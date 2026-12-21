# Held Robolectric API 34 weather GPS retry pair

Pinned app commit `1336e0b3861dcc2f5f897d197ea88cc4f29aa302`, tree `d0143d630a326faafc3327bb98f74f200a9b03a8`. Exactly these selectors from `ru.dikora.app.ui.WeatherGpsForegroundRetryPairUiTest`:

- `retryWithoutExplicitDrain` maps to CONTROL.
- `retryWithOneDueMainDrain` maps to ONE_DUE_MAIN_DRAIN.

The sole job is literally disabled. Do not create the configured branch, schedule work, or flip the guard on this commit. Any later activation requires separate review and an explicitly approved first-create push when the heavy slot is free. No existing workflow was changed. The pinned shared bridge is used for sealed online graph and warm dependency/compile stages; warm tests are dry-run and their output is quarantined. Runtime only uses a new loopback-only network/PID namespace and an offline Gradle invocation. Checkout/source pins and no APK/AAB are checked before, pre-offline, and after runtime. No reports or logs are uploaded.

PASS requires two fresh exact named JUnit outcomes, Gradle zero, both finite per-arm observation witnesses, all prior stages and integrity, and the ordered runtime isolation/graph markers. Coherent real FAIL stays FAIL even if no bounded failure phase can be admitted. A post-intervention failure phase also needs its matching fixed-vocabulary stdout witness; otherwise phase is UNKNOWN. Exit or evidence mismatch is BLOCKED and not a product assertion. Listener registration and write count are separate observations, not proof of callback delivery; WAIT_FOR_WRITE is a phase, not necessarily a timeout or an Android product diagnosis.

The old independent undrained foreground regression is not in this scope and is neither weakened nor superseded. Do not combine the old [exact red](https://github.com/turrope13/DALVETER-test-builds/actions/runs/50726213980) and the [separate single drain pass](https://github.com/turrope13/DALVETER-test-builds/actions/runs/50743354193) as results of this pair. No physical GPS/foreground acceptance or release conclusion.

Local draft checks, in memory only: YAML and Python syntax, 13 Bash syntax units, five embedded Python blocks, 36 parser/verdict cases, eight stubbed network-predicate cases, and seven mocked full-receipt-stage cases. They do not execute the actual network namespaces, Gradle, Compose, Robolectric or Android. GitHub Actions/runtime: NOT RUN.
