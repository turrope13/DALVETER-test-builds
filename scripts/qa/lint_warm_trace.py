"""Read the runner's existing private warm log; print only fixed disposition codes."""
import json
import re
import sys
from pathlib import Path

STAGES=tuple(b"BEGIN ARGV_OK LAUNCH NETNS_OK FRONT_OK GRADLE_ATTEMPT SETTINGS_BEGIN SETTINGS_OK GRAPH_BEGIN GRAPH_OK INPUTS_OK GRADLE_ZERO SEAL_OK".split())
PREFIX=b"DV_WARM_STAGE_"
INPUT_PREFIX=b"DV_WARM_INPUT_FAILURE"
INPUT_FAILURE=re.compile(
    rb"DV_WARM_INPUT_FAILURE ([1-9][0-9]{0,2}) (ANALYZE|REPORT|FINAL|PREREQUISITE) "
    rb"(PROVIDER_ORDER|DNS|TLS|CONNECT_OR_TIMEOUT|LOCAL_ACCESS|RESOLUTION|UNCLASSIFIED)")
TASKS=(b":app:lintAnalyzeDebug",b":app:lintReportDebug",b":app:lintDebug")
DRY_ROW=re.compile(rb"(:[A-Za-z0-9_:.-]{1,240}) SKIPPED")
DENIED=re.compile(rb"(?i)(assemble.*|package(?:Debug|Release)(?:AndroidTest)?|bundle(?:Debug|Release)|sign(?:Debug|Release)Bundle|test.*|connected.*|install.*)")
FAMILIES={
    "PROVIDER_ORDER": (b"query the mapped value",b"before task",b"has completed"),
    "HTTP_CONNECT": (b"unable to tunnel through proxy",),
    "AGP_PLUGIN_RESOLUTION": (b"plugin [id: 'com.android.application'",b"was not found"),
    "DEPENDENCY_RESOLUTION": (b"could not resolve all files for configuration",),
    "GRADLE_DAEMON": (b"gradle build daemon disappeared",),
    "SDK_MISSING": (b"failed to find target with hash string",),
}
LIMIT=64*1024*1024
LINE=1024*1024

def classify(stream,code):
    marks=[]
    dry=[]
    hints=set()
    total=0
    input_failure=None

    def summary(reason):
        return {"state":"READY" if reason=="EXACT_DRY_RUN_READY" else "BLOCKED",
                "last_proven":marks[-1].decode("ascii") if marks else "NONE",
                "reason":reason,
                "exit_class":str(code) if code in (0,1,2,124,137) else "OTHER",
                "hints": sorted(hints) if code != 0 else [],
                "input_failure": input_failure if reason=="WARM_EXIT_NONZERO" else None}

    while line:=stream.readline(LINE+1):
        total+=len(line)
        if len(line)>LINE or total>LIMIT or b"\0" in line:
            return summary("TRACE_LIMIT_OR_INVALID_DATA")
        line=line.rstrip(b"\r\n")
        if line.startswith(PREFIX):
            item=line[len(PREFIX):]
            if input_failure is not None or len(marks)>=len(STAGES) or item!=STAGES[len(marks)]:
                return summary("UNEXPECTED_WARM_TRACE")
            marks.append(item)
        elif line.startswith(INPUT_PREFIX):
            match=INPUT_FAILURE.fullmatch(line)
            if (code==0 or not marks or marks[-1]!=b"GRAPH_OK" or
                input_failure is not None or match is None or int(match[1])>512):
                return summary("UNEXPECTED_INPUT_FAILURE")
            input_failure={"ordinal":int(match[1]), "bucket":match[2].decode("ascii"),
                           "family":match[3].decode("ascii")}
        elif row:=DRY_ROW.fullmatch(line):
            p=row[1]
            if (not marks or marks[-1]!=b"INPUTS_OK" or len(dry)>=512 or p in dry):
                return summary("UNEXPECTED_DRY_RUN_ROWS")
            if not p.startswith(b":app:") or DENIED.fullmatch(p.rsplit(b":",1)[1]):
                return summary("FORBIDDEN_DRY_RUN_TASK")
            dry.append(p)
        elif code != 0:
            lowered=line.lower()
            for label,tokens in FAMILIES.items():
                if all(t in lowered for t in tokens):
                    hints.add(label)
    if code != 0:
        return summary("WARM_EXIT_NONZERO")
    if marks!=list(STAGES):
        return summary("INCOMPLETE_WARM_TRACE")
    if tuple(x for x in dry if x in TASKS)!=TASKS:
        return summary("MISSING_OR_WRONG_DRY_RUN_TASKS")
    return summary("EXACT_DRY_RUN_READY")

if __name__=="__main__":
    try:
        log=Path(sys.argv[1])
        code=int(sys.argv[2])
        if not 0<=code<=255:
            raise ValueError()
        with log.open("rb") as f:
            result=classify(f,code)
    except (OSError,ValueError,IndexError):
        result={"state":"BLOCKED","last_proven":"NONE","reason":"TRACE_UNAVAILABLE","hints":[],"input_failure":None}
    print(json.dumps(result,sort_keys=True,separators=(",",":")))
    raise SystemExit(0 if result["state"]=="READY" else 2)
