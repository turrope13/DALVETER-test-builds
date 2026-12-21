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

    def observed_failure(self, stack, typ=None, phase=None, case=None):
        case = self.primary if case is None else case
        typ = self.red_type if typ is None else typ
        phase = self.red if phase is None else phase
        message = f"{typ}: JOURNAL_COMPLETED_EDIT:{phase}"
        report = ET.Element(
            "testsuite", name=self.suite, tests="2", failures="1", errors="0", skipped="0"
        )
        for method in (self.primary, self.legacy):
            node = ET.SubElement(report, "testcase", name=method, classname=self.suite)
            if method == case:
                failure = ET.SubElement(node, "failure", type=typ, message=message)
                if stack is not None:
                    failure.text = message + "\n" + stack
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
        self.assertEqual(cases, {
            self.primary: "FAIL" if case == self.primary else "PASS",
            self.legacy: "FAIL" if case == self.legacy else "PASS",
        })
        self.assertEqual(self.receipt["verdict"](state, cases, 1), ("FAIL", 1))
        return witnesses[case]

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


    def test_pinned_ranges_include_both_boundaries(self):
        for case, method, low, high, expected in (
            (self.primary, "<init>", 42, 56, "TEST_CONSTRUCTION_FRAME"),
            (self.legacy, "closeDb", 58, 58, "DB_CLEANUP_FRAME"),
            (self.primary, self.primary, 60, 84, "PRIMARY_BODY_FRAME"),
            (self.legacy, self.legacy, 86, 101, "LEGACY_BODY_FRAME"),
            (self.primary, "assertSaveDisabledAfterInvalidStartAccepted", 137, 163, "SAVE_CHECK_FRAME"),
            (self.primary, "pickStartDate", 175, 193, "DATE_HELPER_FRAME"),
            (self.legacy, "saveAndSeeNote", 195, 205, "SAVE_HELPER_FRAME"),
            (self.primary, "openCompletedEdit", 207, 244, "FIXTURE_FRAME"),
            (self.legacy, "openCompletedEdit", 245, 254, "MOUNT_FRAME"),
            (self.primary, "openCompletedEdit", 255, 261, "EDIT_ENTRY_FRAME"),
        ):
            for line in dict.fromkeys((low, high)):
                with self.subTest(case=case, method=method, line=line):
                    phase, context = self.observed_failure(
                        self.frame(method, line), self.suite + "$PhaseWitness", "FIXTURE_READ", case=case
                    )
                    self.assertEqual(phase, "FIXTURE_READ")
                    self.assertEqual(context["frame"], expected)

    def test_gap_or_unmapped_site_does_not_fall_through_to_later_frame(self):
        for method, line in (
            ("<init>", 41), ("<init>", 57), ("closeDb", 57), ("closeDb", 59),
            (self.primary, 59), (self.primary, 85), (self.legacy, 85), (self.legacy, 102),
            ("assertSaveDisabledAfterInvalidStartAccepted", 136),
            ("assertSaveDisabledAfterInvalidStartAccepted", 164),
            ("pickStartDate", 174), ("pickStartDate", 194),
            ("saveAndSeeNote", 194), ("saveAndSeeNote", 206),
            ("openCompletedEdit", 206), ("openCompletedEdit", 262),
            ("unmappedHelper", 245),
        ):
            case = self.legacy if method == self.legacy else self.primary
            with self.subTest(case=case, method=method, line=line):
                _, context = self.observed_failure(
                    self.frame(method, line) + self.frame("openCompletedEdit", 207), case=case
                )
                self.assertEqual(context["frame"], "UNKNOWN")


if __name__ == "__main__":
    unittest.main()
