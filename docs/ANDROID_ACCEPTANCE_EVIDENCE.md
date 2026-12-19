# DALVETER: acceptance evidence for the regional prototype

One receipt per APK: source commit, final tree after patches, APK SHA-256, application ID, ABI/API, signer and run/artifact IDs. A source tree without a verified APK is not a deliverable. A new APK does not inherit results from a different SHA.

For each check, record PASS / FAIL / BLOCKED / NOT_RUN and its level: host fixture, Android JVM, emulator, or physical phone. A screenshot proves only the visible state. Never turn a blocked fixture into a PASS.

| Scenario | Current verified evidence | Required user-visible outcome |
|---|---|---|
| Region | Source tree 6f460f7b…, run 50486857999: two Android JVM tests for save/change/clear and guest save retry | Choose a region on first launch, relaunch, change and clear in settings. Guest can skip, no GPS and no implicit network call. |
| Overview | Android 35 run 50484555244, earlier overview APK: guest Home and cold restart with offline map visible, screenshot reviewed | Country overview is present after reinstall/cold start without downloads, labels explain limits. |
| Local place search | Android 35 run 50492332415, tree 32fe34fc…: tap opens inline field with no active network; typing and marker not proved by that run | Type «анадырь», see a named choice, select it and see the named marker without enabling online; separately test a miss. |
| Forecast | Live MET response from CI for the public centre of Moscow; this is not app/device evidence | Select a region, test user-triggered query for a named centre, verify source/timestamp and visible forecast, then cached/absent state without network. No GPS disclosure. |
| Local assistant | Earlier package includes ARM64 JNI; real GGUF transfer/inference not proved | Explicit consent before transfer, refuse if the engine is unavailable, real answer from permitted local model in airplane mode, and offline encyclopaedia fallback. |
| Encyclopaedia | Catalog integrity audit is separate from editorial verification or device UI | Open a sourced article offline, go back, search at 200% font, do not misrepresent citations or generated imagery. |
| Map layers | Not established for the newest exact APK | Show active source and attribution, explicit online enable/disable, preserve correct offline layer after restart. |

**Debug handoff** requires an identified, signed, side-by-side APK and an honest list of remaining limits. A stop for launch, data-loss, consent or signing is never bypassed. For direct use on Android, verify launch and offline cold restart on that APK where possible and clearly label checks performed on a different diagnostic APK. **Release** is a separate decision and requires physical-device acceptance, licenses/privacy and store readiness. Use the existing source repository release-evidence verifier; this checklist does not replace it.
