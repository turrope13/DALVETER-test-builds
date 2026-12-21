#!/usr/bin/env python3
"""Synthetic checks of bounded warm evidence; never invoke Gradle or the bridge."""
import json
import unittest

import diagnose_weather_cache_warm as diag


class WarmEvidenceTest(unittest.TestCase):
    def evidence(self, body, rc=1, markers=diag.BRIDGE[:4]):
        return diag.summarize("RED", rc, list(markers) + body)

    def test_graph_filter_rejected(self):
        r = self.evidence([b"> Exact allowlisted method filters required"])
        self.assertEqual(r["reason"], "EXACT_FILTER_REJECTED")
        self.assertEqual(r["graph"], "NOT_OBSERVED")

    def test_kotlin_unit_test_compilation_witness(self):
        r = self.evidence([diag.GRAPH, b"> Task :app:compileDebugUnitTestKotlin FAILED",
                           b"e: file:///NEVER_PUBLISH.kt:12:34 Something private"])
        self.assertEqual(r["failed_task"], "UNIT_TEST_KOTLIN")
        self.assertEqual(r["reason"], "KOTLIN_COMPILATION_DIAGNOSTIC")
        self.assertNotIn("NEVER_PUBLISH", json.dumps(r))

    def test_dependency_has_priority_over_failed_compile_task_name(self):
        r = self.evidence([diag.GRAPH, b"> Task :app:compileDebugKotlin FAILED",
                           b"> Could not resolve all files for configuration ':app:debugCompileClasspath'.",
                           b"> Could not GET 'https://private.invalid/sensitive'."])
        self.assertEqual(r["failed_task"], "APP_KOTLIN")
        self.assertEqual(r["reason"], "DEPENDENCY_RESOLUTION_DIAGNOSTIC")
        self.assertNotIn("private.invalid", json.dumps(r))

    def test_android_resources_and_javac_are_not_conflated(self):
        res = self.evidence([diag.GRAPH, b"Execution failed for task ':app:processDebugResources'.",
                             b"> Android resource linking failed"])
        javac = self.evidence([diag.GRAPH, b"> Task :app:compileDebugJavaWithJavac FAILED",
                               b"Example.java:72: error: unreported symbol"])
        self.assertEqual(res["reason"], "ANDROID_RESOURCE_DIAGNOSTIC")
        self.assertEqual(javac["reason"], "JAVA_COMPILATION_DIAGNOSTIC")

    def test_bridge_bootstrap_subphases(self):
        for end, why in enumerate(("BRIDGE_LAUNCH_NOT_OBSERVED", "BRIDGE_NETNS_NOT_OBSERVED",
                                   "BRIDGE_FRONT_NOT_OBSERVED", "GRADLE_ATTEMPT_NOT_OBSERVED")):
            with self.subTest(end=end):
                self.assertEqual(self.evidence([], rc=2, markers=diag.BRIDGE[:end])["reason"], why)

    def test_missing_seal_does_not_claim_compile_failure(self):
        r = self.evidence([diag.GRAPH], rc=2, markers=diag.BRIDGE[:5])
        self.assertEqual(r["reason"], "GRADLE_ZERO_WITHOUT_SEAL")
        self.assertEqual(r["failed_task"], "NOT_OBSERVED")

    def test_zero_and_full_seal_are_not_the_acceptance_proof(self):
        r = self.evidence([diag.GRAPH, b"> Task :app:testDebugUnitTest"], rc=0, markers=diag.BRIDGE)
        self.assertEqual(r["reason"], "SEALED_REQUIRES_EXISTING_PROOF")
        self.assertEqual(r["test_task_row"], "OBSERVED")
        self.assertEqual(r["test_result"], "NOT_ESTABLISHED_BY_WARM")
        r = self.evidence([diag.GRAPH], rc=0, markers=diag.BRIDGE[:4])
        self.assertEqual(r["reason"], "ZERO_EXIT_WITHOUT_FULL_SEAL")

    def test_timeout_and_unknown_task_both_remain_bounded(self):
        self.assertEqual(self.evidence([], rc=124)["reason"], "TIMEOUT_OR_KILLED")
        r = self.evidence([diag.GRAPH, b"> Task :app:privateTaskName FAILED"])
        self.assertEqual(r["failed_task"], "OTHER_OR_MULTIPLE")
        self.assertEqual(r["reason"], "GRADLE_NONZERO_UNATTRIBUTED")
        self.assertNotIn("privateTaskName", json.dumps(r))

    def test_multiple_tasks_cannot_claim_one_owner(self):
        r = self.evidence([diag.GRAPH, b"> Task :app:compileDebugKotlin FAILED",
                          b"Execution failed for task ':app:compileDebugUnitTestKotlin'."])
        self.assertEqual(r["failed_task"], "OTHER_OR_MULTIPLE")

    def test_duplicate_or_unknown_bridge_marker_is_not_a_valid_sequence(self):
        r = self.evidence([diag.BRIDGE[1], b"DV_WARM_STAGE_MALICIOUS"], markers=diag.BRIDGE[:4])
        self.assertEqual(r["bridge"], "INVALID_ORDER")
        self.assertEqual(r["reason"], "BRIDGE_MARKER_ORDER_INVALID")

    def test_missing_log_does_not_inventory_job_environment(self):
        r = diag.missing("GREEN", 2)
        self.assertEqual(r["reason"], "WARM_LOG_NOT_AVAILABLE")
        self.assertEqual(r["test_result"], "NOT_ESTABLISHED_BY_WARM")
        self.assertEqual(set(r), set(diag.summarize("GREEN", 2, [])))


if __name__ == "__main__":
    unittest.main()
