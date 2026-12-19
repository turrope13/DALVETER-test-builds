# OpenStreetMap derivatives used by the DALVETER vector renderer test

Map data © OpenStreetMap contributors. The three complete derived databases
in `candidates/chukotka-detail-open-odbl.patch` (the `.map` data only) are offered
under the [Open Database License version 1.0](https://opendatacommons.org/licenses/odbl/1-0/).
[OpenStreetMap attribution and license](https://www.openstreetmap.org/copyright).
The patch also contains separate Kotlin code; its existing software license is unchanged.

To extract the complete machine-readable databases at no charge, in a new empty directory
run `git apply --include='app/src/debug/assets/map/chukotka-pilot/*' /path/to/chukotka-detail-open-odbl.patch`.
The patch pins three entire Mapsforge .map files and their attribution, not just raster screenshots.
The application test surface also credits OpenStreetMap contributors.

The three highway-only extracts use [Geo2Day's public Chukotka OSM extract](https://geo2day.com/russia/far_eastern_federal_district/chukotka_autonomous_okrug.pbf)
(source snapshot used: SHA-256 `b97bbe6d1ba3582487e4e3801236d5ac96d02b1fdc265963d71584a5e7181981`).
See `town-bounds.tsv`, `build.sh`, `VerifyMaps.java` and pinned tool digests alongside this notice.
The bounded datasets around Anadyr, Provideniya, and Uelen omit other data. Do not rely on them for navigation,
coverage, or access decisions. No user coordinates or private maps are included.

Exact database SHA-256:
- Anadyr: `b9f78fa3b7d7a6dd7e72f1d4af9675949fbba0288dfd132cd24d219046438ecc`
- Provideniya: `962e24315876b84d492d2a82e2949c8937c52d8d9df10c6b4eb651f6e3fc8b0d`
- Uelen: `cb528445d59541b7082d76ffbd2498a70a06744c319c4bde493601c506d79063`
