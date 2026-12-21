"""Isolated tests for the held journal workflow's exact XML failure receipt."""
import os
from pathlib import Path
import textwrap
import unittest
from unittest.mock import patch
import xml.etree.ElementTree as ET


def read_workflow():
    root = Path(__file__).resolve().parents[2]
    return (root / ".github/workflows/p0-journal-completed-edit-3c219992-bridge-held.yml").read_text(
        encoding="utf-8"
    )


def load_receipt():
    marker = "DALVETER_JOURNAL_RECEIPT_PY"
    workflow = read_workflow()
    body = workflow.split("<<'" + marker + "'\n", 1)[1].split("\n          " + marker, 1)[0]
    scope = {"__name__": "journal_receipt"}
    exec(compile(textwrap.dedent(body), "<held-journal-receipt>", "exec"), scope)
    return scope


class ReportDirectory:
    parents = ()

    def is_symlink(self):
        return False

    def is_dir(self):
        return True

    def __truediv__(self, path):
        return path


@unittest.skipUnless(hasattr(os, "memfd_create"), "needs the Linux runner's memory-backed file")
class JournalFailureReceiptTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.receipt = load_receipt()
        cls.suite = cls.receipt["SUITE"]
        cls.primary = cls.receipt["PRIMARY"]
        cls.legacy = cls.receipt["LEGACY"]
        cls.red = "SAVE_ENABLED_AFTER_INVALID_START_ACCEPTED"
        cls.red_type = cls.suite + "$SaveEnabledAfterInvalidStartAccepted"

    def frame(self, method, line):
        return f"\tat app//{self.suite}.{method}(JournalCompletedEditUiTest.kt:{line})\n"

    def observed_failure(self, stack, typ=None, phase=None):
        typ = self.red_type if typ is None else typ
        phase = self.red if phase is None else phase
        message = f"{typ}: JOURNAL_COMPLETED_EDIT:{phase}"
        report = ET.Element(
            "testsuite", name=self.suite, tests="2", failures="1", errors="0", skipped="0"
        )
        primary = ET.SubElement(report, "testcase", name=self.primary, classname=self.suite)
        failure = ET.SubElement(primary, "failure", type=typ, message=message)
        if stack is not None:
            failure.text = message + "\n" + stack
        ET.SubElement(report, "testcase", name=self.legacy, classname=self.suite)
        fd = os.memfd_create("journal-receipt-fixture")
        try:
            xml = ET.tostring(report, encoding="utf-8")
            self.assertEqual(os.write(fd, xml), len(xml))
            os.lseek(fd, 0, os.SEEK_SET)
            with patch.object(os, "open", side_effect=lambda *args: os.dup(fd)) as opened:
                freshness = os.fstat(fd).st_mtime_ns
                state, cases, _, witnesses = self.receipt["inspect"](
                    ReportDirectory(), freshness, self.suite, (self.primary, self.legacy)
                )
            opened.assert_called_once_with(
                "TEST-" + self.suite + ".xml", os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
            )
        finally:
            os.close(fd)
        self.assertEqual(state, "EXACT")
        self.assertEqual(cases, {self.primary: "FAIL", self.legacy: "PASS"})
        self.assertEqual(self.receipt["verdict"](state, cases, 1), ("FAIL", 1))
        return witnesses[self.primary]

    def test_exact_red_has_direct_guard_throw(self):
        phase, context = self.observed_failure(
            self.frame("assertSaveDisabledAfterInvalidStartAccepted", 161) + self.frame(self.primary, 70)
        )
        self.assertEqual(phase, self.red)
        self.assertEqual(context["frame"], "SAVE_CHECK_FRAME")

    def test_missing_stack_does_not_name_red(self):
        phase, context = self.observed_failure(None)
        self.assertIsNone(phase)
        self.assertEqual(context["frame"], "UNKNOWN")

    def test_conflicting_first_owned_frame_cannot_fall_through(self):
        phase, context = self.observed_failure(
            self.frame("closeDb", 58) + self.frame("assertSaveDisabledAfterInvalidStartAccepted", 161)
        )
        self.assertIsNone(phase)
        self.assertEqual(context["frame"], "DB_CLEANUP_FRAME")

    def test_nested_cause_cannot_name_red(self):
        phase, context = self.observed_failure(
            "Caused by: fixture\n" + self.frame("assertSaveDisabledAfterInvalidStartAccepted", 161)
        )
        self.assertIsNone(phase)
        self.assertEqual(context["frame"], "UNKNOWN")

    def test_context_frame_alone_does_not_prove_direct_throw(self):
        for stack in (
            "\tat example.Worker.run(Worker.kt:9)\n"
            + self.frame("assertSaveDisabledAfterInvalidStartAccepted", 161),
            self.frame("assertSaveDisabledAfterInvalidStartAccepted", 149),
        ):
            with self.subTest(stack=stack):
                phase, context = self.observed_failure(stack)
                self.assertIsNone(phase)
                self.assertEqual(context["frame"], "SAVE_CHECK_FRAME")

    def test_unrelated_phase_without_stack_is_preserved(self):
        phase, context = self.observed_failure(None, self.suite + "$PhaseWitness", "INVALID_REASON")
        self.assertEqual(phase, "INVALID_REASON")
        self.assertEqual(context["frame"], "UNKNOWN")


if __name__ == "__main__":
    unittest.main()
