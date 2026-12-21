#!/usr/bin/env python3
"""Receipt verification for exact DALVETER debug Lint (no native AI).

Handoff: run from the trusted, audited public runner, as the same shell UID
before and after Lint. Supply actual SOURCE_SHA/SOURCE_TREE from its verified
checkout, PREP/INPUTS/NETWORK/LINT_GRAPH=success and BEFORE_INTEGRITY/
PRE_LINT_INTEGRITY=YES, from its graph and package-free integrity checks.
  python3 -I scripts/qa/verify_lint_receipt.py arm "$P0"
With the audited no-packaging init and isolated runner arguments, run only
:app:lintDebug. Keep its stdout/stderr private, record its actual shell exit
as decimal plus LF in "$P0/lint.exit" (runner-owned mode 0600; use umask 077).
After measuring POST_LINT_INTEGRITY=YES, supply that and actual LINT_STAGE=
success/failure, then run:
  python3 -I scripts/qa/verify_lint_receipt.py verify "$P0"
Exit 0 PASS, 1 valid product Lint errors, 2 BLOCKED. Lint is a separate
invocation/receipt; JVM outcomes cannot hide or impersonate its exit.
The verifier alone cannot attest the controller, Gradle execution, network,
flags, or package absence: only trust this receipt with audited provenance.
Never publish raw XML, Gradle or runner logs, ANSI, or exception messages.
Synthetic checks: python3 -I scripts/qa/verify_lint_receipt.py selftest
"""

from contextlib import contextmanager, ExitStack
import hashlib
import json
import os
import re
import stat
import sys
import xml.etree.ElementTree as ET

SHA = "05c0330391ef45344b68a03723e17f6c64519d4b"
TREE = "d68270d317d5017e9fe4df666e783313a97fa1cd"
MARK = (SHA + "\n" + TREE + "\ndebug-lint-no-native-agp-8.7.3-v1\n").encode()
START = "lint.started"
EXIT = "lint.exit"
REPORT_DIR = ("src", "app", "build", "reports")
REPORT = "lint-results-debug.xml"
LIMIT = 16 * 1024 * 1024
PRECURSORS = ("PREP", "INPUTS", "NETWORK", "LINT_GRAPH")
SEVERITY = {
    "Fatal": "fatal", "Error": "error", "Warning": "warning",
    "Information": "informational", "Informational": "informational",
}
INCOMPLETE_IDS = {"LintError", "ParserError"}
OPEN = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC


class Rejected(ValueError):
    pass


def need(ok, reason):
    if not ok:
        raise Rejected(reason)


@contextmanager
def directory(parts, parent=None):
    """Anchor a directory chain using Linux openat, without dereferencing links."""
    with ExitStack() as stack:
        for name in parts:
            parent = os.open(name, OPEN | os.O_DIRECTORY, dir_fd=parent)
            stack.callback(os.close, parent)
        yield parent


def read_regular(parent, name, limit, trusted=False):
    with os.fdopen(os.open(name, OPEN, dir_fd=parent), "rb") as stream:
        first = os.fstat(stream.fileno())
        need(stat.S_ISREG(first.st_mode) and first.st_nlink == 1, "UNSAFE_FILE")
        need(not trusted or (first.st_uid == os.geteuid() and first.st_mode & 0o022 == 0),
             "UNTRUSTED_MARKER")
        need(0 < first.st_size <= limit, "EMPTY_OR_OVERSIZE")
        raw = stream.read(limit + 1)
        last = os.fstat(stream.fileno())
    need((last.st_size, last.st_mtime_ns, last.st_ctime_ns, last.st_nlink) ==
         (first.st_size, first.st_mtime_ns, first.st_ctime_ns, first.st_nlink)
         and len(raw) == first.st_size, "CHANGED_DURING_READ")
    return raw, first.st_mtime_ns


def pending_ok(env):
    need(env.get("SOURCE_SHA") == SHA and env.get("SOURCE_TREE") == TREE, "SOURCE_MISMATCH")
    need(all(env.get(stage) == "success" for stage in PRECURSORS), "PREREQUISITE_REJECTED")
    need(all(env.get(k) == "YES" for k in ("BEFORE_INTEGRITY", "PRE_LINT_INTEGRITY")),
         "INTEGRITY_REJECTED")


def arm(root):
    try:
        os.stat(EXIT, dir_fd=root, follow_symlinks=False)
    except FileNotFoundError:
        pass
    else:
        raise Rejected("PREEXISTING_EXIT")
    try:
        with directory(REPORT_DIR, root) as reports:
            os.stat(REPORT, dir_fd=reports, follow_symlinks=False)
    except FileNotFoundError:
        pass
    else:
        raise Rejected("PREEXISTING_REPORT")
    try:
        fd = os.open(START, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC,
                     0o600, dir_fd=root)
    except FileExistsError:
        raise Rejected("PREEXISTING_MARKER") from None
    with os.fdopen(fd, "wb") as stream:
        stream.write(MARK)


def counts_from_xml(raw):
    need(0 < len(raw) <= LIMIT, "EMPTY_OR_OVERSIZE")
    try:
        decoded = raw.decode("utf-8-sig")
        need(not re.search(r"<!\s*(?:DOCTYPE|ENTITY)\b", decoded, re.I), "UNSAFE_XML")
        root = ET.fromstring(decoded)
    except (UnicodeError, ET.ParseError):
        raise Rejected("INVALID_XML") from None
    need(root.tag == "issues" and root.attrib == {"format": "6", "by": "lint 8.7.3"},
         "BAD_REPORT_HEADER")
    need(not (root.text or "").strip(), "BAD_REPORT_SCHEMA")
    counts = dict.fromkeys(SEVERITY.values(), 0)
    incomplete = False
    for issue in root:
        kind = issue.get("severity")
        ident = issue.get("id")
        need(issue.tag == "issue" and ident and issue.get("message") and
             not ((issue.text or "") + (issue.tail or "")).strip() and
             all(node.tag == "location" and len(node) == 0 and node.get("file") and
                 not ((node.text or "") + (node.tail or "")).strip() for node in issue),
             "BAD_REPORT_SCHEMA")
        need(kind in SEVERITY, "UNKNOWN_SEVERITY")
        counts[SEVERITY[kind]] += 1
        incomplete |= ident in INCOMPLETE_IDS
    return counts, incomplete


def receipt(raw, gradle, stage):
    counts, incomplete = counts_from_xml(raw)
    result = {"source_sha": SHA, "source_tree": TREE, "report_sha256": hashlib.sha256(raw).hexdigest(),
              "counts": counts}
    has_errors = counts["fatal"] > 0 or counts["error"] > 0
    if stage != ("success" if gradle == 0 else "failure") or (gradle == 0 and has_errors):
        return dict(result, disposition="BLOCKED", reason="EXIT_CONTRADICTION"), 2
    if incomplete or gradle not in (0, 1) or (gradle == 1 and not has_errors):
        return dict(result, disposition="BLOCKED", reason="INCOMPLETE_ANALYSIS"), 2
    return (dict(result, disposition="FAIL"), 1) if has_errors else (dict(result, disposition="PASS"), 0)


def verify(root, env):
    need(env.get("POST_LINT_INTEGRITY") == "YES", "INTEGRITY_REJECTED")
    need(env.get("LINT_STAGE") in ("success", "failure"), "LINT_STAGE_NOT_COMPLETE")
    stamp, started = read_regular(root, START, len(MARK), trusted=True)
    need(stamp == MARK, "BAD_START_MARKER")
    status, finished = read_regular(root, EXIT, 4, trusted=True)
    need(re.fullmatch(rb"(0|[1-9][0-9]{0,2})\n", status) and int(status) <= 255, "INVALID_EXIT")
    with directory(REPORT_DIR, root) as reports:
        raw, updated = read_regular(reports, REPORT, LIMIT)
    need(started <= updated <= finished, "REPORT_OUTSIDE_RUN")
    return receipt(raw, int(status), env["LINT_STAGE"])


def main(argv, env):
    try:
        need(len(argv) == 2 and argv[0] in ("arm", "verify"), "INVALID_INVOCATION")
        phase, raw_root = argv
        parts = raw_root.split("/")
        need(raw_root.startswith("/") and len(parts) > 1 and
             all(part not in ("", ".", "..") for part in parts[1:]), "UNSAFE_ROOT")
        pending_ok(env)
        with directory(("/", *parts[1:])) as root:
            if phase == "arm":
                arm(root)
                return 0
            result, code = verify(root, env)
    except Rejected as err:
        result, code = {"disposition": "BLOCKED", "reason": err.args[0]}, 2
    except (OSError, ValueError, OverflowError):
        result, code = {"disposition": "BLOCKED", "reason": "EVIDENCE_UNAVAILABLE"}, 2
    print(json.dumps(result, sort_keys=True, separators=(",", ":"), ensure_ascii=True))
    return code


def selftest():
    from contextlib import nullcontext, redirect_stdout
    import io
    from unittest.mock import patch

    n = 0

    def check(ok):
        nonlocal n
        assert ok
        n += 1

    def rejected(fun, reason):
        try:
            fun()
        except Rejected as exc:
            check(exc.args == (reason,))
        else:
            raise AssertionError("expected rejection")

    def xml(*issues):
        return ('<?xml version="1.0" encoding="UTF-8"?><issues format="6" by="lint 8.7.3">' +
                "".join(f'<issue id="{i}" severity="{s}" message="PRIVATE_TEST_TOKEN">'
                        '<location file="/private/test/path" line="2"/></issue>' for i, s in issues) +
                '</issues>').encode()

    def compare(raw, rc, stage, disposition, expected, code):
        result, actual = receipt(raw, rc, stage)
        msg = json.dumps(result, ensure_ascii=True)
        check((actual, result["disposition"]) == (code, disposition))
        check(result["counts"] == dict(zip(("fatal", "error", "warning", "informational"), expected)))
        check(result["report_sha256"] == hashlib.sha256(raw).hexdigest())
        check("PRIVATE_TEST_TOKEN" not in msg and "/private/" not in msg and "\x1b" not in msg)

    good = xml(("UnusedResources", "Warning"), ("InfoCheck", "Information"),
               ("InfoCheck2", "Informational"))
    bad = xml(("NewApi", "Error"), ("Unsafe", "Fatal"))
    compare(good, 0, "success", "PASS", (0, 0, 1, 2), 0)
    compare(xml(), 0, "success", "PASS", (0, 0, 0, 0), 0)
    compare(bad, 1, "failure", "FAIL", (1, 1, 0, 0), 1)
    compare(bad, 0, "success", "BLOCKED", (1, 1, 0, 0), 2)
    compare(bad, 137, "failure", "BLOCKED", (1, 1, 0, 0), 2)
    compare(bad, 1, "success", "BLOCKED", (1, 1, 0, 0), 2)
    compare(good, 1, "failure", "BLOCKED", (0, 0, 1, 2), 2)
    compare(xml(("LintError", "Warning")), 0, "success", "BLOCKED", (0, 0, 1, 0), 2)
    compare(xml(("ParserError", "Error")), 1, "failure", "BLOCKED", (0, 1, 0, 0), 2)

    for raw, reason in (
        (b"", "EMPTY_OR_OVERSIZE"), (b"x" * (LIMIT + 1), "EMPTY_OR_OVERSIZE"),
        (b"\xff", "INVALID_XML"), (b"<issues>", "INVALID_XML"),
        (b"<!DOCTYPE issues [<!ENTITY x 'unsafe'>]>" + good, "UNSAFE_XML"),
        (good.replace(b'format="6"',b'format="5"'), "BAD_REPORT_HEADER"),
        (good.replace(b'by="lint 8.7.3"',b'by="lint 8.8.0"'), "BAD_REPORT_HEADER"),
        (good.replace(b'format="6"',b'format="6" type="baseline"'), "BAD_REPORT_HEADER"),
        (good.replace(b"<issue id=",b"<other id=").replace(b"</issue>",b"</other>"), "BAD_REPORT_SCHEMA"),
        (good.replace(b"Warning", b"Unexpected"), "UNKNOWN_SEVERITY"),
        (good.replace(b'severity="Warning"', b''), "UNKNOWN_SEVERITY"),
        (good.replace(b"<location file=", b"<nested file="), "BAD_REPORT_SCHEMA"),
        (good.replace(b"PRIVATE_TEST_TOKEN", b"\x1b[31mPWN"), "INVALID_XML"),
    ):
        rejected(lambda: counts_from_xml(raw), reason)

    trust = dict.fromkeys(PRECURSORS, "success")
    trust.update(SOURCE_SHA=SHA, SOURCE_TREE=TREE, BEFORE_INTEGRITY="YES",
                 PRE_LINT_INTEGRITY="YES", POST_LINT_INTEGRITY="YES", LINT_STAGE="success")
    for field in PRECURSORS + ("SOURCE_SHA", "SOURCE_TREE", "BEFORE_INTEGRITY", "PRE_LINT_INTEGRITY"):
        with redirect_stdout(io.StringIO()) as out:
            check(main(["verify", "/fixture"], dict(trust, **{field: "PRIVATE_TEST_TOKEN"})) == 2)
        check("PRIVATE_TEST_TOKEN" not in out.getvalue())
    with redirect_stdout(io.StringIO()) as out:
        check(main(["verify", "/fixture/../PRIVATE_TEST_TOKEN"], trust) == 2)
    check("PRIVATE_TEST_TOKEN" not in out.getvalue())

    meta = {START: (MARK, 100), EXIT: (b"0\n", 120), REPORT: (good, 110)}
    scope = sys.modules[__name__]
    with patch.object(scope, "directory", lambda *_: nullcontext(7)), \
         patch.object(scope, "read_regular", lambda _, name, *a, **k: meta[name]):
        check(verify(7, trust)[1] == 0)
        for t in (99, 121):
            meta[REPORT] = (good, t)
            rejected(lambda: verify(7, trust), "REPORT_OUTSIDE_RUN")
        meta[REPORT] = (good, 110)
        rejected(lambda: verify(7, dict(trust, POST_LINT_INTEGRITY="NO")), "INTEGRITY_REJECTED")
        rejected(lambda: verify(7, dict(trust, LINT_STAGE="cancelled")), "LINT_STAGE_NOT_COMPLETE")
        meta[START] = (b"wrong", 100)
        rejected(lambda: verify(7, trust), "BAD_START_MARKER")
        meta[START] = (MARK, 100)
        meta[EXIT] = (b"256\n", 120)
        rejected(lambda: verify(7, trust), "INVALID_EXIT")
        meta[EXIT] = (b"0\n", 120)

    # Exercise report/marker file reading with real bytes and a controlled regular-file stat.
    from types import SimpleNamespace
    from collections import deque
    fd = os.memfd_create("lint-receipt-selftest", os.MFD_CLOEXEC)
    try:
        os.write(fd, good)

        def regular(size=len(good), nlink=1, uid=os.geteuid(), mtime=111, ctime=112, mode=0o100600):
            return SimpleNamespace(st_size=size, st_nlink=nlink, st_uid=uid,
                                   st_mtime_ns=mtime, st_ctime_ns=ctime, st_mode=mode)

        def with_stats(*states, trusted=False):
            os.lseek(fd, 0, os.SEEK_SET)
            sample = deque(states)
            with patch.object(os, "open", lambda *a, **k: os.dup(fd)), \
                 patch.object(os, "fstat", lambda *_: sample.popleft()):
                return read_regular(7, REPORT, LIMIT, trusted)

        check(with_stats(regular(), regular()) == (good, 111))
        rejected(lambda: with_stats(regular(nlink=2)), "UNSAFE_FILE")
        rejected(lambda: with_stats(regular(size=LIMIT + 1)), "EMPTY_OR_OVERSIZE")
        rejected(lambda: with_stats(regular(mode=0o100666), trusted=True), "UNTRUSTED_MARKER")
        rejected(lambda: with_stats(regular(uid=os.geteuid()+1), trusted=True), "UNTRUSTED_MARKER")
        rejected(lambda: with_stats(regular(), regular(ctime=113)), "CHANGED_DURING_READ")
        rejected(lambda: with_stats(regular(size=len(good)+1), regular(size=len(good)+1)),
                 "CHANGED_DURING_READ")

        def present(name, *_a, **_k):
            if name in exists:
                return object()
            raise FileNotFoundError()

        def create(name, flags, mode, **kwargs):
            check(name == START and (flags & os.O_EXCL) != 0 and mode == 0o600)
            os.ftruncate(fd, 0)
            os.lseek(fd, 0, os.SEEK_SET)
            return os.dup(fd)

        with patch.object(scope, "directory", lambda *_: nullcontext(7)), \
             patch.object(os, "stat", present), patch.object(os, "open", create):
            exists = {EXIT}
            rejected(lambda: arm(7), "PREEXISTING_EXIT")
            exists = {REPORT}
            rejected(lambda: arm(7), "PREEXISTING_REPORT")
            exists = set()
            arm(7)
        os.lseek(fd, 0, os.SEEK_SET)
        check(os.read(fd, len(MARK) + 1) == MARK)
    finally:
        os.close(fd)

    # Real Linux no-follow probes require no writable filesystem and no Gradle.
    for path in (("/", "proc", "self"), ("/", "dev", "null")):
        try:
            with directory(path):
                pass
        except OSError:
            check(True)
        else:
            raise AssertionError("directory chain accepted a link or device")
    with directory(("/", "dev")) as parent:
        rejected(lambda: read_regular(parent, "null", 32), "UNSAFE_FILE")
    print(f"SYNTHETIC_PASS cases={n}")
    return 0


if __name__ == "__main__":
    if sys.argv[1:] == ["selftest"]:
        raise SystemExit(selftest())
    raise SystemExit(main(sys.argv[1:], os.environ))
