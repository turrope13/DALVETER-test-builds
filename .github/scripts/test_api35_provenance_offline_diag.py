#!/usr/bin/env python3
"""Synthetic only; no ADB, emulator, writable state, network or CI job."""
from pathlib import Path
import os
import sys
import subprocess
import textwrap
import unittest
from unittest.mock import patch


def load_workflow(source):
    global guest, classify, adb_bytes
    byte_helpers = textwrap.dedent(source.split("          # BEGIN GUEST ADB BYTE EVIDENCE\n", 1)[1]
                                        .split("          # END GUEST ADB BYTE EVIDENCE\n", 1)[0])
    byte_parser = byte_helpers.split("<<'PYADBEVIDENCE'\n", 1)[1].split("\nPYADBEVIDENCE\n", 1)[0]
    adb_bytes = {"__name__": "synthetic_api35_adb_bytes"}
    exec(compile(byte_parser, "<exact ADB byte parser>", "exec"), adb_bytes)
    guest = byte_helpers + "\n" + textwrap.dedent(source.split("          # BEGIN GUEST OFFLINE EVIDENCE\n", 1)[1]
                                 .split("          # END GUEST OFFLINE EVIDENCE\n", 1)[0])
    receipt = textwrap.dedent(source.split("<<'PYGUESTRECEIPT'", 1)[1].split("\n", 1)[1]
                                   .split("          PYGUESTRECEIPT\n", 1)[0])
    module = {"__name__": "synthetic_api35_receipt"}
    exec(compile(receipt, "<exact guest receipt classifier>", "exec"), module)
    classify = module["classify"]


def run_guest(stub, command, *args):
    return subprocess.run(
        ["/bin/bash", "-euo", "pipefail", "-s", "--", *args],
        input='block() { echo "$1"; exit 2; }\n' + guest + stub + "\n" + command + "\n",
        capture_output=True, encoding="utf-8", timeout=5,
    )


class OfflineEvidenceTests(unittest.TestCase):
    def test_setup_command_order_and_each_nonzero_exit(self):
        stub = r'''
d() {
  local name
  case "$*" in
    "shell cmd connectivity airplane-mode enable") name=AIRPLANE ;;
    "shell svc wifi disable") name=WIFI ;;
    "shell svc data disable") name=DATA ;;
    *) return 95 ;;
  esac
  printf '%s\n' "$name" >&3
  printf 'UNSAFE_STDOUT\n'
  printf 'UNSAFE_STDERR\n' >&2
  [[ "$name" != "$fail" ]]
}
'''
        for fail, calls, code in (
            ("AIRPLANE", "AIRPLANE\n", "OFFLINE_CMD_AIRPLANE_EXIT\n"),
            ("WIFI", "AIRPLANE\nWIFI\n", "OFFLINE_CMD_WIFI_EXIT\n"),
            ("DATA", "AIRPLANE\nWIFI\nDATA\n", "OFFLINE_CMD_DATA_EXIT\n"),
            ("NONE", "AIRPLANE\nWIFI\nDATA\n", ""),
        ):
            with self.subTest(fail=fail):
                result = run_guest(stub, 'fail=$1; exec 3>&2; configure_offline', fail)
                self.assertEqual((result.returncode, result.stdout, result.stderr),
                                 (2 if code else 0, code, calls))

    def test_nonzero_adb_exit_does_not_admit_expected_boot_stdout(self):
        for kind, good in (("boot", b"1\n"), ("api", b"35\n"), ("abi", b"x86_64\n"),
                           ("qemu", b"1\n"), ("user", b"0\n"), ("airplane", b"1\n"),
                           ("wifi", b"0\n"), ("default", b"Active default network: none\n")):
            with self.subTest(kind=kind):
                limit = adb_bytes["LIMITS"][kind]
                argv = [sys.executable, "-B", "-c",
                        f"import sys; sys.stdout.buffer.write({good!r}); sys.exit(7)"]
                with patch.object(adb_bytes["tempfile"], "TemporaryFile", self.memory_file):
                    self.assertIsNone(adb_bytes["capture"](argv, 2, limit, "/unused"))
                    argv[-1] = argv[-1].removesuffix("; sys.exit(7)")
                    self.assertEqual(adb_bytes["capture"](argv, 2, limit, "/unused"), good)

    def test_capture_is_file_size_limited_even_for_flooding_command(self):
        argv = [sys.executable, "-B", "-c", "import os; os.write(1, b'X' * 8192)"]
        with patch.object(adb_bytes["tempfile"], "TemporaryFile", self.memory_file):
            bounded = adb_bytes["capture"](argv, 2, 128, "/unused")
        # A partial successful write still cannot become valid admission evidence.
        if bounded is not None:
            self.assertEqual(len(bounded), 128)
            self.assertEqual(adb_bytes["classify"]("boot", bounded), "UNKNOWN")

    @staticmethod
    def memory_file(**_kwargs):
        return os.fdopen(os.memfd_create("api35-synthetic-regular-stdout"), "w+b")

    def test_boot_gate_rejects_each_nonzero_result_and_unparseable_qemu(self):
        stub = r'''
observe_adb() {
  local field value=EXPECTED
  case "$*" in
    "18 boot shell getprop sys.boot_completed") field=boot ;;
    "18 api shell getprop ro.build.version.sdk") field=api ;;
    "18 abi shell getprop ro.product.cpu.abi") field=abi ;;
    "18 qemu shell getprop ro.boot.qemu") field=qemu; value="$qemu" ;;
    "18 qemu shell getprop ro.kernel.qemu") field=fallback ;;
    "18 user shell cmd activity get-current-user") field=user ;;
    *) return 95 ;;
  esac
  printf '%s\n' "$field" >&3
  printf '%s\n' "$value"
  [[ "$fail" != "$field" ]]
}
'''
        for qemu, fail, calls, ok in (
            ("EXPECTED", "boot", "boot\n", False),
            ("EXPECTED", "api", "boot\napi\n", False),
            ("EXPECTED", "abi", "boot\napi\nabi\n", False),
            ("EXPECTED", "qemu", "boot\napi\nabi\nqemu\n", False),
            ("FALLBACK", "qemu", "boot\napi\nabi\nqemu\n", False),
            ("UNKNOWN", "-", "boot\napi\nabi\nqemu\n", False),
            ("FALLBACK", "fallback", "boot\napi\nabi\nqemu\nfallback\n", False),
            ("EXPECTED", "user", "boot\napi\nabi\nqemu\nuser\n", False),
            ("EXPECTED", "-", "boot\napi\nabi\nqemu\nuser\n", True),
            ("FALLBACK", "-", "boot\napi\nabi\nqemu\nfallback\nuser\n", True),
        ):
            with self.subTest(qemu=qemu, fail=fail):
                cmd = 'qemu=$1; fail=$2; exec 3>&2; boot_complete && check_boot_identity && echo SCOPED'
                result = run_guest(stub, cmd, qemu, fail)
                self.assertEqual((result.returncode, result.stdout, result.stderr),
                                 (0 if ok else 1, "SCOPED\n" if ok else "", calls))

    def test_scalar_value_controls_and_line_endings_are_byte_safe(self):
        decode = adb_bytes["classify"]
        for kind, raw, expected in (
            ("boot", b"1\n", "EXPECTED"),
            ("api", b"35\r\n", "EXPECTED"),
            ("api", b"3\r5\n", "UNKNOWN"),
            ("abi", b"x86_64\n", "EXPECTED"),
            ("abi", b"x86_\x0064\n", "UNKNOWN"),
            ("user", b"0\r", "UNKNOWN"),
            ("user", b"0\n\n", "UNKNOWN"),
            ("qemu", b"\n", "FALLBACK"),
            ("qemu", b"0\n", "FALLBACK"),
            ("qemu", b"", "UNKNOWN"),
            ("qemu", b"1\x00\n", "UNKNOWN"),
            ("airplane", b"1\r\n", "1"),
            ("airplane", b"1\x00\n", "UNKNOWN"),
            ("wifi", b"0\r\n", "0"),
            ("wifi", b"0\r\r\n", "UNKNOWN"),
            ("wifi", b"0\n0\n", "UNKNOWN"),
        ):
            with self.subTest(kind=kind, raw=raw):
                self.assertEqual(decode(kind, raw), expected)

    def test_default_line_anchored_exact_and_unambiguous(self):
        decode = adb_bytes["classify"]
        for raw, code in (
            (b"Hidden default network: none\n Active default network: none   \r\nUNSAFE_PAYLOAD\n",
             "OFFLINE_WITNESSED"),
            (b"Active default network: 123\n", "OFFLINE_POLL_DEFAULT_PRESENT"),
            (b"Active default network: none\nActive default network: 123\n",
             "OFFLINE_POLL_DEFAULT_UNKNOWN"),
            (b"Active default network: none\nActive default network: none\n",
             "OFFLINE_POLL_DEFAULT_UNKNOWN"),
            (b"Active default network: none\n\tActive default network : 123\n",
             "OFFLINE_POLL_DEFAULT_UNKNOWN"),
            (b"Active default network: n\x00one\n", "OFFLINE_POLL_DEFAULT_UNKNOWN"),
            (b"Active default network: n\rone\n", "OFFLINE_POLL_DEFAULT_UNKNOWN"),
            (b"Active default network: none", "OFFLINE_POLL_DEFAULT_UNKNOWN"),
            (b"prefix Active default network: none\n", "OFFLINE_POLL_DEFAULT_UNKNOWN"),
            (b"Active default network: none/garbage\n", "OFFLINE_POLL_DEFAULT_UNKNOWN"),
            (b"Active default network: null\n", "OFFLINE_POLL_DEFAULT_UNKNOWN"),
            (b"Active default network: none\n\xff\n", "OFFLINE_POLL_DEFAULT_UNKNOWN"),
            (b"", "OFFLINE_POLL_DEFAULT_UNKNOWN"),
        ):
            with self.subTest(raw=raw):
                self.assertEqual(decode("default", raw), code)

    def test_poll_reads_adb_exit_even_when_output_looks_good(self):
        for slot, code in (("airplane", "AIRPLANE"), ("wifi", "WIFI"), ("default", "DEFAULT")):
            with self.subTest(slot=slot):
                self.check_probe("1", "0", "OFFLINE_WITNESSED", "OFFLINE_POLL_" + code + "_READ", slot)

    def test_setting_state_codes_are_not_equivalent_to_positive_evidence(self):
        for air, wifi, code in (
            ("0", "0", "AIRPLANE_NOT_ENABLED"),
            ("UNKNOWN", "0", "AIRPLANE_UNKNOWN"),
            ("1", "3", "WIFI_DISABLED_BY_AIRPLANE"),
            ("1", "1", "WIFI_NOT_ZERO"),
            ("1", "2", "WIFI_NOT_ZERO"),
            ("1", "UNKNOWN", "WIFI_UNKNOWN"),
        ):
            with self.subTest(air=air, wifi=wifi):
                self.check_probe(air, wifi, "OFFLINE_WITNESSED", "OFFLINE_POLL_" + code)
        for state in ("OFFLINE_WITNESSED", "OFFLINE_POLL_DEFAULT_PRESENT", "OFFLINE_POLL_DEFAULT_UNKNOWN"):
            self.check_probe("1", "0", state, state)

    def check_probe(self, air, wifi, default, expected, fail="none"):
        stub = r'''
poll_d() {
  shift
  case "$*" in
    "airplane shell settings get global airplane_mode_on") stage=airplane; value=$air ;;
    "wifi shell settings get global wifi_on") stage=wifi; value=$wifi ;;
    "default shell dumpsys connectivity") stage=default; value=$net ;;
    *) return 95 ;;
  esac
  printf '%s\n' "$value"
  [[ "$fail" != "$stage" ]]
}
'''
        result = run_guest(
            stub, 'air=$1; wifi=$2; net=$3; fail=$4; offline_probe "$((SECONDS + 45))"',
            air, wifi, default, fail,
        )
        self.assertEqual((result.returncode, result.stdout, result.stderr),
                         (0, expected + "\n", ""))

    def test_cumulative_poll_deadline_prevents_another_adb_read(self):
        stub = r'''
observe_adb() { printf '%s\n' "$1 $2"; }
SECONDS=50
'''
        for delta, rc, prefix in ((0, 124, ""), (-1, 124, ""),
                                   (5, 0, "5 airplane\n"), (45, 0, "18 airplane\n")):
            with self.subTest(delta=delta):
                result = run_guest(stub, 'poll_d "$((SECONDS+$1))" airplane shell getprop', str(delta))
                self.assertEqual((result.returncode, result.stdout, result.stderr), (rc, prefix, ""))

    def test_poller_expires_with_specific_last_state_not_success(self):
        stub = r'''
offline_probe() { echo OFFLINE_POLL_WIFI_DISABLED_BY_AIRPLANE; }
sleep() { SECONDS=$deadline; }
'''
        result = run_guest(stub, "offline")
        self.assertEqual((result.returncode, result.stdout, result.stderr),
                         (2, "OFFLINE_POLL_WIFI_DISABLED_BY_AIRPLANE\n", ""))

    def test_receipt_requires_strict_shape_and_exit_status_for_boot_and_fingerprint(self):
        marker = b"AVD_BOOT_IDENTITY_OBSERVED\n"
        digest = b"a" * 64
        unknown = (False, "EVIDENCE_UNAVAILABLE", None)
        for exit_code, payload, expected in (
            (2, b"AVD_BOOT_OR_IDENTITY\n", (False, "AVD_BOOT_OR_IDENTITY", None)),
            (2, marker + b"OFFLINE_CMD_WIFI_EXIT\n", (True, "OFFLINE_CMD_WIFI_EXIT", None)),
            (2, marker + b"OFFLINE_POLL_DEFAULT_UNKNOWN\n", (True, "OFFLINE_POLL_DEFAULT_UNKNOWN", None)),
            (2, marker + b"GUEST_FINGERPRINT_UNAVAILABLE\n", (True, "GUEST_FINGERPRINT_UNAVAILABLE", None)),
            (0, marker + digest + b"\n", (True, "NONE", digest.decode())),
            (0, digest + b"\n", unknown),
            (0, marker + b"OFFLINE_CMD_WIFI_EXIT\n", unknown),
            (2, marker + digest + b"\n", unknown),
            (2, marker + b"OFFLINE_WITNESSED\n", unknown),
            (2, marker + b"AVD_BOOT_OR_IDENTITY\n", unknown),
            (2, marker + b"OFFLINE_CMD_WIFI_EXIT\ntrailing\n", unknown),
            (2, marker + b"OFFLINE_CMD_WIFI_EXIT", unknown),
            (2, marker + b"\xff\n", unknown),
            (2, marker + b"x" * 256, unknown),
            (124, marker + b"OFFLINE_CMD_WIFI_EXIT\n", unknown),
        ):
            with self.subTest(exit_code=exit_code, length=len(payload)):
                self.assertEqual(classify(exit_code, payload), expected)


if __name__ == "__main__":
    workflow = Path(__file__).resolve().parents[1] / "workflows/p0-api35-aosp35-050aa607-provenance-held.yml"
    load_workflow(workflow.read_text(encoding="utf-8"))
    unittest.main()
