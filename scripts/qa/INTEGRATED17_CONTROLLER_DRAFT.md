# Integrated archive and Home tests: held exact controller

App source `b53d39afaebc1f11561e22d97e899a85f6a8bab2`, tree
`438534f9413de85ae34ed26feef25e162ab4e5ae`. This is a detached controller.
Its job is hard false and checks typed, first-attempt public branch creation
on `p0-integrated17-b53d39af-20261221-push-held1`. No ref was published and no workflow launched.
Activation and any required archival source ref are separate decisions.

Donor evidence is separate: archive `902f75e2` passed 15 exact tests in
[50759594880](https://github.com/turrope13/DALVETER-test-builds/actions/runs/50759594880),
and Home `e75d52de` passed both exact tests in
[50763165625](https://github.com/turrope13/DALVETER-test-builds/actions/runs/50763165625).
Neither receipt is evidence for execution on the combined tree.

One bounded standard Ubuntu 24.04 job, capped at 55 minutes, runs the
17 pinned method selectors from `integrated17-manifest.json`:
1 MAP merge, 4 Gear, 9 fishing-guide JVM, 1 guide Robolectric and 2 Home.
Every one must pass in five exact, fresh, unskipped XML suites. No stale XML,
other result, failed or dry-run exit, duplicate method or extra suite counts.
Products and test blobs stay pinned and three integrity phases must pass.

The controller keeps scoped checkout umask and post-chown file-read checks,
the Lint G allowlisted broker for genuine warm prerequisites, and a fresh,
fail-closed loopback-only net/PID namespace for actual offline tests.
The warm dry-run XML is quarantined. No packaging, token propagation, shared
cache, uploads or raw public output; only sanitized results.

Local evidence: Bash/YAML/Python and seven hashes, 43/43 typed push cases,
15/15 exact network-shell cases with stubbed `ip`, 14/14 real synthetic
checkout and read cases, and 24/24 real temporary-file receipt fixtures.
Both unsafe shell/permissions mutations are rejected. The exact combined
Gradle run, no-token detached Git fetch, namespace and physical device checks
remain **NOT RUN**.
