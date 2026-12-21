#!/usr/bin/env python3
"""Synthetic only; no ADB, emulator, writable state, network or CI job."""
from pathlib import Path
import subprocess
import textwrap
import unittest


def load_workflow(source):
    global guest, classify
    guest = textwrap.dedent(source.split("          # BEGIN GUEST OFFLINE EVIDENCE\n", 1)[1]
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

    def test_poll_reads_adb_exit_even_when_output_looks_good(self):
        for slot, code in (("airplane", "AIRPLANE"), ("wifi", "WIFI"), ("default", "DEFAULT")):
            with self.subTest(slot=slot):
                self.check_probe("1\r\n", "0\r\n", " Active default network: none\r\n",
                                 "OFFLINE_POLL_" + code + "_READ", slot)

    def test_setting_state_codes_are_not_equivalent_to_positive_evidence(self):
        for air, wifi, code in (
            ("0", "0", "AIRPLANE_NOT_ENABLED"),
            ("null", "0", "AIRPLANE_UNKNOWN"),
            ("1", "3", "WIFI_DISABLED_BY_AIRPLANE"),
            ("1", "1", "WIFI_NOT_ZERO"),
            ("1", "2", "WIFI_NOT_ZERO"),
            ("1", "null", "WIFI_UNKNOWN"),
        ):
            with self.subTest(air=air, wifi=wifi):
                self.check_probe(air, wifi, "Active default network: none",
                                 "OFFLINE_POLL_" + code)

    def test_default_line_anchored_exact_and_unambiguous(self):
        for raw, code in (
            ("Hidden default network: none\n Active default network: none   \r\nUNSAFE_PAYLOAD",
             "OFFLINE_WITNESSED"),
            ("Active default network: 123\n", "OFFLINE_POLL_DEFAULT_PRESENT"),
            ("Active default network: none\nActive default network: 123",
             "OFFLINE_POLL_DEFAULT_UNKNOWN"),
            ("Active default network: none\nActive default network: none",
             "OFFLINE_POLL_DEFAULT_UNKNOWN"),
            ("Active default network: none\n\tActive default network : 123",
             "OFFLINE_POLL_DEFAULT_UNKNOWN"),
            ("SYNTHETIC_NUL", "OFFLINE_POLL_DEFAULT_UNKNOWN"),
            ("prefix Active default network: none\n", "OFFLINE_POLL_DEFAULT_UNKNOWN"),
            ("Active default network: none/garbage\n", "OFFLINE_POLL_DEFAULT_UNKNOWN"),
            ("Active default network: null\n", "OFFLINE_POLL_DEFAULT_UNKNOWN"),
            ("", "OFFLINE_POLL_DEFAULT_UNKNOWN"),
        ):
            with self.subTest(raw=raw):
                self.check_probe("1", "0", raw, code)

    def check_probe(self, air, wifi, raw, expected, fail="none"):
        stub = r'''
poll_d() {
  shift
  local stage value
  case "$*" in
    "shell settings get global airplane_mode_on") stage=airplane; value=$air ;;
    "shell settings get global wifi_on") stage=wifi; value=$wifi ;;
    "shell dumpsys connectivity") stage=default; value=$raw ;;
    *) return 95 ;;
  esac
  printf 'UNSAFE_STDERR\n' >&2
  if [[ "$value" == SYNTHETIC_NUL ]]; then
    printf 'Active default network: n\000one\n'
  else
    printf '%s' "$value"
  fi
  [[ "$fail" != "$stage" ]]
}
'''
        result = run_guest(
            stub, 'air=$1; wifi=$2; raw=$3; fail=$4; offline_probe "$((SECONDS + 45))"',
            air, wifi, raw, fail,
        )
        self.assertEqual((result.returncode, result.stdout, result.stderr),
                         (0, expected + "\n", ""))

    def test_cumulative_poll_deadline_prevents_another_adb_read(self):
        stub = r'''
timeout() { printf '%s\n' "$1 $2"; }
adb_bin=/nonexistent
ANDROID_SERIAL=emulator-5554
SECONDS=50
'''
        for delta, rc, prefix in ((0, 124, ""), (-1, 124, ""),
                                   (5, 0, "--signal=KILL 5s\n"),
                                   (45, 0, "--signal=KILL 18s\n")):
            with self.subTest(delta=delta):
                result = run_guest(stub, 'poll_d "$((SECONDS+$1))" shell getprop', str(delta))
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
