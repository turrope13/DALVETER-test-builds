#!/usr/bin/env python3
"""Offline comparison of two exact Android Lint 8.7.3 XML reports."""
import argparse
from collections import Counter, defaultdict
import hashlib
import json
import os
import re
import stat
import xml.etree.ElementTree as ET

MAX_BYTES = 4 * 1024 * 1024
MAX_FINDINGS = 10_000
MAX_LOCATIONS = 16
MAX_FIELD = 8192
MAX_PATH = 1024
HEADER = {"format": "6", "by": "lint 8.7.3"}
SEVERITIES = ("Fatal", "Error", "Warning", "Information")
DIGEST = re.compile(r"[a-f0-9]{64}")
WINDOWS_ABSOLUTE = re.compile(r"^[A-Za-z]:[\\/]")
QUOTE_OPEN_AFTER = "([{=<"
QUOTE_CLOSE_PUNCTUATION = ")]}>.,;:"
QUOTED_VALUE = {
    quote: re.compile(r"(?s)(?:[^" + quote + r"\\]|\\.)*" + quote)
    for quote in ("'", '"', chr(96))
}


class Rejected(ValueError):
    """Fixed code only; never disclose parser details, arguments or input fields."""


def need(ok, code):
    if not ok:
        raise Rejected(code)


def root_path(value):
    need(0 < len(value) <= MAX_PATH and not any(ord(c) < 32 for c in value), "ROOT")
    windows = bool(WINDOWS_ABSOLUTE.match(value))
    need(windows or value.startswith("/"), "ROOT")
    if windows:
        value = value[0].lower() + value[1:].replace("\\", "/")
    value = value.rstrip("/")
    parts = value[3 if windows else 1:].split("/")
    need(not any(part in ("", ".", "..") for part in parts), "ROOT")
    return value


def repo_path(value, root):
    if not value or len(value) > MAX_PATH or any(ord(c) < 32 for c in value):
        return None
    if WINDOWS_ABSOLUTE.match(root):
        value = value.replace("\\", "/")
        if WINDOWS_ABSOLUTE.match(value):
            value = value[0].lower() + value[1:]
    elif value.startswith("\\"):
        # An apparent Windows rooted/UNC path is not a POSIX report location.
        return None
    if value.startswith("/") or ":" in value:
        if not value.startswith(root + "/"):
            return None
        value = value[len(root) + 1:]
    parts = value.split("/")
    if any(p in ("", "..") or ":" in p for p in parts):
        return None
    relative = "/".join(p for p in parts if p != ".")
    return relative if relative else None


def checkout_prefixes(root, windows):
    prefixes = {root + "/"}
    if windows:
        prefixes.add(root.replace("/", "\\") + "\\")
        prefixes.update(p[0].upper() + p[1:] for p in tuple(prefixes))
    return tuple(sorted(prefixes))


def canonical_message_suffix(path, windows, quoted):
    if not path or any(ord(c) < 32 or not quoted and c.isspace() for c in path):
        return False
    if windows:
        path = path.replace("\\", "/")
    return all(
        part not in ("", ".", "..") and ":" not in part
        and (not windows or (part == part.rstrip(" .") and not any(c in '<>"|?*' for c in part)))
        for part in path.split("/")
    )


def comparable_path_prefix_end(value, prefixes, windows, quote=None):
    if len(value) > MAX_PATH:
        return None
    if (quote in value if quote is not None else any(mark in value for mark in QUOTED_VALUE)):
        return None
    for prefix in prefixes:
        if (value.startswith(prefix) and
                canonical_message_suffix(value[len(prefix):], windows, quote is not None)):
            return len(prefix)
    return None


def message_key(message, prefixes, windows):
    # A bare path is eligible only when it is the entire message. Even a
    # pathname with a space in its first relative component can otherwise make
    # a real checkout prefix look like the start of an unrelated path.
    bare_end = comparable_path_prefix_end(message, prefixes, windows)
    if bare_end is not None:
        return (("literal", ""), ("checkout", ""), ("literal", message[bare_end:]))

    # Process whole, delimited quoted values once. Any earlier unquoted
    # slash/backslash or ambiguous quoting makes the remaining text literal.
    # No search through a path's possible prefixes or whitespace boundaries.
    parts, literal_start, cursor = [], 0, 0
    while cursor < len(message):
        quote = message[cursor]
        if quote in "/\\":
            break
        if quote not in QUOTED_VALUE:
            cursor += 1
            continue
        if cursor and not (message[cursor - 1].isspace() or
                           message[cursor - 1] in QUOTE_OPEN_AFTER):
            break
        path_start = cursor + 1
        quoted = QUOTED_VALUE[quote].match(message, path_start)
        if quoted is None:
            break
        cursor = quoted.end()
        boundary = cursor
        while boundary < len(message) and message[boundary] in QUOTE_CLOSE_PUNCTUATION:
            boundary += 1
        if boundary < len(message) and not message[boundary].isspace():
            break
        value = message[path_start:cursor - 1]
        end = comparable_path_prefix_end(value, prefixes, windows, quote)
        if end is not None:
            parts.extend((("literal", message[literal_start:path_start]), ("checkout", "")))
            literal_start = path_start + end
        cursor = boundary
    parts.append(("literal", message[literal_start:]))
    return tuple(parts)


def location_number(value):
    if value is None:
        return 0
    need(re.fullmatch(r"[1-9][0-9]{0,6}", value), "LOCATION_NUMBER")
    return int(value)


class BoundedTree(ET.TreeBuilder):
    depth = 0
    nodes = 0

    def start(self, tag, attrib):
        self.depth += 1
        self.nodes += 1
        need(self.depth <= 3 and self.nodes <= 1 + MAX_FINDINGS * (1 + MAX_LOCATIONS),
             "REPORT_STRUCTURE")
        return super().start(tag, attrib)

    def end(self, tag):
        self.depth -= 1
        return super().end(tag)


def read_report(raw, root, expected):
    need(isinstance(raw, bytes) and 0 < len(raw) <= MAX_BYTES, "REPORT_SIZE")
    need(DIGEST.fullmatch(expected) and hashlib.sha256(raw).hexdigest() == expected, "REPORT_DIGEST")
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeError:
        raise Rejected("REPORT_ENCODING") from None
    need(not re.search(r"<!DOCTYPE|<!ENTITY", text, re.I), "UNSAFE_XML")
    try:
        document = ET.fromstring(text, parser=ET.XMLParser(target=BoundedTree()))
    except ET.ParseError:
        raise Rejected("REPORT_XML") from None
    need(document.tag == "issues" and document.attrib == HEADER, "REPORT_HEADER")
    need(not (document.text or "").strip() and len(document) <= MAX_FINDINGS, "REPORT_SCHEMA")
    findings, unresolved = defaultdict(list), []
    windows = bool(WINDOWS_ABSOLUTE.match(root))
    prefixes = checkout_prefixes(root, windows)
    for ordinal, issue in enumerate(document, 1):
        need(issue.tag == "issue" and not (issue.text or "").strip() and
             not (issue.tail or "").strip() and len(issue) <= MAX_LOCATIONS, "ISSUE_SCHEMA")
        iid, severity = issue.get("id", ""), issue.get("severity")
        if severity == "Informational":
            severity = "Information"
        message = issue.get("message")
        need(re.fullmatch(r"[A-Za-z][A-Za-z0-9_]{0,95}", iid) and severity in SEVERITIES and
             message is not None and len(message) <= MAX_FIELD, "ISSUE_SCHEMA")
        need(iid not in ("LintError", "ParserError", "LintWarning", "LintFailure", "LintBaseline"), "LINT_INFRA")
        locations, comparable = [], bool(len(issue))
        for loc in issue:
            need(loc.tag == "location" and len(loc) == 0 and not (loc.text or "").strip() and
                 not (loc.tail or "").strip(), "LOCATION_SCHEMA")
            path = repo_path(loc.get("file"), root)
            line = location_number(loc.get("line"))
            column = location_number(loc.get("column"))
            if path is None:
                comparable = False
            else:
                locations.append((path, line, column))
        if comparable:
            # Lint's first location is primary; only additional locations are reordered.
            key = (severity, iid, tuple(locations[:1] + sorted(locations[1:])),
                   message_key(message, prefixes, windows))
            findings[key].append(ordinal)
        else:
            unresolved.append({"severity": severity, "id": iid, "ordinal": ordinal})
    return findings, unresolved


def compare(baseline, current, baseline_root, current_root, baseline_digest, current_digest):
    before, base_unresolved = read_report(baseline, root_path(baseline_root), baseline_digest)
    after, curr_unresolved = read_report(current, root_path(current_root), current_digest)
    groups = {s: dict.fromkeys(("baseline_total", "current_total", "baseline_unresolved",
                              "current_unresolved", "retained", "removed", "added"), 0)
              for s in SEVERITIES}
    before_counts, after_counts = Counter(x["severity"] for x in base_unresolved), Counter(
        x["severity"] for x in curr_unresolved)
    for severity, row in groups.items():
        row["baseline_total"] = row["baseline_unresolved"] = before_counts[severity]
        row["current_total"] = row["current_unresolved"] = after_counts[severity]
    changes = []
    for key in sorted(before.keys() | after.keys()):
        severity, iid, locations, _message = key
        old, new = before.get(key, []), after.get(key, [])
        common = min(len(old), len(new))
        row = groups[severity]
        row["baseline_total"] += len(old)
        row["current_total"] += len(new)
        row["retained"] += common
        row["removed"] += len(old) - common
        row["added"] += len(new) - common
        if len(old) != len(new):
            changes.append({
                "severity": severity, "id": iid,
                "locations": [{"path": p, "line": line or None, "column": col or None}
                              for p, line, col in locations],
                "added": len(new) - common, "removed": len(old) - common,
                "baseline_ordinals": old, "current_ordinals": new,
            })
    if any(groups[key]["current_total"] for key in ("Fatal", "Error")):
        state = "BLOCKING_FINDINGS"
    elif any(x["added"] or x["baseline_unresolved"] or x["current_unresolved"]
             for x in groups.values()):
        state = "REVIEW_REQUIRED"
    else:
        state = "NO_NEW_COMPARABLE"
    public = {"schema": "dalveter_lint_delta_v1", "state": state, "groups": groups}
    private = {
        "summary": public, "baseline_digest": baseline_digest, "current_digest": current_digest,
        "changes": changes, "baseline_unresolved": base_unresolved,
        "current_unresolved": curr_unresolved,
    }
    return public, private


def bounded_file(path):
    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC
    with os.fdopen(os.open(path, flags), "rb") as stream:
        st = os.fstat(stream.fileno())
        need(stat.S_ISREG(st.st_mode) and 0 < st.st_size <= MAX_BYTES, "INPUT_FILE")
        data = stream.read(MAX_BYTES + 1)
        need(len(data) == st.st_size, "INPUT_FILE")
        return data


def write_private(path, delta):
    parent, name = os.path.split(os.fspath(path))
    need(name not in ("", ".", ".."), "PRIVATE_DESTINATION")
    directory = os.open(parent or ".", os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC)
    try:
        st = os.fstat(directory)
        need(st.st_uid == os.geteuid() and stat.S_IMODE(st.st_mode) == 0o700, "PRIVATE_DESTINATION")
        flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC
        new = os.open(name, flags, 0o600, dir_fd=directory)
        try:
            with os.fdopen(new, "w", encoding="utf-8") as stream:
                os.fchmod(stream.fileno(), 0o600)
                json.dump(delta, stream, sort_keys=True, ensure_ascii=True)
                stream.write("\n")
        except Exception:
            os.unlink(name, dir_fd=directory)
            raise
    finally:
        os.close(directory)


class SafeArgs(argparse.ArgumentParser):
    def error(self, _message):
        raise Rejected("ARGUMENTS")


def main(argv=None):
    parser = SafeArgs(prog="lint_finding_delta.py", allow_abbrev=False)
    for arg in ("baseline", "current", "baseline-root", "current-root", "baseline-sha256",
                "current-sha256"):
        parser.add_argument("--" + arg, required=True)
    parser.add_argument("--private-output")
    try:
        args = parser.parse_args(argv)
        summary, private = compare(bounded_file(args.baseline), bounded_file(args.current),
                                   args.baseline_root, args.current_root, args.baseline_sha256,
                                   args.current_sha256)
        if args.private_output:
            write_private(args.private_output, private)
    except Rejected as exc:
        print(json.dumps({"state": "BLOCKED", "code": str(exc)}))
        return 2
    except (OSError, ValueError):
        print('{"state":"BLOCKED","code":"IO"}')
        return 2
    print(json.dumps(summary, sort_keys=True))
    return 0 if summary["state"] == "NO_NEW_COMPARABLE" else 1


if __name__ == "__main__":
    raise SystemExit(main())
