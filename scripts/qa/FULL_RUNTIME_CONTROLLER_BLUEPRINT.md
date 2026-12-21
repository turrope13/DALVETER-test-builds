# DALVETER exact full JVM controller: implementation blueprint

**HOLD / NOT RUN.** This document is intentionally non-executable. It does
not create or authorize a branch, workflow, dispatch, retry, license change,
cache or billable compute. Nothing in this document is a test result. The
discovery prerequisite is still NOT RUN, as are actual JVM tests, Lint, device
tests and packaging.

## Immutable inputs

| Purpose | Exact lock |
| --- | --- |
| Public application commit | turrope13/DALVETER at 05c0330391ef45344b68a03723e17f6c64519d4b |
| Application tree | d68270d317d5017e9fe4df666e783313a97fa1cd |
| Discovery-only controller template (do not promote as runtime) | turrope13/DALVETER-test-builds 1c03e818bf519f90bdcdb199f1d0ec80145b1f12 |
| Discovery/source roster verifier | 21f260e71bd8233f1520403f99d24e9d09154acb; file SHA-256 dac6698e1703e788fd83a78043a0ef68603635aa585182b0ad32375457745ca0 |
| Full runtime verifier, including multi-throwable cases | bda0eea21b6eef031b2caa6faba8fcaab296aa9a; file SHA-256 a7e74a33611ed3087aff8692cc4a456195ec0bc68f71570fff9c25a0592f458e |
| App packaging-denial init | gradle/verify-no-packaging.init.gradle, app-tree blob 2f142da706b7b0564e3fdc180b80f0a82896203b |
| Four-SDK lock | scripts/diagnostic/robolectric-lock.json, app-tree blob 2c21fe28cb4b247bb0f49a2387386541f857ff60 and exact file SHA-256 99146764c2d6a53282f1fdb37fc14fbc484e370fc1f678dc64d1508f9ec4fc88 |
| Toolchain | JDK 17; SDK 35; Build Tools 34.0.0; Gradle 8.9 archive SHA-256 d725d707bfabd4dfdc958c624003b3c80accc03f7037b5122c4b1d0ef15cecab; AGP 8.7.3; Robolectric 4.14.1 |

The source prediction is 349 suites, 1,816 distinct source methods, 1,819
expanded JUnit descriptions. It is not a runtime count. No historical green
report, HEAD response, cache, source digest or dry-run placeholder can replace
the full real receipt.

## Trigger and runner boundaries

1. Draft a detached workflow object only after pre-publish checks below.
   Independently verify the repo is still public with the matching repository
   ID 1503109573 and that the proposed single-use branch does not exist. Use
   permissions: {}, exactly one job on the standard public ubuntu-24.04 label,
   timeout-minutes at most 55, no matrix, no larger/custom runners, no Actions
   cache save/restore, no artifacts, no service containers and no external Work.
2. First normal push of that exact independently approved branch name only:
   exact owner/repo/ref and event ref; push event; private=false; created=true;
   deleted=false; forced=false; before=all zeroes; after=current SHA; attempt=1.
   No dispatch, PR, schedule, force-push, recreation, repeated run or rerun.
   Protect against concurrency with one fixed group and no cancel-in-progress.
   The branch guard is defense in depth, not approval to create the branch.
3. Keep the runner-owned controller, scripts, init, metadata and receipt
   directory outside the test UID's writable paths. Use a single private log per
   stage, owner-only access, fixed diagnostics, no shell tracing, no stdout
   forwarding from Gradle/tests, no credentials. Disable network for the
   actual runtime independently of Gradle's --offline.
4. Record start at the beginning of the job. Gate on actual available RAM,
   free filesystem bytes and inodes before warm-up and again before runtime;
   measure the volume that stores both workspace and Gradle home. Conservative
   starting floors: before warm-up 10 GiB writable space and 100,000 free
   inodes; after warm-up 5 GiB and 50,000; before runtime 5 GiB MemAvailable.
   These are proposed minimum gates, not verified runner figures. Use bounded
   steps; calculate actual remaining time against the 55-minute cap and
   reserve at least 4 minutes for post-integrity and evidence. If any floor or
   remaining budget cannot be checked/met, stop BLOCKED. No provisioning that
   violates the 0-ruble policy, images, SDK downloads outside scope, or shared
   restoration caches.

## Execution sequence, all steps serial

1. PREP/INPUTS. Fetch the exact public commit, not a branch tip, in a clean
   checkout; verify commit/tree, clean worktree and no local.properties.
   Verify JDK/SDK/Build Tools. Verify Gradle distribution before extracting;
   no GitHub token given to Gradle. Verify both verifier bytes and the
   independently reviewed controller and inline init byte locks. A generated
   hash read from the same writable directory is not an independent allowlist.
2. NETWORK/GRAPH. For dependency resolution only, use the audited official
   CONNECT host allowlist and unprivileged empty environment. Use the fixed
   app no-packaging init and confirm exactly :app:testDebugUnitTest is the JVM
   task admitted by the graph. Use only a task graph preview here, not test
   execution. Distinguish AGP failure and general dependency block; emit only
   project-approved fixed host/coordinate codes.
3. SDK_BODIES. From the approved artifact origin
   https://maven-central.storage-download.googleapis.com/maven2/org/robolectric/android-all-instrumented/
   download full GET bodies in sequence, HTTPS-only with normal TLS checks,
   no redirects, no proxy inheritance, no credential, HTTP 200 only, bounded
   connect/receive time, bounded streamed bytes and no implicit resume. The
   verified app lock is the expected SHA-512 source, not a checksum downloaded
   from the same request. Write each partial file privately; abort on short,
   long or mismatched content; no promotion without expected length and digest.
   Use an owner-controlled read-only flat SDK directory visible to the test UID.
   Keep the four normal basenames and verify they remain exact at arm and verify.

   | API | Instrumented version | Bytes |
   | --- | --- | ---: |
   | 26 | 8.0.0_r4-robolectric-r1-i7 | 94,512,384 |
   | 27 | 8.1.0-robolectric-4611349-i7 | 96,651,178 |
   | 34 | 14-robolectric-10818077-i7 | 151,142,227 |
   | 35 | 15-robolectric-12650502-i7 | 199,527,464 |
   | | Total expected input body bytes | 541,833,253 |

4. WARM. Resolve/compile in a clean, ephemeral Gradle home via the allowed
   official HTTPS proxy. Reuse the audited one-selector dry warm command (or
   audited compile-only equivalent); never relabel compilation as body
   execution. Stop if exact no-packaging/tracked source checks fail. Quarantine
   warm XML/binary outside the runtime JUnit path and keep it private.
5. DISCOVERY (separate recorded prerequisite). Run the exact independently
   verified unfiltered, offline dry-run under its existing protected sequence:
   arm before invocation, exact dry-run argv, actual exit, post-integrity and
   immutable report verification. Ambiguous count, missing XML, init error,
   reported raw path or any lock drift is BLOCKED. Only accept the discovery
   verifier's full hashes/counts matching the source prediction. No dry-run XML
   is body evidence. Quarantine all dry-run JUnit XML/binary before runtime.
6. PRE_RUNTIME. Independently recheck authoritative checkout SHA/tree/worktree,
   no packages across the isolated source/evidence and Gradle home, exact
   hashes of the controller init, both verifier inputs and Gradle. Verify SDK
   body integrity. Recheck resource gates and enforce that the real JUnit
   output directory is absent or empty; arm exactly once. Use protected,
   never reused receipt names.
7. RUNTIME. Direct exec from src of the pinned Gradle binary using the exact
   ordered argv below, from one runner-owned array used both for invocation and
   capture. Do not construct via eval and do not accept caller extras. Run
   as the dedicated non-login UID with clean env and an isolated network
   namespace with loopback only; do not carry the warm proxy into this stage.
   Gradle java tasks must have no alternate network/download resolver.
   SDK directory must match DV_ROBOLECTRIC_DIR. Explicitly pin failFast=false,
   ignoreFailures=false, forkEvery=32, maxParallelForks=1, outputPerTestCase=false,
   mergeReruns=false, no fail-fast/filter/retry plugin, JUnit XML enabled and
   stdout/stderr per testcase disabled. Verify final Gradle Test settings at the
   graph, not merely in a config earlier reconfigurable by the checked-out
   project. Do not use global task re-run or any source/repo overrides.

   Exact ordered Gradle arguments (exclude the pinned Gradle executable path):

       --offline --no-daemon --no-build-cache --no-configuration-cache
       --no-parallel --max-workers=1 --console=plain
       -Pkotlin.compiler.execution.strategy=in-process -PdalveterNativeAi=false
       -Pandroid.builder.sdkDownload=false -I gradle/verify-no-packaging.init.gradle
       -I ../runtime-serial.init.gradle :app:testDebugUnitTest --rerun

   Capture observed Gradle Test task execution, not just planned argv or a
   generic BUILD SUCCESSFUL line. Plan: use a pinned controller-owned Gradle
   lifecycle listener for the exact task, emit bounded begin and terminal
   execution markers to the private runner log with exact Gradle task state.
   The controller must establish both markers, terminal state not skipped,
   not up-to-date or no-source, actual argv above, single invocation,
   normal process exit 0/1 and externally supervised wall clock. Reject an
   isolated Gradle task state without the required full fresh XML.
   Test output must not be forwarded; do not trust free-text log claims.
   This mechanism is for the pinned trusted app/controller, not adversarial
   attestation against a compromised runner or forged test process.
8. POST_RUNTIME. Always attempt the walk-back integrity and package-free
   inventory, with an explicit BLOCKED state on missing or incomplete scans.
   Stop the runtime process scope before parsing reports. Only after proven
   stage outcomes and post integrity, atomically write runner-owned
   runtime.result.json with runtime-v1 schema, exact pinned SHA/tree, captured
   argv, observed task=EXECUTED, actual exit and actual PREP INPUTS NETWORK GRAPH
   SDK_BODIES WARM PRE_RUNTIME POST_RUNTIME statuses. PRE_RUNTIME must depend
   directly on the separate discovery verifier's success and on the clean
   quarantine, not only on a stage name. The runtime verifier does not prove a
   claim never observed by its invoking controller.
9. Verify via the pinned script from the trusted process. Recompute offline
   SDK lengths and digests, clean source and independent roster. Confirm
   fresh direct per-class XML and exact 349/1816/1819 coverage. Scope
   MONOLITHIC_OFFLINE_JVM only. PASS_WITH_SKIPS is not all passed; stable source
   IDs account for skips. Gradle 8.9 may serialize several failure children
   for one case and typically writes throwables as failure tags; count failed
   cases once; ERROR means the explicit error tag. No output of arbitrary XML,
   exception types/text, machine paths or raw logs. No artifacts uploaded.

## Blocking and test-before-attachment rules

- A nonzero Gradle exit without complete, consistent, fresh test XML is
  BLOCKED, never a proof of product failure. With full consistent XML and
  matching exit, FAIL is a legitimate runtime result. An all-skipped report is
  not full body evidence. A task canceled for resource/time pressure or
  incomplete walk-back remains BLOCKED, not PASS/FAIL. Keep original
  discovered/expected counts separate from any runtime report.
- Before a runnable draft can even be considered, parse the YAML and statically
  verify the event guard, no extra jobs/permissions/dispatch/caches/artifacts,
  the no-packaging graph constraint, exact argv/init/verifier locks, SDK host
  and no-redirect/length rules, and absence of raw stdout paths.
  Run Bash syntax on extracted steps; compile embedded Python and synthetic
  state-machine probes for missing predecessor, discovery-only XML, wrong
  hash/wrong SDK size, stale receipt, stage failure, pass, skip and real
  JUnit failure. Simulate fake/missing task marker and resource exhaustion and
  verify that neither can yield a claimed real test verdict.
- A public standard-label Actions run is not authorized by drafting this plan.
  Require independent review of the proposed workflow, source/runner
  eligibility and separately approved one-use launch. Keep Android Lint and
  real Android/realme device checks separate. Do not publish APK/AAB.
