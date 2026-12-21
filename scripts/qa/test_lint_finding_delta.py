"""Synthetic tests only; no Android, Gradle, or network."""
import hashlib
import json
import unittest
from xml.sax.saxutils import quoteattr

import lint_finding_delta as m

BASE = "/baseline checkout"
NOW = "/private/OWNER_TOKEN"
SAMPLE = "app/src/main/java/Q.kt"
OTHER = "app/src/main/java/Other.kt"


def issue(file=SAMPLE, line=7, *, rid="UnusedResources", severity="Warning",
          message="RAW_MESSAGE_TOKEN", more="", no_location=False):
    at = ("" if no_location else
          f"<location file={quoteattr(file)} line='{line}' column='2'/>")
    return (f"<issue id={quoteattr(rid)} severity={quoteattr(severity)} "
            f"message={quoteattr(message)}>{at}{more}</issue>")


def report(*rows, by="lint 8.7.3"):
    return ('<?xml version="1.0" encoding="UTF-8"?>'
            f'<issues format="6" by={quoteattr(by)}>' + "".join(rows) + "</issues>").encode()


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def compare(a, b):
    return m.compare(a, b, BASE, NOW, digest(a), digest(b))


class LintDeltaTests(unittest.TestCase):
    def group(self, a, b, severity="Warning"):
        return compare(a, b)[0]["groups"][severity]

    def test_whole_message_checkout_paths_match_after_move(self):
        a = issue(BASE + "/" + SAMPLE, message=BASE + "/" + SAMPLE)
        b = issue(NOW + "/" + SAMPLE, message=NOW + "/" + SAMPLE)
        self.assertEqual(self.group(report(a), report(b))["retained"], 1)


    def test_unquoted_checkout_substrings_after_words_remain_literal(self):
        for lead in ("At external directory ", "At vendor ", "At "):
            with self.subTest(lead=lead):
                a = issue(message=f"{lead}{BASE}/{SAMPLE}")
                b = issue(message=f"{lead}{NOW}/{SAMPLE}")
                pub, _ = compare(report(a), report(b))
                x = pub["groups"]["Warning"]
                self.assertEqual((x["added"], x["removed"], x["retained"]), (1, 1, 0))
                self.assertEqual(pub["state"], "REVIEW_REQUIRED")

    def test_quoted_path_must_have_a_complete_delimited_value(self):
        for template in ('At "{root}/{path}"/external', 'At "{root}/{path}"suffix',
                         'At "{root}/{path}"):/external',
                         r'At "{root}/{path}\"tail"'):
            with self.subTest(template=template):
                a = issue(message=template.format(root=BASE, path=SAMPLE))
                b = issue(message=template.format(root=NOW, path=SAMPLE))
                x = self.group(report(a), report(b))
                self.assertEqual((x["added"], x["removed"], x["retained"]), (1, 1, 0))

    def test_quoted_candidate_after_earlier_unquoted_path_stays_literal(self):
        a = issue(message=f'At /external directory "{BASE}/{SAMPLE}"')
        b = issue(message=f'At /external directory "{NOW}/{SAMPLE}"')
        x = self.group(report(a), report(b))
        self.assertEqual((x["added"], x["removed"], x["retained"]), (1, 1, 0))

    def test_whole_quoted_path_at_a_delimited_boundary_still_matches(self):
        a = issue(message=f'At ("{BASE}/{SAMPLE}"); check this')
        b = issue(message=f'At ("{NOW}/{SAMPLE}"); check this')
        x = self.group(report(a), report(b))
        self.assertEqual((x["added"], x["removed"], x["retained"]), (0, 0, 1))

    def test_quote_bound_counts_the_whole_path(self):
        for extra, verdict in ((0, (0, 0, 1)), (1, (1, 1, 0))):
            with self.subTest(extra=extra):
                x, y = "/prior", "/after"
                suffix = "a" * (m.MAX_PATH - len(x) - 1 + extra)
                a, b = [report(issue(message=f'At "{root}/{suffix}"')) for root in (x, y)]
                public, _ = m.compare(a, b, x, y, digest(a), digest(b))
                row = public["groups"]["Warning"]
                self.assertEqual((row["added"], row["removed"], row["retained"]), verdict)

    def test_external_path_substrings_do_not_hide_added_and_removed_duplicates(self):
        for template in ('Path /outside{root}/{path}',
                         'Path "/outside with spaces {root}/{path}"',
                         'Path /outside with spaces {root}/{path}'):
            with self.subTest(template=template):
                def finding(root):
                    return issue(message=template.format(root=root, path=SAMPLE))
                a, b = finding(BASE), finding(NOW)
                pub, _ = compare(report(a, a), report(b, b))
                x = pub["groups"]["Warning"]
                self.assertEqual((x["added"], x["removed"], x["retained"]), (2, 2, 0))
                self.assertEqual(pub["state"], "REVIEW_REQUIRED")

    def test_dot_or_empty_path_components_are_not_checkout_moves(self):
        for suffix in ("../outside/Foo.kt", "src/../../outside/Foo.kt",
                       "app/./Foo.kt", "app//Foo.kt"):
            for template in ('At "{root}/{suffix}"', "{root}/{suffix}"):
                with self.subTest(suffix=suffix, template=template):
                    a = issue(message=template.format(root=BASE, suffix=suffix))
                    b = issue(message=template.format(root=NOW, suffix=suffix))
                    pub, _ = compare(report(a), report(b))
                    x = pub["groups"]["Warning"]
                    self.assertEqual((x["added"], x["removed"], x["retained"]), (1, 1, 0))
                    self.assertEqual(pub["state"], "REVIEW_REQUIRED")

    def test_prefixed_external_paths_keep_ambiguous_suffix_literal(self):
        for lead in ("~/external", "+outside/with spaces"):
            with self.subTest(lead=lead):
                a = issue(message=f"At {lead} {BASE}/{SAMPLE}")
                b = issue(message=f"At {lead} {NOW}/{SAMPLE}")
                x = self.group(report(a, a), report(b, b))
                self.assertEqual((x["added"], x["removed"], x["retained"]), (2, 2, 0))

    def test_posix_backslash_does_not_alias_a_directory_separator(self):
        for root in ("", "absolute"):
            with self.subTest(root=root):
                a = report(issue(r"app/dir\Foo.kt" if not root else BASE + r"/app/dir\Foo.kt"))
                b = report(issue("app/dir/Foo.kt" if not root else NOW + "/app/dir/Foo.kt"))
                x = self.group(a, b)
                self.assertEqual((x["added"], x["removed"], x["retained"]), (1, 1, 0))

    def test_canonical_moved_posix_path_preserves_literal_backslash(self):
        previous, current = r"/before/base\part", r"/after/current\part"
        a = report(issue(previous + r"/app/dir\Foo.kt", message=f'At "{previous}/app/dir\\Foo.kt"'))
        b = report(issue(current + r"/app/dir\Foo.kt", message=f'At "{current}/app/dir\\Foo.kt"'))
        pub, _ = m.compare(a, b, previous, current, digest(a), digest(b))
        x = pub["groups"]["Warning"]
        self.assertEqual((x["added"], x["removed"], x["retained"]), (0, 0, 1))

    def test_canonical_windows_message_path_matches_after_checkout_move(self):
        a = report(issue(r"C:\base\app\src\Foo.kt", message=r'At "C:\base\app\src\Foo.kt"'))
        b = report(issue(r"c:\now\app\src\Foo.kt", message=r'At "c:\now\app\src\Foo.kt"'))
        pub, _ = m.compare(a, b, r"c:\base", r"C:\now", digest(a), digest(b))
        x = pub["groups"]["Warning"]
        self.assertEqual((x["added"], x["removed"], x["retained"]), (0, 0, 1))

    def test_literal_checkout_marker_does_not_equal_a_checkout_path(self):
        a = issue(message=f"{BASE}/{SAMPLE}")
        b = issue(message=f"<checkout>/{SAMPLE}")
        pub, _ = compare(report(a), report(b))
        x = pub["groups"]["Warning"]
        self.assertEqual((x["added"], x["removed"], x["retained"]), (1, 1, 0))
        self.assertEqual(pub["state"], "REVIEW_REQUIRED")

    def test_quoted_checkout_paths_match_after_move_without_touching_other_paths(self):
        def finding(root):
            return issue(root + "/" + SAMPLE,
                         message=f'At "{root}/{SAMPLE}" from "/outside/private.kt"; then "{root}/{OTHER}"')
        a, b = finding(BASE), finding(NOW)
        x = self.group(report(a, a), report(b, b))
        self.assertEqual((x["added"], x["removed"], x["retained"]), (0, 0, 2))

    def test_windows_roots_supported_without_casefolding_repo_path(self):
        a = report(issue(r"C:\base\app\src\main\java\Q.kt"))
        b = report(issue(r"c:\now\app\src\main\java\Q.kt"))
        pub, _ = m.compare(a, b, r"c:\base", r"C:\now", digest(a), digest(b))
        self.assertEqual(pub["groups"]["Warning"]["retained"], 1)

    def test_same_total_different_issue_is_added_and_removed(self):
        a = report(issue())
        b = report(issue(rid="NewApi"))
        x = self.group(a, b)
        self.assertEqual((x["added"], x["removed"], x["retained"]), (1, 1, 0))

    def test_duplicates_use_multiset_not_set(self):
        k = issue()
        x = self.group(report(k), report(k, k, k))
        self.assertEqual((x["added"], x["retained"]), (2, 1))

    def test_changed_location_or_message_never_matches_by_id_alone(self):
        for changed in (issue(OTHER), issue(line=8), issue(message="changed body")):
            with self.subTest(changed=changed):
                x = self.group(report(issue()), report(changed))
                self.assertEqual((x["added"], x["removed"], x["retained"]), (1, 1, 0))

    def test_secondary_location_order_does_not_change_finding(self):
        a = '<location file="app/First.kt" line="1"/>'
        b = '<location file="app/Second.kt" line="1"/>'
        self.assertEqual(self.group(report(issue(more=a+b)), report(issue(more=b+a)))["retained"], 1)
        self.assertEqual(self.group(report(issue(more=a)), report(issue(more=b)))["added"], 1)

    def test_severity_change_is_not_silently_matched(self):
        p, _ = compare(report(issue()), report(issue(severity="Error")))
        self.assertEqual(p["state"], "BLOCKING_FINDINGS")
        self.assertEqual(p["groups"]["Warning"]["removed"], 1)
        self.assertEqual(p["groups"]["Error"]["added"], 1)

    def test_informational_alias_normalizes_to_one_severity(self):
        a = report(issue(severity="Informational"))
        b = report(issue(severity="Information"))
        self.assertEqual(self.group(a, b, "Information")["retained"], 1)

    def test_agp_parser_error_is_not_an_ordinary_delta(self):
        with self.assertRaisesRegex(m.Rejected, "^LINT_INFRA$"):
            compare(report(), report(issue(rid="ParserError", severity="Error")))

    def test_retained_error_still_blocks(self):
        x = report(issue(severity="Fatal"))
        p, _ = compare(x, x)
        self.assertEqual(p["state"], "BLOCKING_FINDINGS")
        self.assertEqual(p["groups"]["Fatal"]["retained"], 1)

    def test_new_warning_and_info_are_review_required(self):
        for sev in ("Warning", "Information"):
            p, _ = compare(report(), report(issue(severity=sev)))
            self.assertEqual(p["state"], "REVIEW_REQUIRED")

    def test_only_removed_no_new_comparable_is_not_release_pass(self):
        p, _ = compare(report(issue()), report())
        self.assertEqual(p["state"], "NO_NEW_COMPARABLE")
        self.assertEqual(p["groups"]["Warning"]["removed"], 1)

    def test_unknown_location_counted_not_dropped_or_matched(self):
        for x in (issue("/external/SECRET_PATH/Foo.kt"), issue("../escape.kt"),
                  issue(NOW + "-lookalike/app/Q.kt"), issue(no_location=True),
                  issue("file:///private/secret.kt"), issue(r"\\server\private\Foo.kt")):
            with self.subTest(x=x):
                j = report(x)
                p, _ = compare(j, j)
                g = p["groups"]["Warning"]
                self.assertEqual((g["baseline_unresolved"], g["current_unresolved"], g["retained"]), (1, 1, 0))
                self.assertEqual(p["state"], "REVIEW_REQUIRED")

    def test_generated_repo_location_is_not_excluded(self):
        now = report(issue("app/build/generated/Foo.kt"))
        self.assertEqual(self.group(report(), now)["added"], 1)

    def test_safe_public_totals_and_private_only_normalized_location(self):
        current = report(issue(NOW + "/" + SAMPLE, rid="RAW_ISSUE_TOKEN",
                               message=NOW + "/SECRET_MESSAGE_TOKEN"))
        public, private = compare(report(), current)
        for token in ("OWNER_TOKEN", "SECRET_MESSAGE_TOKEN", "RAW_ISSUE_TOKEN", SAMPLE):
            self.assertNotIn(token, json.dumps(public))
        self.assertIn(SAMPLE, json.dumps(private))
        self.assertIn("RAW_ISSUE_TOKEN", json.dumps(private))
        self.assertNotIn("SECRET_MESSAGE_TOKEN", json.dumps(private))
        self.assertNotIn("OWNER_TOKEN", json.dumps(private))

    def test_digest_must_match_each_input(self):
        x = report()
        with self.assertRaises(m.Rejected):
            m.compare(x, x, BASE, NOW, digest(x), "0"*64)

    def test_public_cli_errors_never_echo_unknown_args_or_input_paths(self):
        import contextlib
        import io
        for args in (["--unknown-SECRET"], [
            "--baseline", "/DO_NOT_ECHO/unavailable.xml", "--current", "/DO_NOT_ECHO/current.xml",
            "--baseline-root", BASE, "--current-root", NOW, "--baseline-sha256", "0"*64,
            "--current-sha256", "0"*64,
        ]):
            out, err = io.StringIO(), io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                self.assertEqual(m.main(args), 2)
            self.assertEqual(json.loads(out.getvalue())["state"], "BLOCKED")
            self.assertNotIn("SECRET", out.getvalue())
            self.assertNotIn("DO_NOT_ECHO", out.getvalue())
            self.assertEqual(err.getvalue(), "")

    def test_parser_rejects_excess_structure_during_parsing(self):
        with self.assertRaisesRegex(m.Rejected, "^REPORT_STRUCTURE$"):
            compare(report(), report("<a>"*2000 + "</a>"*2000))

    def test_private_destination_requires_owner_only_without_writing(self):
        import os
        mode = os.stat("/tmp").st_mode & 0o7777
        if mode == 0o700 and os.stat("/tmp").st_uid == os.geteuid():
            self.skipTest("system temp root is private on this host")
        with self.assertRaisesRegex(m.Rejected, "^PRIVATE_DESTINATION$"):
            m.write_private("/tmp/dalveter-never-created.json", {"sensitive": "never written"})

    def test_private_output_is_mode_0600_under_owner_bit_umask(self):
        import os
        from pathlib import Path
        import stat
        from tempfile import TemporaryDirectory

        with TemporaryDirectory() as temporary:
            destination = Path(temporary) / "delta.json"
            original = os.umask(0o200)
            try:
                m.write_private(destination, {"fixture": True})
            finally:
                os.umask(original)
            self.assertEqual(stat.S_IMODE(destination.stat().st_mode), 0o600)
            self.assertEqual(json.loads(destination.read_bytes()), {"fixture": True})

    def test_bad_analyzer_schema_or_unsafe_xml_rejected(self):
        bad = (
            report(by="lint 8.8.0"), report(issue(severity="Other")),
            report(issue(rid="LintError")), report(issue(rid="LintWarning")),
            b"<?xml version='1.0'?><!DOCTYPE issues [<!ENTITY x 'private'>]><issues/>",
            b"<issues", report("<foo/>"), report(issue(more="<other/>")),
            report(issue(more='<location file="app/Foo.kt"><a/></location>')),
            report(issue(line="999999999")),
            report(issue(message="x"*(m.MAX_FIELD+1))),
            b" "*(m.MAX_BYTES+1),
        )
        for x in bad:
            with self.subTest(size=len(x)):
                with self.assertRaises(m.Rejected):
                    compare(report(), x)

    def test_public_counts_are_conserved_when_mixed(self):
        u = issue("/external/no.kt")
        k = issue()
        baseline, current = report(u, k, k, issue(OTHER)), report(u, u, k, issue(line=17))
        d = self.group(baseline, current)
        self.assertEqual(sum(d[x] for x in ("baseline_unresolved", "retained", "removed")), 4)
        self.assertEqual(sum(d[x] for x in ("current_unresolved", "retained", "added")), 4)


if __name__ == "__main__":
    unittest.main()
