#!/usr/bin/env python3
"""Public, exact reduced-toolbar receipt. Raw XML, logs and exception text stay private."""
import collections
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import sys
import time
import xml.etree.ElementTree as ET

SHA = "6bf1e9e7cf5a3e8183819209bef8d9f01bd6fb13"
TREE = "08d120929e8031e74f3d68fb16321fcf871278a4"
TEST_BLOB = "9394dad6a19d6b38b1abc9d651f46ae2a9320391"
SCOPE = "map_reduced_toolbar_target_6bf1e9e7_api34_four"
SUITE = "ru.dikora.app.ui.MapToolbarTargetControlTest"
CASES = {
    "defaultBareToolbarOneTouch": ("DEFAULT", "BARE"),
    "defaultLazyToolbarOneTouch": ("DEFAULT", "LAZY"),
    "nativeBareToolbarOneTouch": ("NATIVE", "BARE"),
    "nativeLazyToolbarOneTouch": ("NATIVE", "LAZY"),
}
NAMES = {mode_host: name for name, mode_host in CASES.items()}
RESULTS = Path("src/app/build/test-results/testDebugUnitTest")
PREFIX = "DV_MAP_TOOLBAR_CONTROL_V1"
WIRE = re.compile(r"DV_MAP_TOOLBAR_CONTROL_V1 mode=(DEFAULT|NATIVE) host=(BARE|LAZY) phase=([A-Z_]{1,48})(?: (.{1,640}))?", re.ASCII)
BLOCKED_PHASES = {"BLOCKED_VIEWPORT", "BLOCKED_BASELINE", "BLOCKED_TARGET_GEOMETRY", "BLOCKED_LOCAL_TOUCH"}
WARM = ("DV_WARM_STAGE_LAUNCH", "DV_WARM_STAGE_NETNS_OK", "DV_WARM_STAGE_FRONT_OK",
        "DV_WARM_STAGE_GRADLE_ATTEMPT", "DV_MAPTARGET4_WARM_BEGIN", "DV_MAPTARGET4_WARM_END",
        "DV_WARM_STAGE_GRADLE_ZERO", "DV_WARM_STAGE_SEAL_OK")
RUNTIME = ("DV_MAPTARGET4_OFFLINE_NET_OK", "DV_MAPTARGET4_RUNTIME_BEGIN")
LOG_LIMIT = 12 * 1024 * 1024
XML_LIMIT = 4 * 1024 * 1024

class Gate(ValueError):
    pass

def need(ok, reason="UNTRUSTED_EVIDENCE"):
    if not ok:
        raise Gate(reason)

def read_private(path, limit, newer=0):
    fd = os.open(path, os.O_RDONLY | os.O_CLOEXEC | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as stream:
        first = os.fstat(stream.fileno())
        need(stat.S_ISREG(first.st_mode) and first.st_nlink == 1 and
             0 < first.st_size <= limit and newer <= first.st_mtime_ns <= time.time_ns(), "STALE_OR_UNSAFE_FILE")
        data = stream.read(limit + 1)
        last = os.fstat(stream.fileno())
        need(len(data) == first.st_size and (last.st_size, last.st_mtime_ns, last.st_ctime_ns) ==
             (first.st_size, first.st_mtime_ns, first.st_ctime_ns), "CHANGED_DURING_READ")
        return data, first.st_mtime_ns

def safe_dir(root, rel=None):
    need(stat.S_ISDIR(root.lstat().st_mode), "UNSAFE_PATH")
    for piece in rel.parts if rel is not None else ():
        root /= piece
        need(stat.S_ISDIR(root.lstat().st_mode), "UNSAFE_PATH")
    return root

def ordered(raw, expected):
    prefixes = (b"DV_MAPTARGET4_", b"DV_WARM_STAGE_")
    rows = [line for line in raw.splitlines() if line.startswith(prefixes)]
    need(rows == [s.encode() for s in expected], "RUNTIME_OR_WARM_TRACE_REJECTED")

def vector(raw, arity, maxv):
    need(re.fullmatch(r"(?:0|[1-9][0-9]{0,5})(?:,(?:0|[1-9][0-9]{0,5})){"+str(arity-1)+r"}",raw,re.ASCII),
         "BAD_VECTOR")
    v = list(map(int, raw.split(",")))
    need(all(x <= maxv for x in v), "VECTOR_OUT_OF_RANGE")
    return v

def fields(raw, keys):
    parts = [] if raw is None else raw.split(" ")
    need(len(parts) == len(keys), "WRONG_FIELD_COUNT")
    out = {}
    for key, part in zip(keys, parts, strict=True):
        prefix = key + "="
        need(part.startswith(prefix) and len(part) > len(prefix), "WRONG_FIELD_ORDER")
        out[key] = part[len(prefix):]
    return out

def classified_gesture(down, up, cancel, foreign):
    need(foreign <= up + cancel and (down != 0 or foreign == up + cancel), "GESTURE_COUNTERS_IMPOSSIBLE")
    if foreign or down > 1 or up + cancel > 1:
        return "AMBIGUOUS"
    if down == 0:
        return "NONE"
    if up == 1:
        return "RELEASED"
    if cancel == 1:
        return "CANCELLED"
    return "PRESS_PENDING"

def witness(line, case=None, passing=False):
    need(len(line) <= 820, "WITNESS_TOO_LONG")
    m = WIRE.fullmatch(line)
    need(m is not None, "WITNESS_FORMAT")
    mode, host, phase, raw = m.groups()
    who = NAMES[mode, host]
    need(case is None or who == case, "WITNESS_METHOD_MISMATCH")
    proof = {"mode":mode,"host":host,"phase":phase}
    if not passing and phase in BLOCKED_PHASES:
        need(raw is None, "BLOCKED_PHASE_HAS_EXTRA_FIELDS")
        return who, proof
    need(phase == "SEARCH_CALLBACK_ONCE" if passing else phase in ("CALLBACK_TIMEOUT","WRONG_CALLBACK"),
         "PHASE_STATUS_MISMATCH")
    data = fields(raw, ("row_px100","view_px100","touch_px100","local_px100","callbacks","gestures","state"))
    row, view, touch = (vector(data[k], 4, 200000) for k in ("row_px100","view_px100","touch_px100"))
    local = vector(data["local_px100"], 2, 200000)
    need(all(r[0] < r[2] and r[1] < r[3] for r in (row,view,touch)), "RECT_EMPTY")
    x2, y2 = view[0]+view[2], view[1]+view[3]
    need(all(2*r[0]-1 <= x2 <= 2*r[2]+1 and 2*r[1]-1 <= y2 <= 2*r[3]+1 for r in (row,touch)),
         "VIEW_CENTER_OUTSIDE_EXPECTED_RECT")
    need(local[0] <= touch[2]-touch[0]+100 and local[1] <= touch[3]-touch[1]+100,
         "LOCAL_TOUCH_OUTSIDE_CONTROL")
    callbacks = vector(data["callbacks"], 3, 64)
    g = vector(data["gestures"], 4, 64)
    need(data["state"] == classified_gesture(*g), "GESTURE_STATE_MISMATCH")
    if passing:
        need(callbacks == [0,1,0], "CALLBACK_PROOF_MISMATCH")
    elif phase == "WRONG_CALLBACK":
        need(callbacks != [0,1,0] and sum(callbacks) > 0, "WRONG_CALLBACK_PHASE_MISMATCH")
    proof.update(row_px100=row,view_px100=view,touch_px100=touch,local_px100=local,callbacks=callbacks,
                 gestures=g,gesture_state=data["state"])
    return who, proof

def fail_proof(marker, case):
    try:
        prefix = "java.lang.AssertionError: "
        msg = marker.get("message","")
        need(marker.tag == "failure" and marker.get("type") == "java.lang.AssertionError" and msg.startswith(prefix), "NO_PHASE")
        return witness(msg[len(prefix):], case=case)[1]
    except Gate:
        mode, host = CASES[case]
        return {"mode":mode,"host":host,"phase":"UNKNOWN"}

def inspect_xml(data):
    src = data.decode("utf-8-sig", "strict")
    need(not re.search(r"<!\s*(DOCTYPE|ENTITY)\b",src,re.I), "UNSAFE_XML")
    doc = ET.fromstring(src)
    need(doc.tag == "testsuite" and doc.get("name") == SUITE, "WRONG_SUITE")
    states, failed, output, problems = {}, {}, [], set()
    counts = collections.Counter()
    seen_meta = set()
    for e in doc:
        if e.tag in ("properties","system-out","system-err"):
            need(e.tag not in seen_meta, "DUPLICATE_XML_STREAM")
            seen_meta.add(e.tag)
            if e.tag == "properties":
                need(all(c.tag == "property" and not len(c) for c in e), "UNEXPECTED_XML")
            else:
                need(not len(e), "UNEXPECTED_XML")
            if e.tag == "system-out":
                output.extend((e.text or "").splitlines())
            continue
        need(e.tag == "testcase" and e.get("classname") == SUITE, "UNEXPECTED_XML")
        name = e.get("name","")
        for suffix in ("()[34]","[34]","()"):
            if name.endswith(suffix):
                name = name[:-len(suffix)]
                break
        need(name in CASES and name not in states, "CASE_SET_MISMATCH")
        m = {"failure":"FAIL","error":"ERROR","skipped":"SKIP"}
        need(all(c.tag in (*m,"system-out","system-err") and not len(c) for c in e), "UNEXPECTED_XML")
        fault = [c for c in e if c.tag in m]
        need(len(fault) <= 1, "MULTIPLE_CASE_OUTCOMES")
        if any(c.tag == "system-out" and (c.text or "").strip() for c in e):
            problems.add("PER_CASE_STDOUT_NOT_ADMITTED")
        state = states[name] = m[fault[0].tag] if fault else "PASS"
        counts[state] += 1
        if state in ("FAIL","ERROR"):
            failed[name] = fail_proof(fault[0],name)
    need(set(states) == set(CASES), "CASE_SET_MISMATCH")
    need(doc.get("tests") == "4" and all(doc.get(k) == str(counts[v]) for k,v in
         (("failures","FAIL"),("errors","ERROR"),("skipped","SKIP"))), "COUNT_MISMATCH")
    passed = {}
    for line in output:
        if not line.startswith(PREFIX):
            continue
        try:
            name, proof = witness(line,passing=True)
            need(states[name] == "PASS" and name not in passed, "EXTRA_OR_DUPLICATE_PASS_PROOF")
            passed[name] = proof
        except Gate:
            problems.add("UNTRUSTED_PASS_WITNESS")
    if any(n not in passed for n,k in states.items() if k == "PASS"):
        problems.add("MISSING_PASS_WITNESS")
    if problems:
        passed = {}
    return states, passed, failed, sorted(problems)

def paired(passed, failed):
    pairs = {}
    evidence = passed | failed
    for mode in ("DEFAULT","NATIVE"):
        n1,n2 = NAMES[mode,"BARE"],NAMES[mode,"LAZY"]
        a,b = evidence.get(n1,{}),evidence.get(n2,{})
        keys = ("row_px100","view_px100","touch_px100","local_px100")
        if not all(k in a and k in b for k in keys):
            pairs[mode] = "MISSING_TRUSTED_GEOMETRY"
        elif not all(a[k] == b[k] for k in keys):
            pairs[mode] = "GEOMETRY_MISMATCH"
        else:
            pairs[mode] = "GEOMETRY_MATCH"
    return pairs

def choose(states, passed, failed, problems, rc):
    if rc not in (0,1) or rc != (1 if failed else 0):
        return "BLOCKED","REPORT_EXIT_MISMATCH",2
    if failed:
        if all(x["phase"] in BLOCKED_PHASES for x in failed.values()):
            return "BLOCKED","CONTROL_PRECONDITION",2
        return "FAIL","EXACT_WITH_UNVERIFIED_PASSES" if problems else "EXACT",1
    if problems:
        return "BLOCKED","PASS_EVIDENCE_REJECTED",2
    if "SKIP" in states.values():
        return "INCOMPLETE","EXACT",3
    if any(x != "GEOMETRY_MATCH" for x in paired(passed,failed).values()):
        return "BLOCKED","PAIR_COMPARABILITY_REJECTED",2
    return "PASS","EXACT",0

def receipt(root):
    out = {"scope":SCOPE,"source":SHA,"tree":TREE,"status":"BLOCKED","state":"EVIDENCE_UNAVAILABLE",
           "gradle_exit":None,"cases":{},"executed":0}
    try:
        need(re.fullmatch(r"/tmp/dalveter-maptarget4\.[A-Za-z0-9]+", str(root)) is not None, "WORK_ROOT_UNAVAILABLE")
        for phase in ("before","pre-offline","after"):
            raw, _ = read_private(root/("integrity-"+phase),160)
            need(raw == (SHA+" "+TREE+" "+phase+"\n").encode(), "INTEGRITY_MARKER_REJECTED")
        check_warm(root)
        arm, _ = read_private(root/"runtime.arm",40)
        need(re.fullmatch(rb"[1-9][0-9]{0,24}\n",arm), "ARM_INVALID")
        stamp = int(arm)
        now = time.time_ns()
        need(now - 3600*10**9 <= stamp <= now, "ARM_INVALID")
        exit_raw, _ = read_private(root/"runtime.exit",16,stamp)
        need(re.fullmatch(rb"(0|[1-9][0-9]{0,2})\n",exit_raw), "INVALID_EXIT")
        rc = out["gradle_exit"] = int(exit_raw)
        need(rc in (0,1), "GRADLE_PROCESS_BLOCKED")
        runtime, _ = read_private(root/"runtime.log",LOG_LIMIT,stamp)
        ordered(runtime,RUNTIME+(("DV_MAPTARGET4_RUNTIME_END_OK",) if rc == 0 else ("DV_MAPTARGET4_RUNTIME_END_FAILED",)))
        target = safe_dir(root,RESULTS)
        entries = {p.name:p for p in target.iterdir()}
        xml_name = "TEST-"+SUITE+".xml"
        need(set(entries)-{"binary"} == {xml_name}, "UNEXPECTED_REPORT")
        if "binary" in entries:
            binary = safe_dir(target,Path("binary"))
            need(all(p.name in {"output.bin","output.bin.idx","results.bin"} and
                     stat.S_ISREG(p.lstat().st_mode) for p in binary.iterdir()), "UNEXPECTED_BINARY_ENTRY")
        xml, _ = read_private(entries[xml_name],XML_LIMIT,stamp)
        states,passed,failed,problems = inspect_xml(xml)
        status,reason,code = choose(states,passed,failed,problems,rc)
        if reason == "REPORT_EXIT_MISMATCH":
            passed,failed = {},{}
        safe_cases = {n:("UNVERIFIED_PASS" if v == "PASS" and n not in passed else v) for n,v in states.items()}
        totals = {k:list(safe_cases.values()).count(k) for k in ("PASS","UNVERIFIED_PASS","FAIL","ERROR","SKIP")}
        out.update(status=status,state=reason,cases=safe_cases,executed=4-totals["SKIP"],
                   report_sha256=hashlib.sha256(xml).hexdigest(), totals=totals,pass_witnesses=passed,
                   failure_witnesses=failed,pair_geometry=paired(passed,failed),pass_evidence_problems=problems)
        return out,code
    except Gate as e:
        out["state"] = str(e)
    except (OSError,UnicodeError,ET.ParseError):
        out["state"] = "MISSING_OR_INVALID_FILES"
    return out,2

def check_warm(root):
    need(read_private(root/"warm.exit",16)[0] == b"0\n","WARM_EXIT_NONZERO")
    ordered(read_private(root/"warm.log",LOG_LIMIT)[0],WARM)

def selftest():
    sample = ("DV_MAP_TOOLBAR_CONTROL_V1 mode=DEFAULT host=BARE phase=SEARCH_CALLBACK_ONCE "
              "row_px100=1200,800,46800,6000 view_px100=38400,1000,43200,5800 "
              "touch_px100=38400,1000,43200,5800 local_px100=2400,2400 "
              "callbacks=0,1,0 gestures=1,1,0,0 state=RELEASED")
    need(witness(sample,passing=True)[0] == "defaultBareToolbarOneTouch","SELFTEST_PASS")
    mutations = (("callbacks=0,1,0","callbacks=1,0,0"),("state=RELEASED","state=CANCELLED"),
                 ("local_px100=2400,2400","local_px100=7200,7200"),("host=BARE","host=BAD"),
                 ("phase=SEARCH_CALLBACK_ONCE","phase=CALLBACK_TIMEOUT"))
    for old,new in mutations:
        try:
            witness(sample.replace(old,new),passing=True)
        except Gate:
            continue
        raise Gate("SELFTEST_UNSAFE_ACCEPT")
    print("maptarget4_receipt_selftest=6/6")

def main(argv):
    match argv:
        case ["pins"]:
            print(TEST_BLOB,"app/src/test/java/"+SUITE.replace(".","/")+".kt")
        case ["filters"]:
            for name in CASES:
                print(SUITE+"."+name)
        case ["selftest"]:
            selftest()
        case ["check-warm",p]:
            check_warm(Path(p))
        case ["arm",p]:
            root = Path(p)
            need(not os.path.lexists(root/RESULTS),"STALE_RESULT_PRESENT")
            with (root/"runtime.arm").open("x") as stream:
                stream.write(str(time.time_ns())+"\n")
        case ["verify",p]:
            out,code = receipt(Path(p))
            print(json.dumps(out,sort_keys=True,separators=(",",":")))
            return code
        case _:
            raise Gate("UNKNOWN_VERIFIER_OPERATION")
    return 0

if __name__ == "__main__":
    try:
        raise SystemExit(main(sys.argv[1:]))
    except (Gate,OSError,UnicodeError,ET.ParseError):
        print("maptarget4_receipt=BLOCKED",file=sys.stderr)
        raise SystemExit(2)
