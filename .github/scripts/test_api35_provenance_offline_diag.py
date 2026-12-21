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
    def check_offline_setup(self, initial_airplane, wifi_after_disable, fail, calls, code):
        stub = r'''
observe_adb() {
  local name value
  case "$*" in
    "18 airplane shell settings get global airplane_mode_on")
      name=READ_INITIAL_AIRPLANE; value=$fixture_airplane ;;
    "18 wifi shell settings get global wifi_on")
      name=READ_WIFI_AFTER_DISABLE; value=$fixture_wifi ;;
    *) return 96 ;;
  esac
  printf '%s\n' "$name" >&3
  printf '%s\n' "$value"
  [[ "$name" != "$fail" ]]
}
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
        result = run_guest(
            stub, 'fixture_airplane=$1; fixture_wifi=$2; fail=$3; exec 3>&2; configure_offline',
            initial_airplane, wifi_after_disable, fail,
        )
        self.assertEqual((result.returncode, result.stdout, result.stderr),
                         (2 if code else 0, code + "\n" if code else "", "\n".join(calls) + "\n"))

    def test_setup_command_order_and_each_nonzero_exit(self):
        calls = ("READ_INITIAL_AIRPLANE", "WIFI", "READ_WIFI_AFTER_DISABLE", "AIRPLANE", "DATA")
        for fail, prefix, code in (
            ("WIFI", calls[:2], "OFFLINE_CMD_WIFI_EXIT"),
            ("AIRPLANE", calls[:4], "OFFLINE_CMD_AIRPLANE_EXIT"),
            ("DATA", calls, "OFFLINE_CMD_DATA_EXIT"),
            ("NONE", calls, ""),
        ):
            with self.subTest(fail=fail):
                self.check_offline_setup("0", "0", fail, prefix, code)

    def test_setup_never_writes_if_airplane_initially_on_unknown_or_read_fails(self):
        only_read = ("READ_INITIAL_AIRPLANE",)
        for initial, fail, code in (
            ("1", "NONE", "OFFLINE_PREP_AIRPLANE_ALREADY_ON"),
            ("UNKNOWN", "NONE", "OFFLINE_PREP_AIRPLANE_UNKNOWN"),
            ("PRIVATE_UNEXPECTED_VALUE", "NONE", "OFFLINE_PREP_AIRPLANE_UNKNOWN"),
            ("0", "READ_INITIAL_AIRPLANE", "OFFLINE_PREP_AIRPLANE_READ"),
        ):
            with self.subTest(code=code):
                self.check_offline_setup(initial, "0", fail, only_read, code)

    def test_setup_never_enables_airplane_before_fresh_exact_wifi_zero(self):
        calls = ("READ_INITIAL_AIRPLANE", "WIFI", "READ_WIFI_AFTER_DISABLE")
        for after_disable, fail, code in (
            ("1", "NONE", "OFFLINE_PREP_WIFI_STILL_ENABLED"),
            ("2", "NONE", "OFFLINE_PREP_WIFI_APM_OVERRIDE"),
            ("3", "NONE", "OFFLINE_PREP_WIFI_APM_DISABLED"),
            ("UNKNOWN", "NONE", "OFFLINE_PREP_WIFI_UNKNOWN"),
            ("PRIVATE_UNEXPECTED_VALUE", "NONE", "OFFLINE_PREP_WIFI_UNKNOWN"),
            ("0", "READ_WIFI_AFTER_DISABLE", "OFFLINE_PREP_WIFI_READ"),
        ):
            with self.subTest(code=code):
                self.check_offline_setup("0", after_disable, fail, calls, code)

    def test_setup_failure_receipts_require_boot_and_cannot_be_samples_or_pass(self):
        marker = b"AVD_BOOT_IDENTITY_OBSERVED\n"
        unknown = (False, "EVIDENCE_UNAVAILABLE", None, None)
        for code in (
            "OFFLINE_PREP_AIRPLANE_READ", "OFFLINE_PREP_AIRPLANE_ALREADY_ON", "OFFLINE_PREP_AIRPLANE_UNKNOWN",
            "OFFLINE_PREP_WIFI_READ", "OFFLINE_PREP_WIFI_STILL_ENABLED", "OFFLINE_PREP_WIFI_APM_OVERRIDE",
            "OFFLINE_PREP_WIFI_APM_DISABLED", "OFFLINE_PREP_WIFI_UNKNOWN",
        ):
            with self.subTest(code=code):
                row = code.encode() + b"\n"
                self.assertEqual(classify(2, marker + row), (True, code, None, None))
                self.assertEqual(classify(0, marker + row), unknown)
                self.assertEqual(classify(2, row), unknown)
                forged = b"WIFI_SAMPLE_V1:BEFORE_FINGERPRINT:DISABLED:DISABLED:NONE\n"
                self.assertEqual(classify(2, marker + forged + row), unknown)
        self.assertEqual(classify(2, marker + b"OFFLINE_PREP_PRIVATE_UNRECOGNIZED\n"), unknown)

    def test_nonzero_adb_exit_does_not_admit_expected_boot_stdout(self):
        for kind, good in (("boot", b"1\n"), ("api", b"35\n"), ("abi", b"x86_64\n"),
                           ("qemu", b"1\n"), ("user", b"0\n"), ("airplane", b"1\n"),
                           ("wifi", b"0\n"), ("default", b"Active default network: none\n"),
                           ("wifi_runtime", self.warden_state(b"disabled"))):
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

    @staticmethod
    def warden_state(state):
        return (b"SettingsStore:\nWifiState 1\nDump of WifiActiveModeWarden\r\n"
                b"Current wifi mode: SyntheticState\nWi-Fi is " + state + b"\n"
                b"NumActiveModeManagers: 0\nRAW_PRIVATE_SSID_SENTINEL\n")

    def test_exact_warden_section_distinguishes_enabled_and_both_transitions(self):
        decode = adb_bytes["classify"]
        for state, expected in ((b"disabled", "DISABLED"), (b"enabled", "ENABLED"),
                                (b"enabling", "ENABLING"), (b"disabling", "DISABLING"),
                                (b"unknown state", "PARSE_WARDEN_STATE_VALUE"),
                                 (b"[invalid state]", "PARSE_WARDEN_STATE_VALUE")):
            with self.subTest(state=state):
                self.assertEqual(decode("wifi_runtime", self.warden_state(state)), expected)
        for malformed, expected in (
            (b"Wifi is disabled\nWifi scanning is always available\n", "PARSE_WARDEN_ANCHOR"),  # cmd wifi status substitute
            (b"Wi-Fi is disabled\n", "PARSE_WARDEN_ANCHOR"),
            (self.warden_state(b"disa\rbled"), "PARSE_NONPRINTABLE"),
            (self.warden_state(b"dis\x00abled"), "PARSE_NONPRINTABLE"),
            (self.warden_state(b"disabled") + b"Wi-Fi is enabled\n", "PARSE_WARDEN_STATE_COUNT"),
            (self.warden_state(b"disabled").replace(b"Dump of WifiActiveModeWarden", b"Dump of ActiveModeWarden"),
             "PARSE_WARDEN_ANCHOR"),
            (self.warden_state(b"disabled").replace(b"Current wifi mode: SyntheticState", b"Missing mode"),
             "PARSE_WARDEN_MODE"),
            (self.warden_state(b"disabled").replace(b"Wi-Fi is disabled", b"Wi-Fi is disabled "), "PARSE_WARDEN_STATE_VALUE"),
            (self.warden_state(b"disabled") + self.warden_state(b"disabled"), "PARSE_WARDEN_ANCHOR"),
        ):
            with self.subTest(expected=expected):
                self.assertEqual(decode("wifi_runtime", malformed), expected)


    def test_runtime_parse_reports_framing_encoding_and_only_fixed_control_categories(self):
        decode = adb_bytes["classify"]
        disabled = self.warden_state(b"disabled")
        for cause, raw in (
            ("PARSE_FRAME", b""),
            ("PARSE_FRAME", disabled[:-1]),
            ("PARSE_UTF8", disabled + b"\xff\n"),
            ("PARSE_TAB_ONLY", disabled + b"PRIVATE\tPAYLOAD\n"),
            ("PARSE_NONPRINTABLE", disabled + b"PRIVATE\tPAYLOAD\x00\n"),
            ("PARSE_NONPRINTABLE", disabled + b"PRIVATE\rPAYLOAD\n"),
            ("PARSE_NONPRINTABLE", disabled + b"PRIVATE\x0bPAYLOAD\n"),
        ):
            with self.subTest(cause=cause):
                self.assertEqual(decode("wifi_runtime", raw), cause)
        default = b"Active default network: none\nPRIVATE\tPAYLOAD\n"
        self.assertEqual(decode("default", default), "OFFLINE_POLL_DEFAULT_UNKNOWN")
        for kind, raw in (("wifi", b"0\t\n"), ("airplane", b"\t1\n")):
            self.assertEqual(decode(kind, raw), "UNKNOWN")

    def test_runtime_parse_reports_exact_warden_milestone_without_relaxing_grammar(self):
        decode = adb_bytes["classify"]
        disabled = self.warden_state(b"disabled")
        for cause, raw in (
            ("PARSE_WARDEN_ANCHOR", disabled.replace(b"Dump of WifiActiveModeWarden", b"Wrong anchor")),
            ("PARSE_WARDEN_ANCHOR", disabled.replace(b"Dump of WifiActiveModeWarden", b" Dump of WifiActiveModeWarden")),
            ("PARSE_WARDEN_ANCHOR", b"Dump of WifiActiveModeWarden\n" + disabled),
            ("PARSE_WARDEN_STATE_COUNT", disabled.replace(b"Wi-Fi is disabled", b"No state")),
            ("PARSE_WARDEN_STATE_COUNT", disabled + b"Wi-Fi is enabled\n"),
            ("PARSE_WARDEN_POSITION", disabled.replace(b"Wi-Fi is disabled", b"Extra private line\nWi-Fi is disabled")),
            ("PARSE_WARDEN_MODE", disabled.replace(b"Current wifi mode: SyntheticState", b"Wrong mode")),
            ("PARSE_WARDEN_MANAGERS", disabled.replace(b"NumActiveModeManagers: 0", b"Missing count")),
            ("PARSE_WARDEN_MANAGERS", disabled.split(b"NumActiveModeManagers:")[0]),
            ("PARSE_WARDEN_STATE_VALUE", self.warden_state(b"unknown state")),
            ("PARSE_WARDEN_STATE_VALUE", self.warden_state(b"disabled ")),
        ):
            with self.subTest(cause=cause):
                self.assertEqual(decode("wifi_runtime", raw), cause)
        self.assertEqual(decode("wifi_runtime", disabled), "DISABLED")

    def test_runtime_parse_enum_is_blocked_on_guest_and_host_and_never_accepted_as_route(self):
        causes = (
            "PARSE_FRAME", "PARSE_UTF8", "PARSE_TAB_ONLY", "PARSE_NONPRINTABLE",
            "PARSE_WARDEN_ANCHOR", "PARSE_WARDEN_STATE_COUNT", "PARSE_WARDEN_POSITION",
            "PARSE_WARDEN_MODE", "PARSE_WARDEN_MANAGERS", "PARSE_WARDEN_STATE_VALUE",
        )
        stub = r'''
poll_d() {
  case "$2" in
    airplane) echo 1 ;;
    wifi) echo 0 ;;
    wifi_runtime) printf '%s\n' "$fixture_runtime" ;;
    default) echo OFFLINE_WITNESSED ;;
    *) return 95 ;;
  esac
}
sleep() { SECONDS=$deadline; }
'''
        marker = b"AVD_BOOT_IDENTITY_OBSERVED\n"
        code = "OFFLINE_POLL_WIFI_RUNTIME_UNKNOWN"
        unknown = (False, "EVIDENCE_UNAVAILABLE", None, None)
        for cause in (*causes, "PARSE_PRIVATE_SENTINEL"):
            with self.subTest(cause=cause):
                expected = cause if cause in causes else "UNKNOWN"
                observed = run_guest(stub, 'fixture_runtime=$1; offline BEFORE_FINGERPRINT', cause)
                self.assertEqual((observed.returncode, observed.stdout, observed.stderr),
                                 (2, f"WIFI_SAMPLE_V1:BEFORE_FINGERPRINT:DISABLED:{expected}:NONE\n{code}\n", ""))
                self.assertEqual(classify(2, marker + observed.stdout.encode()),
                                 (True, code, None, f"BEFORE_FINGERPRINT DISABLED {expected} NONE"))
                self.assertEqual(classify(0, marker + observed.stdout.encode()), unknown)
                spoofed = f"WIFI_SAMPLE_V1:BEFORE_FINGERPRINT:DISABLED:DISABLED:{cause}\n{code}\n"
                self.assertEqual(classify(2, marker + spoofed.encode()), unknown)
                if cause not in causes:
                    invalid = f"WIFI_SAMPLE_V1:BEFORE_FINGERPRINT:DISABLED:{cause}:NONE\n{code}\n"
                    self.assertEqual(classify(2, marker + invalid.encode()), unknown)

    def test_android15_timeout_footer_rejects_both_successful_command_prefixes(self):
        for kind, service, prefix in (
            ("wifi_runtime", "wifi", self.warden_state(b"disabled")),
            ("default", "connectivity", b"Active default network: none\n"),
        ):
            with self.subTest(kind=kind):
                footer = f"\n*** SERVICE '{service}' DUMP TIMEOUT (10000ms) EXPIRED ***\n\n".encode()
                exact = prefix + footer
                # A genuine local process exits zero and returns the exact genuine-format Android footer.
                argv = [sys.executable, "-B", "-c",
                        f"import sys; sys.stdout.buffer.write({exact!r})"]
                with patch.object(adb_bytes["tempfile"], "TemporaryFile", self.memory_file):
                    raw = adb_bytes["capture"](argv, 2, adb_bytes["LIMITS"][kind], "/unused",
                                               service_dump=True)
                self.assertEqual(raw, exact)
                self.assertEqual(adb_bytes["classify"](kind, raw), "DUMP_INCOMPLETE")
                self.assertEqual(adb_bytes["classify"](kind, footer + prefix), "DUMP_INCOMPLETE")
                crlf = exact.replace(b"\r\n", b"\n").replace(b"\n", b"\r\n")
                self.assertEqual(adb_bytes["classify"](kind, crlf), "DUMP_INCOMPLETE")
                self.assertEqual(adb_bytes["classify"](kind, prefix + footer.split(b"(")[0] + b"\n"),
                                 "DUMP_INCOMPLETE")
                self.assertEqual(adb_bytes["classify"](kind, prefix + b"Permission Denial: PRIVATE\n"),
                                 "DUMP_INCOMPLETE")

    def test_reserved_service_banner_blocks_spacing_variants_and_partial_errors(self):
        for kind, service, prefix in (
            ("wifi_runtime", b"wifi", self.warden_state(b"disabled")),
            ("default", b"connectivity", b"Active default network: none\n"),
        ):
            for marker in (
                b"***  SERVICE '" + service + b"' DUMP TIMEOUT (10000ms) EXPIRED ***",
                b"    *** SERVICE '" + service + b"' DUMP  TIMEOUT (10000ms) EXPIRED ***",
                b"*** SERVICE '" + service + b"' DUMP TIME",
                b"*** SERVICE",
            ):
                for separator in (b"\n", b"\r\n"):
                    with self.subTest(kind=kind, marker=marker, separator=separator):
                        raw = prefix + marker + separator
                        self.assertEqual(adb_bytes["classify"](kind, raw), "DUMP_INCOMPLETE")

    def test_normal_android15_service_headers_keep_valid_evidence(self):
        for kind, service, prefix, expected in (
            ("wifi_runtime", b"wifi", self.warden_state(b"disabled"), "DISABLED"),
            ("default", b"connectivity", b"Active default network: none\n", "OFFLINE_WITNESSED"),
        ):
            for priority in (b"", b"HIGH "):
                with self.subTest(kind=kind, priority=priority):
                    header = b"-" * 79 + b"\nDUMP OF SERVICE " + priority + service + b":\n"
                    self.assertEqual(adb_bytes["classify"](kind, header + prefix), expected)

    def test_zero_status_stderr_service_error_is_not_evidence(self):
        for kind, prefix in (("wifi_runtime", self.warden_state(b"disabled")),
                             ("default", b"Active default network: none\n")):
            with self.subTest(kind=kind):
                argv = [sys.executable, "-B", "-c",
                        f"import sys; sys.stdout.buffer.write({prefix!r}); "
                        "sys.stderr.write(\"Error with service 'PRIVATE_NAME' while dumping: PRIVATE\\n\")"]
                with patch.object(adb_bytes["tempfile"], "TemporaryFile", self.memory_file):
                    self.assertIsNone(adb_bytes["capture"](argv, 2, adb_bytes["LIMITS"][kind], "/unused",
                                                           service_dump=True))

    def test_runtime_count_is_a_structure_marker_not_a_wifi_state(self):
        decode = adb_bytes["classify"]
        disabled = self.warden_state(b"disabled")
        enabled = self.warden_state(b"enabled")
        self.assertEqual(decode("wifi_runtime", disabled.replace(b"NumActiveModeManagers: 0",
                                                                 b"NumActiveModeManagers: 3")), "DISABLED")
        self.assertEqual(decode("wifi_runtime", enabled), "ENABLED")
        for marker in (b"", b"NumActiveModeManagers: -1", b"NumActiveModeManagers: unknown",
                       b"NotNumActiveModeManagers: 0"):
            with self.subTest(marker=marker):
                self.assertEqual(decode("wifi_runtime", disabled.replace(b"NumActiveModeManagers: 0", marker)),
                                 "PARSE_WARDEN_MANAGERS")
        self.assertEqual(decode("wifi_runtime", disabled + b"Wi-Fi is enabled\n"), "PARSE_WARDEN_STATE_COUNT")
        self.assertEqual(decode("default", b"Active default network: none\nActive default network: 42\n"),
                         "OFFLINE_POLL_DEFAULT_UNKNOWN")

    def test_poll_reads_adb_exit_even_when_output_looks_good(self):
        for slot, expected in (
            ("airplane", "OFFLINE_POLL_AIRPLANE_READ NOT_READ NOT_READ NOT_READ"),
            ("wifi", "OFFLINE_POLL_WIFI_READ READ_FAILED DISABLED NONE"),
            ("runtime", "OFFLINE_POLL_WIFI_RUNTIME_READ DISABLED READ_FAILED NONE"),
            ("default", "OFFLINE_POLL_DEFAULT_READ DISABLED DISABLED READ_FAILED"),
        ):
            with self.subTest(slot=slot):
                self.check_probe("1", "0", "DISABLED", "OFFLINE_WITNESSED", expected, slot)

    def test_settings_runtime_and_default_are_independent_and_nonzero_never_passes(self):
        for air, wifi, runtime, default, expected in (
            ("0", "0", "DISABLED", "OFFLINE_WITNESSED",
             "OFFLINE_POLL_AIRPLANE_NOT_ENABLED NOT_READ NOT_READ NOT_READ"),
            ("UNKNOWN", "0", "DISABLED", "OFFLINE_WITNESSED",
             "OFFLINE_POLL_AIRPLANE_UNKNOWN NOT_READ NOT_READ NOT_READ"),
            ("1", "1", "DISABLED", "OFFLINE_WITNESSED",
             "OFFLINE_POLL_WIFI_NOT_ZERO ENABLED DISABLED NONE"),
            ("1", "1", "ENABLED", "OFFLINE_POLL_DEFAULT_PRESENT",
             "OFFLINE_POLL_WIFI_NOT_ZERO ENABLED ENABLED PRESENT"),
            ("1", "2", "DISABLED", "OFFLINE_WITNESSED",
             "OFFLINE_POLL_WIFI_NOT_ZERO APM_OVERRIDE DISABLED NONE"),
            ("1", "3", "DISABLED", "OFFLINE_WITNESSED",
             "OFFLINE_POLL_WIFI_DISABLED_BY_AIRPLANE APM_DISABLED DISABLED NONE"),
            ("1", "UNKNOWN", "DISABLED", "OFFLINE_WITNESSED",
             "OFFLINE_POLL_WIFI_UNKNOWN UNKNOWN DISABLED NONE"),
            ("1", "0", "ENABLED", "OFFLINE_WITNESSED",
             "OFFLINE_POLL_WIFI_RUNTIME_ENABLED DISABLED ENABLED NONE"),
            ("1", "0", "ENABLING", "OFFLINE_WITNESSED",
             "OFFLINE_POLL_WIFI_RUNTIME_TRANSITION DISABLED ENABLING NONE"),
            ("1", "0", "DISABLING", "OFFLINE_WITNESSED",
             "OFFLINE_POLL_WIFI_RUNTIME_TRANSITION DISABLED DISABLING NONE"),
            ("1", "0", "UNKNOWN", "OFFLINE_WITNESSED",
             "OFFLINE_POLL_WIFI_RUNTIME_UNKNOWN DISABLED UNKNOWN NONE"),
            ("1", "0", "DUMP_INCOMPLETE", "OFFLINE_WITNESSED",
             "OFFLINE_POLL_WIFI_RUNTIME_INCOMPLETE DISABLED INCOMPLETE NONE"),
            ("1", "0", "DISABLED", "OFFLINE_POLL_DEFAULT_PRESENT",
             "OFFLINE_POLL_DEFAULT_PRESENT DISABLED DISABLED PRESENT"),
            ("1", "0", "DISABLED", "DUMP_INCOMPLETE",
             "OFFLINE_POLL_DEFAULT_INCOMPLETE DISABLED DISABLED INCOMPLETE"),
            ("1", "0", "DISABLED", "OFFLINE_POLL_DEFAULT_UNKNOWN",
             "OFFLINE_POLL_DEFAULT_UNKNOWN DISABLED DISABLED UNKNOWN"),
            ("1", "0", "DISABLED", "OFFLINE_WITNESSED",
             "OFFLINE_WITNESSED DISABLED DISABLED NONE"),
        ):
            with self.subTest(air=air, wifi=wifi, runtime=runtime, default=default):
                self.check_probe(air, wifi, runtime, default, expected)

    def check_probe(self, air, wifi, runtime, default, expected, fail="none"):
        stub = r'''
poll_d() {
  shift
  case "$*" in
    "airplane shell settings get global airplane_mode_on") stage=airplane; value=$air ;;
    "wifi shell settings get global wifi_on") stage=wifi; value=$wifi ;;
    "wifi_runtime shell dumpsys wifi") stage=runtime; value=$fixture_runtime ;;
    "default shell dumpsys connectivity") stage=default; value=$net ;;
    *) return 95 ;;
  esac
  printf '%s\n' "$value"
  [[ "$fail" != "$stage" ]]
}
'''
        result = run_guest(
            stub, 'air=$1; wifi=$2; fixture_runtime=$3; net=$4; fail=$5; offline_probe "$((SECONDS + 45))"',
            air, wifi, runtime, default, fail,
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
offline_probe() { echo 'OFFLINE_POLL_WIFI_DISABLED_BY_AIRPLANE APM_DISABLED DISABLED NONE'; }
sleep() { SECONDS=$deadline; }
'''
        result = run_guest(stub, "offline BEFORE_FINGERPRINT")
        self.assertEqual((result.returncode, result.stdout, result.stderr),
                         (2, "WIFI_SAMPLE_V1:BEFORE_FINGERPRINT:APM_DISABLED:DISABLED:NONE\n"
                             "OFFLINE_POLL_WIFI_DISABLED_BY_AIRPLANE\n", ""))
        self.assertEqual(classify(result.returncode, b"AVD_BOOT_IDENTITY_OBSERVED\n" + result.stdout.encode()),
                         (True, "OFFLINE_POLL_WIFI_DISABLED_BY_AIRPLANE", None,
                          "BEFORE_FINGERPRINT APM_DISABLED DISABLED NONE"))

    def test_wifi_sample_is_bounded_coherent_and_not_success_evidence(self):
        marker = b"AVD_BOOT_IDENTITY_OBSERVED\n"
        unknown = (False, "EVIDENCE_UNAVAILABLE", None, None)
        code = b"OFFLINE_POLL_WIFI_NOT_ZERO\n"
        for phase in (b"BEFORE_FINGERPRINT", b"AFTER_FINGERPRINT"):
            for setting, runtime, route in ((b"ENABLED", b"DISABLED", b"NONE"),
                                            (b"APM_OVERRIDE", b"ENABLED", b"PRESENT")):
                row = b"WIFI_SAMPLE_V1:" + b":".join((phase, setting, runtime, route)) + b"\n"
                self.assertEqual(classify(2, marker + row + code),
                                 (True, code[:-1].decode(), None,
                                  b" ".join((phase, setting, runtime, route)).decode()))
                self.assertEqual(classify(0, marker + row + b"a" * 64 + b"\n"), unknown)
                self.assertEqual(classify(2, marker + row + row + code), unknown)
                self.assertEqual(classify(2, marker + row + b"OFFLINE_POLL_DEFAULT_READ\n"), unknown)
        for row, token, parsed in (
            (b"WIFI_SAMPLE_V1:AFTER_FINGERPRINT:DISABLED:INCOMPLETE:NONE\n",
             b"OFFLINE_POLL_WIFI_RUNTIME_INCOMPLETE\n", "AFTER_FINGERPRINT DISABLED INCOMPLETE NONE"),
            (b"WIFI_SAMPLE_V1:BEFORE_FINGERPRINT:DISABLED:DISABLED:INCOMPLETE\n",
             b"OFFLINE_POLL_DEFAULT_INCOMPLETE\n", "BEFORE_FINGERPRINT DISABLED DISABLED INCOMPLETE"),
        ):
            self.assertEqual(classify(2, marker + row + token), (True, token[:-1].decode(), None, parsed))
            self.assertEqual(classify(0, marker + row + b"a" * 64 + b"\n"), unknown)
        for row in (b"WIFI_SAMPLE_V1:BEFORE_FINGERPRINT:PRIVATE_SSID:ENABLED:PRESENT\n",
                    b"WIFI_SAMPLE_V1:BEFORE_FINGERPRINT:DISABLED:DISABLED:NONE\n",
                    b"WIFI_SAMPLE_V1:NOT_A_PHASE:ENABLED:DISABLED:NONE\n"):
            self.assertEqual(classify(2, marker + row + code), unknown)

    def test_service_capture_reports_only_fixed_failure_categories(self):
        capture = adb_bytes.get("capture_result")
        self.assertIsNotNone(capture, "service read failures need a bounded typed result")
        prefix = "import sys; sys.stdout.buffer.write(b'PRIVATE_STDOUT\\n'); "
        for command, expected in (
            (prefix + "sys.exit(7)", "COMMAND_EXIT"),
            (prefix + "sys.stderr.write('PRIVATE_DIAGNOSTIC\\n')", "STDERR_PRESENT"),
            ("import os; os.write(2, b'x' * 8192)", "OUTPUT_LIMIT"),
            ("import time; time.sleep(3)", "COMMAND_TIMEOUT_OR_KILLED"),
        ):
            with self.subTest(expected=expected), patch.object(
                    adb_bytes["tempfile"], "TemporaryFile", self.memory_file):
                result = capture([sys.executable, "-B", "-c", command], 1, 128, "/unused",
                                 service_dump=True)
                self.assertEqual(result, (None, expected))
        with patch.object(adb_bytes["tempfile"], "TemporaryFile", side_effect=OSError("PRIVATE")):
            self.assertEqual(capture([], 1, 128, "/unused", service_dump=True),
                             (None, "LOCAL_CAPTURE_ERROR"))
        with patch.object(adb_bytes["tempfile"], "TemporaryFile", self.memory_file):
            self.assertEqual(capture([sys.executable, "-B", "-c", prefix + "sys.exit(0)"],
                                     1, 128, "/unused", service_dump=True),
                             (b"PRIVATE_STDOUT\n", None))

    def test_finite_read_causes_are_preserved_on_failed_probe_not_success(self):
        for cause in ("COMMAND_EXIT", "COMMAND_TIMEOUT_OR_KILLED", "STDERR_PRESENT",
                      "OUTPUT_LIMIT", "LOCAL_CAPTURE_ERROR"):
            with self.subTest(cause=cause):
                self.check_probe("1", "0", cause, "OFFLINE_WITNESSED",
                                 "OFFLINE_POLL_WIFI_RUNTIME_READ DISABLED " + cause + " NONE",
                                 fail="runtime")
                self.check_probe("1", "0", "DISABLED", cause,
                                 "OFFLINE_POLL_DEFAULT_READ DISABLED DISABLED " + cause,
                                 fail="default")
        self.check_probe("1", "0", "PRIVATE_TOKEN", "OFFLINE_WITNESSED",
                         "OFFLINE_POLL_WIFI_RUNTIME_READ DISABLED READ_FAILED NONE", fail="runtime")
        self.check_probe("1", "0", "DISABLED", "PRIVATE_TOKEN",
                         "OFFLINE_POLL_DEFAULT_READ DISABLED DISABLED READ_FAILED", fail="default")

    def test_no_remaining_budget_is_distinct_from_a_dump_that_was_attempted(self):
        stub = r'''
poll_d() {
  case "$2" in
    airplane) echo 1 ;;
    wifi) echo 0 ;;
    wifi_runtime) echo DISABLED ;;
    default) return 124 ;;
    *) return 95 ;;
  esac
}
'''
        result = run_guest(stub, 'offline_probe "$((SECONDS + 45))"')
        self.assertEqual((result.returncode, result.stdout, result.stderr),
                         (0, "OFFLINE_POLL_DEFAULT_READ DISABLED DISABLED BUDGET_EXHAUSTED\n", ""))

    def test_typed_failed_reads_are_public_enums_only_and_never_admit_success(self):
        marker = b"AVD_BOOT_IDENTITY_OBSERVED\n"
        unknown = (False, "EVIDENCE_UNAVAILABLE", None, None)
        for cause in ("COMMAND_EXIT", "COMMAND_TIMEOUT_OR_KILLED", "STDERR_PRESENT",
                      "OUTPUT_LIMIT", "LOCAL_CAPTURE_ERROR", "BUDGET_EXHAUSTED"):
            for name, state in (
                ("OFFLINE_POLL_WIFI_RUNTIME_READ", f"DISABLED:{cause}:NONE"),
                ("OFFLINE_POLL_DEFAULT_READ", f"DISABLED:DISABLED:{cause}"),
            ):
                with self.subTest(cause=cause, name=name):
                    row = f"WIFI_SAMPLE_V1:BEFORE_FINGERPRINT:{state}\n".encode()
                    proof = marker + row
                    self.assertEqual(classify(2, proof + name.encode() + b"\n"),
                                     (True, name, None, "BEFORE_FINGERPRINT " + state.replace(":", " ")))
                    self.assertEqual(classify(0, proof + b"a" * 64 + b"\n"), unknown)

    def test_receipt_requires_strict_shape_and_exit_status_for_boot_and_fingerprint(self):
        marker = b"AVD_BOOT_IDENTITY_OBSERVED\n"
        digest = b"a" * 64
        unknown = (False, "EVIDENCE_UNAVAILABLE", None, None)
        for exit_code, payload, expected in (
            (2, b"AVD_BOOT_OR_IDENTITY\n", (False, "AVD_BOOT_OR_IDENTITY", None, None)),
            (2, marker + b"OFFLINE_CMD_WIFI_EXIT\n", (True, "OFFLINE_CMD_WIFI_EXIT", None, None)),
            (2, marker + b"OFFLINE_POLL_DEFAULT_UNKNOWN\n", unknown),
            (2, marker + b"GUEST_FINGERPRINT_UNAVAILABLE\n", (True, "GUEST_FINGERPRINT_UNAVAILABLE", None, None)),
            (0, marker + digest + b"\n", (True, "NONE", digest.decode(), None)),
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
