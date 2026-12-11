"""Feature schema v3: header-aware attack vocabulary and a scaling policy that keeps rare features bounded."""

from __future__ import annotations

import json
from pathlib import Path
import time
import unittest

import numpy as np

from core.contracts import SUPPORTED_FEATURE_SCHEMA_VERSION, SUPPORTED_FEATURE_SCHEMA_VERSIONS
from core.features import FEATURE_NAMES_V2, FEATURE_NAMES_V3, Preprocessor, extract_raw_features

PROBES = json.loads((Path(__file__).resolve().parents[2] / "ML" / "probes" / "manual_probes_v1.json").read_text("utf-8"))["probes"]
PROBE = {probe["probe_id"]: probe["request_text"] for probe in PROBES}

BROWSER_HEADERS = (
    "Host: www.example-news.test\n"
    "User-Agent: Mozilla/5.0 (X11; Ubuntu; Linux x86_64; rv:70.0) Gecko/20100101 Firefox/70.0\n"
    "Accept: text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,*/*;q=0.8\n"
    "Accept-Language: en-US,en;q=0.5\n"
    "Accept-Encoding: gzip, deflate\n"
)


def v3(text: str) -> dict[str, float]:
    vector = extract_raw_features(text, schema_version=3)
    return dict(zip(FEATURE_NAMES_V3, vector.tolist()))


def request(target: str = "/", extra_headers: str = "", body: str = "", method: str = "GET") -> str:
    return f"{method} {target} HTTP/1.1\n{BROWSER_HEADERS}{extra_headers}\n{body}"


class SchemaRegistryTests(unittest.TestCase):
    def test_v3_is_supported_and_is_the_default(self) -> None:
        self.assertEqual(SUPPORTED_FEATURE_SCHEMA_VERSIONS, (1, 2, 3))
        self.assertEqual(SUPPORTED_FEATURE_SCHEMA_VERSION, 3)

    def test_v3_keeps_the_54_v2_names_in_order(self) -> None:
        self.assertEqual(FEATURE_NAMES_V3, FEATURE_NAMES_V2)
        self.assertEqual(extract_raw_features(request(), schema_version=3).shape, (54,))

    def test_v2_extractor_is_unchanged(self) -> None:
        # The v2 false positive stays reproducible so installed v2 bundles keep their behaviour.
        names = dict(zip(FEATURE_NAMES_V2, extract_raw_features(PROBE["BN1"], schema_version=2).tolist()))
        self.assertGreater(names["log_sql_comment"], 0.0)


class HeaderSyntaxIsNotEvidenceTests(unittest.TestCase):
    def test_accept_header_wildcards_are_not_sql_comments(self) -> None:
        self.assertEqual(v3(request())["log_sql_comment"], 0.0)

    def test_bare_comment_closers_are_not_sql_comments(self) -> None:
        self.assertEqual(v3(request("/a?x=*/")) ["log_sql_comment"], 0.0)

    def test_referer_and_origin_urls_are_not_url_scheme_evidence(self) -> None:
        headers = "Referer: http://blog.example.test/blog/\nOrigin: https://blog.example.test\n"
        features = v3(request(extra_headers=headers))
        self.assertEqual(features["log_url_scheme"], 0.0)
        self.assertEqual(features["log_internal_host"], 0.0)

    def test_host_localhost_is_not_an_internal_host_payload(self) -> None:
        text = "GET / HTTP/1.1\nHost: localhost:3000\nAccept: */*\n\n"
        self.assertEqual(v3(text)["log_internal_host"], 0.0)

    def test_cookie_values_with_percent_escapes_are_not_attacks(self) -> None:
        headers = "Cookie: wordpress_test_cookie=WP%20Cookie%20check; PHPSESSID=3f1c2b9a8d7e6f5a4b3c2d1e0f9a8b7c\n"
        features = v3(request(extra_headers=headers))
        for name in FEATURE_NAMES_V3[FEATURE_NAMES_V3.index("log_sql_keyword"):]:
            self.assertEqual(features[name], 0.0, name)

    def test_normal_probes_have_no_attack_vocabulary(self) -> None:
        for probe_id in ("A1", "A2", "A3", "BN1", "BN2"):
            features = v3(PROBE[probe_id])
            for name in FEATURE_NAMES_V3[FEATURE_NAMES_V3.index("log_sql_comment"):]:
                if name == "log_sql_keyword":
                    continue
                self.assertEqual(features[name], 0.0, f"{probe_id} {name}")

    def test_multipart_boundaries_are_not_sql_comments(self) -> None:
        body = '--XyZ123boundary\nContent-Disposition: form-data; name="a"\n\nhello\n--XyZ123boundary--\n'
        text = request("/upload", "Content-Type: multipart/form-data; boundary=XyZ123boundary\n", body, "POST")
        self.assertEqual(v3(text)["log_sql_comment"], 0.0)

    def test_json_arrays_are_not_template_markers(self) -> None:
        text = request("/api/x", "Content-Type: application/json\n", '{"ids": [[1, 2], [3, 4]], "n": {"a": {"b": 1}}}', "POST")
        self.assertEqual(v3(text)["log_template_marker"], 0.0)


class AttackEvidenceIsStillDetectedTests(unittest.TestCase):
    def assertFires(self, text: str, name: str) -> None:
        self.assertGreater(v3(text)[name], 0.0, name)

    def test_sql_line_comments(self) -> None:
        self.assertFires(request("/x?u=admin'--"), "log_sql_comment")
        self.assertFires(request("/x?u=1%27%20or%201=1%20--%20"), "log_sql_comment")
        self.assertFires(request("/x?id=1;--"), "log_sql_comment")
        self.assertFires(request("/x?u=admin'%23"), "log_sql_comment")

    def test_sql_block_comments(self) -> None:
        self.assertFires(request("/x?id=1/**/union/**/select/**/1"), "log_sql_comment")
        self.assertFires(request("/x?id=1/*!50000select*/1"), "log_sql_comment")
        self.assertFires(request("/x?u=admin'/*"), "log_sql_comment")

    def test_obfuscated_sql_keywords_are_still_keywords(self) -> None:
        self.assertFires(request("/x?id=1/**/union/**/select/**/1"), "log_sql_keyword")
        self.assertFires(request("/x?id=1/*!50000select*/1"), "log_sql_keyword")
        self.assertFires(request("/x?id=1%2520UNION%2520SELECT%25201"), "log_sql_keyword")

    def test_comment_payload_in_a_cookie_or_body_is_seen(self) -> None:
        self.assertFires(request(extra_headers="Cookie: u=admin'--\n"), "log_sql_comment")
        self.assertFires(request("/login", "Content-Type: application/x-www-form-urlencoded\n", "u=admin'--&p=x", "POST"), "log_sql_comment")

    def test_a_malformed_accept_header_is_still_scanned(self) -> None:
        text = "GET / HTTP/1.1\nHost: a.test\nAccept: x' or 1=1 --\n\n"
        self.assertFires(text, "log_sql_comment")

    def test_ssrf_urls_in_parameters(self) -> None:
        self.assertFires(request("/fetch?url=http://169.254.169.254/latest/meta-data/"), "log_url_scheme")
        self.assertFires(request("/fetch?url=http://169.254.169.254/latest/meta-data/"), "log_internal_host")
        self.assertFires(request("/fetch?url=file:///etc/passwd"), "log_url_scheme")
        self.assertFires(request("/fetch?url=gopher://127.0.0.1:6379/_INFO"), "log_url_scheme")
        self.assertFires(request("/fetch?url=http%3A%2F%2Flocalhost%3A8080%2Fadmin"), "log_internal_host")
        self.assertFires(request("/fetch?url=http://2130706433/"), "log_internal_host")
        self.assertFires(request("/fetch?url=//evil.test/x"), "log_url_scheme")

    def test_ssrf_url_inside_a_referer_query_is_seen(self) -> None:
        text = request(extra_headers="Referer: http://blog.example.test/x?next=http://169.254.169.254/\n")
        self.assertFires(text, "log_internal_host")

    def test_referer_with_userinfo_is_scanned_whole(self) -> None:
        text = request(extra_headers="Referer: http://user@127.0.0.1/\n")
        self.assertFires(text, "log_url_scheme")

    def test_xss_and_entity_encodings(self) -> None:
        self.assertFires(request("/c?a=%3Cscript%3Ealert(1)%3C/script%3E"), "log_xss_tag")
        self.assertFires(request("/c?a=%253Cscript%253E"), "log_xss_tag")
        self.assertFires(request("/c?a=&lt;script&gt;alert(1)&lt;/script&gt;"), "log_xss_tag")
        self.assertFires(request("/c?a=<img src=x onerror=alert(1)>"), "log_xss_script")

    def test_traversal_encodings(self) -> None:
        self.assertFires(request("/f?p=..%2f..%2fetc%2fpasswd"), "log_traversal_sequence")
        self.assertFires(request("/f?p=%252e%252e%252f%252e%252e%252fetc%252fpasswd"), "log_traversal_sequence")
        self.assertFires(request("/f?p=..%5c..%5cwindows%5cwin.ini"), "log_sensitive_path")

    def test_shell_and_template_and_code(self) -> None:
        self.assertFires(request("/p", "Content-Type: application/x-www-form-urlencoded\n", "host=1;cat /etc/passwd", "POST"), "log_shell_command")
        self.assertFires(request("/p?x=$(id)"), "log_shell_substitution")
        self.assertFires(request(extra_headers="Cookie: lang=en%7B%7B7*7%7D%7D\n"), "log_template_marker")
        self.assertFires(request(extra_headers="Cookie: g=%24%7B7*7%7D\n"), "log_template_marker")
        self.assertFires(request("/p?x=<%= 7*7 %>"), "log_template_marker")
        self.assertFires(request("/p?x=phpinfo()"), "log_code_exec_call")
        self.assertFires(request("/p?x=<!ENTITY xxe SYSTEM \"file:///etc/passwd\">"), "log_xml_entity")

    def test_total_matches_the_group_counts(self) -> None:
        features = v3(request("/a?x=<script>alert(1)</script>&f=../../etc/passwd"))
        groups = FEATURE_NAMES_V3[FEATURE_NAMES_V3.index("log_sql_keyword"):FEATURE_NAMES_V3.index("log_attack_vocab_total")]
        expected = np.log1p(sum(np.expm1(features[name]) for name in groups))
        self.assertAlmostEqual(features["log_attack_vocab_total"], float(expected), places=12)


class VocabularyBreadthTests(unittest.TestCase):
    """Added after the dev probe set showed missed commands, SQL prose false alarms and a missing template form."""

    def fires(self, text: str, name: str) -> bool:
        return v3(text)[name] > 0.0

    def test_prose_that_sounds_like_sql_is_not_a_keyword_or_comment(self) -> None:
        body = '{"bio": "Please select a plan from the list below; where possible I order by price -- thanks"}'
        text = request("/api/v2/profile", "Content-Type: application/json\n", body, "PATCH")
        features = v3(text)
        self.assertEqual(features["log_sql_keyword"], 0.0)
        self.assertEqual(features["log_sql_comment"], 0.0)
        self.assertEqual(v3(request("/c?text=Great+post+--+really+enjoyed+it"))["log_sql_comment"], 0.0)
        self.assertEqual(v3(request("/h?q=how+to+compute+the+union+of+two+sets"))["log_sql_keyword"], 0.0)

    def test_real_sql_still_counts_as_keyword_and_comment(self) -> None:
        for target in (
            "/x?id=1%20union%20select%201,2", "/x?id=1;select%20version()", "/x?q=select%20*%20from%20users",
            "/x?q=select%20username,password%20from%20users", "/x?id=1%20order%20by%205", "/x?id=1%20or%201=1%20where%20id=1",
            "/x?id=1%20and%20sleep(5)", "/x?id=1%20waitfor%20delay%20'0:0:5'",
        ):
            self.assertTrue(self.fires(request(target), "log_sql_keyword"), target)
        for target in ("/x?id=1--", "/x?id=1%20--%20", "/x?id=1%20--+-", "/x?id=1%27--&p=2", "/x?id=1%20--"):
            self.assertTrue(self.fires(request(target), "log_sql_comment"), target)

    def test_dashes_that_are_not_comments(self) -> None:
        for target in ("/x?s=-----", "/x?rule=%0A-----%0A", "/x?a=b---c", "/x?t=a-b--c"):
            self.assertFalse(self.fires(request(target), "log_sql_comment"), target)

    def test_more_shell_commands_after_a_separator(self) -> None:
        for payload in ("8.8.8.8 && ps aux", "example.test;hostname -f", "x|uptime", "$(hostname)", "`printenv`", "\"&sleep 15&\"", "a;env", "a;pwd"):
            text = request("/t", "Content-Type: application/x-www-form-urlencoded\n", "h=" + payload, "POST")
            self.assertTrue(self.fires(text, "log_shell_command"), payload)

    def test_command_like_names_in_cookies_and_user_agents_are_not_shell_commands(self) -> None:
        for headers in (
            "Cookie: a=1; id=5; ps=2; env=prod; date=today; find=x\n",
            "User-Agent: Mozilla/5.0 (compatible; MSIE 11.0; Windows NT 6.3; Trident/7.0; Touch; rv:11.0) like Gecko\n",
            "Cookie: sid=1; type=a; dir=ltr; ip=1.2.3.4\n",
        ):
            self.assertFalse(self.fires(request(extra_headers=headers), "log_shell_command"), headers)
        self.assertFalse(self.fires(request("/s?id=7&type=book&dir=asc&ps=20"), "log_shell_command"))

    def test_template_directives_and_php_code_calls(self) -> None:
        self.assertTrue(self.fires(request("/p?t=<#assign ex=1>"), "log_template_marker"))
        self.assertTrue(self.fires(request("/p?x=create_function('', $a)"), "log_code_exec_call"))
        self.assertTrue(self.fires(request("/p?x=call_user_func_array('f', $a)"), "log_code_exec_call"))
        self.assertFalse(self.fires(request("/p?x=ib+create+function+list"), "log_code_exec_call"))


class LineEndingAndSafetyTests(unittest.TestCase):
    def test_every_probe_has_identical_vectors_for_lf_and_crlf(self) -> None:
        for probe in PROBES:
            lf = probe["request_text"]
            np.testing.assert_array_equal(
                extract_raw_features(lf, schema_version=3),
                extract_raw_features(lf.replace("\n", "\r\n"), schema_version=3),
                probe["probe_id"],
            )

    def test_hostile_inputs_finish_quickly(self) -> None:
        hostile = [
            "GET /" + "/*" * 50_000 + " HTTP/1.1\nHost: a\n\n",
            "GET /" + "{{" * 50_000 + " HTTP/1.1\nHost: a\n\n",
            "GET /" + "%25" * 30_000 + " HTTP/1.1\nHost: a\n\n",
            "POST /x HTTP/1.1\nHost: a\n\n" + "'-- " * 25_000,
            "GET / HTTP/1.1\nAccept: " + "a/b," * 25_000 + "\n\n",
            "GET / HTTP/1.1\nReferer: http://" + "a" * 100_000 + "\n\n",
        ]
        for text in hostile:
            started = time.perf_counter()
            vector = extract_raw_features(text, schema_version=3)
            self.assertTrue(np.isfinite(vector).all())
            self.assertLess(time.perf_counter() - started, 3.0)


class ScalingPolicyTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        # Mostly GET traffic with a handful of rare-method and rare-evidence rows, like the WAMM training split.
        common = [
            request(f"/p/{'x' * (i % 23)}{i}?q={'Ab1' * (i % 17)}&n={i}", f"Cookie: s={'z' * (i % 31)}\n", "" if i % 5 else f"id={i}", "GET" if i % 5 else "POST")
            for i in range(400)
        ]
        rare = [request("/x", method="PUT"), request("/y", method="DELETE"), request("/z?a=<script>alert(1)</script>")]
        cls.pre3 = Preprocessor.fit(common + rare, schema_version=3)
        cls.pre2 = Preprocessor.fit(common + rare, schema_version=2)

    def test_rare_method_and_vocabulary_columns_stay_bounded(self) -> None:
        for method in ("GET", "POST", "PUT", "DELETE", "PATCH", "OPTIONS", "TRACE"):
            z = self.pre3.transform_one(PROBE["A3"].replace("PUT ", f"{method} ", 1))
            governed = list(range(7, 12)) + list(range(FEATURE_NAMES_V3.index("log_sql_keyword"), len(FEATURE_NAMES_V3)))
            self.assertLess(float(np.max(np.abs(z[governed]))), 6.0, method)
            for name in ("method_get", "method_post", "method_put", "method_delete", "method_other"):
                self.assertLessEqual(abs(float(z[FEATURE_NAMES_V3.index(name)])), 1.0, f"{method} {name}")

    def test_v2_scaling_is_unchanged_and_shows_the_problem(self) -> None:
        z = self.pre2.transform_one(PROBE["A3"])
        self.assertGreater(abs(float(z[FEATURE_NAMES_V2.index("method_put")])), 10.0)

    def test_dense_features_are_still_standardised(self) -> None:
        index = FEATURE_NAMES_V3.index("log_request_length")
        self.assertNotEqual(float(self.pre3.mean[index]), 0.0)
        self.assertNotEqual(float(self.pre3.std[index]), 1.0)

    def test_passthrough_columns_store_identity_parameters(self) -> None:
        for name in ("method_put", "method_delete", "log_xss_tag"):
            index = FEATURE_NAMES_V3.index(name)
            self.assertEqual((float(self.pre3.mean[index]), float(self.pre3.std[index])), (0.0, 1.0), name)

    def test_the_policy_is_data_driven_not_method_specific(self) -> None:
        # With PUT common enough to be a real category, it is still binary, so it is still passed through.
        rows = [request(f"/p/{i}", method="PUT" if i % 2 else "GET") for i in range(200)]
        pre = Preprocessor.fit(rows, schema_version=3)
        index = FEATURE_NAMES_V3.index("method_put")
        self.assertEqual((float(pre.mean[index]), float(pre.std[index])), (0.0, 1.0))

    def test_round_trip_through_the_bundle_format(self) -> None:
        restored = Preprocessor.from_dict(json.loads(json.dumps(self.pre3.to_dict())))
        np.testing.assert_array_equal(restored.transform_one(PROBE["A3"]), self.pre3.transform_one(PROBE["A3"]))
        self.assertEqual(restored.feature_schema_version, 3)


if __name__ == "__main__":
    unittest.main()
