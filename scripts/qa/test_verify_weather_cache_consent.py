#!/usr/bin/env python3
"""Synthetic controller receipt tests: no Gradle, network, or Android execution."""
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path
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


if __name__ == "__main__":
    unittest.main()
