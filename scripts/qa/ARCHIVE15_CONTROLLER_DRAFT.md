# Archived 902f75e backup and offline guide checks: detached draft

Source commit `902f75e2433ceff9b2c793fb9a1893e91e201761`, tree
`a10fa2354d883f3b8ce21f5bdff873cf38e5ddde`. This test-builds controller has a
literal false job guard. Its only configured trigger is first creation of
`p0-archive15-902f75e-20261221-push-held1`; guards at the job and runner check
the public repository, the creation event and exact workflow provenance.
Do not publish this ref, remove the guard or reuse the branch name. Any
activation is a separate review.

The expected exact evidence is 1 MAP merge + 4 Gear persistence + 9 pure-JVM
guide + 1 API 34 Robolectric guide case in one `:app:testDebugUnitTest`
invocation. The pinned app tests are listed in `archive15-manifest.json`.
This scope cannot clear known map regressions, enable public restore, verify
physical Android or Qwen, or establish release readiness.

The workflow verifies its controller input hashes and runs the pinned shell
fixture against the actual offline gate before Gradle provisioning. It uses the Lint G pinned
loopback-only allowlisted dependency broker, and warms actual Android
resource and compiler prerequisites while Gradle test dry-run prevents test
bodies. Warm dry-run outputs are quarantined. Runtime alone enters a new
loopback-only network and PID scope and runs actual selected test bodies.
The checkout and tool inputs are verified before, after warm, and after
runtime; no packaging tasks, APK/AAB, uploads, remote cache, action token
propagation, or raw test output publication. Only sanitized count/state
receipts may enter the public run log. JUnit must be fresh, exact and clean.

Draft checks: Python parser syntax, bash syntax for both entry points,
inert workflow and six matching input hashes. Archive offline gate shell
fixture: 15/15 with stubbed `ip`. Synthetic XML/receipt logic:
21/21 expected accept/reject outcomes with filesystem path/metadata I/O
mocked. The physical filesystem self-test is built into the controller for
future execution. Gradle, Actions, namespace behavior and exact product test
bodies on this draft: **NOT RUN**.
