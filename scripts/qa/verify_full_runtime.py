#!/usr/bin/env python3
"""Verify one complete, unfiltered, offline DALVETER JVM runtime receipt.

Run with python3 -I scripts/qa/verify_full_runtime.py {arm,verify} RUN_ROOT.
This is a post-run verifier, not a workflow or launcher. No external modules.
The trusted controller owns RUN_ROOT, meta.git, sdks, runtime-serial.init.gradle
and the two runtime receipt files; only src outputs belong to the test UID.

Controller contract (real run, not discovery):
  1. Check public source, standard runner and free disk/heap headroom. Resolve and
     compile via the audited official allowlist; do not run any bodies there.
     Make all four official SDK JARs available under RUN_ROOT/sdks using the
     exact flat file basenames in the app lock. Before/after integrity also
     checks the isolated work/Gradle home for zero APK/AAB files.
  2. Run arm after successful pre-runtime integrity and before invoking Gradle.
     The direct JUnit results directory must not exist or must be empty.
  3. From src run pinned Gradle 8.9 with exactly ARGV below (no dry run, no
     filters) as an isolated unprivileged user in a loopback-only namespace;
     disable fail-fast/ignore-failures, use maxParallelForks=1 and forkEvery=32.
     Disable XML outputPerTestCase/mergeReruns and independently pin the actual
     init script, argv and gates in the controller.
     Set the exact toolchain and DV_ROBOLECTRIC_DIR to the verified offline inputs.
     Capture the actual command argv, exit and observed Gradle Test task result.
  4. After the process ends and post-runtime integrity succeeds, create
     runtime.result.json exactly once (atomically in the controller-owned dir):
     {schema, app_sha, app_tree, argv: [...], gates: {name: "success"},
      gradle_exit: 0|1, task: "EXECUTED"}. GATES defines the exact stage set.
     Execute verify from the trusted process using the pinned sibling helper.
     Gate result RC: 0 PASS / PASS_WITH_SKIPS, 1 complete FAIL, 2 BLOCKED.

Only stable source-roster IDs, counts/digests and fixed status codes leave this
verifier. PASSED IDs are the roster complement of the reported FAIL/ERROR/SKIP.
No trace, XML, logs, timings, file paths or manifest contents are printed.
This proves consistency/completeness for a trusted controller, not authenticity
against a dishonest controller or malicious test producing fabricated XML.
Explicit JUnit skips are preserved (not an assertion that skipped bodies ran).
FAIL/ERROR reflect Gradle XML tags, not a guess about throwable kinds.
No Android-device, native AI, emulator or Lint claims are made here.
"""
from collections import Counter
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
from types import ModuleType
import xml.etree.ElementTree as ET

SCHEMA = "dalveter-exact-full-junit-runtime-v1"
HELPER_SHA256 = "dac6698e1703e788fd83a78043a0ef68603635aa585182b0ad32375457745ca0"
SDK_LOCK_SHA256 = "99146764c2d6a53282f1fdb37fc14fbc484e370fc1f678dc64d1508f9ec4fc88"
SDK_SIZES = {
    "android-all-instrumented-8.0.0_r4-robolectric-r1-i7.jar": 94512384,
    "android-all-instrumented-8.1.0-robolectric-4611349-i7.jar": 96651178,
    "android-all-instrumented-14-robolectric-10818077-i7.jar": 151142227,
    "android-all-instrumented-15-robolectric-12650502-i7.jar": 199527464,
}
ARGV = (
    "--offline", "--no-daemon", "--no-build-cache", "--no-configuration-cache",
    "--no-parallel", "--max-workers=1", "--console=plain",
    "-Pkotlin.compiler.execution.strategy=in-process", "-PdalveterNativeAi=false",
    "-Pandroid.builder.sdkDownload=false", "-I", "gradle/verify-no-packaging.init.gradle",
    "-I", "../runtime-serial.init.gradle", ":app:testDebugUnitTest", "--rerun",
)
GATES = ("PREP", "INPUTS", "NETWORK", "GRAPH", "SDK_BODIES", "WARM", "PRE_RUNTIME", "POST_RUNTIME")
JROOT = Path("src/app/build/test-results/testDebugUnitTest")
SROOT = Path("src/app/src/test/java")
START = "runtime.started"
RESULT = "runtime.result.json"
FQ = r"[A-Za-z_][A-Za-z_0-9]*(?:\.[A-Za-z_][A-Za-z_0-9]*)+"
MAX_XML = 2 * 1024 * 1024
MAX_TOTAL_XML = 64 * 1024 * 1024
MAX_FAILURE_CHILDREN = 16
STATUS = ("PASS", "FAIL", "ERROR", "SKIP")


class Rejected(ValueError):
    pass


def need(ok, code):
    if not ok:
        raise Rejected(code)


def safe(path):
    need(".." not in path.parts and not any(p.is_symlink() for p in (path, *path.parents)), "UNSAFE_PATH")


def readonly(path):
    safe(path)
    return os.fdopen(os.open(path, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW), "rb")


def fingerprint(s):
    return s.st_dev, s.st_ino, s.st_size, s.st_ctime_ns, s.st_mtime_ns


def stable(fd, initial):
    need(fingerprint(initial) == fingerprint(os.fstat(fd)), "CHANGED_FILE")


def read_small(path, limit):
    with readonly(path) as f:
        meta = os.fstat(f.fileno())
        need(stat.S_ISREG(meta.st_mode) and meta.st_nlink == 1 and 0 <= meta.st_size <= limit, "UNSAFE_FILE")
        data = f.read(limit + 1)
        stable(f.fileno(), meta)
        need(len(data) == meta.st_size, "CHANGED_FILE")
    return data, meta


def ensure_window(meta, start, end):
    need(min(meta.st_mtime_ns, meta.st_ctime_ns) >= start, "STALE_EVIDENCE")
    need(max(meta.st_mtime_ns, meta.st_ctime_ns) <= end, "REPORT_AFTER_MANIFEST")


def helper():
    path = Path(__file__).absolute().parent / "verify_full_discovery.py"
    source, _ = read_small(path, 64 * 1024)
    need(hashlib.sha256(source).hexdigest() == HELPER_SHA256, "ROSTER_HELPER_DIGEST_MISMATCH")
    mod = ModuleType("dalveter_pinned_roster")
    exec(compile(source, "pinned_roster", "exec"), mod.__dict__)
    return mod


def pinned(root, ro):
    try:
        ro.pinned(root)
    except ro.Rejected:
        raise Rejected("WRONG_SOURCE") from None
    checkout = root / "src"
    safe(checkout)
    need(checkout.is_dir(), "MISSING_SOURCE")
    local = checkout / "local.properties"
    safe(local)
    need(not local.exists(), "LOCAL_PROPERTIES_PRESENT")
    command = [
        "/usr/bin/git", "--no-optional-locks", "--git-dir=" + str(root / "meta.git"),
        "--work-tree=" + str(checkout), "-c", "safe.directory=" + str(checkout),
        "-c", "core.fsmonitor=false", "-c", "core.hooksPath=/dev/null", "status",
        "--porcelain=v1", "--untracked-files=all", "--ignore-submodules=none",
    ]
    reply = subprocess.run(command, cwd=root, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                           stderr=subprocess.DEVNULL, timeout=30, check=False,
                           env={"PATH": "/usr/bin:/bin", "LC_ALL": "C", "GIT_CONFIG_NOSYSTEM": "1",
                                "GIT_CONFIG_GLOBAL": "/dev/null", "GIT_OPTIONAL_LOCKS": "0",
                                "GIT_ALLOW_PROTOCOL": "", "GIT_TERMINAL_PROMPT": "0", "GIT_NO_LAZY_FETCH": "1"})
    need(reply.returncode == 0 and not reply.stdout, "WORKTREE_NOT_CLEAN")


def verify_sdks(root):
    path = root / "src/scripts/diagnostic/robolectric-lock.json"
    data, _ = read_small(path, 8192)
    need(hashlib.sha256(data).hexdigest() == SDK_LOCK_SHA256, "SDK_LOCK_MISMATCH")
    expected = json.loads(data)
    directory = root / "sdks"
    safe(directory)
    need(directory.is_dir() and set(expected) == set(SDK_SIZES), "SDK_INVENTORY_MISMATCH")
    need({p.name for p in directory.iterdir()} == set(SDK_SIZES), "SDK_INVENTORY_MISMATCH")
    for name, size in SDK_SIZES.items():
        with readonly(directory / name) as f:
            s = os.fstat(f.fileno())
            need(stat.S_ISREG(s.st_mode) and s.st_nlink == 1 and s.st_size == size, "SDK_SIZE_MISMATCH")
            # Bound streaming even if a concurrent writer changes the file.
            digest = hashlib.sha512()
            remaining = size
            while remaining:
                data = f.read(min(remaining, 1024 * 1024))
                need(data, "SDK_SIZE_MISMATCH")
                remaining -= len(data)
                digest.update(data)
            need(f.read(1) == b"", "SDK_SIZE_MISMATCH")
            stable(f.fileno(), s)
            need(digest.hexdigest() == expected[name], "SDK_SHA512_MISMATCH")


def unique(items):
    mapping = {}
    for key, value in items:
        need(key not in mapping, "DUPLICATE_MANIFEST_KEY")
        mapping[key] = value
    return mapping


def parse_manifest(data, ro):
    result = json.loads(data.decode("utf-8"), object_pairs_hook=unique)
    need(type(result) is dict and set(result) == {
        "schema", "app_sha", "app_tree", "argv", "gates", "gradle_exit", "task"
    } and result["schema"] == SCHEMA, "INVALID_MANIFEST")
    need((result["app_sha"], result["app_tree"]) == (ro.SHA, ro.TREE), "WRONG_SOURCE")
    need(result["argv"] == list(ARGV), "UNEXPECTED_GRADLE_ARGUMENTS")
    need(result["task"] == "EXECUTED", "NO_GRADLE_TASK_EXECUTION")
    need(result["gates"] == dict.fromkeys(GATES, "success"), "PREREQUISITE_REJECTED")
    code = result["gradle_exit"]
    need(type(code) is int and code in (0, 1), "UNSUPPORTED_GRADLE_EXIT")
    return code


def marker(ro):
    return (SCHEMA + "\n" + ro.SHA + "\n" + ro.TREE + "\n").encode()


def arm(root, ro):
    pinned(root, ro)
    directory = root / JROOT
    safe(directory)
    need(not directory.exists() or directory.is_dir() and not any(directory.iterdir()), "PREEXISTING_REPORT_DIRECTORY")
    for name in (START, RESULT):
        p = root / name
        safe(p)
        need(not p.exists(), "PREEXISTING_RUNTIME_RECEIPT")
    verify_sdks(root)
    # Only the trusted controller writes this private marker (never the Gradle UID).
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW
    with os.fdopen(os.open(root / START, flags, 0o600), "wb") as stream:
        stream.write(marker(ro))
    return {"state": "ARMED", "test_result": "NOT_RUN"}


def reports(directory, start, end):
    safe(directory)
    need(directory.is_dir(), "MISSING_XML")
    size = 0
    for p in sorted(directory.iterdir()):
        safe(p)
        if p.name == "binary" and p.is_dir():
            continue
        match = re.fullmatch(r"TEST-(" + FQ + r")\.xml", p.name, re.ASCII)
        need(match is not None, "UNKNOWN_REPORT_FILE")
        data, info = read_small(p, MAX_XML)
        ensure_window(info, start, end)
        size += len(data)
        need(size <= MAX_TOTAL_XML, "XML_TOTAL_SIZE")
        yield match.group(1), data


def blank(text):
    return not (text or "").strip()


def inspect(suite, data, expected):
    upper = data.upper()
    need(len(data) <= MAX_XML and b"\x00" not in data and b"<!DOCTYPE" not in upper
         and b"<!ENTITY" not in upper, "UNSAFE_XML")
    top = ET.fromstring(data.decode("utf-8"))
    need(top.tag == "testsuite" and top.get("name") == suite and blank(top.text), "SUITE_IDENTITY")
    need(set(top.attrib) <= {"name", "tests", "skipped", "failures", "errors", "timestamp", "hostname", "time"},
         "UNKNOWN_SUITE_ATTRIBUTE")
    metadata = set()
    seen = {}
    for node in top:
        need(blank(node.tail), "UNKNOWN_SUITE_ELEMENT")
        if node.tag in ("properties", "system-out", "system-err"):
            need(node.tag not in metadata and not node.attrib, "UNKNOWN_SUITE_METADATA")
            metadata.add(node.tag)
            if node.tag == "properties":
                need(blank(node.text) and all(
                    prop.tag == "property" and set(prop.attrib) == {"name", "value"} and len(prop) == 0
                    and blank(prop.text) and blank(prop.tail) for prop in node), "UNKNOWN_SUITE_METADATA")
            else:
                need(len(node) == 0, "UNKNOWN_SUITE_METADATA")
            continue
        need(node.tag == "testcase" and blank(node.text), "UNKNOWN_CASE_STRUCTURE")
        need(set(node.attrib) <= {"classname", "name", "time"} and node.get("classname") == suite,
             "CASE_IDENTITY")
        name = node.get("name")
        need(name in expected, "UNEXPECTED_CASE")
        need(name not in seen, "DUPLICATE_CASE")
        status = "PASS"
        if len(node):
            tag = node[0].tag
            need(tag in ("skipped", "failure", "error"), "UNKNOWN_CASE_STRUCTURE")
            # Gradle 8.9 emits one failure element per throwable, but increments
            # testsuite.failures once per failed testcase. Never read or emit
            # throwable messages/types/text. No other repeated/mixed outcome.
            limit = MAX_FAILURE_CHILDREN if tag == "failure" else 1
            need(len(node) <= limit and all(
                child.tag == tag and len(child) == 0 and blank(child.tail)
                and set(child.attrib) <= {"message", "type"} for child in node
            ), "UNKNOWN_CASE_STRUCTURE")
            status = {"skipped": "SKIP", "failure": "FAIL", "error": "ERROR"}[tag]
        seen[name] = status
    need(set(seen) == expected and seen, "MISSING_CASE")
    counts = Counter(seen.values())
    fields = {"tests": len(seen), "skipped": counts["SKIP"], "failures": counts["FAIL"], "errors": counts["ERROR"]}
    need(all(top.get(key) == str(n) for key, n in fields.items()), "SUITE_TOTALS_MISMATCH")
    return seen


def scan(entries, expected):
    seen = set()
    outcomes = {}
    for suite, data in entries:
        need(suite in expected, "UNKNOWN_SUITE")
        need(suite not in seen, "DUPLICATE_SUITE")
        seen.add(suite)
        outcomes.update({suite + "#" + case: status for case, status in inspect(suite, data, expected[suite]).items()})
    need(seen == set(expected), "MISSING_XML")
    return outcomes


def summarize(outcomes, code):
    count = Counter(outcomes.values())
    counts = {status: count[status] for status in STATUS}
    need(len(outcomes) > counts["SKIP"], "NO_BODY_OUTCOME")
    failed = bool(counts["FAIL"] or counts["ERROR"])
    need((code == 1) == failed, "GRADLE_OUTCOME_MISMATCH")
    state = "FAIL" if failed else ("PASS_WITH_SKIPS" if counts["SKIP"] else "PASS")
    exceptional = {status: sorted(case for case in outcomes if outcomes[case] == status)
                   for status in STATUS if status != "PASS"}
    status_hash = hashlib.sha256(
        "".join(case + "\t" + outcomes[case] + "\n" for case in sorted(outcomes)).encode()
    ).hexdigest()
    return state, counts, exceptional, status_hash


def verify(root, ro):
    pinned(root, ro)
    start_bytes, began = read_small(root / START, 256)
    need(start_bytes == marker(ro) and began.st_ctime_ns == began.st_mtime_ns, "INVALID_ARM_MARKER")
    manifest, finished = read_small(root / RESULT, 4096)
    need(finished.st_mtime_ns > began.st_mtime_ns and finished.st_ctime_ns >= finished.st_mtime_ns,
         "STALE_MANIFEST")
    code = parse_manifest(manifest, ro)
    verify_sdks(root)
    try:
        expected = ro.source_roster(ro.sources(root / SROOT))
    except ro.Rejected:
        raise Rejected("SOURCE_ROSTER_MISMATCH") from None
    outcomes = scan(reports(root / JROOT, began.st_mtime_ns, finished.st_mtime_ns), expected)
    digests = (ro.digest(expected),
               ro.digest({re.sub(r"\[(?:26|27|34|35)\]$", "", case) for case in outcomes}),
               ro.digest(outcomes))
    need(digests == ro.LOCK, "RESULT_ROSTER_MISMATCH")
    state, counts, exceptional, status_hash = summarize(outcomes, code)
    result = {
        "state": state, "test_result": state, "app_sha": ro.SHA, "app_tree": ro.TREE,
        "scope": "MONOLITHIC_OFFLINE_JVM", "gradle_exit": code, "suites": len(expected),
        "descriptions": len(outcomes), "sdk_bodies_sha512_verified": len(SDK_SIZES),
        "counts": counts, "exceptional_ids": exceptional, "coverage_digests": digests,
        "case_outcome_sha256": status_hash,
    }
    return result, code


def main(args):
    try:
        if args == ["selftest"]:
            result, code = selftest(), 0
        else:
            need(len(args) == 2 and args[0] in ("arm", "verify"), "INVALID_INVOCATION")
            root = Path(args[1]).absolute()
            safe(root)
            need(root.is_dir(), "INVALID_RUN_ROOT")
            ro = helper()
            result, code = (arm(root, ro), 0) if args[0] == "arm" else verify(root, ro)
    except Rejected as exc:
        result, code = {"state": "BLOCKED", "reason": exc.args[0], "test_result": "NOT_VERIFIED"}, 2
    except (OSError, ValueError, ET.ParseError, subprocess.SubprocessError, RecursionError):
        result, code = {"state": "BLOCKED", "reason": "INVALID_OR_UNAVAILABLE_EVIDENCE",
                        "test_result": "NOT_VERIFIED"}, 2
    print(json.dumps(result, sort_keys=True))
    return code

def selftest():
    from unittest.mock import patch
    from types import SimpleNamespace
    a, b = "sample.AlphaTest", "sample.BetaTest"
    expected = {a: {"first", "first[26]"}, b: {"second"}}
    payload = {
        "PASS": "",
        "SKIP": "<skipped/>",
        "FAIL": '<failure message="NEVER_PRINT" type="t">NEVER_PRINT</failure>',
        "ERROR": '<error message="NEVER_PRINT" type="t">NEVER_PRINT</error>',
    }

    def xml(suite, cases):
        totals = Counter(status for _, status in cases)
        rows = "".join(
            f'<testcase classname="{suite}" name="{name}" time="0.01">{payload[status]}</testcase>'
            for name, status in cases)
        return (f'<testsuite name="{suite}" tests="{len(cases)}" '
                f'skipped="{totals["SKIP"]}" failures="{totals["FAIL"]}" errors="{totals["ERROR"]}">'
                '<properties/><system-err>NEVER_PRINT</system-err>' + rows + '</testsuite>').encode()

    def one(first="PASS", expansion="PASS", second="PASS"):
        return [(a, xml(a, [("first", first), ("first[26]", expansion)])),
                (b, xml(b, [("second", second)]))]

    probes = 0

    def check(predicate):
        nonlocal probes
        need(predicate, "SELFTEST_ASSERTION")
        probes += 1

    def rejects(call, reason):
        try:
            call()
        except Rejected as exc:
            check(exc.args == (reason,))
        else:
            need(False, "SELFTEST_MISSED_REJECTION")

    def accepted(conditions, code, state, expected_counts):
        status, counts, ids, _ = summarize(conditions, code)
        check(status == state and counts == expected_counts)
        check("NEVER_PRINT" not in json.dumps(ids))
        return ids

    ids = accepted(scan(one(), expected), 0, "PASS", {"PASS": 3, "FAIL": 0, "ERROR": 0, "SKIP": 0})
    check(all(not values for values in ids.values()))
    ids = accepted(scan(one(second="SKIP"), expected), 0, "PASS_WITH_SKIPS",
                   {"PASS": 2, "FAIL": 0, "ERROR": 0, "SKIP": 1})
    check(ids["SKIP"] == [b + "#second"])
    ids = accepted(scan(one("FAIL", "ERROR", "SKIP"), expected), 1, "FAIL",
                   {"PASS": 0, "FAIL": 1, "ERROR": 1, "SKIP": 1})
    check(ids == {"FAIL": [a + "#first"], "ERROR": [a + "#first[26]"], "SKIP": [b + "#second"]})
    # Gradle 8.9 JUnitXmlResultWriter writes all TestFailures within one testcase;
    # TestClassResult counts the failed testcase once, not its throwables.
    fail = payload["FAIL"].encode()
    teardown = b'<failure message="NEVER_PRINT teardown" type="t2">NEVER_PRINT</failure>'
    single_report = one("FAIL")[0][1]
    two_report = single_report.replace(fail, fail + teardown, 1)

    def reports_with_alpha(report):
        return [(a, report), one("FAIL")[1]]

    ids = accepted(scan(reports_with_alpha(two_report), expected), 1, "FAIL",
                   {"PASS": 2, "FAIL": 1, "ERROR": 0, "SKIP": 0})
    check(ids["FAIL"] == [a + "#first"])
    check(summarize(scan(reports_with_alpha(two_report), expected), 1)[3] ==
          summarize(scan(one("FAIL"), expected), 1)[3])
    rejects(lambda: scan(reports_with_alpha(two_report.replace(b'failures="1"', b'failures="2"')), expected),
            "SUITE_TOTALS_MISMATCH")
    for extra in (b"<error/>", b"<skipped/>", b"<rerunFailure/>", b"<unknown/>"):
        rejects(lambda: scan(reports_with_alpha(single_report.replace(fail, fail + extra)), expected),
                "UNKNOWN_CASE_STRUCTURE")
    rejects(lambda: scan(reports_with_alpha(single_report.replace(fail, fail * 17)), expected),
            "UNKNOWN_CASE_STRUCTURE")
    rejects(lambda: scan(reports_with_alpha(two_report.replace(teardown, b"<failure><nested/></failure>")), expected),
            "UNKNOWN_CASE_STRUCTURE")
    for status in ("SKIP", "ERROR"):
        token = payload[status].encode()
        duplicate = one(status)[0][1].replace(token, token * 2)
        rejects(lambda: scan(reports_with_alpha(duplicate), expected), "UNKNOWN_CASE_STRUCTURE")
    rejects(lambda: summarize(scan(one("SKIP", "SKIP", "SKIP"), expected), 0), "NO_BODY_OUTCOME")
    rejects(lambda: summarize(scan(one("FAIL"), expected), 0), "GRADLE_OUTCOME_MISMATCH")
    rejects(lambda: summarize(scan(one(), expected), 1), "GRADLE_OUTCOME_MISMATCH")
    rejects(lambda: scan(one()[:1], expected), "MISSING_XML")
    rejects(lambda: scan(one() + one()[:1], expected), "DUPLICATE_SUITE")
    rejects(lambda: scan([("sample.Third", one()[0][1])], expected), "UNKNOWN_SUITE")
    rejects(lambda: scan([(a, one()[1][1])], expected), "SUITE_IDENTITY")
    rejects(lambda: scan([(a, one()[0][1].replace(b"first[26]", b"first"))], expected), "DUPLICATE_CASE")
    rejects(lambda: scan([(a, one()[0][1].replace(b"first[26]", b"initializationError"))], expected),
            "UNEXPECTED_CASE")
    rejects(lambda: scan([(a, xml(a, [("first", "PASS")]))], expected), "MISSING_CASE")
    rejects(lambda: scan([(a, one("FAIL")[0][1].replace(b'failures="1"', b'failures="0"'))], expected),
            "SUITE_TOTALS_MISMATCH")
    rejects(lambda: scan([(a, b"<!DOCTYPE x>" + one()[0][1])], expected), "UNSAFE_XML")
    rejects(lambda: scan([(a, one("SKIP")[0][1].replace(b"<skipped/>", b"<skipped/><error/>"))], expected),
            "UNKNOWN_CASE_STRUCTURE")
    rejects(lambda: scan([(a, one("FAIL")[0][1].replace(b"NEVER_PRINT</failure>",
                   b"<testcase/>NEVER_PRINT</failure>"))], expected), "UNKNOWN_CASE_STRUCTURE")

    def manifest(**overrides):
        v = dict(schema=SCHEMA, app_sha="pinned-sha", app_tree="pinned-tree", argv=list(ARGV),
                 gates=dict.fromkeys(GATES, "success"), gradle_exit=0, task="EXECUTED")
        return json.dumps(v | overrides).encode()

    ro = SimpleNamespace(SHA="pinned-sha", TREE="pinned-tree")
    check(parse_manifest(manifest(), ro) == 0)
    check(parse_manifest(manifest(gradle_exit=1), ro) == 1)
    rejects(lambda: parse_manifest(manifest(argv=[*ARGV, "--test-dry-run"]), ro), "UNEXPECTED_GRADLE_ARGUMENTS")
    rejects(lambda: parse_manifest(manifest(argv=[*ARGV, "--tests", a]), ro), "UNEXPECTED_GRADLE_ARGUMENTS")
    rejects(lambda: parse_manifest(manifest(task="UP_TO_DATE"), ro), "NO_GRADLE_TASK_EXECUTION")
    rejects(lambda: parse_manifest(manifest(gradle_exit=124), ro), "UNSUPPORTED_GRADLE_EXIT")
    rejects(lambda: parse_manifest(manifest(gradle_exit=False), ro), "UNSUPPORTED_GRADLE_EXIT")
    rejects(lambda: parse_manifest(manifest(gates={}), ro), "PREREQUISITE_REJECTED")
    rejects(lambda: parse_manifest(manifest(gates=dict.fromkeys(GATES, "skipped")), ro), "PREREQUISITE_REJECTED")
    rejects(lambda: parse_manifest(manifest(app_sha="wrong"), ro), "WRONG_SOURCE")
    rejects(lambda: parse_manifest(manifest(extra="NEVER_PRINT"), ro), "INVALID_MANIFEST")
    rejects(lambda: parse_manifest(b'{"schema":"X","schema":"Y"}', ro), "DUPLICATE_MANIFEST_KEY")

    def stamps(mtime, ctime):
        return SimpleNamespace(st_mtime_ns=mtime, st_ctime_ns=ctime)

    ensure_window(stamps(101, 105), 100, 110)
    probes += 1
    rejects(lambda: ensure_window(stamps(99, 105), 100, 110), "STALE_EVIDENCE")
    rejects(lambda: ensure_window(stamps(105, 99), 100, 110), "STALE_EVIDENCE")
    rejects(lambda: ensure_window(stamps(105, 111), 100, 110), "REPORT_AFTER_MANIFEST")

    # mock path entries only; reading the reports and classifying XML above uses the real parser
    with patch.object(Path, "is_symlink", return_value=True):
        rejects(lambda: safe(Path("/sample/report.xml")), "UNSAFE_PATH")
    good = Path("/sample/TEST-sample.AlphaTest.xml")
    extra = Path("/sample/elsewhere.xml")
    with patch.object(Path, "is_symlink", return_value=False), patch.object(Path, "is_dir", return_value=True), \
         patch.object(Path, "iterdir", return_value=iter((good, extra))), \
         patch.object(sys.modules[__name__], "read_small", return_value=(one()[0][1], stamps(101, 101))):
        rejects(lambda: list(reports(Path("/sample"), 100, 110)), "UNKNOWN_REPORT_FILE")
    # Synthetic SDK integrity uses the real streaming SHA-512 routine on byte files in memory.
    from io import BytesIO
    toy = b"demo-sdk"
    toy_size = {"toy.jar": len(toy)}
    toy_lock = json.dumps({"toy.jar": hashlib.sha512(toy).hexdigest()}).encode()

    class ToyStream(BytesIO):
        def fileno(self):
            return 7

    file_info = SimpleNamespace(st_mode=stat.S_IFREG | 0o400, st_nlink=1, st_size=len(toy),
                                st_dev=1, st_ino=2, st_ctime_ns=110, st_mtime_ns=110)
    own = sys.modules[__name__]
    with patch.object(own, "SDK_SIZES", toy_size), \
         patch.object(own, "SDK_LOCK_SHA256", hashlib.sha256(toy_lock).hexdigest()), \
         patch.object(own, "read_small", return_value=(toy_lock, None)), \
         patch.object(Path, "is_symlink", return_value=False), patch.object(Path, "is_dir", return_value=True), \
         patch.object(Path, "iterdir", return_value=[Path("toy.jar")]), \
         patch.object(os, "fstat", return_value=file_info):
        with patch.object(own, "readonly", return_value=ToyStream(toy)):
            verify_sdks(Path("/root"))
            probes += 1
        with patch.object(own, "readonly", return_value=ToyStream(b"bad-data")):
            rejects(lambda: verify_sdks(Path("/root")), "SDK_SHA512_MISMATCH")
        with patch.object(own, "readonly", return_value=ToyStream(b"short")):
            rejects(lambda: verify_sdks(Path("/root")), "SDK_SIZE_MISMATCH")
        with patch.object(Path, "iterdir", return_value=[]):
            rejects(lambda: verify_sdks(Path("/root")), "SDK_INVENTORY_MISMATCH")
        with patch.object(own, "read_small", return_value=(b"{}", None)):
            rejects(lambda: verify_sdks(Path("/root")), "SDK_LOCK_MISMATCH")
    return {"state": "SYNTHETIC_PROBES_PASS", "checks": probes, "android_runtime": "NOT_RUN"}


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
