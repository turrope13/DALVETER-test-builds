#!/usr/bin/env python3
"""Seal only dependency data and produce scoped local compile evidence."""
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import stat
import sys
import zipfile

CACHE_DIRS = {"files-2.1", "metadata-2.106"}
CACHE_STATE = {"modules-2.lock", "gc.properties"}
TASKS = (
    "processDebugResources", "kspDebugKotlin", "compileDebugKotlin",
    "compileDebugJavaWithJavac", "kspDebugUnitTestKotlin", "compileDebugUnitTestKotlin",
)
TARGET = ":app:compileDebugUnitTestKotlin"
GRAPH = "DV_TZ01_EXACT_COMPILE_GRAPH"
NET = "DV_TZ01_OFFLINE_NET_OK"
WARM = ["DV_WARM_STAGE_LAUNCH", "DV_WARM_STAGE_NETNS_OK", "DV_WARM_STAGE_FRONT_OK",
        "DV_WARM_STAGE_GRADLE_ATTEMPT", "repository_config central_mirror=true android_google_maven=true",
        GRAPH]
WARM_END = ["DV_WARM_STAGE_GRADLE_ZERO", "DV_WARM_STAGE_SEAL_OK"]
MAX_FILES, MAX_CACHE, MAX_LOG = 50000, 4 * 1024**3, 32 * 1024**2
RJAR = "intermediates/compile_and_runtime_not_namespaced_r_class_jar/debug/processDebugResources/R.jar"
TEST_CLASS = "tmp/kotlin-classes/debugUnitTest/ru/dikora/app/ui/HomeMyPlansAccessibilityTest.class"

def need(ok):
    if not ok:
        raise ValueError("fixed verification failure")

def checked(path, directory, sealed=False):
    mode = path.lstat()
    need((stat.S_ISDIR(mode.st_mode) if directory else stat.S_ISREG(mode.st_mode)))
    if sealed:
        need(mode.st_uid == os.geteuid() and stat.S_IMODE(mode.st_mode) == (0o555 if directory else 0o444))
    return mode

def errstop(exc):
    raise exc

def cache(root, destination=None):
    sealed = destination is None
    checked(root, True, sealed)
    children = {p.name: p for p in root.iterdir()}
    need(CACHE_DIRS <= children.keys())
    if sealed:
        need(children.keys() == CACHE_DIRS)
    else:
        need(children.keys() <= CACHE_DIRS | CACHE_STATE)
        for name in CACHE_STATE & children.keys():
            checked(children[name], False)
        destination.mkdir(mode=0o755)
    combined = hashlib.sha256()
    n, size = 0, 0
    created = []
    top_counts = {}
    for top in sorted(CACHE_DIRS):
        top_counts[top] = 0
        for parent, directories, files in os.walk(root / top, onerror=errstop, followlinks=False):
            here = Path(parent)
            checked(here, True, sealed)
            for name in sorted(directories):
                checked(here / name, True, sealed)
            directories.sort()
            if destination is not None:
                out = destination / here.relative_to(root)
                out.mkdir(mode=0o755)
                created.append(out)
            for name in sorted(files):
                source = here / name
                rel = source.relative_to(root).as_posix()
                need(not any(ord(c) < 32 or ord(c) == 127 for c in rel) and not name.endswith(".lock"))
                meta = checked(source, False, sealed)
                n += 1
                top_counts[top] += 1
                size += meta.st_size
                need(n <= MAX_FILES and size <= MAX_CACHE)
                fd = os.open(source, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
                digest = hashlib.sha256()
                with os.fdopen(fd, "rb") as stream:
                    opened = os.fstat(stream.fileno())
                    need(stat.S_ISREG(opened.st_mode) and os.path.samestat(meta, opened))
                    if destination is not None:
                        target = destination / rel
                        with target.open("xb") as sink:
                            while chunk := stream.read(1024 * 1024):
                                digest.update(chunk)
                                sink.write(chunk)
                        target.chmod(0o444)
                    else:
                        digest = hashlib.file_digest(stream, "sha256")
                    final = os.fstat(stream.fileno())
                    need((opened.st_size, opened.st_mtime_ns, opened.st_ctime_ns) ==
                         (final.st_size, final.st_mtime_ns, final.st_ctime_ns))
                combined.update(json.dumps([rel,meta.st_size,digest.hexdigest()], ensure_ascii=True,
                                           separators=(",",":")).encode("ascii") + b"\n")
    need(all(top_counts.values()) and size > 0)
    if destination is not None:
        for directory in reversed(created):
            directory.chmod(0o555)
        destination.chmod(0o555)
    print(f"cache_files={n} cache_bytes={size} content_sha256={combined.hexdigest()}")

def log_evidence(path, phase):
    need(phase in ("warm", "offline"))
    meta = checked(path, False)
    need(0 < meta.st_size <= MAX_LOG)
    with path.open("rb") as stream:
        raw = stream.read(MAX_LOG + 1)
    need(len(raw) == meta.st_size and b"\0" not in raw)
    lines = raw.decode("utf-8", "replace").splitlines()
    out = []
    seen = set()
    any_build_success = 0
    for line in lines:
        if line.startswith(("DV_WARM_STAGE_", "DV_TZ01_", "repository_config ")):
            out.append(line)
        if re.fullmatch(r"BUILD SUCCESSFUL in [0-9mh s]+", line):
            any_build_success += 1
            out.append("BUILD_OK")
        if not line.startswith("> Task "):
            continue
        name, _, suffix = line[7:].partition(" ")
        need(not re.search(r"(?i):(test[^:]*|assemble[^:]*|sign[^:]*|package(?:Debug|Release)(?:AndroidTest)?|bundle(?:Debug|Release))$", name))
        short = name.removeprefix(":app:")
        if short in TASKS:
            need(name == ":app:" + short and not suffix and short not in seen)
            seen.add(short)
            if name == TARGET:
                out.append("TARGET_ACTUAL")
    need(seen == set(TASKS) and any_build_success == 1)
    expected = WARM + ["TARGET_ACTUAL", "BUILD_OK"] + WARM_END if phase == "warm" else [
        NET, "repository_config central_mirror=true android_google_maven=true", GRAPH, "TARGET_ACTUAL", "BUILD_OK",
    ]
    need(out == expected)
    print("actual_tasks=" + ",".join(TASKS))

def artifacts(root):
    paths = [root / RJAR, root / TEST_CLASS]
    for path in paths:
        for parent in (path.parent, *path.parent.parents):
            checked(parent, True)
        meta = checked(path, False)
        need(0 < meta.st_size <= 16 * 1024**2)
    jar, test = paths
    with zipfile.ZipFile(jar) as z:
        names = z.namelist()
        need(0 < len(names) <= 8192 and len(names) == len(set(names)) and
             "ru/dikora/app/R.class" in names and z.testzip() is None)
    with test.open("rb") as f:
        need(f.read(4) == bytes.fromhex("cafebabe"))
    with jar.open("rb") as f:
        digest = hashlib.file_digest(f, "sha256").hexdigest()
    print(f"R_jar_bytes={jar.stat().st_size} R_jar_sha256={digest} unit_test_class=FRESH")

def main(argv):
    mode, *args = argv
    if mode == "seal-cache" and len(args) == 2:
        cache(Path(args[0]), Path(args[1]))
    elif mode == "check-cache" and len(args) == 1:
        cache(Path(args[0]))
    elif mode == "log" and len(args) == 2:
        log_evidence(Path(args[0]), args[1])
    elif mode == "artifacts" and len(args) == 1:
        artifacts(Path(args[0]))
    else:
        raise ValueError("arguments")

if __name__ == "__main__":
    try:
        main(sys.argv[1:])
    except (OSError, ValueError, RuntimeError, zipfile.BadZipFile):
        print("tz01_verifier=BLOCKED", file=sys.stderr)
        raise SystemExit(2)
