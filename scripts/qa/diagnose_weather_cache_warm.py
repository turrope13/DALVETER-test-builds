#!/usr/bin/env python3
"""Publish bounded, allowlisted evidence from private warm stdout.

This is not a gate. The original controller proof and all test receipts remain required.
"""
import json
import os
import re
import stat
import sys

BRIDGE = tuple(b"DV_WARM_STAGE_" + stage for stage in (
    b"LAUNCH", b"NETNS_OK", b"FRONT_OK", b"GRADLE_ATTEMPT", b"GRADLE_ZERO", b"SEAL_OK",
))
BRIDGE_LABELS = ("NOT_OBSERVED", "LAUNCH", "NETNS_OK", "FRONT_OK", "GRADLE_ATTEMPT", "GRADLE_ZERO", "SEALED")
GRAPH = b"DV_WEATHER_CONSENT_EXACT_TEST_GRAPH"
TASK = b":app:testDebugUnitTest"
FAILED_ROW = re.compile(rb"> Task (:[A-Za-z0-9_:-]+) FAILED")
FAILED_STANZA = re.compile(rb"Execution failed for task '(:[A-Za-z0-9_:-]+)'\.")
TASK_LABELS = {
    b":app:compileDebugKotlin": "APP_KOTLIN",
    b":app:compileDebugUnitTestKotlin": "UNIT_TEST_KOTLIN",
    b":app:compileDebugJavaWithJavac": "APP_JAVA",
    b":app:compileDebugUnitTestJavaWithJavac": "UNIT_TEST_JAVA",
    b":app:kspDebugKotlin": "APP_KSP",
    b":app:kspDebugUnitTestKotlin": "UNIT_TEST_KSP",
    b":app:processDebugResources": "APP_RESOURCES",
    b":app:mergeDebugResources": "APP_RESOURCES",
    b":app:parseDebugLocalResources": "APP_RESOURCES",
    b":app:generateDebugRFile": "APP_RESOURCES",
    b":app:processDebugUnitTestResources": "UNIT_TEST_RESOURCES",
    b":app:checkDebugAarMetadata": "ANDROID_DEPENDENCIES",
    TASK: "WARM_TEST_TASK",
}
MAX_LOG = 64 * 1024 * 1024
MAX_LINE = 1024 * 1024

FILTER = b"Exact allowlisted method filters required"
TEST_GRAPH = b"Only :app:testDebugUnitTest is admitted"
REPO_CONFIG = b"Expected approved repository configuration not active"
DEPENDENCY = re.compile(rb"(?:Could not (?:resolve|download|GET |HEAD )|"
                        rb"Could not find (?:com\.android|org\.)|"
                        rb"Plugin \[id: [^\r\n]{1,512}\] was not found)", re.I)


def empty(arm, rc):
    return dict(arm=arm, stage="WARM", command_exit=rc, bridge="NOT_OBSERVED",
                graph="NOT_OBSERVED", test_task_row="NOT_OBSERVED", failed_task="NOT_OBSERVED",
                reason="NOT_CLASSIFIED", test_result="NOT_ESTABLISHED_BY_WARM")


def missing(arm, rc):
    return dict(empty(arm, rc), reason="WARM_LOG_NOT_AVAILABLE")


def summarize(arm, rc, lines):
    out = empty(arm, rc)
    bridges = []
    failed = set()
    graph_count = 0
    test_task_count = 0
    filter_rejected = graph_rejected = repo_rejected = bridge_blocked = False
    dependency = kotlin = resources = java = False
    for line in lines:
        if line.startswith(b"DV_WARM_STAGE_"):
            bridges.append(line)
        if line == GRAPH:
            graph_count += 1
        stripped = line.strip()
        if stripped == b"> Task " + TASK:
            test_task_count += 1
        match = FAILED_ROW.fullmatch(stripped) or FAILED_STANZA.fullmatch(stripped)
        if match:
            failed.add(match[1])
        filter_rejected |= FILTER in stripped
        graph_rejected |= TEST_GRAPH in stripped
        repo_rejected |= REPO_CONFIG in stripped
        bridge_blocked |= stripped == b"lint_warm_network=BLOCKED"
        dependency |= bool(DEPENDENCY.search(stripped))
        kotlin |= stripped.startswith((b"e: ", b"Compilation error. See log for more details",
                                       b"> Compilation error. See log for more details"))
        resources |= b"Android resource linking failed" in stripped or b"AAPT: error:" in stripped
        java |= bool(re.search(rb"\.java:[0-9]+: error:", stripped))
    count = len(bridges)
    order_ok = count <= len(BRIDGE) and tuple(bridges) == BRIDGE[:count]
    out["bridge"] = BRIDGE_LABELS[count] if order_ok else "INVALID_ORDER"
    out["graph"] = ("EXACT_MARKER_OBSERVED" if graph_count == 1 else
                    "MULTIPLE_MARKERS" if graph_count else "NOT_OBSERVED")
    out["test_task_row"] = ("OBSERVED" if test_task_count == 1 else
                            "MULTIPLE_ROWS" if test_task_count else "NOT_OBSERVED")
    if len(failed) == 1:
        out["failed_task"] = TASK_LABELS.get(next(iter(failed)), "OTHER_OR_MULTIPLE")
    elif failed:
        out["failed_task"] = "OTHER_OR_MULTIPLE"

    if not order_ok:
        why = "BRIDGE_MARKER_ORDER_INVALID"
    elif rc in (124, 137):
        why = "TIMEOUT_OR_KILLED"
    elif rc == 0:
        why = "SEALED_REQUIRES_EXISTING_PROOF" if count == len(BRIDGE) else "ZERO_EXIT_WITHOUT_FULL_SEAL"
    elif count == len(BRIDGE):
        why = "NONZERO_AFTER_FULL_SEAL"
    elif count == 5:
        why = "GRADLE_ZERO_WITHOUT_SEAL"
    elif count < 4:
        why = ("BRIDGE_LAUNCH_NOT_OBSERVED", "BRIDGE_NETNS_NOT_OBSERVED",
               "BRIDGE_FRONT_NOT_OBSERVED", "GRADLE_ATTEMPT_NOT_OBSERVED")[count]
    elif filter_rejected or graph_rejected or repo_rejected:
        why = ("EXACT_FILTER_REJECTED" if filter_rejected else
               "TEST_GRAPH_REJECTED" if graph_rejected else "REPOSITORY_CONFIG_REJECTED")
    elif bridge_blocked:
        why = "BRIDGE_REPORTED_BLOCK_DURING_GRADLE"
    elif dependency:
        why = "DEPENDENCY_RESOLUTION_DIAGNOSTIC"
    elif kotlin and out["failed_task"] in ("APP_KOTLIN", "UNIT_TEST_KOTLIN", "APP_KSP", "UNIT_TEST_KSP"):
        why = "KOTLIN_COMPILATION_DIAGNOSTIC"
    elif resources and out["failed_task"] in ("APP_RESOURCES", "UNIT_TEST_RESOURCES"):
        why = "ANDROID_RESOURCE_DIAGNOSTIC"
    elif java and out["failed_task"] in ("APP_JAVA", "UNIT_TEST_JAVA"):
        why = "JAVA_COMPILATION_DIAGNOSTIC"
    else:
        why = "GRADLE_NONZERO_UNATTRIBUTED"
    out["reason"] = why
    return out


def read_log_lines(path):
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as stream:
        props = os.fstat(stream.fileno())
        if not (stat.S_ISREG(props.st_mode) and props.st_nlink == 1 and 0 < props.st_size <= MAX_LOG):
            raise ValueError("unusable log")
        total = 0
        while raw := stream.readline(MAX_LINE + 1):
            total += len(raw)
            if len(raw) > MAX_LINE or total > MAX_LOG or b"\0" in raw:
                raise ValueError("unusable log")
            yield raw.rstrip(b"\r\n")
        if total != props.st_size:
            raise ValueError("unusable log")


def main(argv):
    if len(argv) != 4 or argv[1] not in ("RED", "GREEN") or re.fullmatch(r"[0-9]{1,3}", argv[2]) is None:
        return 2
    arm, rc = argv[1], int(argv[2])
    if not 0 <= rc <= 255:
        return 2
    try:
        result = summarize(arm, rc, read_log_lines(argv[3]))
    except (OSError, ValueError):
        result = missing(arm, rc)
    print("weather_consent_warm_evidence=" + json.dumps(result, sort_keys=True, separators=(",", ":")))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
