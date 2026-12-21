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

SOURCE = "05c0330391ef45344b68a03723e17f6c64519d4b"
TREE = "d68270d317d5017e9fe4df666e783313a97fa1cd"
SCOPE = "map_original_four_05c03303_api34"
BASIS = "ru.dikora.app.ui."
CONTROL = BASIS + "StarterBasemapOverviewUiTest"
PROBE = BASIS + "StarterMapRootPointerProbeTest"
SUITES = {
    CONTROL: {"firstOpenShowsBundledGeographyWithoutPersistingNetworkOptIn": ("default", 47),
              "firstOpenInNativeGraphicsAtSameViewport": ("native", 51)},
    PROBE: {"defaultRootProbe": ("default", 49), "nativeRootProbe": ("native", 53)},
}
STAGES = ("PREP", "INPUTS", "NETWORK", "GRAPH", "ROBO", "WARM", "PRE_OFFLINE", "POST")
OFFLINE_MARKER = b"DV_ORIGINAL_MAP_OFFLINE_NET_OK"
GRAPH_MARKER = b"DV_MAP_EXACT_TEST_GRAPH"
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


TIMEOUT = "androidx.compose.ui.test.ComposeTimeoutException"
TYPES = {TIMEOUT: "COMPOSE_TIMEOUT", "java.lang.AssertionError": "ASSERTION",
         "junit.framework.AssertionFailedError": "ASSERTION",
         "java.lang.IllegalStateException": "ILLEGAL_STATE"}
SITES = {
    CONTROL: ("exercise", 91, 93, 94, {69:"INITIAL_OVERVIEW_WAIT", 114:"POST_OPEN_INPUT",
               115:"POST_INPUT_RESULT_WAIT", 118:"RESULT_ACTOR", 119:"RESULT_ASSERT", 120:"CONSENT_ASSERT",
               121:"CONSENT_ASSERT", 122:"ONLINE_CONTROL_ACTOR", 123:"ONLINE_CONTROL_WAIT",
               124:"ONLINE_CONTROL_ASSERT", 125:"STARTER_MAP_ABSENCE"}),
    PROBE: ("probe", 139, 140, 124, {109:"INITIAL_OVERVIEW_WAIT", 117:"PRE_TOUCH_TARGET",
               121:"PRE_TOUCH_GEOMETRY", 137:"PRE_TOUCH_ASSERT", 145:"POST_OPEN_DIAGNOSTIC"}),
}

def selected_phase(suite, case, marker):
    raw = marker.text or ""
    kind = marker.get("type", "")
    answer = {"phase":"UNKNOWN", "kind":TYPES.get(kind, "OTHER"), "line":None}
    if not raw or len(raw) > 1024 * 1024 or len(kind) > 240:
        return answer
    lines = raw.splitlines()[:128]
    if not lines or not (lines[0] == kind or lines[0].startswith(kind + ":")):
        return answer
    file = suite.rsplit(".", 1)[1] + ".kt"
    frame = re.compile(r"^[ \t]*at (?:app//)?(?P<owner>"+re.escape(suite)+
                       r"(?:\$[A-Za-z0-9_$]{1,120})?)\.(?P<method>[A-Za-z0-9_$-]{1,160})\("+
                       re.escape(file)+r":(?P<line>[1-9][0-9]{0,3})\)[ \t]*$", re.ASCII)
    own = []
    for line in lines[1:]:
        if line.lstrip().startswith(("Suppressed:", "Caused by:")):
            break
        hit = frame.fullmatch(line)
        if hit:
            own.append((hit["owner"], hit["method"], int(hit["line"])))
    _, entry_line = SUITES[suite][case]
    entry = (suite, case, entry_line)
    if own.count(entry) != 1 or any(f[0] == suite and f[1] in SUITES[suite] and f != entry for f in own):
        return answer
    proof = own[:own.index(entry)]
    routine, actor, wait, lookup, others = SITES[suite]
    shared = [f for f in proof if f[0] == suite and f[1] == routine]
    if len(shared) != 1 or not proof:
        return answer
    main = shared[0]
    top = proof[0]
    phase, line = None, None
    if top == main:
        line = main[2]
        if line == actor:
            phase = "SEARCH_ACTOR_CALL"
        elif line == wait:
            phase = "PANEL_WAIT_TIMEOUT" if kind == TIMEOUT else "PANEL_WAIT_CALL"
        else:
            phase = others.get(line)
    elif main[2] == wait and top[2] == lookup and (
            (top[0] == suite and top[1].startswith(routine + "$")) or
            (top[0].startswith(suite + "$" + routine + "$") and top[1] in ("invoke", "invokeSuspend"))):
        phase, line = "PANEL_QUERY_PREDICATE", lookup
    if phase is not None:
        answer.update(phase=phase, line=line)
    return answer

POINTER_COUNTS = ("iDown","iUp","iInsideDown","iInsideUp","iUntranslated",
                  "fDown","fUp","fInsideDown","fInsideUp","fUntranslated","lists")
POINTER_FLAGS = ("searchKey","query","catalog","layers")
POINTER = re.compile(r"^MAP-POINTER mode=(default|native)"+ "".join(
    " "+k+r"=(0|[1-9][0-9]{0,3})" for k in POINTER_COUNTS)+ "".join(
    " "+k+r"=(true|false)" for k in POINTER_FLAGS)+r"\r?$", re.M | re.ASCII)
CTRL_PHASES = ("before-touch","after-touch-success","after-touch-timeout","after-diagnostic-semantics-action")
CTRL_MARKER = re.compile(r"^MAP-FIXTURE (default|native) ("+"|".join(CTRL_PHASES)+r") toolbar=", re.M | re.ASCII)
CTRL_TAIL = re.compile(r" keyToIndex=\[((?:-?(?:0|[1-9][0-9]{0,5})(?:, -?(?:0|[1-9][0-9]{0,5})){0,31})?)\]"
                       r" tags=(0|[1-9][0-9]{0,3})/(0|[1-9][0-9]{0,3}) editable=(0|[1-9][0-9]{0,3})\r?$", re.M | re.ASCII)

def suite_witness(suite, out):
    if suite == PROBE:
        picks = {"default":[], "native":[]}
        for m in POINTER.finditer(out):
            mode, *values = m.groups()
            counts = dict(zip(POINTER_COUNTS, map(int, values[:len(POINTER_COUNTS)]), strict=True))
            if any(counts[x+"Inside"+e] > counts[x+e] for x in ("i","f") for e in ("Down","Up")):
                continue
            if any(counts[x+"Untranslated"] + counts[x+"InsideDown"] + counts[x+"InsideUp"] >
                   counts[x+"Down"] + counts[x+"Up"] for x in ("i","f")):
                continue
            token = counts | dict(zip(POINTER_FLAGS, [x == "true" for x in values[len(POINTER_COUNTS):]], strict=True))
            picks[mode].append(token)
        return {mode:values[0] for mode,values in picks.items()
                if len(values) == 1 and out.count("MAP-POINTER mode="+mode+" ") == 1}
    picks = {mode: {} for mode in ("default","native")}
    for mode in picks:
        values = re.findall(r"^MAP-FIXTURE "+mode+r" viewport=([^\r\n]{1,40})\r?$", out, re.M | re.ASCII)
        picks[mode]["viewport_exact"] = values == ["480x1050dp"]
    candidates = {}
    for hit in CTRL_MARKER.finditer(out):
        mode, stage = hit.groups()
        end = re.search(r"^MAP-FIXTURE ", out[hit.end():hit.end()+16384], re.M | re.ASCII)
        section = out[hit.end():hit.end()+end.start()] if end else out[hit.end():hit.end()+16384]
        tail = CTRL_TAIL.findall(section)
        key = mode, stage
        candidates.setdefault(key, []).append(tail)
    for (mode, stage), values in candidates.items():
        if len(values) == 1 and len(values[0]) == 1:
            raw, merged, unmerged, editable = values[0][0]
            idx = [int(x) for x in raw.split(", ")] if raw else []
            picks[mode][stage] = {"registered":sum(x >= 0 for x in idx), "not_registered":sum(x < 0 for x in idx),
                                  "tags_merged":int(merged), "tags_unmerged":int(unmerged), "editable":int(editable)}
    return picks

def inspect_xml(data, suite):
    src = data.decode("utf-8-sig", "strict")
    need(not re.search(r"<!\s*(DOCTYPE|ENTITY)\b", src, re.I), "UNSAFE_XML")
    doc = ET.fromstring(src)
    need(doc.tag == "testsuite" and doc.get("name") == suite, "WRONG_SUITE")
    expected = SUITES[suite]
    cases, failures, passes = {}, {}, {}
    counts = Counter()
    seen_meta = set()
    output = ""
    for e in doc:
        if e.tag in ("properties", "system-out", "system-err"):
            need(e.tag not in seen_meta, "DUPLICATE_XML_STREAM")
            seen_meta.add(e.tag)
            if e.tag == "properties":
                need(all(c.tag == "property" and not len(c) for c in e), "UNEXPECTED_XML")
            else:
                need(not len(e), "UNEXPECTED_XML")
            if e.tag == "system-out":
                output = e.text or ""
            continue
        need(e.tag == "testcase" and e.get("classname") == suite, "UNEXPECTED_XML")
        name = e.get("name", "")
        for suffix in ("()[34]", "[34]", "()"):
            if name.endswith(suffix):
                name = name[:-len(suffix)]
                break
        need(name in expected and name not in cases, "CASE_SET_MISMATCH")
        m = {"failure":"FAIL", "error":"ERROR", "skipped":"SKIP"}
        need(all(c.tag in (*m, "system-out", "system-err") and not len(c) for c in e), "UNEXPECTED_XML")
        marker = [c for c in e if c.tag in m]
        need(len(marker) <= 1, "MULTIPLE_CASE_OUTCOMES")
        status = cases[name] = m[marker[0].tag] if marker else "PASS"
        counts[status] += 1
        if status in ("FAIL", "ERROR"):
            failures[name] = selected_phase(suite, name, marker[0])
    need(set(cases) == set(expected), "CASE_SET_MISMATCH")
    need(doc.get("tests") == "2" and all(doc.get(k) == str(counts[v]) for k,v in
         (("failures","FAIL"),("errors","ERROR"),("skipped","SKIP"))), "COUNT_MISMATCH")
    witness = suite_witness(suite, output)
    for name, state in cases.items():
        mode = expected[name][0]
        record = witness.get(mode, {})
        if state != "PASS":
            continue
        if suite == PROBE:
            passes[name] = record.get("query") is True
        else:
            before, after = record.get("before-touch",{}), record.get("after-touch-success",{})
            passes[name] = (record.get("viewport_exact") is True and before.get("tags_merged") == 0 and
                            after.get("tags_merged",0) > 0 and "after-touch-timeout" not in record and
                            "after-diagnostic-semantics-action" not in record)
    return cases, failures, witness, passes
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
        need(re.fullmatch(r"/tmp/p0-search-original\.[A-Za-z0-9]+", str(root)) is not None, "WORK_ROOT_UNAVAILABLE")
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
        entries = {p.name:p for p in target.iterdir()}
        need(set(entries) - {"binary"} == {"TEST-"+s+".xml" for s in SUITES}, "UNEXPECTED_REPORT")
        if "binary" in entries:
            binary = owned_directory(target, "binary")
            need(all(p.name in {"output.bin","output.bin.idx","results.bin"} and
                     stat.S_ISREG(p.lstat().st_mode) for p in binary.iterdir()), "UNEXPECTED_BINARY_ENTRY")
        cases, failures, safe_observations, reports, missing_passes = {}, {}, {}, {}, []
        for suite in SUITES:
            xml, _ = inspect_bytes(entries["TEST-"+suite+".xml"], XML_LIMIT, start_ns)
            c, f, w, p = inspect_xml(xml, suite)
            reports[suite] = hashlib.sha256(xml).hexdigest()
            safe_observations[suite] = w
            for name, value in c.items():
                key = suite+"#"+name
                cases[key] = value if value != "PASS" or p[name] else "UNVERIFIED_PASS"
                if value == "PASS" and not p[name]:
                    missing_passes.append(key)
            failures.update({suite+"#"+name:phase for name,phase in f.items()})
        receipt.update(cases=cases,failure_phases=failures,report_sha256=reports,
                       safe_observations=safe_observations,missing_pass_proof=missing_passes,
                       executed=4-list(cases.values()).count("SKIP"),
                       totals={k:list(cases.values()).count(k) for k in ("PASS","UNVERIFIED_PASS","FAIL","ERROR","SKIP")})
        if rc != (1 if failures else 0):
            receipt.update(state="REPORT_EXIT_MISMATCH", safe_observations={},
                           cases={k:"UNVERIFIED_PASS" if v=="PASS" else v for k,v in cases.items()})
            receipt["totals"]["UNVERIFIED_PASS"] += receipt["totals"]["PASS"]
            receipt["totals"]["PASS"] = 0
            return receipt, 2
        if failures:
            receipt.update(status="FAIL",state="EXACT_WITH_UNVERIFIED_PASSES" if missing_passes else "EXACT")
            return receipt, 1
        if missing_passes:
            receipt.update(state="PASS_EVIDENCE_REJECTED")
            return receipt, 2
        if "SKIP" in cases.values():
            receipt.update(status="INCOMPLETE",state="EXACT")
            return receipt, 3
        receipt.update(status="PASS",state="EXACT")
        return receipt, 0
    except Gate as error:
        receipt["state"] = str(error)
    except (OSError, UnicodeError, ET.ParseError):
        receipt["state"] = "MISSING_OR_INVALID_FILES"
    return receipt, 2

def main():
    receipt, code = collect(Path(os.environ.get("P0") or "/tmp/map-original-absent"), os.environ)
    print(json.dumps(receipt, sort_keys=True, separators=(",",":")))
    return code

if __name__ == "__main__":
    raise SystemExit(main())
