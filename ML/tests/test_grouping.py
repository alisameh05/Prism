"""Inert checkpoints for the grouping boundary and stable component IDs."""

import hashlib
import json
from pathlib import Path
import tempfile
import unittest

from prism_ml.data_prep.grouping import GroupLinks, exact_signature, group_rows, structural_signature
from prism_ml.data_prep.wamm import PreparationError


class HttpSignatureTests(unittest.TestCase):
    def test_head_normalization_preserves_body_and_meaningful_head_differences(self):
        first = "GET /items?id=12&v=some%20value HTTP/1.1\r\nHost: local\r\nX-Tag: one\r\nX-Tag: two\r\n\r\nBody\r\n\r\n"
        variant = "get\t /items?id=84&v=some%20value\tHTTP/1.1\nhost:\t local\t\nx-tag:one  \nx-tag:two\n\nBody\r\n\r\n"
        signature = structural_signature(first)
        self.assertIsNotNone(signature)
        self.assertEqual(exact_signature(first), hashlib.sha256(first.encode("utf-8")).digest())
        self.assertNotEqual(exact_signature(first), exact_signature(variant))
        self.assertEqual(signature, structural_signature(variant))
        for old, new in (
            ("/items", "/other"),
            ("id=12", "key=12"),
            ("id=12&v=some%20value", "v=some%20value&id=12"),
            ("%20", "+"),
            ("HTTP/1.1", "HTTP/1.0"),
            ("Host: local", "Host: Local"),
            ("X-Tag: one\r\nX-Tag: two", "X-Tag: two\r\nX-Tag: one"),
            ("X-Tag: one\r\n", ""),
            ("Body\r\n\r\n", "Body\n\n"),
        ):
            with self.subTest(old=old, new=new):
                difference = structural_signature(first.replace(old, new))
                self.assertIsNotNone(difference)
                self.assertNotEqual(signature, difference)

    def test_typed_query_markers_keep_literals_and_delimiters_distinct(self):
        def signature(query):
            return structural_signature(f"GET /items{query} HTTP/1.1")

        digits = signature("?id=12")
        uuid = signature("?id=00112233-4455-6677-8899-aabbccddeeff")
        self.assertEqual(digits, signature("?id=0"))
        self.assertEqual(uuid, signature("?id=FFEEDDCC-BBAA-9988-7766-554433221100"))
        distinct = (
            "?id=digits", "?id=uuid", "?id=%31%32", "?id=١٢", "?id=12=84",
            "?id", "?id=", "?id=+12", "?id=12&", "?id=12;", "?", "",
        )
        self.assertEqual(len({digits, uuid, *(signature(query) for query in distinct)}), len(distinct) + 2)

    def test_accepted_heads_and_exact_only_fallback(self):
        for request in (
            "GET / HTTP/1.0", "GET / HTTP/1.1\n", "GET / HTTP/2",
            "GET / HTTP/2.0\nX-Lesson: inert\n", "OPTIONS * HTTP/3", "GET / HTTP/3.0",
        ):
            self.assertIsNotNone(structural_signature(request))
        for request in (
            "inert note", "GET /", "GET / HTTP/9.9", "GET example.invalid HTTP/1.1",
            "GET * HTTP/1.1", "GET /#fragment HTTP/1.1", "GET / HTTP/1.1\nX-Fold: a\n b",
            "GET / HTTP/1.1\nBad Header: yes", "GET / HTTP/1.1\rBare: value",
            "GET / HTTP/1.1\nNo colon\n\n",
        ):
            with self.subTest(request=request):
                self.assertIsNone(structural_signature(request))


class GroupAssignmentTests(unittest.TestCase):
    def test_indirect_links_and_separate_key_spaces(self):
        links = GroupLinks()
        for exact, structural in ((b"a", None), (b"a", b"x"), (b"b", b"x"), (b"x", None)):
            links.add(exact, structural, "Normal")
        roots = [links.components.find(position) for position in range(4)]
        self.assertEqual(len(set(roots[:3])), 1)
        self.assertNotEqual(roots[0], roots[3])
        self.assertEqual(
            links.group_ids()[0][roots[0]],
            hashlib.sha256(b'["wamm_http_v1","61"]').hexdigest(),
        )

    def test_order_independent_ids_and_exact_only_repeats(self):
        rows = [
            "GET /lesson?n=10 HTTP/1.1",
            "GET /lesson?n=20 HTTP/1.1",
            "GET /separate HTTP/1.1",
            "inert partial",
            "inert partial",
        ]
        records = [
            {"row_id": f"{i:064x}", "request_text": request, "source_label": "Normal", "class_id": "normal"}
            for i, request in enumerate(rows)
        ]
        with tempfile.TemporaryDirectory() as td:
            cleaned = Path(td) / "cleaned.jsonl"
            grouped = Path(td) / "grouped.jsonl"
            assignments = []
            for sequence in (records, list(reversed(records))):
                cleaned.write_text("".join(json.dumps(row) + "\n" for row in sequence), encoding="utf-8")
                aggregate = group_rows(cleaned, grouped, ("normal",), len(rows))
                self.assertEqual(aggregate["exact_only_rows"], 2)
                self.assertEqual(aggregate["exact_repeats"], 1)
                assignments.append({
                    row["row_id"]: row["group_id"]
                    for row in map(json.loads, grouped.read_text(encoding="utf-8").splitlines())
                })
            self.assertEqual(assignments[0], assignments[1])
            self.assertEqual(len(set(assignments[0].values())), 3)
            cleaned.write_text((json.dumps(records[0]) + "\n") * 2, encoding="utf-8")
            with self.assertRaisesRegex(PreparationError, "row IDs or totals"):
                group_rows(cleaned, grouped, ("normal",), 2)
