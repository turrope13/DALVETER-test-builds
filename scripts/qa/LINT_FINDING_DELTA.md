# DALVETER №03: review Lint finding changes offline

This helper does not run Lint, modify Lint configuration, admit CI, or approve
warnings. It compares two completed Android Debug Lint 8.7.3 / XML format 6
reports after their provenance has been checked separately. Equal severity
totals or different raw XML digests do not show whether findings changed.

## Inputs and comparison

- Use two exact reports with independently recorded SHA-256 digests, clean
  commit/tree identity, successful analysis, equal debug variant/Lint checks,
  and compatible JDK, SDK, dependencies and flags. The tool verifies bytes and
  XML analyzer identity, not run provenance or compatibility.
- One finding is severity, rule ID, primary location, a sorted multiset of
  secondary locations, and its message. Locations identify normalized
  repository-relative path, line and column. Only the exact declared checkout
  prefix is stripped; POSIX backslashes stay literal, and only drive-rooted
  Windows input accepts both separator spellings. A leading backslash in a
  POSIX input is considered ambiguous. For message equality, a
  distinct in-memory token marks that prefix only if an unquoted canonical path
  is the **entire message**, or within an entire quoted path with clear opening
  and closing boundaries. Unquoted path fragments after prose remain literal,
  even at the end of a message. Empty, `.` and `..` components, an earlier
  unquoted slash/backslash, ambiguous quotes and spaces in an unquoted suffix
  are not guessed. Keeping such text literal can yield a new/removed pair
  rather than silently retaining a finding. This is lexical; it does not resolve
  filesystem links. Message
  bodies, location descriptions and absolute paths are never serialized. Line
  moves and rewritten wording conservatively become a new/removed pair.
- A repeated identical finding counts repeatedly. The parser normalizes the
  analyzer's Information/Informational spelling only. No findings are ignored
  based on ID, severity, path, generated code, or a previous waiver. Missing,
  outside-checkout or ambiguous locations are **counted** separately for review,
  never considered a match. Missing line/column on an otherwise recognized
  file is a file/line-level finding, not an exclusion. XML metadata such as
  snippets, links and location descriptions is not used for equality.
- Invalid input, unsafe XML, incompatible analyzer format and Lint infrastructure
  markers (LintError, ParserError, LintWarning, LintFailure, LintBaseline)
  block the comparison instead of returning a partial result. Limits: 4 MiB
  per report, 10,000 findings, 16 locations per finding, XML depth 3, 8,192
  message characters and 1,024 path characters. There is no network access.
- Public stdout is one bounded JSON object of counts grouped by severity, with
  a fixed state/error vocabulary. It omits even issue IDs to avoid arbitrary
  fields from the supplied XML leaking. The presence of current Fatal or Error
  findings is BLOCKING_FINDINGS (exit 1), including entries retained from the
  old report. Any unmatched new Warning/Information or unresolved location is
  REVIEW_REQUIRED (exit 1). NO_NEW_COMPARABLE (exit 0) is a comparator verdict,
  not a release PASS. BLOCKED (exit 2) is not evidence about the app.

## Owner-only triage

On a trusted Linux host, verify the run receipts before invoking:

    python3 -I scripts/qa/lint_finding_delta.py \
      --baseline "$BASELINE_XML" --baseline-root "$BASELINE_CHECKOUT" \
      --baseline-sha256 "$BASELINE_RECORDED_DIGEST" \
      --current "$CURRENT_XML" --current-root "$CURRENT_CHECKOUT" \
      --current-sha256 "$CURRENT_RECORDED_DIGEST" \
      --private-output "$OWNER_ONLY_DIR/lint-delta.json"

The optional private output requires an existing owner-owned mode-0700 final
directory and atomically claims a new path without following a symlink at the
file or immediate parent or overwriting another file. The open file is chmod
0600 before writing, regardless of umask. Keep originals and the separately
recorded exact app SHAs/trees and receipts in an owner-only restricted location.
Keep any copy encrypted under the owner's established storage controls; limit
access to named reviewers, and delete or expire it after the review window.
Do not place raw XML or private delta in git, public Actions logs/artifacts,
a shared cloud link, or a chat. A private delta contains only normalized
relative paths, issue IDs, duplicate counts, and
1-based issue ordinals for opening the originals locally. The aggregate
stdout is the only result intended for public reporting. Document each new
warning as fix-required or an explicit, individually reasoned human decision;
a prior count, finding group or review state is not a blanket waiver.

Existing completed run 50753577582 exposed only a count/digest receipt and no
downloadable XML. The exact baseline a28df30 also has no accessible XML here.
Do not fabricate a comparison. If both digest-matched originals cannot be
recovered, a separately authorized and reviewed comparable re-collection must
take place in a private environment; this draft does not alter any workflow.

Synthetic tests (no build):

    python3 -B scripts/qa/test_lint_finding_delta.py
