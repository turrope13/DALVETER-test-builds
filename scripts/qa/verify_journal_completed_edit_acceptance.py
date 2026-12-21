import hashlib, json, os, pathlib, re, stat, sys, xml.etree.ElementTree as ET
from collections import Counter

SUITE = "ru.dikora.app.ui.JournalCompletedEditUiTest"
PRIMARY = "changedStartAfterEndShowsInlineErrorAndAllowsSavingAtEnd"
LEGACY = "legacyInvertedIntervalAllowsSavingNoteWithoutChangingStart"
SUITES = {SUITE: (PRIMARY, LEGACY)}
PHASE_TYPE = SUITE + "$PhaseWitness"
GUARD_RED = "SAVE_ENABLED_AFTER_INVALID_START_ACCEPTED"
# Exact throw in the pinned app SHA's JournalCompletedEditUiTest.kt.
GUARD_RED_THROW_LINE = 161
COMMON_PHASES = (
    "FIXTURE_SETUP","FIXTURE_SEED","FIXTURE_READ","FIXTURE_VALUES","SCREEN_MOUNT",
    "EDIT_DISCOVERY","EDIT_OPEN","EDIT_TITLE","INITIAL_START_LABEL","FIXTURE_END","FIXTURE_INTERVAL",
    "INITIAL_SAVE","NOTE_INPUT","SAVE_CLICK","SAVE_RETURN","SAVED_NOTE_VISIBLE",
    "PERSISTED_ROW","PERSISTED_NOTE","PERSISTED_START","PERSISTED_END",
)
WITNESS_CODES = {
    PRIMARY: {
        PHASE_TYPE: COMMON_PHASES + (
            "INVALID_SEMANTICS_READ","INVALID_REASON","INVALID_DRAFT",
            "INVALID_DATE_FORMAT","INVALID_DATE_OPEN","INVALID_DATE_DAY","INVALID_DATE_CONFIRM","INVALID_DATE_LABEL",
            "EQUALITY_DATE_FORMAT","EQUALITY_DATE_OPEN","EQUALITY_DATE_DAY","EQUALITY_DATE_CONFIRM","EQUALITY_DATE_LABEL",
            "EQUALITY_REASON","EQUALITY_SAVE","EQUALITY_DRAFT",
        ),
        SUITE + "$SaveEnabledAfterInvalidStartAccepted": (GUARD_RED,),
        "java.lang.AssertionError": (
            "INVALID_START_NOT_CONFIRMED","SAVE_NOT_FOUND","SAVE_AMBIGUOUS","SAVE_ACTION_NOT_CONFIRMED",
        ),
    },
    LEGACY: {PHASE_TYPE: COMMON_PHASES + ("LEGACY_REASON","LEGACY_START","LEGACY_SAVE")},
}

def journal_phase(case, failure, direct_guard_throw):
    if failure.tag != "failure" or set(failure.attrib) != {"message","type"} or len(failure):
        return None
    for kind, codes in WITNESS_CODES.get(case, {}).items():
        if failure.get("type") == kind:
            phase = next((code for code in codes
                          if failure.get("message") == kind + ": JOURNAL_COMPLETED_EDIT:" + code), None)
            return None if phase == GUARD_RED and not direct_guard_throw else phase
    return None


# Classification describes the exact XML marker and first test-owned top-level
# stack frame, not the origin of a defect or the order of lifecycle events.
# Keys below are comparisons only; only fixed right-hand literals may be emitted.
DIRECT_TYPES = {
    "androidx.test.espresso.AppNotIdleException": "ESPRESSO_APP_NOT_IDLE",
    "androidx.test.espresso.IdlingResourceTimeoutException": "ESPRESSO_RESOURCE_TIMEOUT",
    "androidx.compose.ui.test.junit4.android.ComposeNotIdleException": "COMPOSE_NOT_IDLE",
    "androidx.compose.ui.test.ComposeTimeoutException": "COMPOSE_TIMEOUT",
    "kotlinx.coroutines.test.UncompletedCoroutinesError": "COROUTINES_UNCOMPLETED",
    "kotlinx.coroutines.TimeoutCancellationException": "COROUTINE_TIMEOUT",
    "org.junit.runners.model.TestTimedOutException": "JUNIT_TIMEOUT",
    "java.util.concurrent.TimeoutException": "JVM_TIMEOUT",
    **dict.fromkeys(("java.lang.LinkageError","java.lang.NoClassDefFoundError",
                     "java.lang.NoSuchMethodError","java.lang.NoSuchFieldError",
                     "java.lang.AbstractMethodError","java.lang.IncompatibleClassChangeError",
                     "java.lang.UnsatisfiedLinkError","java.lang.ExceptionInInitializerError",
                     "java.lang.VerifyError","java.lang.UnsupportedClassVersionError"), "JVM_LINKAGE"),
}
# Exact test blob 1b335f47, unchanged from 3c219992 in this candidate. Do not infer a body from a
# missing frame. Reflection, inline/SMAP and coroutine frames may be absent.
PINNED_FRAME = re.compile(re.escape(SUITE) +
    r"\.([A-Za-z0-9_$<>]+)\(JournalCompletedEditUiTest\.kt:([1-9][0-9]{0,3})\)")
OWNED_FRAME_PREFIX = re.compile(r"(?:[A-Za-z0-9_$.@-]*/){0,2}" +
    re.escape(SUITE) + r"[.$]")
OWN_SITES = {
    "<init>": ((42,56,"TEST_CONSTRUCTION_FRAME"),),
    "closeDb": ((58,58,"DB_CLEANUP_FRAME"),),
    PRIMARY: ((60,84,"PRIMARY_BODY_FRAME"),),
    LEGACY: ((86,101,"LEGACY_BODY_FRAME"),),
    "assertSaveDisabledAfterInvalidStartAccepted": ((137,163,"SAVE_CHECK_FRAME"),),
    "pickStartDate": ((175,193,"DATE_HELPER_FRAME"),),
    "saveAndSeeNote": ((195,205,"SAVE_HELPER_FRAME"),),
    "openCompletedEdit": ((207,244,"FIXTURE_FRAME"),(245,254,"MOUNT_FRAME"),
                          (255,261,"EDIT_ENTRY_FRAME")),
}
OTHER_FRAME = re.compile(
    r"(?:[A-Za-z0-9_$.@-]+/){0,2}[A-Za-z0-9_$]+(?:\.[A-Za-z0-9_$<>]+)+"
    r"\((?:[A-Za-z0-9_$.-]+(?::[0-9]{1,6})?|Native Method|Unknown Source)\)")
def direct_context(case, marker):
    unknown = {"class":"UNKNOWN","frame":"UNKNOWN"}
    if (case not in SUITES[SUITE] or marker.tag not in ("failure","error")
            or set(marker.attrib) != {"message","type"} or len(marker)):
        return unknown, False
    typ, msg = marker.get("type"), marker.get("message")
    if (len(typ) > 256 or not re.fullmatch(r"[A-Za-z_$][A-Za-z0-9_$]*(?:\.[A-Za-z_$][A-Za-z0-9_$]*)+", typ)
            or not (msg == typ or msg.startswith(typ + ": "))):
        return unknown, False
    result = {"class":DIRECT_TYPES.get(typ, "UNKNOWN"),"frame":"UNKNOWN"}
    body = marker.text or ""
    # No splitting, normalization or search across opaque diagnostic text.
    # Single matching header; reject ambiguous multiline headers. At most
    # 64 consecutive ASCII frames, 512 chars per line and <64 KiB inspected.
    if (len(msg) > 512 or "\r" in msg or "\n" in msg or
            not body.startswith(msg + "\n")):
        return result, False
    pos = len(msg) + 1
    for depth in range(64):
        end = body.find("\n", pos, pos + 513)
        if end < 0:
            end = len(body)
        if end <= pos or end - pos > 512:
            break
        line = body[pos:end]
        pos = end + 1
        if not line.isascii():
            break
        # Both Caused by and Suppressed terminate here, as do an ellipsis,
        # multiline messages, scheduler/debug annotations, or malformed frames.
        prefix = next((p for p in ("\tat ","    at ") if line.startswith(p)), None)
        if prefix is None:
            break
        frame = line[len(prefix):].removeprefix("app//")
        own = PINNED_FRAME.fullmatch(frame)
        if own:
            method, number = own.group(1), int(own.group(2))
            if ((method in (PRIMARY, LEGACY) and method != case) or
                    (method in ("pickStartDate","assertSaveDisabledAfterInvalidStartAccepted") and case != PRIMARY)):
                break
            for low, high, code in OWN_SITES.get(method, ()):
                if low <= number <= high:
                    result["frame"] = code
                    # The red phase needs the direct throw site, not a matching caller.
                    return result, (
                        depth == 0 and code == "SAVE_CHECK_FRAME" and number == GUARD_RED_THROW_LINE
                    )
            # A real but unmapped position (for example an inline SMAP line)
            # is UNKNOWN. A later caller cannot speak for this first own frame.
            break
        if OWNED_FRAME_PREFIX.match(frame) or not OTHER_FRAME.fullmatch(frame):
            break
    return result, False

STAGES = {
    "PREP":"source_and_runner","INPUTS":"verified_gradle_distribution",
    "NETWORK":"allowlist_setup","GRAPH":"graph","ROBO":"verified_robolectric_sdks",
    "WARM":"dependency_warm","PRE_OFFLINE":"integrity_pre_offline",
}
LIMIT = 4 * 1024 * 1024
PRIMARY_PASS_MARKER = b"EXACT_FRESH_PRIMARY_PASS\n"

def inspect(directory, started, suite, cases):
    filename = "TEST-" + suite + ".xml"
    if any(p.is_symlink() for p in (directory, *directory.parents)):
        return "UNSAFE_PATH", {}, None, {}
    if not directory.is_dir():
        return "MISSING", {}, None, {}
    report = directory / filename
    try:
        fd = os.open(report, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(fd, "rb") as stream:
            meta = os.fstat(stream.fileno())
            if not stat.S_ISREG(meta.st_mode) or meta.st_size < 1 or meta.st_size > LIMIT:
                return "UNSAFE_FILE", {}, None, {}
            if meta.st_mtime_ns < started:
                return "STALE", {}, None, {}
            data = stream.read(LIMIT + 1)
            final = os.fstat(stream.fileno())
            if len(data) != meta.st_size or final.st_size != meta.st_size or final.st_mtime_ns != meta.st_mtime_ns or final.st_ctime_ns != meta.st_ctime_ns:
                return "CHANGED_DURING_READ", {}, None, {}
    except FileNotFoundError:
        return "MISSING", {}, None, {}
    except OSError:
        return "UNSAFE_FILE", {}, None, {}
    try:
        decoded = data.decode("utf-8-sig")
        if re.search(r"<!\s*(DOCTYPE|ENTITY)\b", decoded, re.I):
            return "UNSAFE_XML", {}, None, {}
        root = ET.fromstring(decoded)
    except (UnicodeError, ET.ParseError):
        return "INVALID_XML", {}, None, {}
    if root.tag != "testsuite" or root.get("name") != suite:
        return "CASE_SET_MISMATCH", {}, None, {}
    if any(el.tag not in ("properties", "testcase", "system-out", "system-err") for el in root):
        return "INVALID_XML", {}, None, {}
    states, phases = {}, {}
    markers = {"failure":"FAIL","error":"ERROR","skipped":"SKIP"}
    for el in root.findall("testcase"):
        raw_name = el.get("name", "")
        for suffix in ("()[34]","[34]","()"):
            if raw_name.endswith(suffix):
                raw_name = raw_name[:-len(suffix)]
                break
        name = next((case for case in cases if case == raw_name), None)
        if el.get("classname") != suite or name is None or name in states:
            return "CASE_SET_MISMATCH", {}, None, {}
        if any(c.tag not in ("failure","error","skipped","system-out","system-err") for c in el):
            return "INVALID_XML", {}, None, {}
        sub = [c for c in el if c.tag in markers]
        if len(sub) > 1 or any(len(c) for c in sub):
            return "INVALID_XML", {}, None, {}
        states[name] = markers[sub[0].tag] if sub else "PASS"
        if states[name] in ("FAIL","ERROR"):
            ctx, direct_guard_throw = direct_context(name, sub[0])
            phases[name] = (journal_phase(name, sub[0], direct_guard_throw), ctx)
    if set(states) != set(cases):
        return "CASE_SET_MISMATCH", {}, None, {}
    totals = Counter(states.values())
    aggregates = {"tests":len(cases),"failures":totals["FAIL"],"errors":totals["ERROR"],"skipped":totals["SKIP"]}
    if any(root.get(k) != str(v) for k,v in aggregates.items()):
        return "COUNT_MISMATCH", {}, None, {}
    # Reject nested markers/testcases; only direct case evidence is admissible.
    if len(list(root.iter("testcase"))) != len(cases) or any(
            sum(1 for _ in root.iter(tag)) != totals[outcome] for tag, outcome in markers.items()):
        return "INVALID_XML", {}, None, {}
    return "EXACT", states, hashlib.sha256(data).hexdigest(), phases

def verdict(state, states, rc):
    if state != "EXACT":
        return "BLOCKED", 2
    if "FAIL" in states.values() or "ERROR" in states.values():
        return "FAIL", 1
    if rc != 0:
        return "BLOCKED", 2
    if "SKIP" in states.values():
        return "INCOMPLETE", 3
    return "PASS", 0

def allowed_entry(path, expected):
    if path.is_symlink(): return False
    if path.name in expected: return path.is_file()
    if path.name != "binary" or not path.is_dir(): return False
    return all(not c.is_symlink() and c.is_file() and c.name in {"output.bin","output.bin.idx","results.bin"} for c in path.iterdir())


def regular(path):
    return not path.is_symlink() and path.is_file()

def case_receipt(root, lane, case, stage_key, *, require_post=True):
    rc, state, fixed, digest, phases = None, "NOT_STARTED", {}, None, {}
    bucket = root / ("case-" + lane)
    stamp, exitfile, cleared = (bucket / name for name in ("started","exit","secured"))
    if any(p.is_symlink() for p in (bucket, *bucket.parents, stamp, exitfile, cleared)):
        state = "UNSAFE_PATH"
    elif regular(stamp):
        try:
            if not regular(exitfile):
                state = "STARTED_NO_EXIT"
            else:
                with exitfile.open("rb") as stream:
                    raw = stream.read(5)
                if re.fullmatch(rb"[0-9]{1,3}\n", raw) is None:
                    state = "INVALID_EXIT"
                else:
                    rc = int(raw)
                    if (require_post and os.environ.get("POST_INTEGRITY") != "YES") or not all(
                        regular(root / name) for name in ("integrity-before-ok","integrity-pre-offline-ok")
                    ):
                        state = "INTEGRITY_REJECTED"
                    elif any(os.environ.get(key) != "success" for key in STAGES):
                        state = "PREREQUISITE_REJECTED"
                    elif not regular(cleared):
                        state = "CASE_NOT_SECURED"
                    elif not regular(bucket / "offline-net-ok"):
                        state = "OFFLINE_PROOF_MISSING"
                    elif os.environ.get(stage_key) != ("success" if rc == 0 else "failure"):
                        state = "STAGE_EXIT_MISMATCH"
                    else:
                        d = bucket / "reports"
                        if d.is_symlink():
                            state = "UNSAFE_PATH"
                        elif not d.is_dir():
                            state = "MISSING"
                        elif not all(allowed_entry(p, {"TEST-" + SUITE + ".xml"}) for p in d.iterdir()):
                            state = "UNEXPECTED_REPORT"
                        else:
                            state, fixed, digest, phases = inspect(d, stamp.stat().st_mtime_ns, SUITE, (case,))
                            if state == "EXACT":
                                if set(fixed) != {case}:
                                    state = "MANIFEST_REJECTED"
                                elif rc != (1 if fixed[case] in ("FAIL","ERROR") else 0):
                                    state = "REPORT_EXIT_MISMATCH"
        except OSError:
            state = "UNSAFE_FILE"
    status, code = verdict(state, fixed, rc)
    result = {
        "scope":"journal_completed_edit_95dc7acc_acceptance", "lane":lane,
        "source_sha":"95dc7accdd3467e8ec122c67dc364305ecd2778a",
        "test_suite":SUITE, "test_case":case, "state":state, "status":status,
        "gradle_exit":rc if rc is not None else "UNAVAILABLE",
        "executed":int(state == "EXACT" and fixed.get(case) in ("PASS","FAIL","ERROR")),
    }
    if state == "EXACT":
        result["test_outcome"] = fixed[case]
        result["xml_sha256"] = digest
    if state == "EXACT" and status == "FAIL" and rc == 1 and case in phases:
        phase, context = phases[case]
        result["direct_failure_context"] = context
        if phase is not None:
            result["failure_phase"] = phase
    return result, code

def early_primary_pass(root):
    # This runs only after the primary worker stopped and its XML was quarantined.
    # Reuse the final receipt validator, omitting only the not-yet-run post check.
    result, rc = case_receipt(root, "primary", PRIMARY, "PRIMARY_STAGE", require_post=False)
    if (rc != 0 or result["state"] != "EXACT" or result.get("test_outcome") != "PASS"
            or result["gradle_exit"] != 0):
        print("journal_primary_predecessor=BLOCKED")
        return 2
    try:
        # The offline worker cannot reach this runner-owned, mode-0700 bucket.
        directory = os.open(root / "case-primary", os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            meta = os.fstat(directory)
            if meta.st_uid != os.geteuid() or stat.S_IMODE(meta.st_mode) != 0o700:
                print("journal_primary_predecessor=BLOCKED")
                return 2
            fd = os.open("primary-pass-ok", os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW,
                         0o600, dir_fd=directory)
            with os.fdopen(fd, "wb") as stream:
                stream.write(PRIMARY_PASS_MARKER)
        finally:
            os.close(directory)
    except OSError:
        print("journal_primary_predecessor=BLOCKED")
        return 2
    print("journal_primary_predecessor=EXACT_FRESH_PASS")
    return 0


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    p = pathlib.Path(os.environ.get("P0") or "/tmp/journal-acceptance-missing")
    if argv == ["primary-pass"]:
        return early_primary_pass(p)
    if argv != ["receipt"]:
        return 2
    for key, label in STAGES.items():
        raw = os.environ.get(key)
        print(f"{label}={raw if raw in ('success','failure','cancelled','skipped') else 'not_run'}")
    reports_and_codes = (case_receipt(p, "primary", PRIMARY, "PRIMARY_STAGE"),
                         case_receipt(p, "legacy", LEGACY, "LEGACY_STAGE"))
    for result, _ in reports_and_codes:
        print(json.dumps(result, sort_keys=True))
    codes = {code for _, code in reports_and_codes}
    # A verified primary red remains FAIL when legacy was correctly not started.
    return next((code for code in (1,2,3) if code in codes), 0)

if __name__ == "__main__":
    raise SystemExit(main())
