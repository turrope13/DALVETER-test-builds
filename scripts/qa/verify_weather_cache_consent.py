#!/usr/bin/env python3
"""Fail-closed, fixed-vocabulary receipt. Never print raw logs, errors or XML."""
import json
import re
import stat
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

PREFIX = "ru.dikora.app.ui."
SCOPES = {
    "RED": {
        "WeatherExplicitRecheckUiTest": [
            "coldOpenAndUncachedSelectionWaitForExplicitProviderRequest"
        ]
    },
    "GREEN": {
        "WeatherExplicitRecheckUiTest": [
            "explicitRecheckDoesNotDisappearIntoFreshCacheOrFollowAnotherPlace",
            "coldOpenAndUncachedSelectionWaitForExplicitProviderRequest",
            "unconfiguredFirstLaunchExplainsNextStepAndKeepsDiaryWithoutRefresh",
            "unconfiguredProviderKeepsCacheButDoesNotOfferRefresh"
        ],
        "WeatherForecastFallbackUiTest": [
            "staleValuesStayVisibleWhileRetryRunsAndAfterItFailsWithoutChangingReceiptTime",
            "switchingPlaceHidesOldForecastWhileNewPlaceLoadsAndAfterOldRequestFinishes"
        ],
        "WeatherMapRefreshUiTest": [
            "missingMapDisablesRefreshNow",
            "missingMapDisablesDailyRefresh",
            "missingMapDisablesHourlyRefresh",
            "standaloneLocationCanStillRefresh"
        ],
        "WeatherForecastClockRollbackUiTest": [
            "rollingClockBackHidesAlreadyReadForecastUntilTimeIsCorrected",
            "elapsedValidityDoesNotHideConfirmedHistoricalValues"
        ]
    }
}
RED_CLASS = PREFIX + "WeatherExplicitRecheckUiTest"
RED_METHOD = "coldOpenAndUncachedSelectionWaitForExplicitProviderRequest"
RED_TYPE = "java.lang.AssertionError"
RED_MESSAGE = "DALVETER_WEATHER_CONSENT_V1:COLD_OPEN expected:<0> but was:<1>"
GRAPH = b"DV_WEATHER_CONSENT_EXACT_TEST_GRAPH"
OFFLINE = b"DV_WEATHER_CONSENT_OFFLINE_NET_OK"
RUNTIME_BEGIN = b"DV_WEATHER_CONSENT_RUNTIME_BEGIN"
RUNTIME_END_OK = b"DV_WEATHER_CONSENT_RUNTIME_END_OK"
RUNTIME_END_FAILED = b"DV_WEATHER_CONSENT_RUNTIME_END_FAILED"
APP_TASK = b":app:testDebugUnitTest"
BUILD_FAILURE = b"FAILURE: Build failed with an exception."
WHAT_WENT_WRONG = b"* What went wrong:"
TEST_TASK_FAILURE = b"Execution failed for task '" + APP_TASK + b"'."
TEST_DIAGNOSTIC = b"> There were failing tests. See the report at: "
LOCAL_HTML_REPORT = re.compile(re.escape(TEST_DIAGNOSTIC) +
                               rb"file:///(?:(?:[A-Za-z0-9._~!$&'()*+,;=:@-]|%[0-9A-Fa-f]{2})+/)*index\.html")
FAILED_FOOTER = re.compile(
    rb"BUILD FAILED in (?:[0-9]+ms|[1-9][0-9]*s|[1-9][0-9]*m(?: [1-9][0-9]*s)?"
    rb"|[1-9][0-9]*h(?: [1-9][0-9]*m)?(?: [1-9][0-9]*s)?)"
)
CAUSE_LINES = (b"Caused by:", b"Suppressed:")
BRIDGE = b"DV_WARM_STAGE_"


class Invalid(ValueError):
    pass


def need(ok, reason):
    if not ok:
        raise Invalid(reason)


def regular(path):
    s = path.lstat()
    need(stat.S_ISREG(s.st_mode) and s.st_nlink == 1, "NOT_A_REGULAR_FILE")
    return s


def bounded(path, limit):
    s = regular(path)
    need(0 < s.st_size <= limit, "UNEXPECTED_FILE_SIZE")
    with path.open("rb") as f:
        data = f.read(limit + 1)
    need(len(data) == s.st_size and b"\0" not in data, "UNEXPECTED_FILE_CONTENT")
    return data


def dir_below(root, *children):
    for name in children:
        root = root / name
        need(stat.S_ISDIR(root.lstat().st_mode), "NOT_A_REAL_DIRECTORY")
    return root


def runtime_failure_proof(lines, exit_code, end_index):
    # Gradle separates the main error from the "* Try:" suggestions. A test failure
    # is the sole admissible cause; passing markers or XML alone cannot establish it.
    clean = [line.strip() for line in lines]
    failure_headers = [i for i, line in enumerate(clean) if line.startswith(b"FAILURE:")]
    what = [i for i, line in enumerate(clean) if line == WHAT_WENT_WRONG]
    tasks = [i for i, line in enumerate(clean) if line.startswith(b"Execution failed for task ")]
    diagnostics = [i for i, line in enumerate(clean) if line.startswith(b"> There were failing tests.")]
    failed_task_rows = [line for line in clean if re.fullmatch(rb"> Task \S+ FAILED", line)]
    footers = [i for i, line in enumerate(clean) if line.startswith(b"BUILD FAILED")]
    need(not any(line.startswith(CAUSE_LINES) for line in clean), "UNATTRIBUTED_GRADLE_CAUSE")
    if exit_code == 0:
        need(not (failure_headers or what or tasks or diagnostics or failed_task_rows or footers),
             "UNEXPECTED_GRADLE_FAILURE")
        return
    need(len(failure_headers) == len(what) == len(tasks) == len(diagnostics) == len(footers) == 1
         and (not failed_task_rows or failed_task_rows == [b"> Task " + APP_TASK + b" FAILED"]),
         "GRADLE_FAILURE_STANZA_NOT_SOLE")
    header, why, task, diagnostic, footer = failure_headers[0], what[0], tasks[0], diagnostics[0], footers[0]
    need(end_index < header < why < task < diagnostic < footer
         and lines[header] == BUILD_FAILURE and lines[why] == WHAT_WENT_WRONG
         and lines[task] == TEST_TASK_FAILURE and len(lines[diagnostic]) <= 8192
         and LOCAL_HTML_REPORT.fullmatch(lines[diagnostic]) and FAILED_FOOTER.fullmatch(lines[footer]),
         "GRADLE_FAILURE_NOT_TEST_TASK")
    next_section = next((i for i in range(why + 1, len(clean))
                         if clean[i].startswith((b"* ", b"BUILD "))), len(clean))
    need([line for line in clean[why + 1:next_section] if line] == [clean[task], clean[diagnostic]]
         and not any(line.startswith(b"BUILD SUCCESSFUL") for line in clean), "GRADLE_FAILURE_CAUSE_AMBIGUOUS")


def stage_proof(mode, path, *, exit_code=None):
    config = b"repository_config central_mirror=true android_google_maven=true"
    lines = bounded(path, 64 * 1024 * 1024).splitlines()
    need(all(len(line) <= 1024 * 1024 for line in lines), "UNEXPECTED_LOG_LINE_SIZE")
    if mode == "offline":
        need(exit_code in (0, 1), "UNEXPECTED_RUNTIME_EXIT")
        end_marker = RUNTIME_END_OK if exit_code == 0 else RUNTIME_END_FAILED
        # Discover padded aliases, but admit only one exact column-zero copy of each marker.
        # Keep the actual raw line index so a padded earlier END cannot order the failure stanza.
        markers = [(i, line) for i, line in enumerate(lines) if line.strip().startswith((b"DV_WEATHER_CONSENT_", BRIDGE))]
        need([line for _, line in markers] == [OFFLINE, GRAPH, RUNTIME_BEGIN, end_marker],
             "OFFLINE_TEST_TASK_PROOF_MISSING")
        runtime_failure_proof(lines, exit_code, markers[-1][0])
        return
    test_row = APP_TASK + b" SKIPPED" if mode == "graph" else b"> Task " + APP_TASK
    wanted = [BRIDGE + v for v in (b"LAUNCH", b"NETNS_OK", b"FRONT_OK", b"GRADLE_ATTEMPT")]
    wanted += [config, GRAPH, test_row, BRIDGE + b"GRADLE_ZERO", BRIDGE + b"SEAL_OK"]
    rows = [line for line in lines if
            line.startswith((BRIDGE, b"DV_WEATHER_CONSENT_", b"repository_config ")) or
            line.split(b" ", 1)[0] == APP_TASK or
            line.startswith(b"> Task ") and line[7:].split(b" ", 1)[0] == APP_TASK]
    need(rows == wanted, "ISOLATION_OR_GRAPH_PROOF_MISSING")


def is_intended_red(failure):
    if failure.tag != "failure" or failure.get("type") != RED_TYPE or len(failure) != 0:
        return False
    if failure.get("message") not in (RED_MESSAGE, RED_TYPE + ": " + RED_MESSAGE):
        return False
    stack = (failure.text or "").splitlines()
    if not stack or stack[0].strip() != RED_TYPE + ": " + RED_MESSAGE:
        return False
    if any(line.lstrip().startswith(("Caused by:", "Suppressed:")) for line in stack[1:]):
        return False
    frames = [line.strip() for line in stack[1:] if line.strip().startswith("at ")]
    own = [f for f in frames if f.startswith("at ru.dikora.")]
    # Do not freeze the compiler-generated local-function name, but anchor both source frames.
    return (len(own) >= 2 and
            re.fullmatch(r"at " + re.escape(RED_CLASS) +
                         r"\.[A-Za-z0-9_$]+\(WeatherExplicitRecheckUiTest\.kt:121\)", own[0]) is not None and
            own[1] == f"at {RED_CLASS}.{RED_METHOD}(WeatherExplicitRecheckUiTest.kt:125)")


def collect_class(path, class_name, expected_methods, attempt_ns):
    need(regular(path).st_mtime_ns >= attempt_ns, "STALE_TEST_XML")
    raw = bounded(path, 2 * 1024 * 1024)
    need(re.search(rb"<!\s*(DOCTYPE|ENTITY)", raw, re.I) is None, "XML_DECLARATIONS_REJECTED")
    suite = ET.fromstring(raw)
    need(suite.tag == "testsuite" and suite.get("name") == class_name
         and all(x.tag in ("properties", "testcase", "system-out", "system-err") for x in suite),
         "UNEXPECTED_XML_SUITE")
    counter_names = {"tests", "failures", "errors", "skipped"}
    need(not any(counter_names.intersection(n.attrib) for n in suite.iter() if n is not suite),
         "NESTED_XML_COUNTS")
    for child in suite:
        if child.tag == "properties":
            need(all(prop.tag == "property" and len(prop) == 0 for prop in child),
                 "MALFORMED_SUITE_METADATA")
        elif child.tag != "testcase":
            # Gradle output is text/CDATA; XML elements inside it cannot carry result or totals.
            need(len(child) == 0, "MALFORMED_SUITE_METADATA")
    actual = {}
    red_witness = False
    rows = suite.findall("testcase")
    for row in rows:
        method = row.get("name")
        need(row.get("classname") == class_name and method in expected_methods and method not in actual,
             "TESTCASE_SET_MISMATCH")
        results = [n for n in row if n.tag in ("failure", "error", "skipped")]
        need(len(results) <= 1 and all(n.tag in ("failure", "error", "skipped", "system-out", "system-err")
                                       and len(n) == 0 for n in row), "MALFORMED_TESTCASE")
        result = results[0] if results else None
        actual[method] = {"failure": "FAIL", "error": "ERROR", "skipped": "SKIP"}.get(
            result.tag if result is not None else "", "PASS")
        if result is not None and class_name == RED_CLASS and method == RED_METHOD:
            red_witness = is_intended_red(result)
    need(set(actual) == set(expected_methods), "TESTCASE_SET_MISMATCH")
    counts = {k: list(actual.values()).count(v) for k, v in
              [("failures", "FAIL"), ("errors", "ERROR"), ("skipped", "SKIP")]}
    counts["tests"] = len(actual)
    need(all(suite.get(k) == str(v) for k, v in counts.items()), "XML_COUNTS_MISMATCH")
    return actual, red_witness


def verdict(arm, states, exit_code, red_witness):
    failure = any(s in ("FAIL", "ERROR") for s in states)
    skipped = "SKIP" in states
    if failure and exit_code == 1:
        if arm == "RED" and not skipped and list(states) == ["FAIL"] and red_witness:
            return "FAIL", "EXPECTED_RED_CONTROL_ACCEPTED", 0
        return "FAIL", "UNEXPECTED_TEST_FAILURE", 1
    if not failure and exit_code == 0:
        if skipped:
            return "BLOCKED", "SKIPPED_TESTCASE", 2
        if arm == "RED":
            return "FAIL", "CONTROL_UNEXPECTEDLY_PASSED", 1
        return "PASS", "GREEN_ACCEPTED", 0
    return "BLOCKED", "EXIT_XML_MISMATCH", 2


def receipt(arm, root):
    cases = SCOPES[arm]
    summary = dict(arm=arm, status="BLOCKED", state="NO_VERIFIED_RECEIPT", expected=sum(map(len, cases.values())))
    try:
        # These are runner-owned, required markers emitted only after their guards pass.
        for marker in ("integrity-before-ok", "integrity-pre-offline-ok", "integrity-after-ok",
                       "graph-ok", "sdk-ok", "warm-ok", "worker-cleaned"):
            regular(root / marker)
        started = regular(root / "started").st_mtime_ns
        raw_exit = bounded(root / "exit", 8)
        need(re.fullmatch(rb"(0|[1-9][0-9]{0,2})\n", raw_exit) is not None, "INVALID_EXIT_RECORD")
        rc = int(raw_exit)
        stage_proof("offline", root / "test.log", exit_code=rc)
        output = dir_below(root, "src", "app", "build", "test-results", "testDebugUnitTest")
        expected = {"TEST-" + PREFIX + cls + ".xml" for cls in cases}
        names = {p.name for p in output.iterdir()}
        need(names == expected or names == expected | {"binary"}, "XML_FILE_SET_MISMATCH")
        if "binary" in names:
            dir_below(output, "binary")
        all_cases = {}
        witnessed_red = False
        for cls, methods in cases.items():
            name = PREFIX + cls
            results, witness = collect_class(output / ("TEST-" + name + ".xml"), name, methods, started)
            witnessed_red |= witness
            all_cases.update((name + "." + method, state) for method, state in results.items())
        status, state, code = verdict(arm, all_cases.values(), rc, witnessed_red)
        summary.update(status=status, state=state, gradle_exit=rc, cases=all_cases)
        return summary, code
    except Invalid as exc:
        summary["state"] = str(exc)
    except (OSError, UnicodeError, ET.ParseError):
        summary["state"] = "MISSING_OR_MALFORMED_EVIDENCE"
    return summary, 2


def main():
    if len(sys.argv) != 4:
        return 2
    mode, item, path = sys.argv[1:]
    if mode == "scope" and item in SCOPES and path == "-":
        for cls, methods in SCOPES[item].items():
            for case in methods:
                print(f"{PREFIX}{cls}.{case}")
        return 0
    if mode == "proof" and item in ("graph", "warm"):
        try:
            stage_proof(item, Path(path))
        except (Invalid, OSError):
            print("weather_consent_stage=BLOCKED_ISOLATION_OR_GRAPH")
            return 2
        return 0
    if mode == "receipt" and item in SCOPES:
        summary, code = receipt(item, Path(path))
        print(json.dumps(summary, sort_keys=True, separators=(",", ":")))
        return code
    return 2


if __name__ == "__main__":
    sys.exit(main())
