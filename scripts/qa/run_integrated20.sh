#!/bin/bash
# Entry point is the guarded GitHub job. Do not execute this controller manually.
set -euo pipefail
umask 077
export PATH=/usr/bin:/usr/sbin:/bin
export LC_ALL=C.UTF-8
readonly w="$PWD"
readonly sha=336c1435ebecb49ac98e2deebbcd89581deea3c2 tree=d4c4c753e6151e9a474f33c8a939c44555a5c3d9
readonly user=integrated20jvm home=/home/integrated20jvm
[[ "$w" =~ ^/tmp/dalveter-integrated20\.[A-Za-z0-9]+$ ]]
[[ -d "$w" && ! -L "$w" ]]
: "${JAVA_HOME_17_X64:?}" "${ANDROID_HOME:?}"

stage=entry
made_user=0
stopping() {
    local rc=$?
    trap - EXIT
    if ((made_user==1)); then stop_worker || rc=2; fi
    if ((rc!=0)); then printf 'integrated20=BLOCKED stage=%s exit=%d\n' "$stage" "$rc"; fi
    exit "$rc"
}
trap stopping EXIT
trap 'exit 143' TERM
trap 'exit 130' INT

gitclean=(/usr/bin/env -i PATH=/usr/bin:/bin GIT_CONFIG_NOSYSTEM=1 GIT_CONFIG_GLOBAL=/dev/null GIT_TERMINAL_PROMPT=0 /usr/bin/git -c credential.helper= -c http.followRedirects=false -c core.hooksPath=/dev/null -c core.fsmonitor=false)
py=(/usr/bin/python3 -I "$w/verify_integrated20.py")
# Reject mismatched or malformed source pins before any worker, fetch or Gradle.
[[ "$sha" =~ ^[0-9a-f]{40}$ && "$tree" =~ ^[0-9a-f]{40}$ ]]
"${py[@]}" check-source "$sha" "$tree"
stop_worker() {
    local uid rc=0
    uid=$(id -u "$user") || return 2
    sudo pkill -KILL -u "$uid" >/dev/null 2>&1 || rc=$?
    [[ "$rc" == 0 || "$rc" == 1 ]] || return 2
    for _ in {1..20}; do
        rc=0
        sudo pgrep -u "$uid" >/dev/null 2>&1 || rc=$?
        if [[ "$rc" == 1 ]]; then return 0; fi
        [[ "$rc" == 0 ]] || return 2
        sleep .1
    done
    return 2
}
pin_inputs() {
    (cd "$w/gradle-8.9" && sha256sum --check --status "$w/gradle-files.lock")
    printf '%s  %s\n' 'd725d707bfabd4dfdc958c624003b3c80accc03f7037b5122c4b1d0ef15cecab' "$w/gradle.zip" | sha256sum --check --status
    (cd "$w/sdks" && sha512sum --check --status "$w/sdks.sha512")
}
integrity() {
    local phase=$1 h t st actual blob path
    case "$phase" in before|pre-offline|after) ;; *) return 2 ;; esac
    local inspect=(sudo /usr/bin/setpriv "--reuid=$user" "--regid=$user" --init-groups --no-new-privs
        "${gitclean[@]}" --no-optional-locks --git-dir="$w/meta.git" --work-tree="$w/src" -c safe.directory="$w/src")
    h=$("${inspect[@]}" rev-parse --verify HEAD)
    t=$("${inspect[@]}" rev-parse --verify 'HEAD^{tree}')
    st=$("${inspect[@]}" status --porcelain=v1 --untracked-files=all)
    [[ "$h" == "$sha" && "$t" == "$tree" && -z "$st" ]]
    [[ ! -e "$w/src/local.properties" && ! -L "$w/src/local.properties" ]]
    while read -r blob path; do
        actual=$("${inspect[@]}" hash-object --no-filters "$w/src/$path")
        [[ "$actual" == "$blob" ]] || return 2
    done < "$w/source.pins"
    # Check the whole isolated scratch dir and dedicated test home, not just APK output paths.
    sudo /usr/bin/python3 -I - "$w" "$home" <<'PY'
import os, sys
def stop(e): raise e
for root in sys.argv[1:]:
    if not os.path.isdir(root) or os.path.islink(root):
        raise SystemExit(2)
    for _, dirs, files in os.walk(root, onerror=stop, followlinks=False):
        if any(f.lower().endswith((".apk", ".aab")) for f in dirs + files):
            raise SystemExit(2)
PY
    (set -o noclobber; printf '%s %s %s\n' "$h" "$t" "$phase" > "$w/integrity-$phase")
    printf 'integrated20_integrity=%s head=exact tree=exact tracked=clean apk_aab=0\n' "$phase"
}

stage=prepare
"${py[@]}" selftest
"${py[@]}" pins > "$w/source.pins"
printf '%s %s\n' 425bcbe61399212781656b92373f37283a0d429c app/src/main/java/ru/dikora/app/data/backup/BackupArchive.kt >> "$w/source.pins"
printf '%s %s\n' db44858298aed15d64c236247356b8008cd00db6 app/src/main/java/ru/dikora/app/data/ai/FishingMethodsGuide.kt >> "$w/source.pins"
printf '%s %s\n' 00a612889ffec684ff2b8d85e38c87de5d5b8996 app/src/main/java/ru/dikora/app/ui/screens/Screens.kt >> "$w/source.pins"
printf '%s %s\n' 2f142da706b7b0564e3fdc180b80f0a82896203b gradle/verify-no-packaging.init.gradle >> "$w/source.pins"
printf '%s %s\n' 2c21fe28cb4b247bb0f49a2387386541f857ff60 scripts/diagnostic/robolectric-lock.json >> "$w/source.pins"
printf '%s %s\n' 2251f6f042335e2230b0312f92c5ff06f13b7486 app/src/main/java/ru/dikora/app/DikoraApp.kt >> "$w/source.pins"
printf '%s %s\n' 8e6be4d1d6ce6439eccac0c92642a549f2262bb6 app/src/main/java/ru/dikora/app/ui/screens/OfflineCenterScreen.kt >> "$w/source.pins"
printf '%s %s\n' 06a4b22185fdc24bb581ddbae197d0273b9fdc60 app/src/main/java/ru/dikora/app/ui/screens/PlacesScreen.kt >> "$w/source.pins"
"${py[@]}" filters > "$w/selectors"
chmod 644 "$w/selectors"
mapfile -t selections < "$w/selectors"
[[ "${#selections[@]}" == 20 ]]
[[ "$("$JAVA_HOME_17_X64/bin/javac" -version 2>&1)" =~ ^javac[[:space:]]17(\.|$) ]]
[[ -s "$ANDROID_HOME/platforms/android-35/android.jar" && -x "$ANDROID_HOME/build-tools/34.0.0/aapt2" ]]
"$ANDROID_HOME/build-tools/34.0.0/aapt2" version >/dev/null 2>&1
for tool in /usr/bin/setpriv /usr/bin/unshare /usr/bin/python3 /usr/bin/curl /usr/bin/git; do [[ -x "$tool" ]]; done
command -v ip >/dev/null
! id "$user" >/dev/null 2>&1
sudo useradd -m -d "$home" -s /usr/sbin/nologin "$user"
made_user=1
[[ "$(getent passwd "$user" | cut -d: -f6)" == "$home" ]]
sudo chmod 700 "$home"
sudo install -d -o "$user" -g "$user" -m 700 "$home/tmp"
sudo test ! -e "$home/gradle"
mkdir -m 755 "$w/src"
"${gitclean[@]}" init -q --bare "$w/meta.git"
timeout 180s "${gitclean[@]}" --git-dir="$w/meta.git" fetch -q --no-tags --depth=1 https://github.com/turrope13/DALVETER.git "$sha" >"$w/source-fetch.log" 2>&1
[[ "$("${gitclean[@]}" --git-dir="$w/meta.git" rev-parse --verify FETCH_HEAD)" == "$sha" ]]
# Similar to Lint G: separate read-only Git metadata; checkout test user can never update it.
# The pinned source is public; runner verifiers still need read/traverse access after chown.
# Apply the public mask only to Git checkout. Open its log under the caller's private mask.
(
    umask 022
    "${gitclean[@]}" --git-dir="$w/meta.git" --work-tree="$w/src" checkout -q --detach FETCH_HEAD
) >"$w/source-checkout.log" 2>&1
chmod -R a-w,go+rX "$w/meta.git"
sudo chown -hR "$user:$user" "$w/src"
sudo chmod 755 "$w/src"
# Probe as the unprivileged runner verifier after chown, not as the worker or root.
while read -r _blob path; do
    [[ -f "$w/src/$path" && -r "$w/src/$path" && ! -L "$w/src/$path" ]]
done < "$w/source.pins"
integrity before
[[ ! -e "$w/src/app/build/test-results" && ! -L "$w/src/app/build/test-results" ]]

stage=distribution
download_distribution() {
python3 -I - <<'PY'
import urllib.request as u, urllib.parse as p, time
class Guard(u.HTTPRedirectHandler):
    def redirect_request(self,req,fp,code,msg,headers,newurl):
        t=p.urlsplit(newurl)
        if t.scheme!="https" or t.hostname!="release-assets.githubusercontent.com" or t.port not in (443,None) or t.username or t.password:
            raise RuntimeError("unapproved_gradle_redirect")
        return super().redirect_request(req,fp,code,msg,headers,newurl)
url="https://github.com/gradle/gradle-distributions/releases/download/v8.9.0/gradle-8.9-bin.zip"
try:
    with u.build_opener(u.ProxyHandler({}),Guard()).open(url,timeout=60) as r,open("gradle.zip","xb") as f:
        limit=160*1024*1024
        deadline=time.monotonic()+120
        if r.status != 200: raise RuntimeError("gradle_http")
        written=0
        while True:
            buf=r.read(1024*1024)
            if not buf: break
            written+=len(buf)
            if written>limit or time.monotonic()>deadline: raise RuntimeError("gradle_download_bound")
            f.write(buf)
except Exception:
    raise SystemExit("gradle_distribution_download_failed")
PY
echo 'd725d707bfabd4dfdc958c624003b3c80accc03f7037b5122c4b1d0ef15cecab  gradle.zip' | sha256sum -c
unzip -q gradle.zip
# The validated archive is the authority for the extracted distribution.
(cd gradle-8.9 && find . -type f -print0 | LC_ALL=C sort -z | xargs -0 sha256sum) > gradle-files.lock
chmod -R a-w gradle-8.9
}
download_distribution >"$w/gradle-input.log" 2>&1
chmod -R go+rX "$w/gradle-8.9"

stage=robolectric
mkdir -m 755 "$w/sdks"
"${gitclean[@]}" --git-dir="$w/meta.git" cat-file blob "$sha:scripts/diagnostic/robolectric-lock.json" > "$w/robo-lock.json"
python3 -I - "$w/robo-lock.json" > "$w/sdks.pins" <<'PY'
import json,re,sys
pins=json.load(open(sys.argv[1]))
for v in ("14-robolectric-10818077-i7", "15-robolectric-12650502-i7"):
    name=f"android-all-instrumented-{v}.jar"
    pin=pins[name]
    if not re.fullmatch(r"[a-f0-9]{128}",pin): raise SystemExit(2)
    print(v, name, pin)
PY
while read -r version jar pin; do
    url="https://maven-central.storage-download.googleapis.com/maven2/org/robolectric/android-all-instrumented/$version/$jar"
    code=$(/usr/bin/env -i PATH=/usr/bin:/bin /usr/bin/curl -q -fsS --noproxy '*' --proto '=https' --tlsv1.2 --max-redirs 0 --connect-timeout 15 --max-time 120 --max-filesize 268435456 -w '%{http_code}' -o "$w/sdks/$jar" "$url" 2>>"$w/sdks-fetch.log")
    [[ "$code" == 200 ]]
    chmod 444 "$w/sdks/$jar"
    printf '%s  %s\n' "$pin" "$jar" >> "$w/sdks.sha512"
done < "$w/sdks.pins"
[[ "$(wc -l < "$w/sdks.sha512")" == 2 ]]
pin_inputs
printf '%s\n' 'integrated20_inputs=VERIFIED sdk=35 tools=34.0.0 gradle=8.9 robolectric_api34_and_api35=2/2'

# Shared argv exactly reconstructed, no shell concatenation and no caller arguments.
task=(--no-daemon --no-build-cache --no-configuration-cache --no-parallel --max-workers=1 --console=plain
    -Pkotlin.compiler.execution.strategy=in-process -PdalveterNativeAi=false -Pandroid.builder.sdkDownload=false
    -I gradle/verify-no-packaging.init.gradle -I "$w/integrated20.init.gradle" :app:testDebugUnitTest --rerun)
for selector in "${selections[@]}"; do task+=(--tests "$selector"); done
shared=(/usr/bin/setpriv "--reuid=$user" "--regid=$user" --init-groups --no-new-privs
    /usr/bin/env -i "PATH=$JAVA_HOME_17_X64/bin:/usr/bin:/bin" "HOME=$home" "TMPDIR=$home/tmp"
    "JAVA_HOME=$JAVA_HOME_17_X64" "ANDROID_HOME=$ANDROID_HOME" "ANDROID_SDK_ROOT=$ANDROID_HOME"
    "GRADLE_USER_HOME=$home/gradle" DALVETER_CI_MAVEN_MIRROR=1
    "DV_ROBOLECTRIC_DIR=$w/sdks" "DV_INTEGRATED20_FILTERS=$w/selectors" LC_ALL=C.UTF-8)
cd "$w/src"
stage=warm
rc=0
sudo timeout --kill-after=5s 1100s /usr/bin/python3 -I "$w/lint_warm_bridge.py" launch "$(id -u)" "$(id -g)" \
    "${shared[@]}" DV_INTEGRATED20_MODE=warm "$w/gradle-8.9/bin/gradle" \
    "-Dhttps.proxyHost=127.0.0.1" "-Dhttps.proxyPort=__DV_PORT__" \
    "-Dhttp.proxyHost=127.0.0.1" "-Dhttp.proxyPort=__DV_PORT__" \
    "${task[@]}" --test-dry-run >"$w/warm.log" 2>&1 || rc=$?
(set -o noclobber; printf '%s\n' "$rc" > "$w/warm.exit")
stop_worker
"${py[@]}" check-warm "$w"
# The warm test task dry-runs its exact filter; real resource/compiler prerequisites
# must have produced the AGP R.jar and all seven compiled test class entry points.
python3 -I - "$w/src/app/build" "$w/selectors" <<'PY'
from pathlib import Path
import sys
build=Path(sys.argv[1])
suites={x.rpartition(".")[0].replace(".","/")+".class" for x in Path(sys.argv[2]).read_text().splitlines()}
def good(p): return not p.is_symlink() and p.is_file() and p.stat().st_size>0
if not any(good(p) for p in (build/"intermediates").rglob("R.jar")):
    raise SystemExit("integrated20_resource_prerequisite=BLOCKED")
classes=tuple(p.relative_to(build).as_posix() for p in build.rglob("*.class") if good(p))
if not all(any(p.endswith("/"+s) for p in classes) for s in suites):
    raise SystemExit("integrated20_compilation_prerequisite=BLOCKED")
PY
j="$w/src/app/build/test-results/testDebugUnitTest"
[[ -d "$j" && ! -L "$j" && ! -e "$w/warm-xml" && ! -L "$w/warm-xml" ]]
sudo mv -- "$j" "$w/warm-xml"
[[ ! -e "$j" && ! -L "$j" ]]
printf '%s\n' 'integrated20_warm=READY actual_prerequisites=READY test_bodies=NOT_RUN'

stage=pre-offline
pin_inputs
integrity pre-offline
"${py[@]}" arm "$w"

stage=runtime
rc=0
sudo timeout --kill-after=5s 1250s /usr/bin/unshare --net --pid --fork --kill-child=KILL -- /bin/sh -ec '
    # A failed probe must not look like a successful query with empty output.
    links=$(ip -o link show) || exit 2
    [ "$(printf "%s\n" "$links" | wc -l)" -eq 1 ] || exit 2
    case "$links" in *": lo: "*) ;; *) exit 2 ;; esac
    ipv4=$(ip route show) || exit 2
    [ -z "$ipv4" ] || exit 2
    ipv6=$(ip -6 route show) || exit 2
    [ -z "$ipv6" ] || exit 2
    ip link set lo up || exit 2
    umask 022
    printf "%s\n" DV_INTEGRATED20_OFFLINE_NET_OK
    exec "$@"
' sh "${shared[@]}" DV_INTEGRATED20_MODE=runtime "$w/gradle-8.9/bin/gradle" --offline "${task[@]}" >"$w/runtime.log" 2>&1 || rc=$?
(set -o noclobber; printf '%s\n' "$rc" > "$w/runtime.exit")
printf 'integrated20_runtime_gradle_exit=%d\n' "$rc"

stage=post
stop_worker
pin_inputs
integrity after

stage=receipt
"${py[@]}" verify "$w"
