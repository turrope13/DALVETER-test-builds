"""Fixed preflight and private log attestation for the DALVETER Lint controller."""
from pathlib import Path
import sys
import time

BASE = ("--no-daemon", "--no-build-cache", "--no-configuration-cache",
        "--no-parallel", "--max-workers=1", "--console=plain",
        "-Pkotlin.compiler.execution.strategy=in-process", "-PdalveterNativeAi=false",
        "-Pandroid.builder.sdkDownload=false", "-I", "gradle/verify-no-packaging.init.gradle",
        "-I", "../lint-graph.init.gradle")
EXACT = {"warm": BASE+(":app:dalveterPrepareLintDebug",), "runtime": ("--offline",)+BASE+(":app:lintDebug",)}

class Stop(ValueError):
    pass

def need(ok):
    if not ok:
        raise Stop("LINT_CONTROLLER_REJECTED")

def audit_argv(mode, data):
    need(mode in EXACT and data == "\n".join(EXACT[mode])+"\n")

def markers(stream, code):
    need(type(code) is int and code in (0,1))
    expected = [b"DV_LINT_ANALYZE_OK", b"DV_LINT_REPORT_BEGIN", b"DV_LINT_REPORT_OK",
                b"DV_LINT_FINAL_BEGIN", b"DV_LINT_FINAL_OK" if code==0 else b"DV_LINT_FINAL_PRODUCT_ERRORS"]
    selected=[]
    total=0
    while line:=stream.readline(1024*1024+1):
        total+=len(line)
        need(total<=64*1024*1024 and len(line)<=1024*1024)
        l=line.rstrip(b"\r\n")
        if l.startswith(b"DV_LINT_"):
            selected.append(l)
            need(len(selected)<=len(expected))
    need(selected==expected)

def resources(stats, memory, remaining):
    gib=1024**3
    need(len(stats)==2 and all(free>=10*gib and inos>=100000 for free,inos in stats))
    need(memory>=5*gib and 510<=remaining<=3300)
    return int(remaining-270)

def allowance(root):
    import os
    stats=[]
    for p in (root,Path("/home")):
        s=os.statvfs(p)
        stats.append((s.f_bavail*s.f_frsize,s.f_favail))
    mem=[int(l.split()[1])*1024 for l in Path("/proc/meminfo").read_text().splitlines() if l.startswith("MemAvailable:")]
    need(len(mem)==1)
    elapsed=time.monotonic()-float((root/"job.start").read_text())
    need(0<=elapsed<=3300)
    return resources(stats,mem[0],3300-elapsed)

def cmd(args):
    op,root= args[0],Path(args[1])
    if op in ("check-warm","check-runtime","attest"):
        mode="warm" if op=="check-warm" else "runtime"
        audit_argv(mode,(root/(mode+".argv")).read_bytes().decode("ascii"))
        if op=="attest":
            code=(root/"lint.exit").read_bytes()
            need(code in (b"0\n",b"1\n"))
            with (root/"lint.runtime.log").open("rb") as f:
                markers(f,int(code))
    elif op=="budget":
        print(allowance(root))
    else:
        raise Stop("LINT_CONTROLLER_REJECTED")

if __name__ == "__main__":
    try:
        cmd(sys.argv[1:])
    except Exception:
        sys.exit("lint_controller=BLOCKED")
