#!/usr/bin/env python3
"""Bounded public receipt for the exact four bottom-tab inputs; never emits raw XML/log text."""
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import time
import xml.etree.ElementTree as ET
from collections import Counter

SUITE = "ru.dikora.app.ui.MapBottomTabRouteDiagnosticTest"
SOURCE = "90bb9956110b09bbfed8c41f92360c213f586131"
TREE = "23a691ac30051df124848c652147d7bbf1a4c2b8"
SCOPE = "map_bottom_tab_route_90bb9956_api34_four"
CASES = {
    "defaultTouchChangesSelectedTab": ("DEFAULT", "TOUCH"),
    "defaultSemanticOnClickChangesSelectedTab": ("DEFAULT", "SEMANTIC"),
    "nativeTouchChangesSelectedTab": ("NATIVE", "TOUCH"),
    "nativeSemanticOnClickChangesSelectedTab": ("NATIVE", "SEMANTIC"),
}
BY_INPUT = {v: k for k, v in CASES.items()}
STAGES = ("PREP", "INPUTS", "NETWORK", "GRAPH", "ROBO", "WARM", "PRE_OFFLINE", "POST")
OFFLINE_MARKER = b"DV_ROUTE_OFFLINE_NET_OK"
GRAPH_MARKER = b"DV_MAP_EXACT_TEST_GRAPH"
PREFIX = "DV_MAP_BOTTOM_TAB_V1"
TABS_HOME = [1, 1, 0, 1, 0, 1, 0]
TABS_MAP = [1, 0, 1, 1, 1, 0, 0]
WIRE = re.compile(r"DV_MAP_BOTTOM_TAB_V1 mode=(DEFAULT|NATIVE) input=(TOUCH|SEMANTIC) phase=([A-Z_]{1,48})(?: (.{1,640}))?", re.ASCII)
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

def num_vector(raw, n, maximum):
    if raw is None or not re.fullmatch(r"(?:0|[1-9][0-9]{0,5})(?:,(?:0|[1-9][0-9]{0,5})){"+str(n-1)+r"}", raw, re.ASCII):
        raise Gate("BAD_VECTOR")
    out = list(map(int, raw.split(",")))
    need(all(x <= maximum for x in out), "VECTOR_OUT_OF_RANGE")
    return out

def tabs(raw):
    if raw == "NA":
        return None
    h, hs, hu, m, ms, mu, shared = out = num_vector(raw, 7, 64)
    need(hs + hu <= h and ms + mu <= m and shared in (0, 1) and
         (not shared or min(h, m) > 0), "IMPOSSIBLE_TAB_COUNTS")
    return out

def fields(raw, keys):
    parts = [] if raw is None else raw.split(" ")
    need(len(parts) == len(keys), "WRONG_FIELD_COUNT")
    out = {}
    for key, part in zip(keys, parts, strict=True):
        prefix = key + "="
        need(part.startswith(prefix) and len(part) > len(prefix), "WRONG_FIELD_ORDER")
        out[key] = part[len(prefix):]
    return out

def geometry(data, route, missing=False):
    l, t, r, b = bounds = num_vector(data["root_bounds_px100"], 4, 250000)
    x, y = center = num_vector(data["root_bounds_center_px100"], 2, 250000)
    need(l < r and t < b and abs(2*x-l-r) <= 2 and abs(2*y-t-b) <= 2, "BAD_ROOT_GEOMETRY")
    local, ack = data["touch_local_px100"], data["semantic_handled"]
    if route == "TOUCH":
        need(ack == "NA" and (local == "NA") == missing, "WRONG_TOUCH_CONTROL")
        local = None if local == "NA" else num_vector(local, 2, 250000)
        if local is not None:
            need(local[0] <= r-l+100 and local[1] <= b-t+100, "TOUCH_OUTSIDE_TARGET")
        ack = None
    else:
        need(local == "NA" and (ack == "NA" if missing else ack in ("0", "1")), "WRONG_SEMANTIC_CONTROL")
        local, ack = None, None if ack == "NA" else int(ack)
    return {"root_bounds_px100":bounds, "root_bounds_center_px100":center,
            "touch_local_px100":local, "semantic_handled":ack}

def witness(line, method=None, passing=False):
    need(len(line) <= 820, "WITNESS_TOO_LONG")
    matched = WIRE.fullmatch(line)
    need(matched is not None, "WITNESS_FORMAT")
    mode, route, phase, raw = matched.groups()
    found = BY_INPUT[mode, route]
    need(method is None or found == method, "WITNESS_METHOD_MISMATCH")
    out = {"mode":mode, "input":route, "phase":phase}
    if passing:
        need(phase == "PAIRED_SELECTION_OBSERVED", "PASS_PHASE_REQUIRED")
    else:
        need(phase in ("PRE_HOME", "PRE_GEOMETRY", "PRE_ACTION_CHANGED", "ACTION_OBSERVATION_MISSING",
                       "PAIRED_SELECTION_TIMEOUT", "SEMANTIC_RETURN_FALSE"), "FAIL_PHASE_REQUIRED")
    if phase == "PRE_HOME":
        d = fields(raw, ("timeout", "pre"))
        out["pre"] = tabs(d["pre"])
        need(d["timeout"] == "1" and out["pre"] != TABS_HOME, "PRE_HOME_NOT_FAILED")
    elif phase == "PRE_GEOMETRY":
        need(fields(raw, ("expected_nonempty_finite_root_bounds",))["expected_nonempty_finite_root_bounds"] == "1")
    elif phase == "PRE_ACTION_CHANGED":
        out["pre"] = tabs(fields(raw, ("pre",))["pre"])
        need(out["pre"] is not None and out["pre"] != TABS_HOME, "PRE_ACTION_UNCHANGED")
    else:
        missing = phase == "ACTION_OBSERVATION_MISSING"
        keys = ("pre",) if missing else ("pre", "first", "last")
        d = fields(raw, keys + ("root_bounds_px100", "root_bounds_center_px100",
                                "touch_local_px100", "semantic_handled"))
        out["pre"] = tabs(d["pre"])
        need(out["pre"] == TABS_HOME, "WRONG_ACTION_BASELINE")
        out.update(geometry(d, route, missing))
        if not missing:
            out["first"], out["last"] = tabs(d["first"]), tabs(d["last"])
            need((out["first"] is None) == (out["last"] is None), "POLL_INCOMPLETE")
            if passing:
                need(out["last"] == TABS_MAP and out["first"] is not None and
                     (route == "TOUCH" or out["semantic_handled"] == 1), "WRONG_PASS_CONTROL")
            elif phase == "PAIRED_SELECTION_TIMEOUT":
                need(out["last"] != TABS_MAP, "TIMEOUT_AFTER_SUCCESS")
            elif phase == "SEMANTIC_RETURN_FALSE":
                need(route == "SEMANTIC" and out["semantic_handled"] == 0 and
                     out["last"] == TABS_MAP, "WRONG_RETURN_FALSE_CONTROL")
    return found, out

def known_failure(marker, method):
    # The XML itself can prove FAIL even when there is no admissible phase message.
    try:
        prefix = "java.lang.AssertionError: "
        text = marker.get("message", "")
        need(marker.tag == "failure" and marker.get("type") == "java.lang.AssertionError" and
             text.startswith(prefix), "NO_PHASE")
        return witness(text[len(prefix):], method)[1]
    except Gate:
        mode, action = CASES[method]
        return {"mode":mode, "input":action, "phase":"UNKNOWN"}

def inspect_xml(data):
    src = data.decode("utf-8-sig", "strict")
    need(not re.search(r"<!\s*(DOCTYPE|ENTITY)\b", src, re.I), "UNSAFE_XML")
    doc = ET.fromstring(src)
    need(doc.tag == "testsuite" and doc.get("name") == SUITE, "WRONG_SUITE")
    states, failed, output = {}, {}, []
    counts = Counter()
    seen_meta = set()
    problems = set()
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
        # Known Gradle/Robolectric representations for the same exact API/method.
        for suffix in ("()[34]", "[34]", "()"):
            if name.endswith(suffix):
                name = name[:-len(suffix)]
                break
        need(name in CASES and name not in states, "CASE_SET_MISMATCH")
        m = {"failure":"FAIL", "error":"ERROR", "skipped":"SKIP"}
        need(all(c.tag in (*m, "system-out", "system-err") and not len(c) for c in element), "UNEXPECTED_XML")
        markers = [c for c in element if c.tag in m]
        need(len(markers) <= 1, "MULTIPLE_CASE_OUTCOMES")
        # No per-case stdout was requested. Reject a second source of PASS receipts.
        if any(c.tag == "system-out" and (c.text or "").strip() for c in element):
            problems.add("PER_CASE_STDOUT_NOT_ADMITTED")
        state = states[name] = m[markers[0].tag] if markers else "PASS"
        counts[state] += 1
        if state in ("FAIL", "ERROR"):
            failed[name] = known_failure(markers[0], name)
    need(set(states) == set(CASES), "CASE_SET_MISMATCH")
    need(doc.get("tests") == "4" and all(doc.get(k) == str(counts[v]) for k,v in
         (("failures","FAIL"),("errors","ERROR"),("skipped","SKIP"))), "COUNT_MISMATCH")
    passes = {}
    for line in output:
        if not line.startswith(PREFIX):
            continue
        try:
            method, proof = witness(line, passing=True)
            need(states[method] == "PASS" and method not in passes, "PASS_PROOF_DUPLICATE_OR_WRONG_STATE")
            passes[method] = proof
        except Gate:
            problems.add("UNTRUSTED_PASS_WITNESS")
    unchecked = sorted(name for name, state in states.items() if state == "PASS" and name not in passes)
    if unchecked:
        problems.add("MISSING_PASS_WITNESS")
    if problems:
        # Never pass favorable case outcomes or coordinates off as independently verified.
        passes = {}
    return states, passes, failed, sorted(problems)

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
        need(re.fullmatch(r"/tmp/p0-tab-route\.[A-Za-z0-9]+", str(root)) is not None, "WORK_ROOT_UNAVAILABLE")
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
        receipt.update(status=status,state=state,cases=safe_cases,executed=4-counts["SKIP"],
                       report_sha256=hashlib.sha256(xml).hexdigest(),
                       totals={k:list(safe_cases.values()).count(k)
                               for k in ("PASS","UNVERIFIED_PASS","FAIL","ERROR","SKIP")},
                       pass_witnesses=passes if state != "REPORT_EXIT_MISMATCH" else {},
                       failure_witnesses=failures, pass_evidence_problems=problems)
        return receipt, code
    except Gate as error:
        # Gate errors contain only our own enumerations.
        receipt["state"] = str(error)
    except (OSError, UnicodeError, ET.ParseError):
        receipt["state"] = "MISSING_OR_INVALID_FILES"
    return receipt, 2

def main():
    root = Path(os.environ.get("P0") or "/tmp/map-bottom-tab-absent")
    receipt, code = collect(root, os.environ)
    print(json.dumps(receipt, sort_keys=True, separators=(",",":")))
    return code

if __name__ == "__main__":
    raise SystemExit(main())
