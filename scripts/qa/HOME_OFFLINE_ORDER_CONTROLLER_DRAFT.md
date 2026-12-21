# Exact Home offline shortcut order: held controller

App source `e8157829dc8395d1c1f7bc7937a5e559a0a3db2c`, tree
`f98a3e50ef300fad07835d686687363d770fad62`; it changes exactly the position
of one Home CTA and extends the existing pinned test. This detached controller
keeps a literal false job guard. Its only possible trigger on a separately
authorized successor is first creation of
`p0-home-offline-order-e8157829-20261221-push-held1`
in the exact public test-builds repository. Never reuse or recreate the ref.
The previous controller `8d432937` and its app pin `1c69a281` are unchanged.

One exact selector:
`ru.dikora.app.ui.HomeOfflineShortcutAccessibilityTest.offlineMapsShortcutIsAvailableBeforeToolsAndKeepsNetworkOff`,
test blob `aeb5fa3a05a96f36a741d529798bcd3529ca5617`.
The Robolectric API 34 Native test uses system 320 dp/200% configuration:
Home order Map, Weather, Field, Offline in one geometry observation, the
existing primary/menu/48 dp layout checks, a semantic action to Offline
Center, and Back to the selected Home bottom tab with unchanged map-network
preferences. It does not prove first-viewport placement, a fully visible
physical touch target, map downloads or TalkBack behavior.

One standard Ubuntu 24.04 job, capped at 55 minutes, shares the concurrency
group of the prior Home shortcut controller and does not cancel in-progress
runs. Its exact branch does not match the other workflows. The group does
not coordinate with unrelated lanes: keep other heavy jobs idle before any
separate activation.

Uses scoped readable checkout, bounded approved dependency warming, warm
dry-run XML quarantine and a separate loopback-only offline test namespace.
Only the pinned API 34 `14-robolectric-10818077-i7` and API 35
`15-robolectric-12650502-i7` instrumented jars are admitted via the app's
SHA-512 lock. The graph admits exactly `:app:testDebugUnitTest` with the one
method filter and the no-packaging init guard. Acceptance requires three
source/integrity checks, ordered warm/offline evidence, Gradle exit 0 and
one fresh exact PASS XML. No APK/AAB, shared cache, artifact upload,
credentials, model requests or raw test output publication.

Locally verified: all seven controller hashes; exact app commit/tree/test
and two SDK lock entries; actionlint for held YAML and the in-memory
hypothetical guard removal; Bash/Python syntax; typed push provenance 27/27,
offline stub checks 15/15, local checkout permissions 14/14 and temporary-file
receipt cases 23/23. No live refs or Actions runs. Gradle/Robolectric,
anonymous app fetch, actual namespace and physical-device tests: **NOT RUN**.
