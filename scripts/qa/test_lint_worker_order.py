#!/usr/bin/env python3
"""Synthetic only: no Gradle, worker or dependency execution."""
import contextlib
import copy
import io
import json
from pathlib import Path
import runpy
import unittest
from unittest.mock import patch


class OrderedLintEngineWitness(unittest.TestCase):
    def fixture(self):
        def jar(group, name, byte):
            return {"cache_labels": [group, name, "31.7.3"], "jar": name + "-31.7.3.jar",
                    "sha256": byte * 64}

        task = {"agp_code": {"origin": "instrumented", "sha256": "3" * 64},
                "version": "31.7.3", "in_process": True, "heap": None,
                "classpath": [jar("com.android.tools.lint", "lint-gradle", "a"),
                              jar("com.android.tools.lint", "lint", "b")]}
        return {"schema": "agp-8.7.3-lint-engine-frozen-files-v2", "status": "ENGINE_FROZEN_FILES_OBSERVED",
                "tasks": {k: copy.deepcopy(task) for k in sorted(helper["WORKER_TASKS"])}}

    @staticmethod
    def encoded(obj):
        return (json.dumps(obj, separators=(",", ":")) + "\n").encode()

    def pair(self, left, right):
        reads = {"left": (self.encoded(left), None), "right": (self.encoded(right), None)}
        output = io.StringIO()
        with patch.dict(helper["worker_pair"].__globals__, {"checked_file": lambda p, _cap: reads[p]}):
            with contextlib.redirect_stdout(output):
                helper["worker_pair"]("left", "right")
        return output.getvalue().strip()

    def test_artifact_order_is_semantic(self):
        left = self.fixture()
        right = self.fixture()
        self.assertEqual(self.pair(left, right), "ENGINE_FROZEN_FILES_EQUAL")
        for task in right["tasks"].values():
            task["classpath"].reverse()
        self.assertEqual(self.pair(left, right), "ENGINE_FROZEN_FILES_DIFFERENT")

    def test_actual_digest_and_settings_change_comparison(self):
        before = self.fixture()
        for field in ("digest", "process-isolation", "defining-agp-jar"):
            with self.subTest(field=field):
                after = self.fixture()
                for task in after["tasks"].values():
                    if field == "digest":
                        task["classpath"][1]["sha256"] = "c" * 64
                    elif field == "process-isolation":
                        task["in_process"] = False
                    else:
                        task["agp_code"]["sha256"] = "4" * 64
                self.assertEqual(self.pair(before, after), "ENGINE_FROZEN_FILES_DIFFERENT")

    def test_incomplete_cannot_equal(self):
        record = {"schema": helper["WORKER_SCHEMA"], "status": "ENGINE_FROZEN_FILES_INCOMPLETE"}
        self.assertEqual(self.pair(record, record), "ENGINE_FROZEN_FILES_INCOMPLETE")
        self.assertEqual(self.pair(self.fixture(), record), "ENGINE_FROZEN_FILES_INCOMPLETE")

    def test_old_resolution_receipt_and_fabricated_variant_identity_rejected(self):
        old = self.fixture()
        old["schema"] = "agp-8.7.3-lint-engine-inputs-v1"
        with self.assertRaises(ValueError):
            helper["worker_shape"](self.encoded(old))
        fabricated = self.fixture()
        for task in fabricated["tasks"].values():
            task["classpath"][0]["variant_owner"] = ["group", "artifact", "version"]
        with self.assertRaises(ValueError):
            helper["worker_shape"](self.encoded(fabricated))

    def test_missing_ambiguous_malformed_or_path_containing_receipt_rejected(self):
        for kind in ("missing task", "distinct same-key loader", "duplicated jar", "missing root",
                     "artifact path", "dot cache label", "wrong root jar", "wrong engine", "forged raw AGP digest", "numeric boolean"):
            with self.subTest(kind=kind):
                payload = self.fixture()
                task = payload["tasks"][":app:lintReportDebug"]
                if kind == "missing task":
                    payload["tasks"].pop(":app:lintReportDebug")
                elif kind == "distinct same-key loader":
                    task["classpath"].reverse()
                elif kind == "duplicated jar":
                    task["classpath"].append(task["classpath"][0])
                elif kind == "missing root":
                    task["classpath"].pop(0)
                elif kind == "artifact path":
                    task["classpath"][0]["jar"] = "/private/absolute.jar"
                elif kind == "dot cache label":
                    task["classpath"][1]["cache_labels"][0] = ".."
                elif kind == "wrong root jar":
                    task["classpath"][0]["jar"] = "incorrect.jar"
                elif kind == "wrong engine":
                    task["version"] = "31.7.4"
                elif kind == "forged raw AGP digest":
                    task["agp_code"]["origin"] = "raw"
                else:
                    task["in_process"] = 1
                with self.assertRaises(ValueError):
                    helper["worker_shape"](self.encoded(payload))


if __name__ == "__main__":
    helper = runpy.run_path(str(Path(__file__).with_name("lint_pair_receipt.py")))
    unittest.main()
