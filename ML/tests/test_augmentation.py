"""Synthetic training rows: deterministic, paired with benign look-alikes and disjoint from the probes."""

from collections import Counter
import unittest

from core.request_parser import parse_http_request
import json
import tempfile
from pathlib import Path

import numpy as np

from core.features import Preprocessor
from prism_ml.augmentation import (
    AugmentationSpec,
    GENERATOR_VERSION,
    PLACEMENTS,
    SYNTHETIC_ATTACK_CLASSES,
    generate_synthetic_rows,
    load_synthetic_arrays,
    publish_synthetic_arrays,
    synthetic_rows_digest,
)
from prism_ml.manual_probes import load_probes

# The distinctive payload text of every manual probe. Synthetic rows must not repeat any of it.
PROBE_PAYLOADS = (
    "admin'--", "' OR '1'='1' --", "UNION SELECT username,password_hash", "UNION+ALL+SELECT+NULL",
    "UNION%20ALL%20SELECT", "document.location=", "document.cookie", "alert(document.domain)",
    "etc/passwd", "etc%2fpasswd", "etc/shadow", "nc evil.test", "evil.test", "sleep%2810%29", "sleep(10)",
    "ping -n 21", "ping%20-n%2021", "{{7*7}}", "%7B%7B7*7%7D%7D", "${7*7}", "%24%7B7*7%7D", "evil.test",
)


# Distinctive payload text of the dev probe set (ML/probes/dev_probes_v1.json), which chooses between retraining
# configurations and so must stay independent of the generated rows.
DEV_PAYLOADS = (
    "ps aux", "hostname -f", "$(hostname)", "`uptime`", "etc/issue", "onerror=prompt(8)", "confirm(2)", "cycler",
    "namespace.__init__", "processbuilder", "create_function", "user-data", "gopher://10.1.2.3", "system.ini",
    "etc/hostname", "drop table accounts", "'a'='a", "select version())", "freemarker", "etc%252fissue",
)


class GenerationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rows = generate_synthetic_rows(attack_rows_per_class=60, seed=256)

    def test_every_attack_class_is_present_with_the_requested_count(self):
        counts = Counter(row.class_id for row in self.rows)
        for class_id in SYNTHETIC_ATTACK_CLASSES:
            self.assertEqual(counts[class_id], 60, class_id)

    def test_every_attack_has_a_benign_look_alike_so_wrappers_do_not_leak_the_label(self):
        counts = Counter(row.class_id for row in self.rows)
        self.assertEqual(counts["normal"], 60 * len(SYNTHETIC_ATTACK_CLASSES))
        by_placement = {
            label: Counter(row.placement for row in self.rows if (row.class_id == "normal") == (label == "normal"))
            for label in ("normal", "attack")
        }
        self.assertEqual(set(by_placement["normal"]), set(PLACEMENTS))
        self.assertEqual(set(by_placement["attack"]), set(PLACEMENTS))

    def test_generation_is_deterministic_and_seed_dependent(self):
        again = generate_synthetic_rows(attack_rows_per_class=60, seed=256)
        self.assertEqual(synthetic_rows_digest(self.rows), synthetic_rows_digest(again))
        other = generate_synthetic_rows(attack_rows_per_class=60, seed=257)
        self.assertNotEqual(synthetic_rows_digest(self.rows), synthetic_rows_digest(other))

    def test_rows_are_parseable_http_requests_with_an_inert_target(self):
        for row in self.rows:
            parsed = parse_http_request(row.request_text)
            self.assertIsNotNone(parsed, row.request_text)
            self.assertRegex(row.request_text.split("\n", 1)[0], r"^[A-Z]+ /\S* HTTP/1\.1\r?$")

    def test_no_probe_payload_appears_in_any_synthetic_row(self):
        corpus = generate_synthetic_rows(attack_rows_per_class=400, seed=256)
        for row in corpus:
            lowered = row.request_text.lower()
            for payload in PROBE_PAYLOADS:
                self.assertNotIn(payload.lower(), lowered, payload)

    def test_no_dev_probe_payload_appears_in_any_synthetic_row(self):
        from urllib.parse import unquote_plus

        from prism_ml.manual_probes import DEV_PROBE_FIXTURE

        dev_texts = {probe.request_text.replace("\r\n", "\n") for probe in load_probes(DEV_PROBE_FIXTURE)}
        for row in generate_synthetic_rows(attack_rows_per_class=1200, seed=256):
            self.assertNotIn(row.request_text.replace("\r\n", "\n"), dev_texts)
            lowered = unquote_plus(row.request_text).lower()
            for payload in DEV_PAYLOADS:
                self.assertNotIn(payload.lower(), lowered, payload)

    def test_no_synthetic_request_equals_a_probe_request(self):
        probe_texts = {probe.request_text.replace("\r\n", "\n") for probe in load_probes()}
        for row in self.rows:
            self.assertNotIn(row.request_text.replace("\r\n", "\n"), probe_texts)

    def test_normal_rows_carry_no_attack_marker(self):
        markers = ("<script", "union select", "../", "etc/passwd", "{{", "${", "169.254.169.254", "phpinfo(", "; ls", "| whoami")
        for row in self.rows:
            if row.class_id == "normal":
                lowered = row.request_text.lower()
                for marker in markers:
                    self.assertNotIn(marker, lowered, row.request_text)

    def test_browser_session_headers_appear_equally_on_attack_and_benign_rows(self):
        def share(is_attack: bool) -> float:
            rows = [row for row in self.rows if (row.class_id != "normal") == is_attack]
            return sum("Sec-Fetch-Mode: navigate" in row.request_text for row in rows) / len(rows)

        self.assertGreater(share(True), 0.10)
        self.assertGreater(share(False), 0.10)
        self.assertLess(abs(share(True) - share(False)), 0.15)

    def test_command_injection_is_not_synthesised_because_the_dataset_gives_it_no_distinct_payload(self):
        self.assertNotIn("command_injection", SYNTHETIC_ATTACK_CLASSES)

    def test_generator_version_is_recorded(self):
        self.assertEqual(GENERATOR_VERSION, 2)
        self.assertEqual({row.generator_version for row in self.rows}, {GENERATOR_VERSION})


CLASS_ORDER = (
    "normal", "code_injection", "command_injection", "cross_site_scripting", "os_command_injection",
    "path_traversal", "server_side_request_forgery", "server_side_template_injection", "sql_injection",
)


class ArrayTests(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name)
        self.spec = AugmentationSpec(attack_rows_per_class=12, seed=5)
        rows = generate_synthetic_rows(attack_rows_per_class=12, seed=5)
        self.preprocessor = Preprocessor.fit([row.request_text for row in rows[:40]], schema_version=3)

    def test_publish_records_counts_and_digests_and_loads_back_identically(self):
        evidence = publish_synthetic_arrays(self.spec, self.preprocessor, CLASS_ORDER, self.root / "synthetic.npz")
        self.assertEqual(evidence["generator_version"], GENERATOR_VERSION)
        self.assertEqual(evidence["rows"], 12 * len(SYNTHETIC_ATTACK_CLASSES) * 2)
        self.assertEqual(evidence["class_rows"]["normal"], 12 * len(SYNTHETIC_ATTACK_CLASSES))
        self.assertEqual(evidence["class_rows"]["command_injection"], 0)
        features, labels = load_synthetic_arrays(self.root / "synthetic.npz", evidence, CLASS_ORDER, len(self.preprocessor.feature_names))
        self.assertEqual(features.dtype, np.float64)
        self.assertEqual(labels.dtype, np.int64)
        self.assertEqual(features.shape, (evidence["rows"], 54))
        self.assertTrue(np.isfinite(features).all())
        json.dumps(evidence)

    def test_load_rejects_an_array_file_that_does_not_match_the_recorded_digest(self):
        path = self.root / "synthetic.npz"
        evidence = publish_synthetic_arrays(self.spec, self.preprocessor, CLASS_ORDER, path)
        path.write_bytes(path.read_bytes() + b"x")
        with self.assertRaises(ValueError):
            load_synthetic_arrays(path, evidence, CLASS_ORDER, 54)

    def test_publish_rejects_a_class_order_missing_a_synthetic_class(self):
        with self.assertRaises(ValueError):
            publish_synthetic_arrays(self.spec, self.preprocessor, ("normal", "sql_injection"), self.root / "x.npz")


if __name__ == "__main__":
    unittest.main()
