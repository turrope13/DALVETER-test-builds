#!/usr/bin/env python3
"""Fail-closed receipt for the exact archived Android test task."""
import collections
import json
import os
from pathlib import Path
import re
import stat
import sys
import tempfile
import time
import xml.etree.ElementTree as ET

SHA = "336c1435ebecb49ac98e2deebbcd89581deea3c2"
TREE = "d4c4c753e6151e9a474f33c8a939c44555a5c3d9"
MANIFEST = Path(__file__).with_name("integrated20-manifest.json")
RESULTS = Path("src/app/build/test-results/testDebugUnitTest")
WARM_MARKERS = (
    "DV_WARM_STAGE_LAUNCH", "DV_WARM_STAGE_NETNS_OK", "DV_WARM_STAGE_FRONT_OK",
    "DV_WARM_STAGE_GRADLE_ATTEMPT", "DV_INTEGRATED20_WARM_BEGIN", "DV_INTEGRATED20_WARM_END",
    "DV_WARM_STAGE_GRADLE_ZERO", "DV_WARM_STAGE_SEAL_OK",
)
BODY_MARKERS = ("DV_INTEGRATED20_OFFLINE_NET_OK", "DV_INTEGRATED20_RUNTIME_BEGIN", "DV_INTEGRATED20_RUNTIME_END")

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
    positions = [lines.index(item) for item in expected if lines.count(item) == 1]
    need(len(positions) == len(expected) and positions == sorted(positions))
    selected = [line for line in lines if line.strip().startswith(("DV_INTEGRATED20_", "DV_WARM_STAGE_"))]
    need(selected == list(expected))

def load_manifest():
    data = json.loads(read(MANIFEST, 16384))
    need([len(v[1]) for v in data.values()] == [1, 4, 9, 1, 2, 2, 1])
    for name, (blob, methods) in data.items():
        need(re.fullmatch(r"ru\.dikora\.app\.(?:[A-Za-z0-9_]+\.)+[A-Za-z0-9_]+", name))
        need(re.fullmatch(r"[a-f0-9]{40}", blob))
        need(len(set(methods)) == len(methods))
        need(all(re.fullmatch(r"[A-Za-z][A-Za-z0-9]*", m) for m in methods))
    return data

def checks(root, specs, newer):
    report = directory_chain(root, RESULTS)
    filenames = {"TEST-" + name + ".xml" for name in specs}
    entries = {p.name: p for p in report.iterdir()}
    need(set(entries) - {"binary"} == filenames)
    if "binary" in entries:
        need(stat.S_ISDIR(entries["binary"].lstat().st_mode))
    for suite, (_, methods) in specs.items():
        raw = read(entries["TEST-" + suite + ".xml"], 128 * 1024, newer)
        text = raw.decode("utf-8", "strict")
        need(not re.search(r"<!DOCTYPE|<!ENTITY", text, re.I))
        doc = ET.fromstring(text)
        need(doc.tag == "testsuite" and doc.get("name") == suite and
             doc.get("tests") == str(len(methods)) and
             all(doc.get(key) == "0" for key in ("failures", "errors", "skipped")))
        seen = collections.Counter()
        for case in doc:
            if case.tag == "properties":
                need(len(case) == 0)
                continue
            if case.tag in ("system-out", "system-err"):
                # Gradle 8.9 may include empty suite-level stream elements even when disabled.
                need(len(case) == 0 and not (case.text or "").strip())
                continue
            need(case.tag == "testcase" and case.get("classname") == suite and
                 len(case) == 0 and not (case.text or "").strip())
            seen[case.get("name")] += 1
        need(seen == collections.Counter(methods))

def verify(root, specs):
    for phase in ("before", "pre-offline", "after"):
        need(read(root / ("integrity-" + phase), 160) ==
             (SHA + " " + TREE + " " + phase + "\n").encode())
    for phase in ("warm", "runtime"):
        need(read(root / (phase + ".exit"), 16) == b"0\n")
    markers(read(root / "warm.log", 12 * 1024**2), WARM_MARKERS)
    markers(read(root / "runtime.log", 12 * 1024**2), BODY_MARKERS)
    arm = int(read(root / "runtime.arm", 40))
    now = time.time_ns()
    need(now - 3600 * 10**9 <= arm <= now)
    checks(root, specs, arm)

def selftest(specs):
    total = 0
    cases = (
        "valid", "stale", "wrong_suite", "extra_suite", "wrong_count", "same_count_wrong_method",
        "duplicate_method", "hidden_skip", "hidden_failure", "declared_skip", "declared_error",
        "output_leak", "symlink_result", "symlink_parent", "hardlinked_result", "xml_dtd",
        "wrong_exit", "missing_stage", "wrong_warm_order", "duplicated_begin", "extra_file",
        "home_missing_control", "home_swapped_other", "home_control_failure",
        "gear_missing_replay", "gear_wrong_replay", "gear_duplicate_method", "gear_hidden_skip",
        "home_offline_missing_suite", "home_offline_wrong_method", "home_offline_duplicate",
        "home_offline_failure", "home_offline_skip", "home_offline_stale", "padded_runtime_marker",
    )
    for mutation in cases:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            report = root / RESULTS
            report.mkdir(parents=True)
            stamp = time.time_ns()
            (root / "runtime.arm").write_text(str(stamp) + "\n")
            for phase in ("before", "pre-offline", "after"):
                if not (mutation == "missing_stage" and phase == "pre-offline"):
                    (root / ("integrity-" + phase)).write_text(SHA + " " + TREE + " " + phase + "\n")
            for phase in ("warm", "runtime"):
                (root / (phase + ".exit")).write_text("1\n" if mutation == "wrong_exit" and phase == "runtime" else "0\n")
            w = list(WARM_MARKERS)
            if mutation == "wrong_warm_order":
                w[1], w[2] = w[2], w[1]
            b = list(BODY_MARKERS)
            if mutation == "duplicated_begin":
                b.append(BODY_MARKERS[1])
            if mutation == "padded_runtime_marker":
                b.append("  " + BODY_MARKERS[2])
            (root / "warm.log").write_text("\n".join(w) + "\n")
            (root / "runtime.log").write_text("\n".join(b) + "\n")
            for i, (suite, (_, methods)) in enumerate(specs.items()):
                doc = ET.Element("testsuite", name=suite, tests=str(len(methods)), errors="0", failures="0", skipped="0")
                for method in methods:
                    ET.SubElement(doc, "testcase", classname=suite, name=method, time="0")
                p = report / ("TEST-" + suite + ".xml")
                if i == 1:
                    if mutation == "same_count_wrong_method": doc[0].set("name", "unexpected")
                    if mutation == "duplicate_method": doc[0].set("name", methods[1])
                    if mutation == "wrong_suite": doc.set("name", "wrongSuite")
                    if mutation == "wrong_count": doc.set("tests", "3")
                    if mutation == "declared_skip": doc.set("skipped", "1")
                    if mutation == "declared_error": doc.set("errors", "1")
                    if mutation == "hidden_skip": ET.SubElement(doc[0], "skipped")
                    if mutation == "hidden_failure": ET.SubElement(doc[0], "failure")
                    if mutation == "output_leak": ET.SubElement(doc, "system-out").text = "unexpected"
                if i == 4:
                    if mutation == "home_missing_control": doc.remove(doc[1])
                    if mutation == "home_swapped_other": doc[1].set("name", "unexpectedHomeMethod")
                    if mutation == "home_control_failure": ET.SubElement(doc[1], "failure")
                if i == 5:
                    if mutation == "gear_missing_replay": doc.remove(doc[1])
                    if mutation == "gear_wrong_replay": doc[1].set("name", "unexpectedGearMethod")
                    if mutation == "gear_duplicate_method": doc[1].set("name", methods[0])
                    if mutation == "gear_hidden_skip": ET.SubElement(doc[1], "skipped")
                if i == 6:
                    if mutation == "home_offline_missing_suite":
                        continue
                    if mutation == "home_offline_wrong_method": doc[0].set("name", "unexpectedOfflineHomeMethod")
                    if mutation == "home_offline_duplicate":
                        ET.SubElement(doc, "testcase", classname=suite, name=methods[0], time="0")
                    if mutation == "home_offline_failure": ET.SubElement(doc[0], "failure")
                    if mutation == "home_offline_skip": ET.SubElement(doc[0], "skipped")
                raw = ET.tostring(doc, encoding="utf-8")
                if i == 1 and mutation == "xml_dtd": raw = b"<!DOCTYPE testsuite>" + raw
                p.write_bytes(raw)
                stale = (i == 1 and mutation == "stale") or (i == 6 and mutation == "home_offline_stale")
                os.utime(p, ns=(stamp, stamp - 1 if stale else stamp))
                if i == 1 and mutation == "symlink_result":
                    q = root / "copy"
                    p.rename(q)
                    p.symlink_to(q)
                if i == 1 and mutation == "hardlinked_result": os.link(p, root / "link")
            if mutation == "extra_file": (report / "extra.txt").write_text("extra")
            if mutation == "extra_suite": (report / "TEST-extra.xml").write_text("<testsuite/>")
            if mutation == "symlink_parent":
                report.rename(root / "moved")
                report.symlink_to(root / "moved", target_is_directory=True)
            accepted = False
            try:
                verify(root, specs)
                accepted = True
            except (OSError, Invalid, ET.ParseError):
                pass
            need(accepted == (mutation == "valid"))
            total += 1
    print("integrated20_receipt_selftest=" + str(total) + "/" + str(len(cases)))

def main():
    need(re.fullmatch(r"[a-f0-9]{40}", SHA) and re.fullmatch(r"[a-f0-9]{40}", TREE))
    specs = load_manifest()
    match sys.argv[1:]:
        case ["check-source", sha, tree]:
            need((sha, tree) == (SHA, TREE))
        case ["selftest"]:
            selftest(specs)
        case ["pins"]:
            for name, (blob, _) in specs.items():
                print(blob, "app/src/test/java/" + name.replace(".", "/") + ".kt")
        case ["filters"]:
            for name, (_, methods) in specs.items():
                for m in methods:
                    print(name + "." + m)
        case ["arm", x]:
            root = Path(x)
            report = root / RESULTS
            need(not os.path.lexists(report))
            (root / "runtime.arm").open("x").write(str(time.time_ns()) + "\n")
        case ["check-warm", x]:
            root = Path(x)
            need(read(root / "warm.exit", 16) == b"0\n")
            markers(read(root / "warm.log", 12 * 1024**2), WARM_MARKERS)
        case ["verify", x]:
            verify(Path(x), specs)
            print("integrated20=PASS map_merge=1/1 gear_write=4/4 gear_merge=2/2 guide_jvm=9/9 guide_robolectric=1/1 home_plans=2/2 home_offline=1/1")
        case _:
            raise Invalid("unknown mode")

if __name__ == "__main__":
    try:
        main()
    except Exception:
        print("integrated20_receipt=BLOCKED", file=sys.stderr)
        raise SystemExit(2)
