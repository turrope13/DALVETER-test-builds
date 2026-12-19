# DALVETER: product quality bar

## How to use this document
Benchmark behavior, not pixels or branding. For each module, identify the job, make the primary action usable with one hand, and prove that the result works on Android. Record the exact source SHA, APK hash, scenario and outcome. Source tests, emulator evidence and phone evidence are different levels. A screenshot or a compiling APK does not stand in for working data.

Reference flows:
- [Google Maps](https://support.google.com/maps/answer/144349?co=GENIE.Platform%3DAndroid&hl=en): map-first entry, controls in context.
- [Organic Maps](https://organicmaps.app/): offline-first usefulness and honest data availability.
- [Windy](https://www.windy.com/): the place, time and near-term forecast come before detail.
- [AllTrails](https://support.alltrails.com/hc/en-us/articles/37228358315668-Using-the-Navigate-feature): route preview, simple metrics and a clear start action.

## Acceptance by module
| Module | First action and verified result |
| --- | --- |
| Home | Map, Weather, Field mode accessible on the first screen; secondary tools remain one explicit disclosure away. Only actual urgent warnings interrupt. |
| Map | App can open a recognizable built-in overview offline without file download. Clearly label overview vs detailed map. Show real rendered detail after one explicit online choice; don't prefetch or silently transmit location. Confirm stored data survives restart. |
| Weather | Show a real forecast for the chosen place, source and update time, near-term details on demand. A saved forecast is clearly marked when stale. No provider, failure, and offline are distinct. |
| Routes / GPS | Show actual line, distance and time with assumptions. One Start action; verify pause/resume, loss of GPS and saved track after restart. |
| Planner / Gear | Next action and checklist first. Summary metrics optional. Preserve edits and plan–kit links through restarts. |
| Diary / Analytics | New entry and recent records first. Save and reopen a synthetic entry and attachment. Derived summaries trace to original records. |
| Knowledge / Search | Start with one search field and a browsable catalog. Offline results show provenance and limitations; do not imply safety-critical species certainty. |
| Field / Safety | High-contrast primary actions, useful offline. Confirm actual notifications separately; never claim emergency delivery without a verified channel. |
| Local AI | Show readiness and reason. Verify default Wi-Fi download on a physical Android device, model integrity and real offline response, or keep it explicitly unready. |
| Data / Settings / CONNECT | Clear irreversible actions, readable receipts, privacy-conscious defaults. Verify export/cancel/reopen and supported device states; restore remains locked unless separately verified. |

### Shared interface
One primary action per screen; compact headers; consistent typography, buttons and navigation; no ornamental blocks ahead of the task. Light/dark and 200% font, adequate touch targets and meaningful Android accessibility labels. Compare screenshots on the exact changed build; test real use, not just layout. Preserve user data and privacy. No copy of third-party layouts, artwork, proprietary source or assets without permission.
