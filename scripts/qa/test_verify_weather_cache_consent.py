#!/usr/bin/env python3
"""Synthetic controller receipt tests: no Gradle, network, or Android execution."""
import contextlib
import io
import json
import sys
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import verify_weather_cache_consent as gate


def failure(extra=""):
    node = ET.Element("failure", type=gate.RED_TYPE, message=gate.RED_TYPE + ": " + gate.RED_MESSAGE)
    test = gate.RED_CLASS + "." + gate.RED_METHOD
    node.text = (
        gate.RED_TYPE + ": " + gate.RED_MESSAGE + "\n"
        "\tat org.junit.Assert.fail(Assert.java:89)\n"
        f"\tat {test}$assertCacheOnly(WeatherExplicitRecheckUiTest.kt:121)\n"
        f"\tat {test}(WeatherExplicitRecheckUiTest.kt:125)\n"
        + extra
    )
    return node


DIAGNOSTIC = b"> There were failing tests. See the report at: file:///synthetic/index.html"
FAILURE_HEADING = b"FAILURE: Build failed with an exception."
WHAT = b"* What went wrong:"
TEST_FAILURE = b"Execution failed for task ':app:testDebugUnitTest'."
OTHER_FAILURE = b"Execution failed for task ':app:compileDebugKotlin'."
END_FAIL = b"DV_WEATHER_CONSENT_RUNTIME_END_FAILED"
END_OK = b"DV_WEATHER_CONSENT_RUNTIME_END_OK"
BEGIN = b"DV_WEATHER_CONSENT_RUNTIME_BEGIN"


def failed_log(stanza=None):
    if stanza is None:
        stanza = [FAILURE_HEADING, b"", WHAT, TEST_FAILURE, DIAGNOSTIC]
    return [
        gate.OFFLINE, gate.GRAPH, BEGIN,
        b"> Task :app:testDebugUnitTest FAILED", END_FAIL, b"",
        *stanza,
        b"", b"* Try:", b"> Run with --scan to get full insights.", b"BUILD FAILED in 12s",
    ]


def green_log():
    return [gate.OFFLINE, gate.GRAPH, BEGIN, b"> Task :app:testDebugUnitTest", END_OK,
            b"BUILD SUCCESSFUL in 12s"]


def test_suite():
    suite = ET.Element("testsuite", name=gate.RED_CLASS, tests="1", failures="0", errors="0", skipped="0")
    row = ET.SubElement(suite, "testcase", classname=gate.RED_CLASS, name=gate.RED_METHOD)
    return suite, row


def collect_fixture(suite):
    with TemporaryDirectory() as tmp:
        path = Path(tmp) / "report.xml"
        ET.ElementTree(suite).write(path, encoding="utf-8")
        return gate.collect_class(path, gate.RED_CLASS, [gate.RED_METHOD], 0)


class ReceiptTest(unittest.TestCase):
    def proof(self, lines, code):
        with patch.object(gate, "bounded", return_value=b"\n".join(lines) + b"\n"):
            gate.stage_proof("offline", Path("/unused"), exit_code=code)

    def test_existing_success_contracts_are_kept(self):
        self.proof(failed_log(), 1)
        self.proof(green_log(), 0)
        self.assertTrue(gate.is_intended_red(failure()))
        self.assertEqual(gate.verdict("RED", ["FAIL"], 1, True), ("FAIL", "EXPECTED_RED_CONTROL_ACCEPTED", 0))
        self.assertEqual(gate.verdict("GREEN", ["PASS"] * 12, 0, False), ("PASS", "GREEN_ACCEPTED", 0))
        self.assertEqual(gate.verdict("RED", ["FAIL"], 1, False), ("FAIL", "UNEXPECTED_TEST_FAILURE", 1))
        self.assertEqual(gate.verdict("GREEN", ["FAIL"] + ["PASS"] * 11, 1, False),
                         ("FAIL", "UNEXPECTED_TEST_FAILURE", 1))

    def test_old_false_accept_with_unrelated_gradle_task_stanza_is_blocked(self):
        with self.assertRaises(gate.Invalid):
            self.proof(failed_log([FAILURE_HEADING, WHAT, OTHER_FAILURE, DIAGNOSTIC]), 1)

    def test_old_false_accept_with_multiple_gradle_failures_is_blocked(self):
        multiple = b"FAILURE: Build completed with 2 failures."
        duplicate_heading = [FAILURE_HEADING, WHAT, TEST_FAILURE, DIAGNOSTIC,
                             FAILURE_HEADING, WHAT, OTHER_FAILURE, b"> Compilation error"]
        for stanza in ([multiple, WHAT, TEST_FAILURE, DIAGNOSTIC, WHAT, OTHER_FAILURE, b"> Compilation error"],
                       duplicate_heading,
                       [FAILURE_HEADING, WHAT, TEST_FAILURE, DIAGNOSTIC, b"    " + OTHER_FAILURE]):
            with self.subTest(stanza=stanza), self.assertRaises(gate.Invalid):
                self.proof(failed_log(stanza), 1)

    def test_old_false_accept_with_suppressed_exception_is_unattributed(self):
        self.assertFalse(gate.is_intended_red(failure("\tSuppressed: java.lang.Exception: unexpected\n")))

    def test_old_false_accept_with_unrelated_cause_is_unattributed(self):
        self.assertFalse(gate.is_intended_red(failure("Caused by: java.lang.Exception: unrelated\n")))

    def test_nested_exception_node_cannot_orphan_the_attributed_red_frame(self):
        node = failure()
        ET.SubElement(node, "exception").text = "unrelated cause"
        self.assertFalse(gate.is_intended_red(node))

    def test_execution_receipts_cannot_be_missing_reversed_duplicated_or_wrong(self):
        for rows, code in (
            ([gate.OFFLINE, gate.GRAPH], 1),
            ([x for x in failed_log() if x != BEGIN], 1),
            ([x for x in failed_log() if x != END_FAIL], 1),
            (failed_log() + [END_FAIL], 1),
            ([END_FAIL] + [x for x in failed_log() if x != END_FAIL], 1),
            (failed_log(), 0),
            (green_log(), 1),
            (failed_log(), 124),
        ):
            with self.subTest(rows=rows, code=code), self.assertRaises(gate.Invalid):
                self.proof(rows, code)

    def test_stanza_must_have_one_diagnostic_directly_under_the_admitted_task(self):
        for stanza in ([FAILURE_HEADING, WHAT, TEST_FAILURE],
                       [FAILURE_HEADING, WHAT, DIAGNOSTIC, TEST_FAILURE],
                       [FAILURE_HEADING, WHAT, TEST_FAILURE, DIAGNOSTIC, DIAGNOSTIC],
                       [FAILURE_HEADING, WHAT, TEST_FAILURE, b"> Worker crashed", DIAGNOSTIC],
                       [FAILURE_HEADING, WHAT, TEST_FAILURE, DIAGNOSTIC, b"> Worker crashed"]):
            with self.subTest(stanza=stanza), self.assertRaises(gate.Invalid):
                self.proof(failed_log(stanza), 1)

    def test_hidden_failed_task_row_and_log_cause_are_rejected(self):
        for extra in (b"> Task :app:compileDebugKotlin FAILED",
                      b"  Suppressed: java.lang.Exception: unrelated",
                      b"Caused by: java.lang.Exception: unrelated"):
            with self.subTest(extra=extra), self.assertRaises(gate.Invalid):
                self.proof(failed_log() + [extra], 1)

    def test_zero_exit_does_not_cover_up_error_stanzas(self):
        for extra in (OTHER_FAILURE, FAILURE_HEADING, DIAGNOSTIC, b"> Task :app:compileDebugKotlin FAILED"):
            with self.subTest(extra=extra), self.assertRaises(gate.Invalid):
                self.proof(green_log() + [extra], 0)


    def test_exact_runtime_marker_must_precede_failure_and_cannot_have_a_padded_alias(self):
        for early, late in ((b" \t" + END_FAIL, END_FAIL), (END_FAIL, b" " + END_FAIL),
                            (END_FAIL, END_FAIL + b"\t")):
            rows = [early if row == END_FAIL else row for row in failed_log()] + [late]
            with self.subTest(early=early, late=late), self.assertRaises(gate.Invalid):
                self.proof(rows, 1)
        green = green_log() + [b" " + END_OK]
        with self.assertRaises(gate.Invalid):
            self.proof(green, 0)

    def test_only_one_gradle_failed_footer_after_the_diagnostic_is_admitted(self):
        rows = failed_log()
        footer = rows[-1]
        cases = (rows[:-1], rows + [footer], rows + [b" " + footer],
                 rows[:-1] + [b"BUILD FAILED in unknown-time"], [footer] + rows[:-1])
        for bad in cases:
            with self.subTest(bad=bad), self.assertRaises(gate.Invalid):
                self.proof(bad, 1)

    def test_a_nonlocal_or_incomplete_test_report_does_not_attribute_red(self):
        for value in (b"https://example.invalid/index.html", b"file://foreign/index.html",
                      b"file:///", b"/not-a-file-url/index.html", b"file:///tmp/bad%zz/index.html",
                      b"file:///tmp/report.txt"):
            rows = [gate.TEST_DIAGNOSTIC + value if row == DIAGNOSTIC else row for row in failed_log()]
            with self.subTest(value=value), self.assertRaises(gate.Invalid):
                self.proof(rows, 1)

    def test_nested_junit_status_tags_or_count_lookalikes_are_not_passes(self):
        for parent_tag in ("suite-output", "properties", "case-output", "case-result"):
            for child_tag in ("failure", "error", "skipped", "failures"):
                suite, row = test_suite()
                if parent_tag == "suite-output":
                    parent = ET.SubElement(suite, "system-out")
                elif parent_tag == "properties":
                    parent = ET.SubElement(ET.SubElement(suite, "properties"), "property",
                                           name="a", value="b")
                elif parent_tag == "case-output":
                    parent = ET.SubElement(row, "system-err")
                else:
                    parent = ET.SubElement(row, "skipped")
                    suite.set("skipped", "1")
                ET.SubElement(parent, child_tag)
                with self.subTest(parent_tag=parent_tag, child_tag=child_tag), self.assertRaises(gate.Invalid):
                    collect_fixture(suite)

    def test_suite_totals_must_be_exact_not_a_nested_count_lookalike(self):
        for key in ("tests", "failures", "errors", "skipped"):
            for value in (None, "2", "00"):
                suite, _ = test_suite()
                if value is None:
                    del suite.attrib[key]
                else:
                    suite.set(key, value)
                with self.subTest(key=key, value=value), self.assertRaises(gate.Invalid):
                    collect_fixture(suite)

    def test_nested_count_attributes_do_not_belong_to_any_child(self):
        for key in ("tests", "failures", "errors", "skipped"):
            for place in ("testcase", "property"):
                suite, row = test_suite()
                child = row if place == "testcase" else ET.SubElement(ET.SubElement(suite, "properties"),
                                                                         "property", name="a", value="b")
                child.set(key, "0")
                with self.subTest(key=key, place=place), self.assertRaises(gate.Invalid):
                    collect_fixture(suite)

    def test_home_format_red_receipt_keeps_raw_report_path_and_xml_output_private(self):
        suite, row = test_suite()
        row.append(failure())
        suite.set("failures", "1")
        ET.SubElement(suite, "system-out").text = "PRIVATE_LOG_SENTINEL <failure>text only</failure>"
        rows = [
            gate.OFFLINE, gate.GRAPH, BEGIN, b"> Task :app:testDebugUnitTest FAILED", END_FAIL, b"",
            FAILURE_HEADING, b"", WHAT, TEST_FAILURE,
            gate.TEST_DIAGNOSTIC +
            b"file:///home/runner/PRIVATE%20REPORT/app/build/reports/tests/testDebugUnitTest/index.html",
            b"", b"* Try:", b"> Run with --stacktrace option to get the stack trace.", b"",
            b"BUILD FAILED in 1m 24s", b"30 actionable tasks: 12 executed, 18 up-to-date",
        ]
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            for name in ("integrity-before-ok", "integrity-pre-offline-ok", "integrity-after-ok",
                         "graph-ok", "sdk-ok", "warm-ok", "worker-cleaned", "started"):
                (root / name).touch()
            output = root / "src/app/build/test-results/testDebugUnitTest"
            output.mkdir(parents=True)
            ET.ElementTree(suite).write(output / ("TEST-" + gate.RED_CLASS + ".xml"), encoding="utf-8")
            (root / "exit").write_bytes(b"1\n")
            (root / "test.log").write_bytes(b"\n".join(rows) + b"\n")
            out = io.StringIO()
            args = ["verify_weather_cache_consent.py", "receipt", "RED", str(root)]
            with patch.object(sys, "argv", args), contextlib.redirect_stdout(out):
                self.assertEqual(gate.main(), 0)
            result = json.loads(out.getvalue())
            self.assertEqual((result["status"], result["state"], result["gradle_exit"]),
                             ("FAIL", "EXPECTED_RED_CONTROL_ACCEPTED", 1))
            self.assertEqual(result["cases"], {gate.RED_CLASS + "." + gate.RED_METHOD: "FAIL"})
            for forbidden in ("file:///", "PRIVATE", "BUILD FAILED", gate.RED_MESSAGE, str(root)):
                self.assertNotIn(forbidden, out.getvalue())


if __name__ == "__main__":
    unittest.main()
