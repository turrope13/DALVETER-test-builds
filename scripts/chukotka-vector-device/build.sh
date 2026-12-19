#!/usr/bin/env bash
set -euo pipefail
pbf=$(realpath "${1:?pass verified chukotka.osm.pbf}")
cd -- "$(dirname -- "$0")"
d=$(pwd)
actual_hash=$(sha256sum -- "$pbf" | cut -d' ' -f1)
test "$actual_hash" = b97bbe6d1ba3582487e4e3801236d5ac96d02b1fdc265963d71584a5e7181981
[[ $(stat -c %s -- "$pbf") = 64690579 ]]
(cd tools && sha256sum -c ../TOOLS_SHA256SUMS)
mkdir -p "$d"/{output,tools/unpacked,temp}
unzip -o -q "$d/tools/osmosis-0.49.2.zip" -d "$d/tools/unpacked"
lib="$d/tools/unpacked/osmosis-0.49.2/lib"
cp -- "$d/tools/mapsforge-map-writer-0.25.0-jar-with-dependencies.jar" "$lib/"
run_osmosis() { java -Djava.io.tmpdir="$d/temp" -Duser.home="$d/temp" -Xmx1g -cp "$lib/*" org.openstreetmap.osmosis.core.Osmosis "$@"; }
while IFS=$'\t' read -r town south west north east lat lon; do
    run_osmosis --read-pbf "file=$pbf" \
      --tag-filter reject-relations --tag-filter accept-ways 'highway=*' \
      --bounding-box "left=$west" "right=$east" "bottom=$south" "top=$north" completeWays=yes \
      --used-node --write-xml "file=$d/temp/$town.osm" > "$d/output/$town.extract.log" 2>&1
    run_osmosis --read-xml "file=$d/temp/$town.osm" enableDateParsing=no \
      --mapfile-writer "file=$d/output/$town-roads-pilot.map" "bbox=$south,$west,$north,$east" \
      "map-start-position=$lat,$lon" map-start-zoom=15 threads=1 \
      "comment=© OpenStreetMap contributors | ODbL 1.0 | https://www.openstreetmap.org/copyright | Local roads sample; not for navigation" \
       > "$d/output/$town.writer.log" 2>&1
done < town-bounds.tsv
reader="$d/tools/mapsforge-core-0.25.0.jar:$d/tools/mapsforge-map-0.25.0.jar:$d/tools/mapsforge-map-reader-0.25.0.jar"
java -cp "$reader" "$d/VerifyMaps.java" "$d/output" "$d/temp" "$d/town-bounds.tsv" | tee "$d/output/reader-check.txt"
(cd output && sha256sum -- *-roads-pilot.map > MAP_SHA256SUMS)
