"""Controller-owned implementation. No arbitrary diagnostic output."""
import json
import os
from pathlib import Path
import stat
import sys
import time

SHA = "05c0330391ef45344b68a03723e17f6c64519d4b"
TREE = "d68270d317d5017e9fe4df666e783313a97fa1cd"
GATES = ("PREP","INPUTS","NETWORK","GRAPH","SDK_BODIES","WARM","PRE_RUNTIME","POST_RUNTIME")
ARGV = "--offline --no-daemon --no-build-cache --no-configuration-cache --no-parallel --max-workers=1 --console=plain -Pkotlin.compiler.execution.strategy=in-process -PdalveterNativeAi=false -Pandroid.builder.sdkDownload=false -I gradle/verify-no-packaging.init.gradle -I ../runtime-serial.init.gradle :app:testDebugUnitTest --rerun".split()

class Stop(ValueError):
    pass

def need(ok):
    if not ok:
        raise Stop("CONTROLLER_GATE_REJECTED")

def check_resources(stage, stats, memory, remaining):
    need(stage in ("warm","runtime"))
    gib = 1024**3
    for free, inodes in stats:
        need(free >= (10 if stage=="warm" else 5)*gib and inodes >= (100000 if stage=="warm" else 50000))
    need(len(stats)==2 and memory >= (5 if stage=="runtime" else 2)*gib)
    # Leave four minutes for verification plus 30s for command/timeout overhead.
    need(remaining >= (15 if stage=="warm" else 4)*60 + 270)
    return int(remaining - 270)

def resource(root, stage):
    stats = []
    # mapjvm home is private; stat the filesystem via its parent (prepared home
    # must not be a separate mount). GNU stat checks the real directories as root in prepare.
    for p in (root, Path("/home")):
        s = os.statvfs(p)
        stats.append((s.f_bavail*s.f_frsize,s.f_favail))
    mem = [int(l.split()[1])*1024 for l in Path("/proc/meminfo").read_text().splitlines() if l.startswith("MemAvailable:")]
    need(len(mem)==1)
    elapsed=time.monotonic()-float((root/"job.start").read_text())
    need(0<=elapsed<=3300)
    return check_resources(stage,stats,mem[0],3300-elapsed)

def scan_markers(stream, code):
    expected=[b"DV_RUNTIME_V1_BEGIN",b"DV_RUNTIME_V1_END_OK" if code==0 else b"DV_RUNTIME_V1_END_FAILED"]
    seen=[]
    count=0
    while True:
        line=stream.readline(1024*1024+1)
        if not line: break
        count+=len(line)
        need(len(line)<=1024*1024 and count<=64*1024*1024)
        l=line.rstrip(b"\r\n")
        if l.startswith(b"DV_RUNTIME_V1_"):
            seen.append(l)
            need(len(seen)<=2)
    need(code in (0,1) and seen==expected)

def manifest(gates, argv, code):
    need(set(gates)==set(GATES) and all(v=="success" for v in gates.values()))
    need(argv==ARGV and type(code) is int and code in (0,1))
    return dict(schema="dalveter-exact-full-junit-runtime-v1", app_sha=SHA, app_tree=TREE,
                argv=argv, gates=gates, gradle_exit=code, task="EXECUTED")

def publish(root):
    code=(root/"runtime.exit").read_bytes()
    need(code in (b"0\n",b"1\n"))
    code=int(code)
    argv=(root/"runtime.argv").read_text("ascii").splitlines()
    with (root/"runtime.log").open("rb") as f:
        scan_markers(f,code)
    data=manifest({k:os.environ.get(k) for k in GATES},argv,code)
    # Protected directory, never overwrite a prior result. link+unlink
    # publishes a complete file exclusively, ending with st_nlink == 1.
    tmp=root/"runtime.result.tmp"
    with tmp.open("xb") as f:
        f.write((json.dumps(data,sort_keys=True)+"\n").encode())
    os.link(tmp,root/"runtime.result.json",follow_symlinks=False)
    tmp.unlink()

if __name__=="__main__":
    try:
        root=Path(sys.argv[2])
        if sys.argv[1]=="publish":
            publish(root)
        elif sys.argv[1] in ("warm","runtime"):
            print(resource(root,sys.argv[1]))
        else:
            raise Stop("BAD_STAGE")
    except Exception:
        sys.exit("runtime_controller=BLOCKED")
