"""Sanitize the private prerequisite run. A warm receipt is never an offline Lint result."""
import json
import re
import sys
from pathlib import Path

STAGES=tuple(b"BEGIN ARGV_OK LAUNCH NETNS_OK FRONT_OK GRADLE_ATTEMPT SETTINGS_BEGIN SETTINGS_OK GRAPH_BEGIN GRAPH_OK PRODUCERS_OK INPUTS_OK GRADLE_ZERO SEAL_OK".split())
PREFIX=b"DV_WARM_STAGE_"
PREP=b":app:dalveterPrepareLintDebug"
ROW=re.compile(rb"> Task (:[A-Za-z0-9_:.-]{1,240})(?: (UP-TO-DATE|NO-SOURCE|SKIPPED|FROM-CACHE|FAILED))?")
DRY=re.compile(rb":[A-Za-z0-9_:.-]+ SKIPPED")
DENIED=re.compile(rb"(?i)(lint.*|assemble.*|package(?:Debug|Release)(?:AndroidTest)?|bundle(?:Debug|Release)|sign(?:Debug|Release)Bundle|test.*|connected.*|install.*)")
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
    hints=set()
    total=0
    prep=0
    producer_rows=set()

    def summary(reason):
        return {"state":"READY" if reason=="EXACT_PREREQUISITES_READY" else "BLOCKED",
                "last_proven":marks[-1].decode("ascii") if marks else "NONE",
                "reason":reason,
                "exit_class":str(code) if code in (0,1,2,124,137) else "OTHER",
                "hints": sorted(hints) if code != 0 else []}

    while line:=stream.readline(LINE+1):
        total+=len(line)
        if len(line)>LINE or total>LIMIT or b"\0" in line:
            return summary("TRACE_LIMIT_OR_INVALID_DATA")
        line=line.rstrip(b"\r\n")
        if line.startswith(PREFIX):
            item=line[len(PREFIX):]
            if len(marks)>=len(STAGES) or item!=STAGES[len(marks)]:
                return summary("UNEXPECTED_WARM_TRACE")
            marks.append(item)
        elif line.startswith((b"DV_WARM_",b"DV_LINT_")) or DRY.fullmatch(line):
            return summary("UNEXPECTED_WARM_TRACE")
        elif line.startswith(b"> Task "):
            hit=ROW.fullmatch(line)
            if hit is None or b"GRAPH_OK" not in marks or b"GRADLE_ZERO" in marks:
                return summary("UNEXPECTED_TASK_ROW")
            path, status=hit.groups()
            if not path.startswith(b":app:") or DENIED.fullmatch(path.rsplit(b":",1)[1]):
                return summary("FORBIDDEN_WARM_TASK")
            if path==PREP:
                if status is not None or prep:
                    return summary("PREPARATION_DID_NOT_EXECUTE")
                prep+=1
            elif status is None:
                producer_rows.add(path)
                if len(producer_rows)>511:
                    return summary("UNEXPECTED_TASK_ROW")
        elif code != 0:
            lowered=line.lower()
            for label,tokens in FAMILIES.items():
                if all(t in lowered for t in tokens):
                    hints.add(label)
    if code != 0:
        return summary("WARM_EXIT_NONZERO")
    if marks!=list(STAGES):
        return summary("INCOMPLETE_WARM_TRACE")
    if not producer_rows or prep!=1:
        return summary("MISSING_EXECUTED_TASK_ROWS")
    return summary("EXACT_PREREQUISITES_READY")
if __name__=="__main__":
    try:
        log=Path(sys.argv[1])
        code=int(sys.argv[2])
        if not 0<=code<=255:
            raise ValueError()
        with log.open("rb") as f:
            result=classify(f,code)
    except (OSError,ValueError,IndexError):
        result={"state":"BLOCKED","last_proven":"NONE","reason":"TRACE_UNAVAILABLE","hints":[]}
    print(json.dumps(result,sort_keys=True,separators=(",",":")))
    raise SystemExit(0 if result["state"]=="READY" else 2)
