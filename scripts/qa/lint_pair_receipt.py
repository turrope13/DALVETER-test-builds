#!/usr/bin/env python3
"""Private receipt verification for the fixed, two-arm Lint fallback."""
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

sys.dont_write_bytecode = True
HERE = Path(__file__).absolute().parent
LIMIT = 4 * 1024**2  # Audited comparator contract, not the old single-arm cap.
NET = b"DV_TZ03_LOOPBACK_ONLY"
REPORT = ("app", "build", "reports", "lint-results-debug.xml")
O = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC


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


def attest(xml, log, rc):
    rc = int(rc)
    lint = load("verify_lint_receipt")
    history = load("lint_controller")
    raw, st = checked_file(xml, LIMIT)
    need(st.st_uid == os.geteuid() and stat.S_IMODE(st.st_mode) == 0o600)
    trace, _ = checked_file(log, 64 * 1024**2)
    need(trace.startswith(NET + b"\n") and trace.splitlines().count(NET) == 1)
    history.markers(io.BytesIO(trace), rc)
    counts, incomplete = lint.counts_from_xml(raw)
    need(not incomplete and (rc == 1) == bool(counts["error"] or counts["fatal"]))
    print(hashlib.sha256(raw).hexdigest())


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
    files, size = 0, 0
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
                b = os.fstat(f.fileno())
                need((a.st_mtime_ns, a.st_ctime_ns, a.st_size, a.st_nlink)
                     == (b.st_mtime_ns, b.st_ctime_ns, b.st_size, b.st_nlink))
            digest.update(json.dumps([rel, a.st_size, h], ensure_ascii=True,
                                     separators=(",", ":")).encode("ascii") + b"\n")
    need(files > 0)
    print(f"{files} {size} {digest.hexdigest()}")


def budget(root, start, cap):
    started = int(start)
    cap = int(cap)
    need(cap in (650, 710))
    available = [int(x.split()[1]) * 1024 for x in Path("/proc/meminfo").read_text().splitlines()
                 if x.startswith("MemAvailable:")]
    need(len(available) == 1 and available[0] >= 5 * 1024**3)
    v = os.statvfs(root)
    need(v.f_bavail * v.f_frsize >= 10 * 1024**3 and v.f_favail >= 100000)
    need(shutil.disk_usage(root).free >= 10 * 1024**3)
    elapsed = time.monotonic_ns() - started
    need(elapsed >= 0)
    limit = min(cap, 3300 - (elapsed // 10**9) - 270)
    need(limit >= 240)
    print(limit)


def compare_args(path, rc):
    raw, _ = checked_file(path, 8192)
    rc = int(rc)
    payload = json.loads(raw)
    need(isinstance(payload, dict) and len(raw.splitlines()) == 1)
    state = payload.get("state")
    need((state, rc) in (("NO_NEW_COMPARABLE", 0), ("REVIEW_REQUIRED", 1), ("BLOCKING_FINDINGS", 1)))
    need(set(payload) == {"schema", "state", "groups"} and payload["schema"] == "dalveter_lint_delta_v1")
    groups = payload["groups"]
    need(type(groups) is dict and set(groups) == {"Fatal", "Error", "Warning", "Information"})
    keys = {"baseline_total", "current_total", "retained", "removed", "added",
            "baseline_unresolved", "current_unresolved"}
    for row in groups.values():
        need(type(row) is dict and set(row) == keys and
             all(type(n) is int and 0 <= n <= 10000 for n in row.values()))
        need(row["baseline_total"] == row["retained"] + row["removed"] + row["baseline_unresolved"] and
             row["current_total"] == row["retained"] + row["added"] + row["current_unresolved"])
    print(json.dumps(payload, sort_keys=True, separators=(",", ":")))


SELECTED_LIMIT = 8 * 1024**2
SELECTED_SCHEMA = "agp-public-variant-configurations-v1"
SCOPES = {f"{part}:{kind}" for part in ("debug", "debugAndroidTest", "debugUnitTest")
          for kind in ("compile", "runtime")}
STATES = {"PARTIAL_UNOBSERVED_SCOPE", "PARTIAL_UNSUPPORTED_SELECTION",
          "PARTIAL_MISSING_WITNESS", "PARTIAL_SELECTED_DECLARED_CLASSPATHS"}


def selected_shape(raw):
    need(raw.endswith(b"\n") and b"\n" not in raw[:-1])
    def unique(pairs):
        values = dict(pairs)
        need(len(values) == len(pairs))
        return values
    doc = json.loads(raw, object_pairs_hook=unique)
    need(type(doc) is dict and doc.get("schema") == SELECTED_SCHEMA and doc.get("status") in STATES)
    if doc["status"] != "PARTIAL_SELECTED_DECLARED_CLASSPATHS":
        need(set(doc) == {"schema", "status"})
        return doc["status"]
    need(set(doc) == {"schema", "status", "configurations"} and type(doc["configurations"]) is dict and
         set(doc["configurations"]) == SCOPES)
    for graph in doc["configurations"].values():
        need(type(graph) is dict and set(graph) == {"request_attrs", "root_edges", "graph", "artifacts"})
        for kind, rows in graph.items():
            need(type(rows) is list and 0 < len(rows) <= 16384 and
                 all(type(row) is str and 0 < len(row) <= 1024**2 for row in rows))
            need(rows == sorted(set(rows)))
            for row in rows:
                value = json.loads(row)
                need(type(value) is list)
                if kind == "artifacts":
                    need(len(value) == 4 and type(value[0]) is list and type(value[1]) is list and
                         type(value[2]) is str and 0 < len(value[2]) <= 512 and
                         "/" not in value[2] and "\\" not in value[2])
                    if value[0] == ["project-output", ":app"]:
                        need(value[3] == "logical")
                    else:
                        need(len(value[0]) == 4 and value[0][0] == "module" and
                             type(value[3]) is str and re.fullmatch(r"[0-9a-f]{64}", value[3]))
    return doc["status"]


def selected_copy(path, started, ended):
    # Only publishes the bytes into a runner-owned private redirection.
    failure = (json.dumps({"schema": SELECTED_SCHEMA, "status": "PARTIAL_MISSING_WITNESS"}) + "\n").encode()
    try:
        p = Path(path)
        need(p.is_absolute() and p.parent.resolve(strict=True) == p.parent)
        raw, st = checked_file(p, SELECTED_LIMIT)
        need(stat.S_IMODE(st.st_mode) == 0o600 and 0 < int(started) <= st.st_mtime_ns <= int(ended))
        selected_shape(raw)
    except (OSError, ValueError, UnicodeError, RecursionError):
        raw = failure
    sys.stdout.buffer.write(raw)


def selected_pair(baseline, current):
    a, _ = checked_file(baseline, SELECTED_LIMIT)
    b, _ = checked_file(current, SELECTED_LIMIT)
    s, t = selected_shape(a), selected_shape(b)
    if s == t == "PARTIAL_SELECTED_DECLARED_CLASSPATHS":
        print("DECLARED_SELECTION_EQUAL" if a == b else "DECLARED_SELECTION_DIFFERENT")
    else:
        print("DECLARED_SELECTION_INCOMPLETE")


WORKER_SCHEMA = "agp-8.7.3-lint-engine-inputs-v1"
WORKER_LIMIT = 512 * 1024
WORKER_TASKS = {":app:lintAnalyzeDebug", ":app:lintAnalyzeDebugAndroidTest",
                ":app:lintAnalyzeDebugUnitTest", ":app:lintReportDebug"}
ENGINE_OBSERVED = "ENGINE_ORDERED_INPUTS_OBSERVED"
ENGINE_INCOMPLETE = "ENGINE_ORDERED_INPUTS_INCOMPLETE"


def worker_shape(raw):
    need(raw.endswith(b"\n") and b"\n" not in raw[:-1])

    def unique(pairs):
        values = dict(pairs)
        need(len(values) == len(pairs))
        return values

    def token(value):
        return type(value) is str and re.fullmatch(r"[A-Za-z0-9_.+:-]{1,256}", value) is not None

    def digest(value):
        return type(value) is str and re.fullmatch(r"[0-9a-f]{64}", value) is not None

    def module(value):
        return type(value) is list and len(value) == 3 and all(token(x) for x in value)

    document = json.loads(raw, object_pairs_hook=unique)
    need(type(document) is dict and document.get("schema") == WORKER_SCHEMA)
    if document.get("status") == ENGINE_INCOMPLETE:
        need(set(document) == {"schema", "status"})
        return None
    need(document.get("status") == ENGINE_OBSERVED and set(document) == {"schema", "status", "tasks"})
    tasks = document["tasks"]
    need(type(tasks) is dict and set(tasks) == WORKER_TASKS)
    for task in tasks.values():
        need(type(task) is dict and set(task) == {"agp_code", "version", "in_process", "heap", "classpath"})
        code, heap, vector = task["agp_code"], task["heap"], task["classpath"]
        need(type(code) is dict and set(code) == {"origin", "sha256"} and
             code["origin"] in ("raw", "instrumented") and digest(code["sha256"]))
        if code["origin"] == "raw":
            need(code["sha256"] == "abb4f9e92c9838bd9989ba05968ec892189e16e23f42adba2e063843da04070d")
        need(task["version"] == "31.7.3" and type(task["in_process"]) is bool and
             (heap is None or (type(heap) is str and re.fullmatch(r"[1-9][0-9]{0,8}[kKmMgG]?", heap))))
        need(type(vector) is list and 0 < len(vector) <= 256)
        seen = set()
        root = 0
        for item in vector:
            need(type(item) is dict and set(item) == {"module", "artifact", "sha256", "variant_owner", "variant_attrs"})
            need(module(item["module"]) and module(item["variant_owner"]) and
                 token(item["artifact"]) and digest(item["sha256"]))
            attrs = item["variant_attrs"]
            need(type(attrs) is dict and len(attrs) <= 64)
            for name, binding in attrs.items():
                need(token(name) and type(binding) is list and len(binding) == 2 and token(binding[0]))
                value = binding[1]
                need(type(value) is list and len(value) == 2 and
                     ((value[0] == "primitive" and type(value[1]) in (bool, int)) or
                      (value[0] in ("named", "enum", "string") and token(value[1]))))
            key = tuple(item["module"] + [item["artifact"]])
            need(key not in seen)
            seen.add(key)
            root += item["module"] == ["com.android.tools.lint", "lint-gradle", "31.7.3"]
        need(root == 1)
    first = tasks[min(tasks)]
    need(all(task == first for task in tasks.values()))
    return tasks


def worker_copy(path, started, ended):
    missing = (json.dumps({"schema": WORKER_SCHEMA, "status": ENGINE_INCOMPLETE}) + "\n").encode()
    try:
        p = Path(path)
        need(p.is_absolute() and p.parent.resolve(strict=True) == p.parent)
        raw, st = checked_file(p, WORKER_LIMIT)
        need(stat.S_IMODE(st.st_mode) == 0o600 and 0 < int(started) <= st.st_mtime_ns <= int(ended))
        worker_shape(raw)
    except (OSError, ValueError, UnicodeError, RecursionError):
        raw = missing
    # Called only into a fresh mode-0600 file in the runner-owned vault.
    sys.stdout.buffer.write(raw)


def worker_pair(baseline, current):
    a, _ = checked_file(baseline, WORKER_LIMIT)
    b, _ = checked_file(current, WORKER_LIMIT)
    x, y = worker_shape(a), worker_shape(b)
    if x is None or y is None:
        print("ENGINE_ORDERED_INCOMPLETE")
    else:
        print("ENGINE_ORDERED_EQUAL" if x == y else "ENGINE_ORDERED_DIFFERENT")


def main():
    op, *args = sys.argv[1:]
    operations = {"absent": (1, absent), "copy": (3, read_report), "attest": (3, attest),
                  "cache": (1, cache_manifest), "budget": (3, budget), "safe-compare": (2, compare_args),
                  "selected-copy": (3, selected_copy), "selected-pair": (2, selected_pair),
                  "worker-copy": (3, worker_copy), "worker-pair": (2, worker_pair)}
    size, f = operations[op]
    need(len(args) == size)
    f(*args)


if __name__ == "__main__":
    try:
        main()
    except Exception:
        print("tz03_receipt=BLOCKED", file=sys.stderr)
        raise SystemExit(2)
