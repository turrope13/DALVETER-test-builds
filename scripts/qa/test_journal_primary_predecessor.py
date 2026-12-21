"""Host-only synthetic acceptance/predecessor tests. No Gradle or network."""
import contextlib
import io
import os
import pathlib
import tempfile
import unittest
from unittest.mock import patch

import verify_journal_completed_edit_acceptance as v

XML = "TEST-" + v.SUITE + ".xml"
STAMP = 1_700_000_000_000_000_000


def report(case=v.PRIMARY, *, failed=False):
    red = (f'<failure type="java.lang.AssertionError" message="java.lang.AssertionError">'
           f'java.lang.AssertionError\n\tat {v.SUITE}.{v.PRIMARY}(JournalCompletedEditUiTest.kt:78)\n'
           '</failure>') if failed else ""
    return (f'<testsuite name="{v.SUITE}" tests="1" failures="{int(failed)}" errors="0" skipped="0">'
            f'<testcase classname="{v.SUITE}" name="{case}">{red}</testcase>'
            '</testsuite>').encode()


def setup(root, *, data=None, stale=False, extra=False, rc=0, offline=True):
    env = {key: "success" for key in v.STAGES}
    env.update(P0=str(root), PRIMARY_STAGE="success" if rc == 0 else "failure",
               LEGACY_STAGE="skipped", POST_INTEGRITY="YES")
    primary = root / "case-primary"
    primary.mkdir(mode=0o700)
    for name in ("integrity-before-ok", "integrity-pre-offline-ok"):
        (root / name).touch()
    for name in ("started", "secured"):
        (primary / name).touch()
    os.utime(primary / "started", ns=(STAMP, STAMP))
    (primary / "exit").write_bytes(f"{rc}\n".encode())
    if offline:
        (primary / "offline-net-ok").touch()
    if data is not None:
        (primary / "reports").mkdir()
        path = primary / "reports" / XML
        path.write_bytes(data)
        ns = STAMP - 1_000_000_000 if stale else STAMP + 1_000_000_000
        os.utime(path, ns=(ns, ns))
        if extra:
            (path.parent / "TEST-extra.xml").write_bytes(b"<testsuite/>")
    return env


class JournalPredecessorTests(unittest.TestCase):
    def run_case(self, *, expected, **settings):
        with tempfile.TemporaryDirectory() as work:
            root = pathlib.Path(work)
            env = setup(root, **settings)
            with patch.dict(v.os.environ, env, clear=True), contextlib.redirect_stdout(io.StringIO()):
                actual = v.early_primary_pass(root)
                marker = root / "case-primary" / "primary-pass-ok"
                self.assertEqual(marker.exists(), actual == 0)
                if actual == 0:
                    self.assertEqual(marker.read_bytes(), v.PRIMARY_PASS_MARKER)
                    self.assertEqual(marker.stat().st_mode & 0o777, 0o600)
                self.assertEqual(actual, expected)
                return v.case_receipt(root, "primary", v.PRIMARY, "PRIMARY_STAGE")

    def test_exit_zero_missing_report_blocks_legacy(self):
        self.run_case(expected=2)

    def test_wrong_method_blocks_legacy(self):
        self.run_case(expected=2, data=report(v.LEGACY))

    def test_stale_report_blocks_legacy(self):
        self.run_case(expected=2, data=report(), stale=True)

    def test_extra_report_blocks_legacy(self):
        self.run_case(expected=2, data=report(), extra=True)

    def test_missing_offline_proof_blocks_legacy(self):
        self.run_case(expected=2, data=report(), offline=False)

    def test_exact_fresh_pass_admits_legacy(self):
        receipt, rc = self.run_case(expected=0, data=report())
        self.assertEqual((receipt["status"], rc), ("PASS", 0))

    def test_exact_fail_survives_without_legacy(self):
        receipt, rc = self.run_case(expected=2, data=report(failed=True), rc=1)
        self.assertEqual((receipt["status"], receipt["state"], rc), ("FAIL", "EXACT", 1))
        self.assertEqual(receipt["direct_failure_context"]["frame"], "PRIMARY_BODY_FRAME")
        self.assertNotIn("failure_phase", receipt)

    def test_final_receipt_preserves_authentic_fail_even_when_legacy_not_started(self):
        with tempfile.TemporaryDirectory() as work:
            root = pathlib.Path(work)
            env = setup(root, data=report(failed=True), rc=1)
            with patch.dict(v.os.environ, env, clear=True), contextlib.redirect_stdout(io.StringIO()) as out:
                rc = v.main(["receipt"])
            self.assertEqual(rc, 1)
            self.assertIn('"status": "FAIL"', out.getvalue())
            self.assertIn('"state": "NOT_STARTED"', out.getvalue())
            self.assertNotIn("java.lang.AssertionError", out.getvalue())

    def test_existing_pass_marker_is_not_overwritten(self):
        with tempfile.TemporaryDirectory() as work:
            root = pathlib.Path(work)
            env = setup(root, data=report())
            marker = root / "case-primary" / "primary-pass-ok"
            marker.write_bytes(b"preexisting\n")
            with patch.dict(v.os.environ, env, clear=True), contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(v.early_primary_pass(root), 2)
            self.assertEqual(marker.read_bytes(), b"preexisting\n")

    def test_early_gate_omits_only_future_post_check(self):
        with tempfile.TemporaryDirectory() as work:
            root = pathlib.Path(work)
            env = setup(root, data=report())
            env.pop("POST_INTEGRITY")
            with patch.dict(v.os.environ, env, clear=True), contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(v.early_primary_pass(root), 0)
                final, rc = v.case_receipt(root, "primary", v.PRIMARY, "PRIMARY_STAGE")
            self.assertEqual((final["state"], rc), ("INTEGRITY_REJECTED", 2))

    def test_failed_prerequisite_blocks_legacy_even_with_exact_pass(self):
        with tempfile.TemporaryDirectory() as work:
            root = pathlib.Path(work)
            env = setup(root, data=report())
            env["WARM"] = "failure"
            with patch.dict(v.os.environ, env, clear=True), contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(v.early_primary_pass(root), 2)
            self.assertFalse((root / "case-primary" / "primary-pass-ok").exists())


if __name__ == "__main__":
    unittest.main()
