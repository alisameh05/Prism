from __future__ import annotations

import asyncio
from contextlib import closing
from datetime import datetime, timedelta
from hashlib import sha256
import json
import logging
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient
from httpx import ASGITransport, AsyncClient
import numpy as np
from starlette.types import Receive, Scope, Send

from backend.config import Settings
from backend.main import create_app
from backend.tests.bulk_contract import assert_b5_example, assert_b5_schema, b5_example_text
from backend.tests.test_bundle_and_readiness import build_valid_bundle


VALIDATE = "/api/v1/bulk/validate"
CSV_LIMIT = 5_242_880
MULTIPART_LIMIT = 5_308_416


def multipart_body(content: bytes, disposition: bytes = b'form-data; name="file"') -> bytes:
    return b"--prism-boundary\r\nContent-Disposition: " + disposition + b"\r\n\r\n" + content + b"\r\n--prism-boundary--\r\n"


class TestBulkValidation(unittest.TestCase):
    def setUp(self):
        directory = self.enterContext(tempfile.TemporaryDirectory())
        self.db_path = Path(directory) / "prism.sqlite3"
        self.client = self.create_client()
        self.app = self.client.app

    def upload_csv(self, content: bytes, *, client: TestClient | None = None):
        return (client or self.client).post(VALIDATE, content=content, headers={"Content-Type": "text/csv"})

    def upload_multipart(self, body: bytes):
        return self.client.post(
            VALIDATE, content=body, headers={"Content-Type": "multipart/form-data; boundary=prism-boundary"},
        )

    def create_client(self, *, allow_mocks: bool = False) -> TestClient:
        directory = self.db_path.parent
        app = create_app(Settings(
            db_path=self.db_path,
            bundle_dir=directory / "bundle",
            samples_dir=directory / "samples",
            allow_mocks=allow_mocks,
        ))
        return self.enterContext(TestClient(app, base_url="http://127.0.0.1:8000"))

    def assert_rejected(self, response, status: int, code: str):
        self.assertEqual(response.status_code, status, response.text)
        assert_b5_schema(self, "BulkApiError", response.json())
        self.assertEqual(response.json()["error"]["code"], code)
        self.assertEqual(response.headers["cache-control"], "no-store")

    def stage_ids(self):
        with closing(sqlite3.connect(self.db_path)) as connection:
            return {row[0] for row in connection.execute("SELECT staging_id FROM bulk_staging")}

    def staged_data(self, staging_id: str):
        with closing(sqlite3.connect(self.db_path)) as connection:
            payload = connection.execute(
                "SELECT staged_data FROM bulk_staging WHERE staging_id = ?", (staging_id,),
            ).fetchone()
        return json.loads(payload[0])

    def test_published_upload_examples_match_both_media_types(self):
        client = self.create_client(allow_mocks=True)
        csv_text = b5_example_text("upload-csv", "csv")
        assert_b5_schema(self, "BulkRawCsvUpload", csv_text)
        assert_b5_schema(self, "BulkMultipartUpload", {"file": csv_text})
        csv = csv_text.encode("utf-8")
        invalid = client.post(VALIDATE, content=csv, headers={"Content-Type": "text/plain"})
        self.assert_rejected(invalid, 415, "UNSUPPORTED_MEDIA_TYPE")
        assert_b5_example(self, "unsupported-upload", "BulkApiError", invalid.json())
        raw = self.upload_csv(csv, client=client)
        multipart = client.post(VALIDATE, files={"file": ("sample.csv", csv, "text/csv")})
        for example, response in (("raw-validation", raw), ("multipart-validation", multipart)):
            with self.subTest(example=example):
                self.assertEqual(response.status_code, 200, response.text)
                self.assertEqual(response.headers["cache-control"], "no-store")
                assert_b5_example(self, example, "BulkValidation", response.json())

    def test_trained_label_coverage_counts_only_usable_records_and_preserves_mapping(self):
        build_valid_bundle(self.db_path.parent / "bundle", classes=[
            {"index": 0, "class_id": "normal", "display_label": "Safe Traffic", "source_labels": ["shared"]},
            {"index": 1, "class_id": "malicious", "display_label": "Shared", "source_labels": ["Malicious", "Attack"]},
        ])
        client = self.create_client(allow_mocks=True)
        content = (
            b'request,label\nfirst,"  MaLiCiOuS  "\nsecond," SAFE TRAFFIC "\nthird,AtTaCk\n'
            b'fourth, LEGITIMATE \nfifth,NoRmAl\nsixth,Shared\nseventh,PRIVATE_UNKNOWN_LABEL\n'
            b'eighth,\nninth," \t "\n ,malicious\n' + b'x' * 65_537 + b',normal\n'
        )
        with (
            self.assertNoLogs("prism", level="INFO"),
            patch("core.bundle_loader.LoadedLogisticRegressionHandle.predict") as trained_predict,
            patch("backend.services.inference.predict_mock") as mock_predict,
        ):
            response = self.upload_csv(content, client=client)
        trained_predict.assert_not_called()
        mock_predict.assert_not_called()
        self.assertEqual(response.status_code, 200)
        self.assertNotIn("PRIVATE_UNKNOWN_LABEL", response.text)
        result = response.json()
        self.assertEqual(result["usable_records"], 9)
        self.assertEqual(result["rejections"], [
            {"record_number": 11, "reason": "blank_request"},
            {"record_number": 12, "reason": "request_too_large"},
        ])
        self.assertEqual(result["label_coverage"], {"eligible_count": 5, "unrecognized_count": 2, "absent_count": 2})
        staged = self.staged_data(result["staging_id"])
        self.assertEqual(staged["validation"]["label_coverage"], result["label_coverage"])
        self.assertEqual([row["mapped_reference_class_id"] for row in staged["rows"]], [
            "malicious", "normal", "malicious", "normal", "normal", None, None, None, None,
        ])
        self.assertEqual([row["eval_eligible"] for row in staged["rows"]], [True] * 5 + [False] * 4)
        self.assertEqual([row["evaluation_exclusion_reason"] for row in staged["rows"]], [
            None, None, None, None, None,
            "unrecognized_reference_label", "unrecognized_reference_label",
            "absent_reference_label", "absent_reference_label",
        ])
        self.assertEqual([row["reference_label"] for row in staged["rows"]], [
            "  MaLiCiOuS  ", " SAFE TRAFFIC ", "AtTaCk", " LEGITIMATE ", "NoRmAl", "Shared",
            "PRIVATE_UNKNOWN_LABEL", "", " \t ",
        ])

    def test_labeled_upload_needs_a_trained_map_or_explicit_mocks(self):
        content = b"request,label\nfirst, LeGiTiMaTe \nsecond,PRIVATE_UNKNOWN_LABEL\nthird,MaLiCiOuS\n"
        with self.assertNoLogs("prism", level="INFO"):
            response = self.upload_csv(content)
        self.assert_rejected(response, 503, "MODEL_UNAVAILABLE")
        self.assertNotIn("LeGiTiMaTe", response.text)
        self.assertNotIn("PRIVATE_UNKNOWN_LABEL", response.text)
        self.assertEqual(self.stage_ids(), set())

        unlabeled = self.upload_csv(b"request,label\nusable,\n ,PRIVATE_REJECTED_LABEL")
        self.assertEqual(unlabeled.status_code, 200)
        self.assertEqual(unlabeled.json()["label_coverage"], {
            "eligible_count": 0, "unrecognized_count": 0, "absent_count": 1,
        })
        self.assertIsNone(self.staged_data(unlabeled.json()["staging_id"])["label_map_identity"])

        mocks = self.create_client(allow_mocks=True)
        with patch("backend.services.inference.predict_mock") as mock_predict:
            response = self.upload_csv(content, client=mocks)
        mock_predict.assert_not_called()
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["label_coverage"], {
            "eligible_count": 2, "unrecognized_count": 1, "absent_count": 0,
        })
        staged = self.staged_data(response.json()["staging_id"])
        self.assertEqual([row["mapped_reference_class_id"] for row in staged["rows"]], ["normal", None, "malicious"])
        self.assertRegex(staged["label_map_identity"], r"^[0-9a-f]{64}$")

    def test_mock_only_operation_uses_mock_map_even_with_installed_labels(self):
        bundle = self.db_path.parent / "bundle"
        build_valid_bundle(bundle)
        (bundle / "logistic_regression.npz").unlink()

        client = self.create_client(allow_mocks=True)
        models = client.get("/api/v1/models").json()["models"]
        self.assertEqual([model["source"] for model in models], ["mock", "mock", "mock"])
        response = self.upload_csv(b"request,label\nfirst,malicious\nsecond,sql_injection", client=client)
        self.assertEqual(response.status_code, 200)
        staged = self.staged_data(response.json()["staging_id"])
        self.assertEqual([row["mapped_reference_class_id"] for row in staged["rows"]], ["malicious", None])

    def test_matching_trims_the_supplied_value_and_compares_stored_aliases_case_insensitively(self):
        build_valid_bundle(self.db_path.parent / "bundle", classes=[
            {"index": 0, "class_id": "normal", "display_label": "Normal", "source_labels": ["Routine"]},
            {"index": 1, "class_id": "malicious", "display_label": " Normal ", "source_labels": ["Suspicious"]},
        ])
        client = self.create_client()
        response = self.upload_csv(b"request,label\nvalid, NoRmAl ", client=client)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["label_coverage"]["eligible_count"], 1)
        staged = self.staged_data(response.json()["staging_id"])
        self.assertEqual(staged["rows"][0]["mapped_reference_class_id"], "normal")

    def test_labeled_stage_identity_tracks_changes_to_the_installed_map(self):
        bundle = self.db_path.parent / "bundle"
        build_valid_bundle(bundle)
        content = b"request,label\nvalid,legitimate\n"
        binary_client = self.create_client()
        binary = self.upload_csv(content, client=binary_client)
        self.assertEqual(binary.status_code, 200)
        self.assertEqual(binary.json()["label_coverage"]["eligible_count"], 1)
        binary_identity = self.staged_data(binary.json()["staging_id"])["label_map_identity"]
        self.assertRegex(binary_identity, r"^[0-9a-f]{64}$")

        build_valid_bundle(bundle, bias=np.zeros(3, dtype=np.float64), classes=[
            {"index": 0, "class_id": "normal", "display_label": "Normal", "source_labels": ["Normal"]},
            {"index": 1, "class_id": "first", "display_label": "First", "source_labels": ["First"]},
            {"index": 2, "class_id": "second", "display_label": "Second", "source_labels": ["Second"]},
        ])
        multiclass_client = self.create_client()
        multiclass = self.upload_csv(content, client=multiclass_client)
        self.assertEqual(multiclass.status_code, 200)
        self.assertEqual(multiclass.json()["label_coverage"]["unrecognized_count"], 1)
        multiclass_identity = self.staged_data(multiclass.json()["staging_id"])["label_map_identity"]
        self.assertRegex(multiclass_identity, r"^[0-9a-f]{64}$")
        self.assertNotEqual(multiclass_identity, binary_identity)

        repeated = self.upload_csv(content, client=multiclass_client)
        self.assertEqual(repeated.status_code, 200)
        self.assertEqual(self.staged_data(repeated.json()["staging_id"])["label_map_identity"], multiclass_identity)

    def test_raw_upload_stages_usable_records_without_creating_analysis(self):
        response = self.upload_csv(
            b'\xef\xbb\xbfFull_HTTP_Request,ignored\r\n'
            b'"  GET /demo HTTP/1.1\r\nX-Note: ""one,two""\n\r\n  ",example\r\n'
            b'\r\n   ,example\r\nGET /second HTTP/1.1,example\r\n'
        )
        self.assertEqual(response.status_code, 200)
        result = response.json()
        staging_id = result.pop("staging_id")
        self.assertEqual(result, {
            "file_name": "upload.csv",
            "data_records": 4,
            "usable_records": 2,
            "rejected_records": 2,
            "rejections": [
                {"record_number": 3, "reason": "blank_request"},
                {"record_number": 4, "reason": "blank_request"},
            ],
            "label_coverage": {"eligible_count": 0, "unrecognized_count": 0, "absent_count": 2},
        })
        self.assertEqual(response.headers["cache-control"], "no-store")
        with closing(sqlite3.connect(self.db_path)) as connection:
            stored = connection.execute(
                "SELECT staged_data FROM bulk_staging WHERE staging_id = ?", (staging_id,),
            ).fetchone()
            for table in ("runs", "requests", "alerts", "run_items", "operation_keys"):
                self.assertEqual(connection.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0], 0)
        staged = json.loads(stored[0])
        self.assertEqual(staged["rows"], [
            {"record_number": 2, "request_text": '  GET /demo HTTP/1.1\r\nX-Note: "one,two"\n\r\n  ',
             "reference_label": None, "mapped_reference_class_id": None, "eval_eligible": False,
             "evaluation_exclusion_reason": "absent_reference_label"},
            {"record_number": 5, "request_text": "GET /second HTTP/1.1", "reference_label": None,
             "mapped_reference_class_id": None, "eval_eligible": False,
             "evaluation_exclusion_reason": "absent_reference_label"},
        ])
        self.assertEqual(staged["validation"], result)
        self.assertIsNone(staged["label_map_identity"])

    def test_multipart_uses_basename_and_preserves_supplied_reference(self):
        response = self.create_client(allow_mocks=True).post(VALIDATE, files={
            "file": (r"C:\private\example.csv", b" Class , RaW_ReQuEsT \n Known ,GET /demo HTTP/1.1"),
        })
        self.assertEqual(response.status_code, 200)
        result = response.json()
        self.assertEqual(result["file_name"], "example.csv")
        self.assertEqual(result["label_coverage"], {"eligible_count": 0, "unrecognized_count": 1, "absent_count": 0})
        self.assertNotIn("private", response.text)
        self.assertNotIn("Known", response.text)
        self.assertEqual(self.staged_data(result["staging_id"])["rows"], [
            {"record_number": 2, "request_text": "GET /demo HTTP/1.1", "reference_label": " Known ",
             "mapped_reference_class_id": None, "eval_eligible": False,
             "evaluation_exclusion_reason": "unrecognized_reference_label"},
        ])

    def test_multipart_filename_is_optional_and_uri_or_path_data_is_excluded(self):
        csv = b"request\nGET /demo HTTP/1.1"
        for parameter, expected in (
            (b"", "upload.csv"),
            (b'; filename=""', "upload.csv"),
            (b'; filename="../private/.."', "upload.csv"),
            (b'; filename="../private/bad:name.csv"', "upload.csv"),
            (b'; filename="' + b"x" * 5_000 + b'.csv"', "upload.csv"),
            (b'; filename="../private/notes.csv"', "notes.csv"),
        ):
            with self.subTest(parameter=parameter):
                body = multipart_body(csv, b'form-data; name="file"' + parameter)
                response = self.upload_multipart(body)
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.json()["file_name"], expected)
                self.assertNotIn("private", response.text)

        escaped_path = self.upload_multipart(multipart_body(csv, b'form-data; filename="folder\\\\"; name="file"'))
        self.assertEqual(escaped_path.status_code, 200)
        self.assertEqual(escaped_path.json()["file_name"], "upload.csv")

    def test_multipart_accepts_preamble_transport_padding_and_epilogue(self):
        body = multipart_body(b"request\nGET /demo HTTP/1.1")
        body = b"Optional preamble\r\n" + body.replace(b"--prism-boundary\r\n", b"--prism-boundary \t\r\n")
        body = body.replace(b"--prism-boundary--\r\n", b"--prism-boundary-- \t\r\n") + b"Optional epilogue"
        response = self.upload_multipart(body)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["usable_records"], 1)

    def test_multipart_content_type_accepts_quoted_pairs_and_empty_parameter_slots(self):
        response = self.client.post(
            VALIDATE, content=multipart_body(b"request\nGET /demo HTTP/1.1"),
            headers={"Content-Type": 'multipart/form-data; ; boundary="prism\\-boundary";'},
        )
        self.assertEqual(response.status_code, 200)

    def test_aliases_and_blank_reference_values_are_accepted(self):
        for header in (b"request,Label", b" HTTP_REQUEST , ReFeReNcE_LaBeL ", b"Full_HTTP_Request,label"):
            with self.subTest(header=header):
                response = self.upload_csv(header + b'\nGET /demo HTTP/1.1,"\t  "')
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.json()["label_coverage"], {
                    "eligible_count": 0, "unrecognized_count": 0, "absent_count": 1,
                })

    def test_file_level_errors_never_stage_partial_input(self):
        for content in (
            b"", b"request", b"request\n\n \n", b"request\n\xff", b"irrelevant\ntext",
            b"request,raw_request\ntext,text", b"request,label,class\ntext,label,label",
            b"request,label\nvalid,label\nIRRELEVANT_PRIVATE_CELL", b"request\nvalid\nextra,field",
            b'request\nvalid\n"unterminated', b'request\nvalid\nstray"quote', b'request\n"closed"suffix',
        ):
            with self.subTest(content=content):
                response = self.upload_csv(content)
                self.assert_rejected(response, 422, "INVALID_INPUT")
                self.assertNotIn("IRRELEVANT_PRIVATE_CELL", response.text)
        self.assertEqual(self.stage_ids(), set())

    def test_unsupported_media_and_malformed_multipart_never_stage(self):
        valid = multipart_body(b"request\nGET / HTTP/1.1")
        requests = [
            self.client.post(VALIDATE, content=valid, headers={"Content-Type": "multipart/form-data"}),
            self.upload_multipart(valid[:valid.rindex(b"\r\n--")]),
            self.upload_multipart(valid.replace(b"--prism-boundary--\r\n", b"--prism-boundary--malformed\r\n")),
            self.upload_multipart(valid.replace(b"name=\"file\"", b"name=\"other\"")),
            self.upload_multipart(valid.replace(b'form-data; name="file"', b'form-data; name="file"; filename="bad')),
            self.upload_multipart(valid.replace(b'form-data; name="file"', b'form-data; name="other"; name="file"')),
            self.upload_multipart(b"--prism-boundary--\r\n"),
            self.client.post(VALIDATE, files=[("file", ("one.csv", b"request\nvalid")),
                                              ("file", ("two.csv", b"request\nvalid"))]),
            self.client.post(VALIDATE, files={"file": ("one.csv", b"request\nvalid")}, data={"extra": "value"}),
        ]
        for response in requests:
            self.assert_rejected(response, 422, "INVALID_INPUT")
        with self.assertNoLogs(logging.getLogger(), level="WARNING"):
            malformed = self.upload_multipart(b"not a boundary; private-file.csv")
        self.assert_rejected(malformed, 422, "INVALID_INPUT")
        self.assertNotIn("private-file.csv", malformed.text)
        self.assert_rejected(self.client.post(VALIDATE, json={"file": "csv"}), 415, "UNSUPPORTED_MEDIA_TYPE")
        self.assertEqual(self.stage_ids(), set())

    def test_file_and_multipart_body_byte_limits_are_independent_and_inclusive(self):
        prefix = b"request,ignored\nGET /demo HTTP/1.1,"
        exact = prefix + b"x" * (CSV_LIMIT - len(prefix))
        for upload in (self.upload_csv, lambda csv: self.upload_multipart(multipart_body(csv))):
            self.assertEqual(upload(exact).status_code, 200)
            self.assert_rejected(upload(exact + b"x"), 413, "PAYLOAD_TOO_LARGE")

        body = multipart_body(exact)
        body += b"e" * (MULTIPART_LIMIT - len(body))
        self.assertEqual(self.upload_multipart(body).status_code, 200)
        self.assert_rejected(self.upload_multipart(body + b"e"), 413, "PAYLOAD_TOO_LARGE")
        self.assertEqual(len(self.stage_ids()), 3)

    def test_stream_limits_use_delivered_bytes_and_stop_reading_after_overflow(self):
        async def check():
            async def over_limit(prefix: bytes):
                yield prefix
                yield b"x" * CSV_LIMIT
                yield b"x"
                self.fail("The route read beyond the oversized chunk")

            async def fragmented(body: bytes):
                for octet in body:
                    yield bytes([octet])

            async def oversized_epilogue(body: bytes):
                yield body
                yield b"e" * (MULTIPART_LIMIT - len(body))
                yield b"e"
                self.fail("The route read beyond the oversized multipart body")

            async with AsyncClient(transport=ASGITransport(app=self.app), base_url="http://127.0.0.1:8000") as client:
                csv_headers = {"Content-Type": "text/csv"}
                raw = await client.post(VALIDATE, content=over_limit(b""), headers=csv_headers)
                self.assert_rejected(raw, 413, "PAYLOAD_TOO_LARGE")
                multipart_headers = {"Content-Type": "multipart/form-data; boundary=prism-boundary"}
                prefix = b'--prism-boundary\r\nContent-Disposition: form-data; name="file"\r\n\r\n'
                oversized = await client.post(
                    VALIDATE, content=over_limit(prefix), headers={**multipart_headers, "Content-Length": "2"},
                )
                self.assert_rejected(oversized, 413, "PAYLOAD_TOO_LARGE")
                valid = multipart_body(b"request\nGET /demo HTTP/1.1")
                oversized_body = await client.post(VALIDATE, content=oversized_epilogue(valid), headers=multipart_headers)
                self.assert_rejected(oversized_body, 413, "PAYLOAD_TOO_LARGE")
                self.assertEqual(self.stage_ids(), set())
                small = await client.post(
                    VALIDATE, content=fragmented(valid),
                    headers={**multipart_headers, "Content-Length": str(MULTIPART_LIMIT + 1)},
                )
                self.assertEqual(small.status_code, 200)

        asyncio.run(check())

    def test_unreadable_upload_does_not_stage_the_received_prefix(self):
        async def interrupted_upload(scope: Scope, _receive: Receive, send: Send):
            disconnected = False

            async def receive():
                nonlocal disconnected
                if disconnected:
                    return {"type": "http.disconnect"}
                disconnected = True
                return {"type": "http.request", "body": b"request\nvalid", "more_body": True}

            await self.app(scope, receive, send)

        async def check():
            transport = ASGITransport(app=interrupted_upload)
            async with AsyncClient(transport=transport, base_url="http://127.0.0.1:8000") as client:
                return await client.post(VALIDATE, headers={"Content-Type": "text/csv"})

        self.assert_rejected(asyncio.run(check()), 422, "INVALID_INPUT")
        self.assertEqual(self.stage_ids(), set())

    def test_data_record_limit_counts_blank_records_and_preserves_logical_numbering(self):
        exact = b'request\r\n"GET /demo HTTP/1.1\r\nX-Note: hello"\r\n' + b"\r\n" * 999
        response = self.upload_csv(exact)
        self.assertEqual(response.status_code, 200)
        result = response.json()
        self.assertEqual((result["data_records"], result["usable_records"], result["rejected_records"]), (1000, 1, 999))
        self.assertEqual(result["rejections"][0], {"record_number": 3, "reason": "blank_request"})
        self.assertEqual(result["rejections"][-1], {"record_number": 1001, "reason": "blank_request"})
        self.assert_rejected(self.upload_csv(exact + b"\r\n"), 413, "PAYLOAD_TOO_LARGE")
        self.assertEqual(self.stage_ids(), {result["staging_id"]})

    def test_request_limit_uses_decoded_utf8_bytes_and_keeps_following_rows(self):
        exact = ("é" * 32_768).encode()
        response = self.upload_csv(b'request\n"' + exact + b'"\n"' + exact + b'x"\nGET /later HTTP/1.1')
        self.assertEqual(response.status_code, 200)
        result = response.json()
        self.assertEqual(result["usable_records"], 2)
        self.assertEqual(result["rejections"], [{"record_number": 3, "reason": "request_too_large"}])
        with closing(sqlite3.connect(self.db_path)) as connection:
            payload = connection.execute("SELECT staged_data FROM bulk_staging").fetchone()[0]
        rows = json.loads(payload)["rows"]
        self.assertEqual([row["record_number"] for row in rows], [2, 4])
        self.assertEqual(rows[0]["request_text"].encode(), exact)

    def test_staging_prunes_expired_stages_preserves_active_input_and_sets_expiry(self):
        csv = b"request\nGET /demo HTTP/1.1"
        first = self.upload_csv(csv).json()["staging_id"]
        with closing(sqlite3.connect(self.db_path)) as connection, connection:
            connection.execute(
                "INSERT INTO bulk_staging VALUES ('expired', 'test-input', '{}', ?, ?)",
                ("2000-01-01T00:00:00.000Z", "2000-01-01T00:30:00.000Z"),
            )
            with self.assertRaises(sqlite3.IntegrityError):
                connection.execute("UPDATE bulk_staging SET staged_data = '{}' WHERE staging_id = ?", (first,))

        self.assert_rejected(self.upload_csv(b"request\n"), 422, "INVALID_INPUT")
        self.assertEqual(self.stage_ids(), {first, "expired"})
        second = self.upload_csv(csv).json()["staging_id"]
        self.assertNotEqual(first, second)
        self.assertEqual(self.stage_ids(), {first, second})
        with closing(sqlite3.connect(self.db_path)) as connection:
            for identity, created, expiry in connection.execute("SELECT input_identity, created_at, expires_at FROM bulk_staging"):
                self.assertEqual(identity, sha256(csv).hexdigest())
                self.assertEqual(datetime.fromisoformat(expiry) - datetime.fromisoformat(created), timedelta(minutes=30))

    def test_failed_stage_insert_rolls_back_expiry_cleanup_and_returns_safe_error(self):
        with closing(sqlite3.connect(self.db_path)) as connection, connection:
            connection.execute(
                "INSERT INTO bulk_staging VALUES ('expired', 'test-input', '{}', ?, ?)",
                ("2000-01-01T00:00:00.000Z", "2000-01-01T00:30:00.000Z"),
            )
            connection.execute(
                "CREATE TRIGGER reject_stage BEFORE INSERT ON bulk_staging "
                "BEGIN SELECT RAISE(ABORT, 'PRIVATE_STORAGE_DETAIL'); END"
            )
        client = self.create_client(allow_mocks=True)
        with self.assertLogs("prism", level="INFO") as logs:
            response = self.upload_csv(b"request,label\nPRIVATE_REQUEST_TEXT,PRIVATE_REFERENCE_LABEL", client=client)
        self.assert_rejected(response, 500, "STORAGE_FAILED")
        for marker in ("PRIVATE_STORAGE_DETAIL", "PRIVATE_REQUEST_TEXT", "PRIVATE_REFERENCE_LABEL"):
            self.assertNotIn(marker, response.text)
            self.assertNotIn(marker, "\n".join(logs.output))
        self.assertEqual(self.stage_ids(), {"expired"})

    def test_guarded_host_and_origin_precede_upload_validation(self):
        body = {"content": b"private", "headers": {"Content-Type": "text/plain", "Origin": "https://example.test"}}
        bad_host = self.client.post(VALIDATE, content=body["content"], headers={**body["headers"], "Host": "example.test"})
        self.assert_rejected(bad_host, 400, "INVALID_HOST")
        self.assert_rejected(self.client.post(VALIDATE, **body), 403, "ORIGIN_FORBIDDEN")
        allowed = self.client.post(
            VALIDATE, content=b"request\nvalid",
            headers={"Content-Type": "text/csv", "Origin": "http://127.0.0.1:3000"},
        )
        self.assertEqual(allowed.status_code, 200)
        self.assertEqual(allowed.headers["cache-control"], "no-store")
