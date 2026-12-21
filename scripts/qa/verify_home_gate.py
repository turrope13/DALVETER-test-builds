#!/usr/bin/env python3
"""Fail closed unless the exact Home plan accessibility red/green receipt matches."""
import collections
import os
from pathlib import Path
import re
import stat
import sys
import tempfile
import time
import xml.etree.ElementTree as ET

TARGETS = {
    "baseline": ("588990930dc3c28ab5e34660346f8d44cc7ed2e1",
                 "12f9fed11f9ccf91a87bac9a1d2112ec0857e976",
                 "17f1fb29b0200c119a4a637e8efa18d7dbf2face"),
    "candidate": ("e75d52de722df0cb6d5b60df7b6bdd185c22ab6c",
                  "756d04a19a1cc5020451f7947c6b513d17e33d7a",
                  "527f91d53d9c95c79b4accc7beb26270e3eddeea"),
}
SUITE = "ru.dikora.app.ui.HomeMyPlansAccessibilityTest"
TEST_BLOB = "cb76e1b081c9ff2922f0f19942cff1faa2fb0f7d"
TITLE = "fullUpcomingPlanTitleIsReadableAtDoubleFont"
CONTROL = "gateRejectsSingleLineClipEvenWhenSemanticsExposeAllText"
METHODS = (TITLE, CONTROL)
EXPECTED_FAILURE = "java.lang.AssertionError: Upcoming Home plan title: ellipsized line expected null, but was:<ellipsized line>"
ASSERTION_FRAME = re.compile(
    r"^\s+at " + re.escape(SUITE) +
    r"(?:\." + TITLE + r"(?:\$lambda\$\d+)*|\$" + TITLE + r"(?:\$[A-Za-z0-9_]+)+\.(?:invoke|invokeSuspend))"
    r"\(HomeMyPlansAccessibilityTest\.kt:131\)$"
)
RESULTS = Path("src/app/build/test-results/testDebugUnitTest")
REPORT = "TEST-" + SUITE + ".xml"
WARM_MARKERS = (
    "DV_WARM_STAGE_LAUNCH", "DV_WARM_STAGE_NETNS_OK", "DV_WARM_STAGE_FRONT_OK",
    "DV_WARM_STAGE_GRADLE_ATTEMPT", "DV_HOME_GATE_WARM_BEGIN", "DV_HOME_GATE_WARM_END",
    "DV_WARM_STAGE_GRADLE_ZERO", "DV_WARM_STAGE_SEAL_OK",
)

class Invalid(ValueError):
    pass

def need(ok):
    if not ok:
        raise Invalid("receipt rejected")

def read(path, limit, newer=0):
    fd = os.open(path, os.O_RDONLY | os.O_CLOEXEC | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as f:
        info = os.fstat(f.fileno())
        need(stat.S_ISREG(info.st_mode) and info.st_nlink == 1 and
             0 < info.st_size <= limit and info.st_mtime_ns >= newer)
        data = f.read(limit + 1)
        need(len(data) == info.st_size)
        return data

def directory_chain(root, rel):
    for piece in rel.parts:
        root = root / piece
        need(stat.S_ISDIR(root.lstat().st_mode))
    return root

def markers(raw, expected):
    lines = raw.decode("utf-8", "replace").splitlines()
    selected = [line for line in lines if line.startswith(("DV_HOME_GATE_", "DV_WARM_STAGE_"))]
    need(selected == list(expected))
    return lines

def checked_title_failure(case):
    need(len(case) == 1 and case[0].tag == "failure")
    failure = case[0]
    need(failure.get("type") == "java.lang.AssertionError" and
         failure.get("message") == EXPECTED_FAILURE and len(failure) == 0)
    lines = (failure.text or "").splitlines()
    need(lines and lines[0] == EXPECTED_FAILURE)
    # Red must identify the product assertion in the pinned test source, not a
    # fixture/setup failure, another ellipsis check, or a worker crash.
    need(any(ASSERTION_FRAME.fullmatch(line) for line in lines[1:]))
    need(not any(line.lstrip().startswith(("Caused by:", "Suppressed:")) for line in lines[1:]))

def parse_receipt(raw, baseline):
    text = raw.decode("utf-8", "strict")
    need(not re.search(r"<!DOCTYPE|<!ENTITY", text, re.I))
    doc = ET.fromstring(text)
    need(doc.tag == "testsuite" and doc.get("name") == SUITE and doc.get("tests") == "2" and
         doc.get("failures") == ("1" if baseline else "0") and
         all(doc.get(key) == "0" for key in ("errors", "skipped")))
    seen = collections.Counter()
    for case in doc:
        if case.tag in ("properties", "system-out", "system-err"):
            need(len(case) == 0 and not (case.text or "").strip())
            continue
        need(case.tag == "testcase" and case.get("classname") == SUITE and not (case.text or "").strip())
        method = case.get("name")
        if baseline and method == TITLE:
            checked_title_failure(case)
        else:
            need(len(case) == 0)
        seen[method] += 1
    need(seen == collections.Counter(METHODS))

def check_logs(root, baseline):
    need(read(root / "warm.exit", 16) == b"0\n")
    markers(read(root / "warm.log", 12 * 1024**2), WARM_MARKERS)
    need(read(root / "runtime.exit", 16) == (b"1\n" if baseline else b"0\n"))
    expected = ("DV_HOME_GATE_OFFLINE_NET_OK", "DV_HOME_GATE_RUNTIME_BEGIN",
                "DV_HOME_GATE_RUNTIME_END_FAILED" if baseline else "DV_HOME_GATE_RUNTIME_END_OK")
    lines = markers(read(root / "runtime.log", 12 * 1024**2), expected)
    failures = [line for line in lines if line.startswith("Execution failed for task ")]
    if baseline:
        need(failures == ["Execution failed for task ':app:testDebugUnitTest'."])
        need(sum(line.startswith("> There were failing tests.") for line in lines) == 1)
        need(sum(line.startswith("FAILURE: Build failed with an exception.") for line in lines) == 1)
    else:
        need(not failures)

def verify(root, phase):
    sha, tree, _ = TARGETS[phase]
    for stage in ("before", "pre-offline", "after"):
        need(read(root / ("integrity-" + stage), 160) ==
             (sha + " " + tree + " " + stage + "\n").encode())
    baseline = phase == "baseline"
    check_logs(root, baseline)
    arm = int(read(root / "runtime.arm", 40))
    now = time.time_ns()
    need(now - 3600 * 10**9 <= arm <= now)
    report = directory_chain(root, RESULTS)
    entries = {p.name: p for p in report.iterdir()}
    need(set(entries) - {"binary"} == {REPORT})
    if "binary" in entries:
        need(stat.S_ISDIR(entries["binary"].lstat().st_mode))
    parse_receipt(read(entries[REPORT], 128 * 1024, arm), baseline)

def synthetic_xml(baseline, mutation):
    doc = ET.Element("testsuite", name=SUITE, tests="2", errors="0", skipped="0",
                     failures="1" if baseline else "0")
    result = ET.SubElement(doc, "testcase", classname=SUITE, name=TITLE)
    ctrl = ET.SubElement(doc, "testcase", classname=SUITE, name=CONTROL)
    if baseline:
        kind = "java.lang.IllegalStateException" if mutation == "wrong_type" else "java.lang.AssertionError"
        msg = EXPECTED_FAILURE.replace("ellipsized line", "no laid-out lines") if mutation == "wrong_phase" else EXPECTED_FAILURE
        if mutation == "wrong_message":
            msg += " fake"
        fail = ET.SubElement(result, "failure", type=kind, message=msg)
        line = "166" if mutation == "wrong_line" else "131"
        fail.text = msg + "\n\tat " + SUITE + "$" + TITLE + "$2.invoke(HomeMyPlansAccessibilityTest.kt:" + line + ")\n"
        if mutation == "stack_mismatch":
            fail.text = fail.text.replace(EXPECTED_FAILURE, "another assertion")
        if mutation == "unrelated_cause":
            fail.text += "Caused by: java.lang.Exception: unexpected\n"
        if mutation == "second_failure":
            ET.SubElement(result, "failure", type=kind, message=msg)
        if mutation == "base_unexpected_pass":
            result.remove(fail)
    if mutation == "control_failure":
        ET.SubElement(ctrl, "failure", type="java.lang.AssertionError", message="unexpected control failure")
    if mutation == "wrong_count":
        doc.set("tests", "3")
    if mutation == "duplicate_method":
        ctrl.set("name", TITLE)
    if mutation == "hidden_skip":
        ET.SubElement(ctrl, "skipped")
    if mutation == "declared_skip":
        doc.set("skipped", "1")
    if mutation == "output_leak":
        ET.SubElement(doc, "system-out").text = "unexpected"
    if mutation == "wrong_class":
        ctrl.set("classname", "unrelated")
    if mutation == "fake_marker":
        ET.SubElement(ctrl, "system-out").text = "DV_HOME_GATE_RUNTIME_END_OK"
    data = ET.tostring(doc, encoding="utf-8")
    return b"<!DOCTYPE testsuite>" + data if mutation == "dtd" else data

def selftest():
    cases = (
        ("baseline", "valid"), ("candidate", "valid"), ("baseline", "wrong_type"),
        ("baseline", "wrong_phase"), ("baseline", "wrong_line"), ("baseline", "wrong_message"),
        ("baseline", "stack_mismatch"), ("baseline", "unrelated_cause"), ("baseline", "second_failure"),
        ("baseline", "base_unexpected_pass"), ("baseline", "control_failure"),
        ("candidate", "control_failure"), ("candidate", "wrong_count"), ("candidate", "duplicate_method"),
        ("candidate", "hidden_skip"), ("candidate", "declared_skip"), ("candidate", "output_leak"),
        ("candidate", "wrong_class"), ("candidate", "fake_marker"), ("candidate", "dtd"),
    )
    for phase, mutation in cases:
        accepted = False
        try:
            parse_receipt(synthetic_xml(phase == "baseline", mutation), phase == "baseline")
            accepted = True
        except (Invalid, ET.ParseError):
            pass
        need(accepted == (mutation == "valid"))
    failures = ("wrong_exit", "wrong_marker", "wrong_task", "extra_task", "missing_diag")
    for mode in ("valid", *failures):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "warm.exit").write_text("0\n")
            (root / "warm.log").write_text("\n".join(WARM_MARKERS) + "\n")
            (root / "runtime.exit").write_text("0\n" if mode == "wrong_exit" else "1\n")
            task = ":app:other" if mode == "wrong_task" else ":app:testDebugUnitTest"
            body = [
                "DV_HOME_GATE_OFFLINE_NET_OK", "DV_HOME_GATE_RUNTIME_BEGIN",
                "DV_HOME_GATE_RUNTIME_END_OK" if mode == "wrong_marker" else "DV_HOME_GATE_RUNTIME_END_FAILED",
                "FAILURE: Build failed with an exception.", "Execution failed for task '" + task + "'.",
            ]
            if mode != "missing_diag":
                body.append("> There were failing tests. See the report at: /local/report")
            if mode == "extra_task":
                body.append("Execution failed for task ':app:extra'.")
            (root / "runtime.log").write_text("\n".join(body) + "\n")
            accepted = False
            try:
                check_logs(root, True)
                accepted = True
            except Invalid:
                pass
            need(accepted == (mode == "valid"))
    print("home_gate_receipt_selftest=" + str(len(cases) + len(failures) + 1) + "/" +
          str(len(cases) + len(failures) + 1))

def main():
    match sys.argv[1:]:
        case ["selftest"]:
            selftest()
        case ["plan", phase]:
            print(*TARGETS[phase][:2])
        case ["pins", phase]:
            _sha, _tree, screen = TARGETS[phase]
            print(TEST_BLOB, "app/src/test/java/" + SUITE.replace(".", "/") + ".kt")
            print(screen, "app/src/main/java/ru/dikora/app/ui/screens/Screens.kt")
        case ["filters"]:
            for name in METHODS:
                print(SUITE + "." + name)
        case ["arm", x]:
            root = Path(x)
            report = root / RESULTS
            need(not os.path.lexists(report))
            with (root / "runtime.arm").open("x") as f:
                f.write(str(time.time_ns()) + "\n")
        case ["check-warm", x]:
            root = Path(x)
            need(read(root / "warm.exit", 16) == b"0\n")
            markers(read(root / "warm.log", 12 * 1024**2), WARM_MARKERS)
        case ["verify", x, phase]:
            verify(Path(x), phase)
            if phase == "baseline":
                print("home_gate=EXPECTED_RED exact_methods=2 control=PASS title=FAIL reason=ellipsized_line")
            else:
                print("home_gate=GREEN exact_methods=2 control=PASS title=PASS")
        case _:
            raise Invalid("unknown mode")

if __name__ == "__main__":
    try:
        main()
    except Exception:
        print("home_gate_receipt=BLOCKED", file=sys.stderr)
        raise SystemExit(2)
