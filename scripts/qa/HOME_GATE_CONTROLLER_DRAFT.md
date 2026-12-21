# Exact Home card accessibility red/green: disabled detached controller

The fixed controller has a literal false job guard and manual-dispatch metadata
only. No ref was published and no workflow was launched. Activation, if ever
authorized, requires separate review and a different commit.

| Leg | Exact application commit | Exact tree | Admissible receipt |
| --- | --- | --- | --- |
| Baseline | `588990930dc3c28ab5e34660346f8d44cc7ed2e1` | `12f9fed11f9ccf91a87bac9a1d2112ec0857e976` | Control passes; title fails at the exact pinned line 131 with the direct JUnit `AssertionError` for `ellipsized line`. |
| Candidate | `e75d52de722df0cb6d5b60df7b6bdd185c22ab6c` | `756d04a19a1cc5020451f7947c6b513d17e33d7a` | Both exact cases pass. |

Both legs use test blob `cb76e1b081c9ff2922f0f19942cff1faa2fb0f7d`.
The only selectors are
`ru.dikora.app.ui.HomeMyPlansAccessibilityTest.fullUpcomingPlanTitleIsReadableAtDoubleFont`
and `ru.dikora.app.ui.HomeMyPlansAccessibilityTest.gateRejectsSingleLineClipEvenWhenSemanticsExposeAllText`.
One warm checkout runs per leg on standard Ubuntu 24.04, serialized at
`max-parallel: 1`, with a separate 55-minute cap per leg and no fail-fast
cancellation. At most one heavy job runs within this workflow at any time;
both legs together can take up to 110 job minutes plus scheduling. This does not
coordinate with other workflows. A successful future workflow requires both
independently verified legs; their schedule order does not change interpretation.

Each leg checks commit/tree, exact test and product blobs, resources and tool
inputs, and no APK/AAB three times around real Gradle prerequisites and the
isolated test step. The Lint G broker permits only allowlisted HTTPS dependency
warming; exact test dry-run cannot execute tests and its XML is quarantined.
Runtime uses a fresh loopback-only net/PID namespace. There are no checkout
tokens, packaging, uploads, shared caches or raw public test output.

The baseline does not accept a generic failure. It requires Gradle 1, the sole
failing task `:app:testDebugUnitTest`, a fresh exact JUnit report, and the
Gradle 8.9/JUnit 4.13.2 failure type, exact string and pinned source frame.
Unknown wrappers, compile/scaffold failure, no work, stale output, missing
source fetch or failure in the synthetic control are BLOCKED. The candidate
requires exit 0 and exactly two unskipped successes.

Checks performed: YAML shell/static guard and four SHA-256 pins, Bash syntax,
Python syntax, 26 synthetic parser/log outcomes and eight synthetic
integrity/freshness outcomes. Filesystem I/O was mocked in the synthetic tests;
the physical fixture self-test is built into the controller. A token-free Git
fetch of the two detached app commits, the Gradle graph, namespace prereqs,
Android/Robolectric test bodies, and physical-device/TalkBack acceptance for
this controller were **not run**.
