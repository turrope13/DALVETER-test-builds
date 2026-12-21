# Exact offline Android Lint: isolated warm-up and conservative failure proof

App `05c0330391ef45344b68a03723e17f6c64519d4b`, tree `d68270d317d5017e9fe4df666e783313a97fa1cd`. Supersedes inactive `a2d19e7fd3a13337c9c516d0e6bc86410705a8ac` and prior `885bbb5d09ecb3831cd1e00988a1f43eaf347f74`. Workflow SHA-256 `2c161c1fb5325f46b15f6079b21ef64efa92f25db2964d99a26d1d4aeffc9cdb`. New one-use ref `p0-lint-exact-05c03303-20261221-c` does not exist. No ref created; no run triggered. Review again before any independently approved launch.

## Why the first version was blocked

The pinned app requests `org.gradle.jvmargs=-Xmx2048m -Dfile.encoding=UTF-8`. [Gradle's daemon documentation](https://docs.gradle.org/current/userguide/gradle_daemon.html#sec:disabling_the_daemon) explains that mismatched launcher arguments create a disposable daemon even with `--no-daemon`. Daemon/workers use TCP loopback on ephemeral ports, not only the HTTP(S) proxy. The old host UID rule blocked them. Allowing all host loopback (including unrelated services), as the older JVM warm topology does, would fail this stricter Lint boundary.

## Corrected warm isolation

Warm Gradle runs as the dedicated non-login UID in fresh network/PID namespaces. The network has only loopback, and the launcher checks no IPv4 routes and no IPv6 routes on other devices, checks that a planted host loopback listener cannot be reached, and proves arbitrary new loopback worker/client TCP. No host firewall changes. No usable egress interface, resolver, host TCP service access, pathname socket for the broker, external proxy or token is passed to the build. This is a network isolation claim, not a general all-files sandbox.

A separate, unprivileged runner-UID front listens inside the namespace on its own loopback port. A socketpair is passed only to that front and an unprivileged runner-UID host broker, never to Gradle. The broker will create TCP descriptors to port 443 only for the exact six approved repository hosts and only globally routable unicast addresses. It passes a connected descriptor back to the front rather than exposing a host TCP or Unix-path proxy. The front parses a bounded HTTPS CONNECT request, forwards bytes without TLS termination and never prints data or targets. The brief host-only dummy listener is solely a negative namespace probe; it serves no requests. The real Lint stage still has its own new loopback-only namespace and no bridge/proxy, with exact offline argv.

## Channel retirement and proof of complete preflight

The previous candidate is held. This revision binds every response to both a monotonically increasing request tag and the exact approved hostname. Unexpected EOF, timeout, malformed/mismatched/truncated response, bad descriptor inventory, bad acknowledgement or inability to prove the session finished permanently retires the bridge; even a new request to an approved host is not sent after retirement. The front process terminates on a retired channel and the warm supervisor stops the worker. After Gradle exits zero, success still requires a new correlated SEAL/SEALED exchange while there is no in-flight broker transaction and a normal front process exit. The runner does not continue to Lint using partially warmed inputs.

Five additional synthetic lifecycle tests passed: verified healthy request and close; channel retirement on timeout with no request after closure; malformed, mismatched and truncated response rejection; refusal to seal an in-flight transaction; refusal of a successful stand-in worker when the front has died or did not emit a valid seal. The real Linux namespace regression passed again with the clean terminal exchange. These tests use no external Gradle, AGP or CI; they are defensive state/normal-behavior checks, not misuse reproduction.

## Exact product-failure boundary

In [AGP 8.7.3's exact Google Maven source JAR](https://dl.google.com/dl/android/maven2/com/android/tools/build/gradle/8.7.3/gradle-8.7.3-sources.jar), `AndroidLintTextOutputTask` reads the worker's plain return-code file and the exact code `1` with `abortOnError` reaches `AndroidLintWorkAction.Companion.maybeThrowException` with a known RuntimeException prefix. The controller checks that exact task/flag/scope, the single-byte return code under the app build tree with no link indirection, and the exact cause type/prefix/stack frame privately. An unrelated final task failure does not yield a product FAIL marker even if fresh error XML exists. The existing pinned XML verifier remains unchanged.

## Evidence

- Checked eight workflow steps with YAML/Bash, three nested Bash scripts and two inline Python scripts. Checked all four file locks, exact argv, distinct trigger, and no host firewall bypass. Standalone actionlint isn't installed in this environment.
- Four new synthetic bridge test groups passed (strict HTTP CONNECT targets and headers, rejecting private destinations, passing valid noninheritable FDs and same-namespace ephemeral worker TCP). Ran the full Linux user+network-namespace regression with the exact bridge code, real TCP loopback and an in-memory synthetic outside server: blocked host canary, isolated caller/worker succeeded, rejected CONNECT never reached broker, approved synthetic CONNECT passed one descriptor and relayed bytes both ways.
- Three controller groups passed, including arbitrary final failure and malformed markers; unchanged exact verifier's 88 synthetic cases passed. Sources for authentic abort behavior were inspected; real AGP exception matching and wrapper execution are not claimed.
- GitHub standard runner warm graph/dependency materialization, real offline Android Lint and issue counts: **NOT RUN**. No packages, artifacts, raw logs, external Work or paid compute.
