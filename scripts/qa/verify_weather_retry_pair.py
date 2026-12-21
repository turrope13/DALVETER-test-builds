#!/usr/bin/env python3
"""Bounded public receipt for the exact two weather GPS scheduler inputs; never emits raw XML/log text."""
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import time
import xml.etree.ElementTree as ET
from collections import Counter

SUITE = "ru.dikora.app.ui.WeatherGpsForegroundRetryPairUiTest"
SOURCE = "1336e0b3861dcc2f5f897d197ea88cc4f29aa302"
TREE = "d0143d630a326faafc3327bb98f74f200a9b03a8"
SCOPE = "weather_gps_retry_pair_1336e0b3_api34_two"
CASES = {
    "retryWithoutExplicitDrain": "CONTROL",
    "retryWithOneDueMainDrain": "ONE_DUE_MAIN_DRAIN",
}
BY_ARM = {arm: method for method, arm in CASES.items()}
STAGES = ("PREP", "INPUTS", "NETWORK", "GRAPH", "ROBO", "WARM", "PRE_OFFLINE", "POST")
OFFLINE_MARKER = b"DV_WEATHER_PAIR_OFFLINE_NET_OK"
GRAPH_MARKER = b"DV_WEATHER_PAIR_EXACT_TEST_GRAPH"
OBS_PREFIX = "DALVETER_WEATHER_PAIR_OBS_V1:"
FAIL_PREFIX = "java.lang.AssertionError: DALVETER_WEATHER_RETRY_PAIR_V1:"
PHASES = ("START", "SETUP", "INITIAL_LISTENER", "STOP", "STOP_FIX", "STOP_DRAIN",
          "STOP_EMPTY", "RESUME", "NO_AUTO_RESTART", "RETRY_LISTENER", "FRESH_INPUT",
          "RETRY_FIX", "PRE_OBSERVATION", "INTERVENTION", "POST_OBSERVATION",
          "WAIT_FOR_WRITE", "EXACT_RESULT")
RANK = {phase: index for index, phase in enumerate(PHASES)}
OBS = {registration + "_" + writes for registration in ("SAME", "ABSENT", "OTHER")
       for writes in ("ZERO", "ONE", "MULTIPLE")}
CLEAN_OBS = {v for v in OBS if not v.startswith("OTHER_") and not v.endswith("_MULTIPLE")}
LOG_LIMIT = 12 * 1024 * 1024
XML_LIMIT = 4 * 1024 * 1024

class Gate(ValueError):
    pass

def need(ok, reason="UNTRUSTED_EVIDENCE"):
    if not ok:
        raise Gate(reason)

def inspect_bytes(path, limit, newer=0, empty=False):
    fd = os.open(path, os.O_RDONLY | os.O_CLOEXEC | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as stream:
        first = os.fstat(stream.fileno())
        need(stat.S_ISREG(first.st_mode) and first.st_nlink == 1 and
             (0 if empty else 1) <= first.st_size <= limit and
             newer <= first.st_mtime_ns <= time.time_ns(), "STALE_OR_UNSAFE_FILE")
        data = stream.read(limit + 1)
        last = os.fstat(stream.fileno())
        need(len(data) == first.st_size and (last.st_size, last.st_mtime_ns, last.st_ctime_ns) ==
             (first.st_size, first.st_mtime_ns, first.st_ctime_ns), "CHANGED_DURING_READ")
        return data, first.st_mtime_ns

def observations_valid(pre, post):
    if pre not in OBS or post not in OBS:
        return False
    # Listener membership and write count are separate reads, not proof of callback delivery.
    count = {"ZERO": 0, "ONE": 1, "MULTIPLE": 2}
    return count[pre.split("_")[1]] <= count[post.split("_")[1]]


def observe(line):
    need(len(line) <= 144 and line.startswith(OBS_PREFIX), "BAD_OBSERVATION")
    parts = line[len(OBS_PREFIX):].split(":")
    need(len(parts) == 4, "BAD_OBSERVATION")
    arm, pre, post, last = parts
    need(arm in BY_ARM and observations_valid(pre, post) and
         last in ("POST_OBSERVATION", "WAIT_FOR_WRITE", "EXACT_RESULT"), "BAD_OBSERVATION")
    return BY_ARM[arm], (pre, post, last)


def phase(marker):
    if marker.tag != "failure" or marker.get("type") != "java.lang.AssertionError":
        return None
    message = marker.get("message", "")
    if not message.startswith(FAIL_PREFIX) or len(message) > 168:
        return None
    parts = message[len(FAIL_PREFIX):].split(":")
    if len(parts) != 4:
        return None
    current, last, pre, post = parts
    index = RANK.get(current, 0)
    if index == 0 or PHASES[index - 1] != last:
        return None
    has_pre = index > RANK["PRE_OBSERVATION"]
    has_post = index > RANK["POST_OBSERVATION"]
    if (pre not in OBS if has_pre else pre != "UNOBSERVED"):
        return None
    if (not observations_valid(pre, post) if has_post else post != "UNOBSERVED"):
        return None
    return current, last, pre, post


def inspect_xml(data):
    src = data.decode("utf-8-sig", "strict")
    need(not re.search(r"<!\s*(DOCTYPE|ENTITY)\b", src, re.I), "UNSAFE_XML")
    doc = ET.fromstring(src)
    need(doc.tag == "testsuite" and doc.get("name") == SUITE, "WRONG_SUITE")
    states, phase_candidates, observations, output = {}, {}, {}, []
    counts, seen_meta, problems, conflicts = Counter(), set(), set(), set()
    for element in doc:
        if element.tag in ("properties", "system-out", "system-err"):
            need(element.tag not in seen_meta, "DUPLICATE_XML_STREAM")
            seen_meta.add(element.tag)
            if element.tag == "properties":
                need(all(c.tag == "property" and not len(c) for c in element), "UNEXPECTED_XML")
            else:
                need(not len(element), "UNEXPECTED_XML")
            if element.tag == "system-out":
                output.extend((element.text or "").splitlines())
            continue
        need(element.tag == "testcase" and element.get("classname") == SUITE, "UNEXPECTED_XML")
        name = element.get("name", "")
        for suffix in ("()[34]", "[34]", "()"):
            if name.endswith(suffix):
                name = name[:-len(suffix)]
                break
        need(name in CASES and name not in states, "CASE_SET_MISMATCH")
        m = {"failure": "FAIL", "error": "ERROR", "skipped": "SKIP"}
        need(all(c.tag in (*m, "system-out", "system-err") and not len(c) for c in element), "UNEXPECTED_XML")
        markers = [c for c in element if c.tag in m]
        need(len(markers) <= 1, "MULTIPLE_CASE_OUTCOMES")
        if any(c.tag == "system-out" and (c.text or "").strip() for c in element):
            problems.add("PER_CASE_STDOUT_NOT_ADMITTED")
            conflicts.add(name)
        state = states[name] = m[markers[0].tag] if markers else "PASS"
        counts[state] += 1
        if state in ("FAIL", "ERROR"):
            phase_candidates[name] = phase(markers[0])
    need(set(states) == set(CASES), "CASE_SET_MISMATCH")
    need(doc.get("tests") == str(len(CASES)) and all(doc.get(k) == str(counts[v]) for k, v in
         (("failures", "FAIL"), ("errors", "ERROR"), ("skipped", "SKIP"))), "COUNT_MISMATCH")
    for line in output:
        if not line.startswith(OBS_PREFIX):
            continue
        try:
            name, observation = observe(line)
            if name in observations or states[name] == "SKIP":
                conflicts.add(name)
                problems.add("DUPLICATE_OR_WRONG_STATE_OBSERVATION")
            else:
                observations[name] = observation
        except Gate:
            problems.add("UNTRUSTED_OBSERVATION")
    passes, failures = {}, {}
    for name, state in states.items():
        obs = observations.get(name)
        if state == "PASS":
            if (name not in conflicts and obs and obs[0] in CLEAN_OBS and
                    obs[1] in CLEAN_OBS and obs[2] == "EXACT_RESULT"):
                passes[name] = {"arm": CASES[name], "pre": obs[0], "post": obs[1], "last": obs[2]}
            else:
                problems.add("MISSING_OR_INVALID_PASS_WITNESS")
        if state in ("FAIL", "ERROR"):
            candidate = phase_candidates[name]
            failures[name] = {"arm": CASES[name], "phase": "UNKNOWN"}
            if candidate and name not in conflicts:
                current, last, pre, post = candidate
                concordant = obs == (pre, post, last) if post in OBS else obs is None
                if concordant:
                    failures[name].update(phase=current, last=last, pre=pre, post=post)
    if problems:
        passes = {}
    return states, passes, failures, sorted(problems)


def result(states, passes, failures, problems, rc):
    if rc not in (0, 1) or rc != (1 if failures else 0):
        return "BLOCKED", "REPORT_EXIT_MISMATCH", 2
    if failures:
        # Preserve observed trustworthy failures despite unrelated missing/invalid PASS witnesses.
        return "FAIL", "EXACT_WITH_UNVERIFIED_PASSES" if problems else "EXACT", 1
    if problems:
        return "BLOCKED", "PASS_EVIDENCE_REJECTED", 2
    if any(v == "SKIP" for v in states.values()):
        return "INCOMPLETE", "EXACT", 3
    return "PASS", "EXACT", 0

def owned_directory(root, *pieces):
    need(stat.S_ISDIR(root.lstat().st_mode), "UNSAFE_PATH")
    for piece in pieces:
        root = root / piece
        need(stat.S_ISDIR(root.lstat().st_mode), "UNSAFE_PATH")
    return root

def collect(root, env):
    receipt = {"scope":SCOPE,"source":SOURCE,"tree":TREE,"status":"BLOCKED","state":"NOT_STARTED",
               "gradle_exit":None,"cases":{},"executed":0}
    try:
        need(re.fullmatch(r"/tmp/p0-weather-retry-pair\.[A-Za-z0-9]+", str(root)) is not None, "WORK_ROOT_UNAVAILABLE")
        need(all(env.get(s) == "success" for s in STAGES), "PREREQUISITE_REJECTED")
        need(env.get("TEST_STAGE") in ("success", "failure"), "TEST_NOT_STARTED")
        for marker in ("integrity-before-ok", "integrity-pre-offline-ok"):
            need(inspect_bytes(root / marker, 16, empty=True)[0] == b"", "INTEGRITY_MARKER_REJECTED")
        start_raw, start_ns = inspect_bytes(root / "started", 16, empty=True)
        need(start_raw == b"", "START_MARKER_REJECTED")
        exit_raw, _ = inspect_bytes(root / "exit", 8, start_ns)
        need(re.fullmatch(rb"(0|[1-9][0-9]{0,2})\n", exit_raw), "INVALID_EXIT")
        rc = receipt["gradle_exit"] = int(exit_raw)
        need(env.get("TEST_STAGE") == ("success" if rc == 0 else "failure"), "STAGE_EXIT_MISMATCH")
        runtime, _ = inspect_bytes(root / "test.log", LOG_LIMIT, start_ns)
        markers = [row for row in runtime.splitlines() if row in (OFFLINE_MARKER, GRAPH_MARKER)]
        need(markers == [OFFLINE_MARKER, GRAPH_MARKER], "OFFLINE_RUNTIME_PROOF_MISSING")
        target = owned_directory(root, "src", "app", "build", "test-results", "testDebugUnitTest")
        filename = "TEST-" + SUITE + ".xml"
        entries = {p.name:p for p in target.iterdir()}
        need(set(entries) - {"binary"} == {filename}, "UNEXPECTED_REPORT")
        if "binary" in entries:
            binary = owned_directory(target, "binary")
            need(all(p.name in {"output.bin","output.bin.idx","results.bin"} and
                     stat.S_ISREG(p.lstat().st_mode) for p in binary.iterdir()), "UNEXPECTED_BINARY_ENTRY")
        xml, _ = inspect_bytes(entries[filename], XML_LIMIT, start_ns)
        states, passes, failures, problems = inspect_xml(xml)
        status, state, code = result(states, passes, failures, problems, rc)
        counts = Counter(states.values())
        safe_cases = {m: ("UNVERIFIED_PASS" if v == "PASS" and (m not in passes or state == "REPORT_EXIT_MISMATCH") else v)
                      for m,v in states.items()}
        receipt.update(status=status,state=state,cases=safe_cases,executed=len(CASES)-counts["SKIP"],
                       report_sha256=hashlib.sha256(xml).hexdigest(),
                       totals={k:list(safe_cases.values()).count(k)
                               for k in ("PASS","UNVERIFIED_PASS","FAIL","ERROR","SKIP")},
                       pass_witnesses=passes if state != "REPORT_EXIT_MISMATCH" else {},
                       failure_witnesses=failures if status == "FAIL" else {},
                       pass_evidence_problems=problems)
        return receipt, code
    except Gate as error:
        # Gate errors contain only our own enumerations.
        receipt["state"] = str(error)
    except (OSError, UnicodeError, ET.ParseError):
        receipt["state"] = "MISSING_OR_INVALID_FILES"
    return receipt, 2

def main():
    root = Path(os.environ.get("P0") or "/tmp/weather-retry-pair-absent")
    receipt, code = collect(root, os.environ)
    print(json.dumps(receipt, sort_keys=True, separators=(",",":")))
    return code

if __name__ == "__main__":
    raise SystemExit(main())
