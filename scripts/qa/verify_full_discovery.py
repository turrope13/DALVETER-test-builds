#!/usr/bin/env python3
r"""Stand-alone comparison of offline Gradle 8.9/JUnit4 *discovery* XML to source.
Not a workflow, test runner or release verdict. Requires an isolated trusted
c4262696-derived controller with the same restricted identity/HTTPS/graph/
no-packaging checks, three integrity checks and no changes to app SHA/tree.
Before discovery move the warm XML + binary to a different directory.
python3 -I verify_full_discovery.py arm "$P0"
In the trusted, unfiltered, offline-network-namespace stage, use one argv array:
  args=(offline :app:testDebugUnitTest --test-dry-run --rerun)
  printf '%s\n' "${args[@]}" > "$P0/discovery.argv"
  "$P0/rungradle" "${args[@]}" >"$P0/discovery.log" 2>&1
Capture the actual exit status (even on failure) in $P0/discovery.exit.
After the walk-back integrity check run:
  python3 -I verify_full_discovery.py verify "$P0"
Provide actual controller outcomes PREP INPUTS NETWORK GRAPH ROBO WARM
PRE_OFFLINE DISCOVERY_STAGE and POST_INTEGRITY (as in the prior controller).
The original controller is NOT itself a full discovery run. argv, timestamps
and stage outcomes are not attestation against a dishonest controller.
Only synthetic tests: python3 -I verify_full_discovery.py selftest
Never publish raw XML, Gradle logs, stdout/stderr or machine paths.
"""
import collections
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
import xml.etree.ElementTree as ET

SHA = "05c0330391ef45344b68a03723e17f6c64519d4b"
TREE = "d68270d317d5017e9fe4df666e783313a97fa1cd"
LOCK = (
    "362c439d87c38b9a7c4a3440695d4e54f7437dae4e4ffa54bb8e3ec65bee553b",
    "dd65d117cf48bc0d7682d3bb9f78bfea561ee1d8c57b0481ebfa29bbfc37bf99",
    "1522256e2acf6870d3918a57c9fe54ec2ddb871e378f28ef1b0cfdf24e9ab02a",
)
STAGES = "PREP INPUTS NETWORK GRAPH ROBO WARM PRE_OFFLINE DISCOVERY_STAGE".split()
ARGV = b"offline\n:app:testDebugUnitTest\n--test-dry-run\n--rerun\n"
MARK = (SHA+"\n"+TREE+"\nfull-junit4-descriptions-only-v1\n").encode()
JROOT = Path("src/app/build/test-results/testDebugUnitTest")
SROOT = Path("src/app/src/test/java")
IDENT = r"[A-Za-z_][A-Za-z_0-9]*"
FQ = IDENT + r"(?:\."+IDENT+r")+"
FLAGS = re.ASCII

class Rejected(ValueError):
    pass

def need(ok, code):
    if not ok:
        raise Rejected(code)

def digest(names):
    return hashlib.sha256(("\n".join(sorted(names))+"\n").encode("utf-8")).hexdigest()

def safe(p):
    need(".." not in p.parts and not any(q.is_symlink() for q in (p,*p.parents)), "UNSAFE_PATH")

def read(p, limit, since=None):
    safe(p)
    with os.fdopen(os.open(p, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW), "rb") as f:
        x = os.fstat(f.fileno())
        need(stat.S_ISREG(x.st_mode) and x.st_nlink == 1 and 0 <= x.st_size <= limit, "UNSAFE_FILE")
        need(since is None or x.st_mtime_ns >= since, "STALE_EVIDENCE")
        b = f.read(limit+1)
        y = os.fstat(f.fileno())
        need(len(b) == x.st_size and (x.st_mtime_ns,x.st_ctime_ns) == (y.st_mtime_ns,y.st_ctime_ns), "CHANGED_FILE")
        return b

def sdk_list(decl):
    hit = re.findall(r"@Config\(([^)]*)\)", decl)
    raw = [m.group(1) for chunk in hit for m in [re.search(r"\bsdk\s*=\s*(\[[^]]+\]|\d+)", chunk)] if m]
    need(len(raw) <= 1, "AMBIGUOUS_SDK")
    if not raw:
        return ()
    ids = tuple(map(int, re.findall(r"\d+",raw[0])))
    need(ids and ids == tuple(sorted(set(ids))) and set(ids) <= {26,27,34,35}, "UNKNOWN_SDK")
    return ids

def source_file(name, s):
    tests = list(re.finditer(r"(?m)^[ \t]*@Test\b", s))
    if not tests:
        return None
    pkg = re.search(r"(?m)^package\s+("+FQ+r")\s*;?", s)
    cls = re.search(r"\bclass\s+"+re.escape(name)+r"\b",s)
    need(pkg and cls and cls.start() < tests[0].start(), "UNKNOWN_SOURCE_CLASS")
    prefix = s[:cls.start()]
    robo = re.search(r"@RunWith\(RobolectricTestRunner(?:::class|\.class)\)",prefix) is not None
    defaults = sdk_list(prefix)
    need(bool(defaults) == robo, "UNKNOWN_RUNNER_CONFIGURATION")
    fq = pkg.group(1)+"."+name
    methods = {}
    for i,test in enumerate(tests):
        between = s[test.end():tests[i+1].start() if i+1<len(tests) else len(s)]
        match = re.search(r"(?:\bfun\s+|\bpublic\s+void\s+)("+IDENT+r")\s*\(",between,FLAGS)
        need(match and match.start()<350 and match.group(1) not in methods, "UNKNOWN_OR_DUPLICATE_SOURCE_METHOD")
        methods[match.group(1)] = sdk_list(between[:match.start()]) or defaults
    return fq,methods

def source_roster(rows):
    byclass,base,expanded,apis = {},set(),set(),collections.Counter()
    robo_classes=robo_methods=0
    for name,s in rows:
        item=source_file(name,s)
        if item is None:
            continue
        fq,methods=item
        need(fq not in byclass, "DUPLICATE_SOURCE_CLASS")
        byclass[fq]=set()
        has_sdk=False
        for method,sdks in methods.items():
            base.add(fq+"#"+method)
            if sdks:
                has_sdk=True
                robo_methods+=1
                apis.update(sdks)
            names=[method+"["+str(n)+"]" for n in sdks[:-1]]+[method]
            byclass[fq].update(names)
            expanded.update(fq+"#"+n for n in names)
        robo_classes+=int(has_sdk)
    need((len(byclass),len(base),len(expanded),robo_classes,robo_methods)==(349,1816,1819,193,1085)
         and apis=={26:4,27:1,34:1080,35:3}, "SOURCE_COUNTS_DRIFT")
    need(any(fq.endswith(".MapsforgeSyntheticRasterTest") for fq in byclass),"MISSING_JAVA_SOURCE")
    need((digest(byclass),digest(base),digest(expanded))==LOCK, "SOURCE_DIGEST_DRIFT")
    return byclass

def sources(where):
    safe(where)
    for folder,dirs,files in os.walk(where,followlinks=False):
        for d in dirs:
            safe(Path(folder,d))
        for f in files:
            p=Path(folder,f)
            if p.suffix in (".kt",".java"):
                yield p.stem,read(p,2*1024*1024).decode("utf-8")

def inspect(fq,data,expected):
    need(len(data)<=2*1024*1024 and b"\x00" not in data and b"<!DOCTYPE" not in data.upper()
         and b"<!ENTITY" not in data.upper(),"UNSAFE_XML")
    root=ET.fromstring(data.decode("utf-8"))
    need(root.tag=="testsuite" and root.get("name")==fq,"SUITE_IDENTITY")
    need(set(root.attrib)<={"name","tests","skipped","failures","errors","timestamp","hostname","time"},"UNKNOWN_SUITE_ATTRIBUTE")
    seen=set()
    meta=set()
    for c in root:
        if c.tag in ("properties","system-out","system-err"):
            need(c.tag not in meta and len(c)==0, "UNKNOWN_SUITE_METADATA")
            meta.add(c.tag)
            continue
        need(c.tag=="testcase","UNKNOWN_SUITE_ELEMENT")
        need(set(c.attrib)<={"name","classname","time"},"UNKNOWN_CASE_ATTRIBUTE")
        name=c.get("name","")
        need(c.get("classname")==fq,"CASE_CLASS_MISMATCH")
        need(name not in ("initializationError","executionError","classMethod"),"RUNNER_INITIALIZATION_ERROR")
        need(name in expected,"UNKNOWN_DESCRIPTION")
        need(name not in seen,"DUPLICATE_DESCRIPTION")
        need(len(c)==1 and c[0].tag=="skipped" and not c[0].attrib and len(c[0])==0
             and not (c[0].text or "").strip() and not (c.text or "").strip()
             and not (c[0].tail or "").strip(), "NOT_DRY_RUN_LEAF")
        seen.add(name)
    need(seen==expected and seen,"MISSING_DESCRIPTION")
    need(all(root.get(k)==str(v) for k,v in {"tests":len(seen),"skipped":len(seen),"failures":0,"errors":0}.items()),
         "SUITE_TOTALS_MISMATCH")
    return seen

def scan(entries,expected):
    # entries are (suite FQCN, XML bytes), from direct regular TEST-*.xml only.
    classes,methods,leaves=set(),set(),set()
    for suite,xml in entries:
        need(suite in expected,"UNKNOWN_SUITE")
        need(suite not in classes,"DUPLICATE_SUITE")
        classes.add(suite)
        for name in inspect(suite,xml,expected[suite]):
            leaves.add(suite+"#"+name)
            methods.add(suite+"#"+re.sub(r"\[(?:26|27|34|35)\]$","",name))
    need(classes==set(expected),"MISSING_XML")
    return classes,methods,leaves

def reports(d,start):
    safe(d)
    need(d.is_dir(),"MISSING_XML")
    for p in d.iterdir():
        safe(p)
        if p.name=="binary" and p.is_dir():
            continue
        m=re.fullmatch(r"TEST-("+FQ+r")\.xml",p.name,FLAGS)
        need(m is not None,"UNKNOWN_REPORT_FILE")
        yield m.group(1),read(p,2*1024*1024,start)

def pinned(p):
    meta=p/"meta.git"
    safe(meta)
    cmd=["/usr/bin/git","--no-optional-locks","--git-dir="+str(meta),"-c","safe.directory="+str(meta),"rev-parse","HEAD","HEAD^{tree}"]
    r=subprocess.run(cmd,stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,check=False,
                     timeout=15,env={"PATH":"/usr/bin:/bin","LC_ALL":"C","GIT_CONFIG_NOSYSTEM":"1",
                     "GIT_CONFIG_GLOBAL":"/dev/null","GIT_ALLOW_PROTOCOL":"","GIT_TERMINAL_PROMPT":"0","GIT_NO_LAZY_FETCH":"1"})
    need(r.returncode==0 and r.stdout==(SHA+"\n"+TREE+"\n").encode(),"WRONG_APP_SHA_OR_TREE")

def arm(p):
    safe(p)
    pinned(p)
    d=p/JROOT
    safe(d)
    need(not d.exists() or (d.is_dir() and not any(d.iterdir())), "STALE_DISCOVERY_DIRECTORY")
    for name in ("discovery.argv","discovery.exit","discovery.started"):
        q=p/name
        safe(q)
        need(not q.exists(),"NOT_FIRST_DISCOVERY_ATTEMPT")
    with (p/"discovery.started").open("xb") as f:
        f.write(MARK)
    return {"state":"ARMED","coverage":"NOT_RUN"}

def verify(p):
    safe(p)
    need(all(os.getenv(k)=="success" for k in STAGES) and os.getenv("POST_INTEGRITY")=="YES","PREREQUISITE_REJECTED")
    pinned(p)
    for name in ("integrity-before-ok","integrity-pre-offline-ok"):
        read(p/name,0)
    stamp=p/"discovery.started"
    need(read(stamp,200)==MARK,"MISSING_ARM")
    t=stamp.stat().st_mtime_ns
    need(read(p/"discovery.argv",200,t)==ARGV,"UNEXPECTED_GRADLE_ARGUMENTS")
    need(read(p/"discovery.exit",8,t) in (b"0",b"0\n"),"DISCOVERY_NONZERO")
    exp=source_roster(sources(p/SROOT))
    groups=scan(reports(p/JROOT,t),exp)
    hashes=tuple(map(digest,groups))
    need(hashes==LOCK,"DISCOVERY_DIGEST_DRIFT")
    return {"state":"DISCOVERY_MATCHES_SOURCE_PREDICTION","app_sha":SHA,"app_tree":TREE,
            "classes":len(groups[0]),"source_methods":len(groups[1]),"descriptions":len(groups[2]),
            "class_method_description_sha256":hashes,"test_result":"NOT_RUN",
            "test_bodies_executed_by_dry_runner":0}

def selftest():
    from xml.sax.saxutils import quoteattr
    x="sample.AlphaTest"; y="sample.BetaTest"
    exp={x:{"one","one[26]"},y:{"two"}}
    def xml(s,names):
        b="".join('<testcase classname='+quoteattr(s)+' name='+quoteattr(n)+'><skipped/></testcase>' for n in names)
        return ('<testsuite name='+quoteattr(s)+' tests="%s" skipped="%s" failures="0" errors="0">'%(len(names),len(names))
                +'<properties/>'+b+'<system-out/><system-err/></testsuite>').encode()
    a=xml(x,["one","one[26]"]); b=xml(y,["two"])
    groups=scan([(y,b),(x,a)],exp)
    need(groups==({x,y},{x+"#one",y+"#two"},{x+"#one",x+"#one[26]",y+"#two"}),"SELFTEST_POSITIVE")
    probes=[
        ([(x,a)],"MISSING_XML"), ([(x,a),(x,a)],"DUPLICATE_SUITE"),
        ([("sample.Other",a)],"UNKNOWN_SUITE"), ([(x,b)],"SUITE_IDENTITY"),
        ([(x,xml(x,["one","one"]))],"DUPLICATE_DESCRIPTION"),
        ([(x,xml(x,["one"]))],"MISSING_DESCRIPTION"),
        ([(x,xml(x,["one","bogus"]))],"UNKNOWN_DESCRIPTION"),
        ([(x,xml(x,["initializationError"]))],"RUNNER_INITIALIZATION_ERROR"),
        ([(x,a.replace(b"<skipped/>",b""))],"NOT_DRY_RUN_LEAF"),
        ([(x,a.replace(b"<skipped/>",b"<failure/>"))],"NOT_DRY_RUN_LEAF"),
        ([(x,a.replace(b"<skipped/>",b"<error/>"))],"NOT_DRY_RUN_LEAF"),
        ([(x,a.replace(b"<skipped/>",b"<other><skipped/></other>"))],"NOT_DRY_RUN_LEAF"),
        ([(x,a.replace(b'<properties/>',b'<properties><testcase/></properties>'))],"UNKNOWN_SUITE_METADATA"),
        ([(x,a.replace(b'skipped="2"',b'skipped="1"'))],"SUITE_TOTALS_MISMATCH"),
        ([(x,a.replace(b'classname="sample.AlphaTest"',b'classname="sample.Wrong"'))],"CASE_CLASS_MISMATCH"),
        ([(x,b"<!DOCTYPE a>"+a)],"UNSAFE_XML"),
        ([(x,a.replace(b"<testcase ",b'<testcase status="passed" '))],"UNKNOWN_CASE_ATTRIBUTE"),
    ]
    for entries,code in probes:
        try: scan(entries,exp)
        except Rejected as e: need(str(e)==code,"WRONG_REJECTION")
        else: raise Rejected("ACCEPTED_INVALID_FIXTURE")
    try:
        verify(Path("/missing-run-root"))
    except (Rejected,OSError):
        pass
    else:
        raise Rejected("ACCEPTED_INCOMPLETE_RUN")
    return {"state":"SYNTHETIC_PARSER_CHECKS_ONLY","positive":1,"negative_xml":len(probes),"negative_incomplete_run":1}

def main(argv):
    if argv==["selftest"]:
        return selftest()
    need(len(argv)==2 and argv[0] in ("arm","verify") and Path(argv[1]).is_absolute(), "USAGE")
    return (arm if argv[0]=="arm" else verify)(Path(argv[1]))

if __name__=="__main__":
    try: result=main(sys.argv[1:])
    except (Rejected,OSError,ET.ParseError,UnicodeError,ValueError,subprocess.TimeoutExpired) as e:
        print(json.dumps({"state":"BLOCKED","reason":str(e) if isinstance(e,Rejected) else type(e).__name__,"test_result":"NOT_RUN"}))
        sys.exit(2)
    print(json.dumps(result,sort_keys=True))
