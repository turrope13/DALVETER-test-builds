#!/bin/bash
# Entry point is the guarded GitHub job. Never run this controller outside it.
# Raw shell and descendant stderr is never public, including failures opening logs.
exec 2>/dev/null || exit 2
set -euo pipefail
umask 077
export PATH=/usr/bin:/usr/sbin:/bin LC_ALL=C.UTF-8
readonly w="$PWD"
readonly sha=050aa60761b6c4a0dd88ee9d63c34451b50f6c02
readonly tree=1dc79bbe8f3d5924cb42fc53190683f19c711e07
readonly recovery=5663feafab15b6242bfd1efef04b11f2318aa01a
readonly user=dalvetertz01
readonly tools="$w/toolchain" archive="$w/archives"
readonly java="$tools/jdk-17" sdk="$tools/android-sdk"
[[ "$w" =~ ^/tmp/dalveter-tz01\.[A-Za-z0-9]{8}$ && -d "$w" && ! -L "$w" ]]

stage=entry
made_user=0
stopping() {
    local rc=$?
    trap - EXIT
    if ((made_user==1)); then stop_worker || rc=2; fi
    if ((rc!=0)); then printf 'tz01=BLOCKED stage=%s exit=%d\n' "$stage" "$rc"; fi
    exit "$rc"
}
trap stopping EXIT
trap 'exit 143' TERM
trap 'exit 130' INT

gitclean=(/usr/bin/env -i PATH=/usr/bin:/bin GIT_CONFIG_NOSYSTEM=1 GIT_CONFIG_GLOBAL=/dev/null GIT_TERMINAL_PROMPT=0 /usr/bin/git -c credential.helper= -c http.followRedirects=false -c core.hooksPath=/dev/null -c core.fsmonitor=false)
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
worker=(/usr/bin/setpriv "--reuid=$user" "--regid=$user" --init-groups --no-new-privs)
py=(/usr/bin/python3 -I "$w/verify_tz01_clean_compile.py")

disk_floor() {
    /usr/bin/python3 -I - "$w" "$1" <<'PY'
import shutil,sys
raise SystemExit(0 if shutil.disk_usage(sys.argv[1]).free >= int(sys.argv[2]) * 1024**3 else 2)
PY
}
integrity() {
    local phase=$1 area=$2 meta="$w/meta-$2.git" src="$w/src-$2" h t st
    case "$phase:$area" in warm-before:warm|warm-after:warm|offline-before:offline|offline-after:offline) ;; *) return 2 ;; esac
    local inspect=(sudo -n "${worker[@]}" "${gitclean[@]}" --no-optional-locks "--git-dir=$meta" "--work-tree=$src" -c "safe.directory=$src")
    h=$("${inspect[@]}" rev-parse --verify HEAD)
    t=$("${inspect[@]}" rev-parse --verify 'HEAD^{tree}')
    st=$("${inspect[@]}" status --porcelain=v1 --untracked-files=all)
    [[ "$h" == "$sha" && "$t" == "$tree" && -z "$st" ]]
    [[ ! -e "$src/local.properties" && ! -L "$src/local.properties" ]]
    # Check the whole temporary controller tree and worker-home scope; no package artifacts.
    sudo -n /usr/bin/python3 -I - "$w" <<'PY'
import os,sys
def failed(error): raise error
root=sys.argv[1]
if not os.path.isdir(root) or os.path.islink(root): raise SystemExit(2)
for _, dirs, files in os.walk(root,onerror=failed,followlinks=False):
    if any(f.lower().endswith((".apk",".aab")) for f in dirs + files): raise SystemExit(2)
PY
    printf 'tz01_integrity=%s head=exact tree=exact tracked=clean apk_aab=0\n' "$phase"
}
checkout() {
    local area=$1 src="$w/src-$1" meta="$w/meta-$1.git"
    case "$area" in warm|offline) ;; *) return 2 ;; esac
    [[ ! -e "$src" && ! -L "$src" && ! -e "$meta" && ! -L "$meta" ]]
    mkdir -m 755 "$src"
    "${gitclean[@]}" init -q --bare "$meta"
    printf '%s\n' "$w/source.git/objects" > "$meta/objects/info/alternates"
    [[ "$("${gitclean[@]}" --git-dir="$meta" rev-parse --verify "$sha^{tree}")" == "$tree" ]]
    (
        umask 022
        "${gitclean[@]}" --git-dir="$meta" --work-tree="$src" checkout -q --detach "$sha"
    ) >>"$w/checkout-$area.log" 2>&1
    chmod -R a-w,go+rX "$meta"
    sudo -n chown -hR "$user:$user" "$src"
    [[ -d "$src/app" && ! -L "$src/app" && ! -e "$src/app/build" && ! -L "$src/app/build" &&
       ! -e "$src/.gradle" && ! -L "$src/.gradle" ]]
    sudo -n install -d -o "$user" -g "$user" -m 700 "$w/home-$area" "$w/home-$area/tmp" \
        "$w/home-$area/android-user" "$w/home-$area/xdg-cache"
    sudo -n test ! -e "$w/home-$area/gradle"
    integrity "$area-before" "$area"
}
worker_paths() {
    local mode=$1 uid gid rc=0 reason
    shift
    case "$mode" in readonly|quarantine) ;; *) return 2 ;; esac
    [[ $# -ge 1 ]] || return 2
    if ! uid=$(/usr/bin/id -u "$user") || ! gid=$(/usr/bin/id -g "$user") ||
        [[ ! "$uid" =~ ^[1-9][0-9]*$ || ! "$gid" =~ ^[1-9][0-9]*$ ]]; then
        printf '%s\n' 'tz01_worker_guard=BLOCKED code=WORKER_IDENTITY'
        return 2
    fi
    # Invert access tests only inside the authenticated worker. A sudo/setpriv
    # failure is an execution error, not evidence that a path was inaccessible.
    sudo -n "${worker[@]}" /bin/sh -eu -c '
        uid=$1; gid=$2; mode=$3; shift 3
        actual_uid=$(/usr/bin/id -u) || exit 71
        actual_gid=$(/usr/bin/id -g) || exit 71
        test "$actual_uid" = "$uid" && test "$actual_gid" = "$gid" || exit 71
        for path do
            case "$mode" in
                readonly)
                    test -r "$path" || exit 72
                    if test -d "$path"; then test -x "$path" || exit 72; fi
                    test ! -w "$path" || exit 73
                    ;;
                quarantine) test ! -x "$path" || exit 74 ;;
                *) exit 75 ;;
            esac
        done
    ' sh "$uid" "$gid" "$mode" "$@" >/dev/null 2>&1 || rc=$?
    case "$rc" in
        0) return 0 ;;
        71) reason=WORKER_IDENTITY ;;
        72) reason=INPUT_UNREADABLE ;;
        73) reason=INPUT_WRITABLE ;;
        74) reason=QUARANTINE_TRAVERSABLE ;;
        *) reason=WORKER_EXECUTION ;;
    esac
    printf 'tz01_worker_guard=BLOCKED code=%s\n' "$reason"
    return 2
}
pin_inputs() {
    (cd "$tools" && sha256sum --check --status "$w/toolchain-files.sha256") || return 2
    (cd "$w/sdks" && sha512sum --check --status "$w/sdks.sha512") || return 2
    worker_paths readonly "$tools" "$tools/gradle-8.9" "$tools/gradle-8.9/bin/gradle" \
        "$java" "$java/bin/java" "$java/bin/javac" "$sdk" \
        "$sdk/platforms/android-35/android.jar" "$sdk/build-tools/34.0.0/aapt2" \
        "$w/sdks" "$w/sdks/"*.jar || return 2
}

stage=prepare
disk_floor 11
for tool in /usr/bin/setpriv /usr/bin/unshare /usr/bin/python3 /usr/bin/curl /usr/bin/git /usr/sbin/ip; do [[ -x "$tool" ]]; done
account_rc=0
/usr/bin/getent passwd "$user" >/dev/null 2>&1 || account_rc=$?
[[ "$account_rc" == 2 ]]
sudo -n useradd -M -d /nonexistent -s /usr/sbin/nologin "$user"
made_user=1
"${gitclean[@]}" init -q --bare "$w/source.git"
timeout 180s "${gitclean[@]}" --git-dir="$w/source.git" fetch -q --no-tags --depth=1 https://github.com/turrope13/DALVETER.git "$sha" >"$w/source-fetch.log" 2>&1
[[ "$("${gitclean[@]}" --git-dir="$w/source.git" rev-parse --verify FETCH_HEAD)" == "$sha" ]]
[[ "$("${gitclean[@]}" --git-dir="$w/source.git" rev-parse --verify "$sha^{tree}")" == "$tree" ]]
[[ "$("${gitclean[@]}" --git-dir="$w/source.git" rev-parse --verify "$sha:gradle/verify-no-packaging.init.gradle")" == 2f142da706b7b0564e3fdc180b80f0a82896203b ]]
[[ "$("${gitclean[@]}" --git-dir="$w/source.git" rev-parse --verify "$sha:scripts/diagnostic/robolectric-lock.json")" == 2c21fe28cb4b247bb0f49a2387386541f857ff60 ]]
[[ "$("${gitclean[@]}" --git-dir="$w/source.git" rev-parse --verify "$sha:gradle/libs.versions.toml")" == 033a323343f3b7e6b56c0b1fe7e60fc7e5dabd07 ]]
chmod -R a-w,go+rX "$w/source.git"
checkout warm

stage=toolchain
toolchain_block() {
    # All arguments come from internal literals or the finite classifier below.
    printf 'tz01_toolchain=BLOCKED phase=%s reason=%s exit=%d\n' "$1" "$2" "$3"
    exit "$3"
}
toolchain_archive_reason() {
    /usr/bin/python3 -I - "$1" "$2" <<'PY'
import os, stat, sys
phase, path = sys.argv[1:]
units = {
    "bootstrap": "BOOTSTRAP", "atomic_publish": "PUBLISH",
    "zulu17.70.201-ca-jdk17.0.21.1-linux_x64.tar.gz": "JDK",
    "gradle-8.9-bin.zip": "GRADLE", "platform-35_r02.zip": "SDK_PLATFORM",
    "build-tools_r34-linux.zip": "SDK_BUILD_TOOLS",
}
download = {
    "download lock differs from the reviewed lock": "LOCK_REJECTED",
    "unexpected toolchain download lock": "LOCK_REJECTED",
    "download lock does not match the offline archive pin": "LOCK_REJECTED",
    "archive transport failed": "TRANSPORT_REJECTED",
    "archive server did not return HTTP 200": "HTTP_REJECTED",
    "download URL is not allowed by the pinned HTTPS policy": "URL_REJECTED",
    "archive redirect is ambiguous or exceeds the limit": "REDIRECT_REJECTED",
    "archive redirect URL is malformed": "REDIRECT_REJECTED",
    "archive redirect limit exceeded": "REDIRECT_REJECTED",
    "archive response length differs from the pin": "BYTES_REJECTED",
    "archive response body differs from the pinned length": "BYTES_REJECTED",
    "archive response length or SHA-256 differs from the pin": "BYTES_REJECTED",
    "archive download deadline exceeded": "TIME_LIMIT",
    "cannot arm archive download deadline while an alarm is active": "TIMER_UNAVAILABLE",
    "archive download failed": "OS_ERROR_REDACTED",
    "archive proxy bypass is not allowed for a pinned HTTPS host": "PROXY_REJECTED",
    "archive HTTPS proxy requires a configured credential-free HTTP CONNECT route": "PROXY_REJECTED",
    "archive directory must not be the filesystem root": "DIRECTORY_REJECTED",
    "unsafe archive directory ownership or write permissions": "DIRECTORY_REJECTED",
    "archive directory is inside an existing tool or cache directory": "DIRECTORY_REJECTED",
}
install = {
    "install parent must not be the filesystem root": "DIRECTORY_REJECTED",
    "install destination is inside an existing tool or cache directory": "DIRECTORY_REJECTED",
    "install destination is inside an existing tool layout": "DIRECTORY_REJECTED",
    "unsafe install parent ownership or write permissions": "DIRECTORY_REJECTED",
    "Linux renameat2 unavailable; refusing non-atomic install": "ATOMIC_PUBLISH_REJECTED",
    "installed entrypoint is not usable as a file": "ENTRYPOINT_REJECTED",
}
result = "TOOL_REJECTED_UNCLASSIFIED"
try:
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as stream:
        info = os.fstat(stream.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_size > 65536:
            raise ValueError()
        data = stream.read(65537)
        if len(data) != info.st_size:
            raise ValueError()
    rows = [line for line in data.decode("utf-8").splitlines() if line.startswith("STOP ")]
    if len(rows) == 1:
        unit, sep, message = rows[0][5:].partition(": ")
        policy = download if phase == "DOWNLOAD" else install if phase == "INSTALL" else {}
        if sep and unit in units and message in policy:
            result = units[unit] + "_" + policy[message]
except (OSError, ValueError, UnicodeError):
    pass
print(result)
PY
}
toolchain_action() {
    local phase=$1 logfile=$2 rc=0 reason
    shift 2
    "$@" >"$logfile" 2>&1 || rc=$?
    if (( rc == 0 )); then return 0; fi
    case "$rc" in
        124) reason=TIMEOUT ;;
        137) reason=KILL_OR_TIMEOUT ;;
        1) reason=$(toolchain_archive_reason "$phase" "$logfile" 2>/dev/null) || reason=TOOL_REJECTED_UNCLASSIFIED ;;
        *) reason=CLI_EXECUTION_FAILED ;;
    esac
    toolchain_block "$phase" "$reason" "$rc"
}

mkdir -m 700 "$archive" "$w/recovery" >"$w/toolchain-setup.log" 2>&1 ||
    toolchain_block RECOVERY_SETUP PRIVATE_DIRECTORY "$?"
"${gitclean[@]}" init -q --bare "$w/recovery.git" >>"$w/toolchain-setup.log" 2>&1 ||
    toolchain_block RECOVERY_SETUP GIT_INIT "$?"
timeout 120s "${gitclean[@]}" --git-dir="$w/recovery.git" fetch -q --no-tags --depth=1 \
    https://github.com/turrope13/DALVETER.git "$recovery" >"$w/recovery-fetch.log" 2>&1 ||
    toolchain_block RECOVERY_FETCH GIT_FETCH "$?"
observed=$("${gitclean[@]}" --git-dir="$w/recovery.git" rev-parse --verify FETCH_HEAD 2>>"$w/recovery-fetch.log") ||
    toolchain_block RECOVERY_IDENTITY GIT_REF_READ "$?"
[[ "$observed" == "$recovery" ]] || toolchain_block RECOVERY_IDENTITY SHA_MISMATCH 1
"${gitclean[@]}" --git-dir="$w/recovery.git" cat-file blob "$recovery:scripts/local/dalveter_verify_toolchain.py" \
    >"$w/recovery/dalveter_verify_toolchain.py" 2>"$w/recovery-materialize.log" ||
    toolchain_block RECOVERY_SCRIPT GIT_BLOB "$?"
"${gitclean[@]}" --git-dir="$w/recovery.git" cat-file blob "$recovery:scripts/local/dalveter-linux-x64-toolchain.lock.json" \
    >"$w/recovery/dalveter-linux-x64-toolchain.lock.json" 2>>"$w/recovery-materialize.log" ||
    toolchain_block RECOVERY_LOCK GIT_BLOB "$?"
(
    cd "$w/recovery" &&
    printf '%s  %s\n' 'c30ed177b57eb92a5e970bbe810e72cf58aa9ded02f78e35d9fb6d6c0b20aba9' dalveter_verify_toolchain.py |
        sha256sum --check --status
) >"$w/recovery-pin.log" 2>&1 || toolchain_block RECOVERY_SCRIPT SHA256_CHECK "$?"
(
    cd "$w/recovery" &&
    printf '%s  %s\n' 'e962e86be842c0035ddf3b0176343709ff884298330d836cb5e9c3619187b562' dalveter-linux-x64-toolchain.lock.json |
        sha256sum --check --status
) >>"$w/recovery-pin.log" 2>&1 || toolchain_block RECOVERY_LOCK SHA256_CHECK "$?"
(
    cd "$w/recovery" || toolchain_block RECOVERY_SETUP PRIVATE_CWD "$?"
    toolchain_action DOWNLOAD "$w/toolchain-download.log" /usr/bin/timeout --kill-after=5s 840s \
        /usr/bin/python3 -I dalveter_verify_toolchain.py --archives "$archive" --download
    toolchain_action INSTALL "$w/toolchain-install.log" /usr/bin/timeout --kill-after=5s 360s \
        /usr/bin/python3 -I dalveter_verify_toolchain.py --archives "$archive" --install "$tools"
)
grep -Fxq 'PASS archive download 4/4; archive layout, install, AGP, Robolectric, tests and packaging NOT RUN' \
    "$w/toolchain-download.log" 2>/dev/null || toolchain_block DOWNLOAD_RECEIPT EXACT_SENTINEL_MISSING "$?"
grep -Fxq 'PASS isolated install 4/4; AGP, Robolectric, tests and packaging NOT RUN' \
    "$w/toolchain-install.log" 2>/dev/null || toolchain_block INSTALL_RECEIPT EXACT_SENTINEL_MISSING "$?"
chmod -R a-w,go+rX "$tools" >"$w/toolchain-seal.log" 2>&1 ||
    toolchain_block INPUT_SEAL READONLY_MODE "$?"
(cd "$tools" && find . -type f -print0 | LC_ALL=C sort -z | xargs -0 sha256sum) \
    >"$w/toolchain-files.sha256" 2>>"$w/toolchain-seal.log" ||
    toolchain_block INPUT_SEAL FILE_MANIFEST "$?"
jversion=$("$java/bin/javac" -version 2>&1) || toolchain_block JDK_ENTRYPOINT VERSION_COMMAND "$?"
[[ "$jversion" == 'javac 17.0.21.1' ]] || toolchain_block JDK_ENTRYPOINT VERSION_MISMATCH 1
[[ -s "$sdk/platforms/android-35/android.jar" && -x "$sdk/build-tools/34.0.0/aapt2" ]] ||
    toolchain_block SDK_ENTRYPOINT EXPECTED_FILE_UNAVAILABLE 1
"$sdk/build-tools/34.0.0/aapt2" version >"$w/aapt2.log" 2>&1 ||
    toolchain_block SDK_ENTRYPOINT VERSION_COMMAND "$?"
grep -Fxq 'Android Asset Packaging Tool (aapt) 2.19-10229193' "$w/aapt2.log" 2>/dev/null ||
    toolchain_block SDK_ENTRYPOINT VERSION_MISMATCH "$?"
printf '%s\n' 'tz01_toolchain=VERIFIED jdk=17.0.21.1 gradle=8.9 agp=8.7.3 kotlin=2.0.21 sdk=35 tools=34.0.0 aapt2=2.19-10229193'

stage=robolectric
mkdir -m 755 "$w/sdks"
"${gitclean[@]}" --git-dir="$w/source.git" cat-file blob "$sha:scripts/diagnostic/robolectric-lock.json" > "$w/robo-lock.json"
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

task=(--no-daemon --no-build-cache --no-configuration-cache --no-parallel --max-workers=1 --console=plain
      -Pkotlin.compiler.execution.strategy=in-process -PdalveterNativeAi=false -Pandroid.builder.sdkDownload=false
      -I gradle/verify-no-packaging.init.gradle -I "$w/tz01-clean-compile.init.gradle" :app:compileDebugUnitTestKotlin)
env_for() {
    local area=$1 home="$w/home-$1"
    common=("/usr/bin/env" -i "PATH=$java/bin:/usr/bin:/bin" "HOME=$home" "TMPDIR=$home/tmp"
            "JAVA_HOME=$java" "ANDROID_HOME=$sdk" "ANDROID_SDK_ROOT=$sdk" "ANDROID_USER_HOME=$home/android-user"
            "JAVA_TOOL_OPTIONS=-Duser.home=$home -Djava.io.tmpdir=$home/tmp" "XDG_CACHE_HOME=$home/xdg-cache"
            "GRADLE_USER_HOME=$home/gradle" DALVETER_CI_MAVEN_MIRROR=1
            "DV_ROBOLECTRIC_DIR=$w/sdks" LC_ALL=C.UTF-8)
}
stage=warm
cd "$w/src-warm"
env_for warm
warm_start=$SECONDS
rc=0
sudo -n timeout --kill-after=5s 1250s /usr/bin/python3 -I "$w/lint_warm_bridge.py" launch "$(id -u)" "$(id -g)" \
    "${worker[@]}" "${common[@]}" DV_TZ01_MODE=warm "$tools/gradle-8.9/bin/gradle" \
    "-Dhttps.proxyHost=127.0.0.1" "-Dhttps.proxyPort=__DV_PORT__" \
    "-Dhttp.proxyHost=127.0.0.1" "-Dhttp.proxyPort=__DV_PORT__" \
    "${task[@]}" >"$w/warm.log" 2>&1 || rc=$?
stop_worker
[[ "$rc" == 0 ]]
"${py[@]}" log "$w/warm.log" warm >"$w/warm-tasks.proof"
"${py[@]}" artifacts "$w/src-warm/app/build" >"$w/warm-artifacts.proof"
integrity warm-after warm
printf 'tz01_warm=COMPILED seconds=%d tests=NOT_RUN\n' "$((SECONDS-warm_start))"

stage=seal-cache-copy
cd "$w"
mkdir -m 755 "$w/shared-deps"
sudo -n "${py[@]}" seal-cache "$w/home-warm/gradle/caches/modules-2" "$w/shared-deps/modules-2" >"$w/cache-before.proof"
stage=seal-cache-readback
sudo -n "${py[@]}" check-cache "$w/shared-deps/modules-2" >"$w/cache-sealed.proof"
chmod 555 "$w/shared-deps"
stage=seal-cache-receipt
cmp -s "$w/cache-before.proof" "$w/cache-sealed.proof"
# Retire both warm trees behind a runner-owned 0700 parent. Only the sealed module snapshot crosses lanes.
stage=seal-cache-quarantine
mkdir -m 700 "$w/warm-quarantine"
sudo -n mv -T -- "$w/src-warm" "$w/warm-quarantine/source"
stage=seal-cache-quarantine-metadata
# A cross-parent Linux rename checks write access on the moved directory.
# Stop the worker, preserve the sealed inode, and do not replace any destination.
stop_worker
[[ -d "$w/warm-quarantine" && ! -L "$w/warm-quarantine" &&
   "$(stat -c '%u:%a' -- "$w/warm-quarantine")" == "$(id -u):700" &&
   -d "$w/meta-warm.git" && ! -L "$w/meta-warm.git" &&
   "$(stat -c '%u:%a' -- "$w/meta-warm.git")" == "$(id -u):555" &&
   "$(stat -c '%d' -- "$w/meta-warm.git")" == "$(stat -c '%d' -- "$w/warm-quarantine")" &&
   ! -e "$w/warm-quarantine/git-metadata" && ! -L "$w/warm-quarantine/git-metadata" ]]
metadata_identity=$(stat -c '%d:%i:%u:%a' -- "$w/meta-warm.git")
sudo -n /usr/bin/mv --no-clobber -T -- "$w/meta-warm.git" "$w/warm-quarantine/git-metadata"
[[ ! -e "$w/meta-warm.git" && ! -L "$w/meta-warm.git" &&
   -d "$w/warm-quarantine/git-metadata" && ! -L "$w/warm-quarantine/git-metadata" &&
   "$(stat -c '%d:%i:%u:%a' -- "$w/warm-quarantine/git-metadata")" == "$metadata_identity" ]]
stage=seal-cache-quarantine
sudo -n mv -T -- "$w/home-warm" "$w/warm-quarantine/home"
[[ ! -e "$w/src-warm" && ! -L "$w/src-warm" && ! -e "$w/home-warm" && ! -L "$w/home-warm" ]]
[[ -d "$w/warm-quarantine" && ! -L "$w/warm-quarantine" &&
   "$(stat -c '%u:%a' -- "$w/warm-quarantine")" == "$(id -u):700" ]]
worker_paths quarantine "$w/warm-quarantine"
worker_paths readonly "$w/shared-deps" "$w/shared-deps/modules-2" \
    "$w/shared-deps/modules-2/files-2.1" "$w/shared-deps/modules-2/metadata-2.106"
printf 'tz01_warm_outputs=UNAVAILABLE_TO_OFFLINE_WORKER %s\n' "$(cat "$w/cache-sealed.proof")"

stage=offline-fresh-checkout
disk_floor 5
checkout offline
pin_inputs
[[ ! -e "$w/src-offline/app/build" && ! -L "$w/src-offline/app/build" && ! -e "$w/home-offline/gradle" ]]
printf '%s\n' 'tz01_offline_prerequisites=fresh_checkout,no_app_build,fresh_gradle_home'
stage=offline-compile
cd "$w/src-offline"
env_for offline
run_started=$SECONDS
rc=0
sudo -n timeout --kill-after=5s 1250s /usr/bin/unshare --net --pid --fork --kill-child=KILL -- /bin/sh -ec '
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
    printf "%s\n" DV_TZ01_OFFLINE_NET_OK
    exec "$@"
' sh "${worker[@]}" "${common[@]}" DV_TZ01_MODE=offline "GRADLE_RO_DEP_CACHE=$w/shared-deps" \
    "$tools/gradle-8.9/bin/gradle" --offline "${task[@]}" >"$w/offline.log" 2>&1 || rc=$?
stop_worker
elapsed=$((SECONDS-run_started))
printf 'tz01_offline_gradle_exit=%d seconds=%d\n' "$rc" "$elapsed"
[[ "$rc" == 0 ]]

stage=post
cd "$w"
pin_inputs
sudo -n "${py[@]}" check-cache "$w/shared-deps/modules-2" > "$w/cache-after.proof"
cmp -s "$w/cache-before.proof" "$w/cache-after.proof"
integrity offline-after offline
"${py[@]}" log "$w/offline.log" offline
"${py[@]}" artifacts "$w/src-offline/app/build"
printf '%s\n' 'tz01=PASS scope=clean_cached_offline_compile tests=NOT_RUN packaging=NOT_RUN cache_unchanged=YES egress=LOOPBACK_ONLY'
