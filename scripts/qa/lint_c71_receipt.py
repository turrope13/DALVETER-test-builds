#!/usr/bin/env python3
"""Finite fresh-output verification for one exact c71a3b3 Lint arm."""
import hashlib
import importlib.util
import io
import json
import os
from pathlib import Path
import re
import shutil
import stat
import sys
import time
import xml.etree.ElementTree as ET

sys.dont_write_bytecode = True
HERE = Path(__file__).absolute().parent
LIMIT = 4 * 1024**2
NET = b"DV_TZ03_LOOPBACK_ONLY"
REPORT = ("app", "build", "reports", "lint-results-debug.xml")
O = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC
# Fixed public stock IDs, verified at Issue.create sites in lint-checks 31.7.3.
# Never interpolate, log, or emit a received ID, even if it matches the syntax.
PUBLIC_IDS = (
    "ContentDescription", "DiscouragedApi", "GradleDeprecated", "HardcodedText",
    "InlinedApi", "MissingPermission", "MissingTranslation", "NewApi", "ObsoleteSdkInt",
    "SetTextI18n", "TypographyDashes", "TypographyEllipsis", "UnusedIds", "UnusedResources",
)
SID = re.compile(r"[A-Za-z][A-Za-z0-9]+", re.ASCII)
SEVERITY_ORDER = ("fatal", "error", "warning", "informational")
CATALOG_REL = ("com.android.tools.lint", "lint-checks", "31.7.3",
               "257aa4a2148c9a6e13057b8a6da228a2645f03bb", "lint-checks-31.7.3.jar")
CATALOG_SHA256 = "6c285320dadd7d590d89030227c766d752bfea1069976ef25d35a0fe15c1a6bf"
CATALOG_BYTES = 6087735


def need(ok):
    if not ok:
        raise ValueError("fixed receipt rejection")


def load(name):
    spec = importlib.util.spec_from_file_location(name, HERE / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def checked_file(p, cap):
    with os.fdopen(os.open(p, O), "rb") as f:
        start = os.fstat(f.fileno())
        need(stat.S_ISREG(start.st_mode) and start.st_nlink == 1 and 0 < start.st_size <= cap)
        data = f.read(cap + 1)
        end = os.fstat(f.fileno())
        need(len(data) == start.st_size and (start.st_mtime_ns, start.st_ctime_ns, start.st_nlink)
             == (end.st_mtime_ns, end.st_ctime_ns, end.st_nlink))
        return data, end


def report_file(root):
    p = Path(root)
    need(p.is_absolute() and p.resolve(strict=True) == p)
    for part in REPORT[:-1]:
        p = p / part
        try:
            need(stat.S_ISDIR(p.lstat().st_mode))
        except FileNotFoundError:
            return None
    return p / REPORT[-1]


def absent(root):
    p = report_file(root)
    if p is not None:
        need(not os.path.lexists(p))


def read_report(root, started, ended):
    p = report_file(root)
    need(p is not None)
    data, info = checked_file(p, LIMIT)
    need(0 < int(started) <= info.st_mtime_ns <= int(ended))
    # Caller sends this pipe only into a new mode-0600 file in the owner's vault.
    sys.stdout.buffer.write(data)


def validate_catalog(rel, digest, size):
    if rel[:3] != CATALOG_REL[:3] or rel[-1] != CATALOG_REL[-1]:
        return False
    need(rel == CATALOG_REL and digest == CATALOG_SHA256 and size == CATALOG_BYTES)
    return True


def public_bins(raw, counts, severity_map):
    # Existing strict counts_from_xml() must validate schema and XML safety first.
    # This second parse reads the same immutable bytes used for counts and digest.
    known = PUBLIC_IDS + ("OTHER",)
    need(len(PUBLIC_IDS) == len(set(PUBLIC_IDS)) and all(SID.fullmatch(x) for x in known))
    by_severity = {s: dict.fromkeys(known, 0) for s in SEVERITY_ORDER}
    for issue in ET.fromstring(raw.decode("utf-8-sig")):
        received = issue.get("id")
        label = "OTHER"
        if isinstance(received, str) and SID.fullmatch(received):
            for allowed in PUBLIC_IDS:
                if received == allowed:
                    label = allowed  # Use only the fixed constant, not an incoming string.
                    break
        severity = severity_map[issue.get("severity")]
        by_severity[severity][label] += 1
    need(all(sum(by_severity[s].values()) == counts[s] for s in SEVERITY_ORDER))
    rendered = ",".join(f"{s}:{rule}:{by_severity[s][rule]}"
                        for s in SEVERITY_ORDER for rule in known if by_severity[s][rule])
    need(len(rendered) <= 2300)
    return rendered or "NONE"


def attest(xml, log, rc):
    rc = int(rc)
    lint = load("verify_lint_receipt")
    history = load("lint_controller")
    raw, st = checked_file(xml, LIMIT)
    need(st.st_uid == os.geteuid() and stat.S_IMODE(st.st_mode) == 0o600)
    trace, logstat = checked_file(log, 64 * 1024**2)
    need(logstat.st_uid == os.geteuid() and stat.S_IMODE(logstat.st_mode) == 0o600)
    lines = trace.splitlines()
    need(trace.startswith(NET + b"\n") and lines.count(NET) == 1)
    history.markers(io.BytesIO(trace), rc)
    footers = [row for row in lines if row.startswith((b"BUILD SUCCESSFUL", b"BUILD FAILED"))]
    token = b"SUCCESSFUL" if rc == 0 else b"FAILED"
    need(len(footers) == 1 and re.fullmatch(rb"BUILD " + token +
         rb" in (?:[0-9]{1,3}m(?: [0-9]{1,2}s)?|[0-9]{1,4}s)", footers[0]))
    failed_tasks = [row for row in lines if row.startswith(b"Execution failed for task ")]
    errors = [row for row in lines if row == b"* What went wrong:"]
    need((not failed_tasks and not errors) if rc == 0 else
         (failed_tasks == [b"Execution failed for task ':app:lintDebug'."] and len(errors) == 1))
    counts, incomplete = lint.counts_from_xml(raw)
    need(not incomplete and (rc == 1) == bool(counts["error"] or counts["fatal"]))
    vector = [counts[k] for k in SEVERITY_ORDER]
    need(all(type(v) is int and 0 <= v <= 10000 for v in vector))
    bins = public_bins(raw, counts, lint.SEVERITY)
    print("PASS" if rc == 0 else "FAIL", *vector, hashlib.sha256(raw).hexdigest(), bins)


PROGRESS = (
    (b"DV_LINT_ANALYZE_OK", "MAIN_ANALYSIS_DONE"),
    (b"DV_LINT_REPORT_BEGIN", "REPORT_STARTED"),
    (b"DV_LINT_REPORT_OK", "REPORT_DONE"),
    (b"DV_LINT_FINAL_BEGIN", "FINAL_STARTED"),
    ((b"DV_LINT_FINAL_OK", b"DV_LINT_FINAL_PRODUCT_ERRORS", b"DV_LINT_FINAL_UNPROVEN_FAILURE"),
     "FINAL_UNATTESTED"),
)


def phase(log):
    # Advisory only. A missing finish marker cannot identify a specific stalled task.
    raw, _ = checked_file(log, 64 * 1024**2)
    state = "UNPROVEN_SETUP"
    if raw.startswith(NET + b"\n") and raw.splitlines().count(NET) == 1:
        state = "OFFLINE_ENTERED"
        markers = [row for row in raw.splitlines() if row.startswith(b"DV_LINT_")]
        for i, marker in enumerate(markers):
            if i >= len(PROGRESS):
                state = "UNRECOGNIZED"
                break
            expected, status = PROGRESS[i]
            if not (marker in expected if isinstance(expected, tuple) else marker == expected):
                state = "UNRECOGNIZED"
                break
            state = status
    print(state)


def valid_store_key(key):
    return re.fullmatch(r"[1-9a-f][0-9a-f]{0,39}", key) is not None


def matches_store_key(key, sha1):
    # Gradle v8.9.0 GroupedAndNamedUniqueFileStore strips leading hex zeros.
    return (valid_store_key(key) and re.fullmatch(r"[0-9a-f]{40}", sha1) is not None
            and key == sha1.lstrip("0"))


def cache_content(stream, expected_size, address):
    need(expected_size > 0 and valid_store_key(address))
    # SHA-1 is used only to validate the Gradle cache address; compare SHA-256.
    store_hash = hashlib.sha1(usedforsecurity=False)
    content_hash = hashlib.sha256()
    read = 0
    while part := stream.read(1024 * 1024):
        read += len(part)
        need(read <= expected_size)
        store_hash.update(part)
        content_hash.update(part)
    need(read == expected_size and matches_store_key(address, store_hash.hexdigest()))
    return content_hash.hexdigest()


def cache_manifest(root):
    root = Path(root)
    need(root.is_absolute() and root.resolve(strict=True) == root and root.is_dir())
    files, size, catalog = 0, 0, 0
    digest = hashlib.sha256()
    def fail(error):
        raise error
    for parent, directories, names in os.walk(root, onerror=fail, followlinks=False):
        at = Path(parent)
        for name in directories:
            need(stat.S_ISDIR((at / name).lstat().st_mode))
        directories.sort()
        for name in sorted(names):
            p = at / name
            rel = p.relative_to(root).parts
            need(len(rel) == 5 and not any(ord(ch) < 32 or ord(ch) == 127 for ch in str(p)))
            need(valid_store_key(rel[3]))
            files += 1
            need(files <= 50000)
            with os.fdopen(os.open(p, O), "rb") as f:
                a = os.fstat(f.fileno())
                need(stat.S_ISREG(a.st_mode) and a.st_nlink == 1 and a.st_size > 0)
                size += a.st_size
                need(size <= 4 * 1024**3)
                h = cache_content(f, a.st_size, rel[3])
                catalog += validate_catalog(rel, h, a.st_size)
                b = os.fstat(f.fileno())
                need((a.st_mtime_ns, a.st_ctime_ns, a.st_size, a.st_nlink)
                     == (b.st_mtime_ns, b.st_ctime_ns, b.st_size, b.st_nlink))
            digest.update(json.dumps([rel, a.st_size, h], ensure_ascii=True,
                                     separators=(",", ":")).encode("ascii") + b"\n")
    need(files > 0 and catalog == 1)
    print(f"{files} {size} {digest.hexdigest()}")


def tool_node(root, path, meta, owner):
    mode = stat.S_IMODE(meta.st_mode)
    need(meta.st_uid == owner and not (mode & 0o7000))
    if stat.S_ISLNK(meta.st_mode):
        target = os.readlink(path)
        need(not os.path.isabs(target) and not any(ord(ch) < 32 or ord(ch) == 127 for ch in target))
        final = path.resolve(strict=True)
        need(final != root and final.is_relative_to(root) and (final.is_dir() or final.is_file()))
        return ["link", target, final.relative_to(root).as_posix()]
    need(not (mode & 0o222))
    if stat.S_ISDIR(meta.st_mode):
        return ["dir", mode]
    need(stat.S_ISREG(meta.st_mode) and meta.st_nlink == 1 and 0 <= meta.st_size <= 512 * 1024**2)
    with os.fdopen(os.open(path, O), "rb") as file:
        a = os.fstat(file.fileno())
        need((a.st_dev, a.st_ino, a.st_uid, a.st_mode, a.st_size, a.st_nlink)
             == (meta.st_dev, meta.st_ino, meta.st_uid, meta.st_mode, meta.st_size, meta.st_nlink))
        digest = hashlib.file_digest(file, "sha256").hexdigest()
        b = os.fstat(file.fileno())
        need((a.st_mtime_ns, a.st_ctime_ns, a.st_size, a.st_nlink)
             == (b.st_mtime_ns, b.st_ctime_ns, b.st_size, b.st_nlink))
    return ["file", mode, meta.st_size, digest]


def tool_inventory(raw_root):
    root = Path(raw_root)
    need(root.is_absolute() and root.resolve(strict=True) == root and root.is_dir())
    need({p.name for p in root.iterdir()} == {"jdk-17", "gradle-8.9", "android-sdk"})
    owner = os.geteuid()
    root_node = tool_node(root, root, root.lstat(), owner)
    digest = hashlib.sha256(json.dumps(root_node, separators=(",", ":")).encode("ascii") + b"\n")
    nodes, size = 0, 0
    def fail(error):
        raise error
    for parent, directories, names in os.walk(root, onerror=fail, followlinks=False):
        at = Path(parent)
        directories.sort()
        for name in sorted(directories + names):
            p = at / name
            key = p.relative_to(root).as_posix()
            need(not any(ord(ch) < 32 or ord(ch) == 127 for ch in key))
            meta = p.lstat()
            nodes += 1
            if stat.S_ISREG(meta.st_mode):
                size += meta.st_size
            need(nodes <= 50000 and size <= 4 * 1024**3)
            row = [key] + tool_node(root, p, meta, owner)
            digest.update(json.dumps(row, ensure_ascii=True,
                                     separators=(",", ":")).encode("ascii") + b"\n")
    need(nodes > 100 and size > 100 * 1024**2)
    print(f"{nodes} {size} {digest.hexdigest()}")


def budget(root, start, cap):
    started = int(start)
    cap = int(cap)
    need(cap in (650, 1120))
    available = [int(x.split()[1]) * 1024 for x in Path("/proc/meminfo").read_text().splitlines()
                 if x.startswith("MemAvailable:")]
    need(len(available) == 1 and available[0] >= 5 * 1024**3)
    v = os.statvfs(root)
    need(v.f_bavail * v.f_frsize >= 10 * 1024**3 and v.f_favail >= 100000)
    need(shutil.disk_usage(root).free >= 10 * 1024**3)
    elapsed = time.monotonic_ns() - started
    need(elapsed >= 0)
    limit = min(cap, 2340 - (elapsed // 10**9) - 210)
    need(limit >= 240)
    print(limit)


def main():
    key, *args = sys.argv[1:]
    operations = {"absent": (1, absent), "copy": (3, read_report), "attest": (3, attest),
                  "cache": (1, cache_manifest), "budget": (3, budget), "phase": (1, phase),
                  "tools": (1, tool_inventory)}
    size, f = operations[key]
    need(len(args) == size)
    f(*args)


if __name__ == "__main__":
    try:
        main()
    except Exception:
        print("tz03_receipt=BLOCKED", file=sys.stderr)
        raise SystemExit(2)
