#!/bin/bash
# Called only by the guarded workflow. Its stdout vocabulary is fixed.
set -euo pipefail
umask 077
export PATH=/usr/bin:/usr/sbin:/bin LC_ALL=C.UTF-8
readonly w="$PWD"
readonly vault="$w/private"
[[ "$w" =~ ^/tmp/dv-lint-pair\.[A-Za-z0-9]{8}$ && -d "$w" && ! -L "$w" &&
   -d "$vault" && ! -L "$vault" && "$(stat -c '%u:%a' "$vault")" == "$(id -u):700" ]]
readonly java="$(realpath -e -- "$1")" sdk="$(realpath -e -- "$2")"
readonly baseline=a28df30e785680366023fd6aee92583c6b74b0ef
readonly baseline_tree=d5932021c4fed65af283c73105e7093ac9f06fdc
readonly current=050aa60761b6c4a0dd88ee9d63c34451b50f6c02
readonly current_tree=1dc79bbe8f3d5924cb42fc53190683f19c711e07
readonly dist=d725d707bfabd4dfdc958c624003b3c80accc03f7037b5122c4b1d0ef15cecab
readonly begin="$(/usr/bin/python3 -I -c 'import time;print(time.monotonic_ns())')"
py=(/usr/bin/python3 -I "$w/lint_pair_receipt.py")
gitclean=(/usr/bin/env -i PATH=/usr/bin:/bin GIT_CONFIG_NOSYSTEM=1 GIT_CONFIG_GLOBAL=/dev/null GIT_TERMINAL_PROMPT=0 /usr/bin/git -c credential.helper= -c http.followRedirects=false -c core.hooksPath=/dev/null -c core.fsmonitor=false)
stage=setup
arm=none
active_user=
result=
stage_seconds=0
arm_base=
arm_current=

stop_user() {
    local who=$1 uid r
    uid=$(id -u "$who") || return 2
    r=0
    sudo -n pkill -KILL -u "$uid" >/dev/null 2>&1 || r=$?
    [[ "$r" == 0 || "$r" == 1 ]] || return 2
    for _ in {1..20}; do
        r=0
        sudo -n pgrep -u "$uid" >/dev/null 2>&1 || r=$?
        if [[ "$r" == 1 ]]; then return 0; fi
        [[ "$r" == 0 ]] || return 2
        sleep .1
    done
    return 2
}
forget_user() {
    stop_user "$1" || return 2
    sudo -n userdel "$1" >/dev/null 2>&1 || return 2
    if id "$1" >/dev/null 2>&1; then return 2; fi
}

finalize() {
    local rc=$? cleanup=0
    trap - EXIT INT TERM
    if [[ -n "$active_user" ]]; then forget_user "$active_user" || cleanup=2; fi
    cd /tmp || cleanup=2
    sudo -n rm -rf --one-file-system -- "$w" >/dev/null 2>&1 || cleanup=2
    if [[ -e "$w" || -L "$w" ]]; then cleanup=2; fi
    if (( cleanup != 0 )); then
        printf '%s\n' 'tz03_lint=BLOCKED stage=CLEANUP_UNVERIFIED'
        exit 2
    fi
    if [[ -n "$result" && "$rc" == 2 ]]; then
        printf '%s\n' "$arm_base" "$arm_current" "$result"
        exit "$rc"
    fi
    printf 'tz03_lint=BLOCKED arm=%s stage=%s seconds=%d\n' "$arm" "$stage" "$stage_seconds"
    exit 2
}
trap finalize EXIT
trap 'exit 143' TERM
trap 'exit 130' INT

# Known historical toolchain versions; never send hosted environment through to Gradle.
[[ "$java" == /* && "$sdk" == /* && -x "$java/bin/javac" &&
   -s "$sdk/platforms/android-35/android.jar" && -x "$sdk/build-tools/34.0.0/aapt2" ]]
[[ "$("$java/bin/javac" -version 2>&1)" == 'javac 17.0.21.1' ]]
[[ "$("$sdk/build-tools/34.0.0/aapt2" version 2>&1)" == 'Android Asset Packaging Tool (aapt) 2.19-10229193' ]]
for bin in /usr/bin/unshare /usr/bin/setpriv /usr/bin/timeout /usr/sbin/ip; do [[ -x "$bin" ]]; done
"${py[@]}" budget "$w" "$begin" 650 >/dev/null

stage=gradle_distribution
/usr/bin/timeout --kill-after=5s 160s /usr/bin/python3 -I - "$vault/gradle.zip" <<'DOWNLOAD' >"$vault/distribution.log" 2>&1
import sys, time, urllib.parse, urllib.request as req
class Redirect(req.HTTPRedirectHandler):
    def redirect_request(self,request,fp,code,msg,headers,url):
        x=urllib.parse.urlsplit(url)
        if (x.scheme!="https" or x.hostname!="release-assets.githubusercontent.com"
                or x.port not in (443,None) or x.username or x.password):
            raise ValueError("redirect")
        return super().redirect_request(request,fp,code,msg,headers,url)
url="https://github.com/gradle/gradle-distributions/releases/download/v8.9.0/gradle-8.9-bin.zip"
deadline=time.monotonic()+120
loader=req.build_opener(req.ProxyHandler({}),Redirect)
with loader.open(url,timeout=60) as response,open(sys.argv[1],"xb") as out:
    if response.status!=200: raise ValueError("http")
    total=0
    while part:=response.read(1024*1024):
        total+=len(part)
        if total>160*1024*1024 or time.monotonic()>deadline: raise ValueError("bound")
        out.write(part)
DOWNLOAD
printf '%s  %s\n' "$dist" "$vault/gradle.zip" | sha256sum --check --status
(umask 022; unzip -q "$vault/gradle.zip" -d "$w") >"$vault/unzip.log" 2>&1
chmod -R a-w,go+rX "$w/gradle-8.9"
(cd "$w/gradle-8.9"; find . -type f -print0 | LC_ALL=C sort -z | xargs -0 sha256sum) >"$vault/gradle.lock"
sha256sum "$java/bin/java" "$java/bin/javac" "$sdk/platforms/android-35/android.jar" \
    "$sdk/build-tools/34.0.0/aapt2" >"$vault/sdk.lock"
inputs() {
    (cd "$w/gradle-8.9"; sha256sum --check --status "$vault/gradle.lock")
    sha256sum --check --status "$vault/sdk.lock"
    printf '%s  %s\n' "$dist" "$vault/gradle.zip" | sha256sum --check --status
    (cd "$w"; sha256sum --check --status "$vault/controllers.lock")
    sudo -n "${worker[@]}" /bin/sh -eu -c '
        for p; do test -r "$p"; test ! -w "$p"; done
    ' sh "$w/gradle-8.9" "$w/gradle-8.9/bin/gradle" "$java" "$java/bin/java" "$sdk" \
         "$sdk/platforms/android-35" "$sdk/build-tools/34.0.0" "$sdk/platforms/android-35/android.jar" "$sdk/build-tools/34.0.0/aapt2" "$w/lint-graph.init.gradle"
}
scan() {
    sudo -n /usr/bin/python3 -I - "$w" <<'SCAN'
import os,sys
def fail(e):raise e
for _,dirs,files in os.walk(sys.argv[1], onerror=fail, followlinks=False):
    if any(n.lower().endswith((".apk",".aab")) for n in dirs+files):
        raise SystemExit(2)
SCAN
}
integrity() {
    local h t status
    local inspect=(sudo -n "${worker[@]}" "${gitclean[@]}" --no-optional-locks
                   "--git-dir=$meta" "--work-tree=$src" -c "safe.directory=$src")
    h=$("${inspect[@]}" rev-parse --verify HEAD)
    t=$("${inspect[@]}" rev-parse --verify 'HEAD^{tree}')
    status=$("${inspect[@]}" status --porcelain=v1 --untracked-files=all)
    [[ "$h" == "$source" && "$t" == "$tree" && -z "$status" ]]
    sudo -n "${worker[@]}" test ! -e "$src/local.properties"
    sudo -n "${worker[@]}" test ! -L "$src/local.properties"
    scan
}
check_source_config() {
    local path pin actual
    while read -r pin path; do
        actual=$("${gitclean[@]}" "--git-dir=$meta" rev-parse --verify "$source:$path")
        [[ "$actual" == "$pin" ]] || return 2
    done <<'CONFIG'
0ae4042672f91731280c23922f15ad2094af48d0 build.gradle.kts
dec2ec87642a3e807e6cfa51db0ed4471514f207 app/build.gradle.kts
dd3942a77b1eb66b533f36727e8afeb1c79777b5 settings.gradle.kts
f90a875143575e30a940d87fcbf986b9c56c7026 gradle.properties
033a323343f3b7e6b56c0b1fe7e60fc7e5dabd07 gradle/libs.versions.toml
7179de4de65b7e498ed8a437905bccaa69c99d35 gradle/wrapper/gradle-wrapper.properties
2f142da706b7b0564e3fdc180b80f0a82896203b gradle/verify-no-packaging.init.gradle
CONFIG
}

run_arm() {
    arm=$1
    local source=$2 tree=$3 username=$4 area="$w/$1" src="$w/$1/src" home="$w/$1/home" meta="$w/meta-$1.git"
    local shadow="$vault/$1" log="$vault/$1.runtime.log" cache="$w/$1/home/gradle/caches/modules-2/files-2.1"
    local before after started ended tick rc limit waitwarm waitlint digest
    local worker=(/usr/bin/setpriv "--reuid=$username" "--regid=$username" --init-groups --no-new-privs)
    local args=(--no-daemon --no-build-cache --no-configuration-cache --no-parallel --max-workers=1
                --console=plain -Pkotlin.compiler.execution.strategy=in-process -PdalveterNativeAi=false
                -Pandroid.builder.sdkDownload=false -I gradle/verify-no-packaging.init.gradle -I "$w/lint-graph.init.gradle")
    local shared=(/usr/bin/env -i "PATH=$java/bin:/usr/bin:/bin" "HOME=$home" "TMPDIR=$home/tmp"
                  "JAVA_HOME=$java" "ANDROID_HOME=$sdk" "ANDROID_SDK_ROOT=$sdk" "ANDROID_USER_HOME=$home/android-user"
                  "XDG_CACHE_HOME=$home/xdg" "GRADLE_USER_HOME=$home/gradle" DALVETER_CI_MAVEN_MIRROR=1
                  "JAVA_TOOL_OPTIONS=-Duser.home=$home -Djava.io.tmpdir=$home/tmp" LC_ALL=C.UTF-8)
    stage=checkout
    stage_seconds=0
    mkdir -m 700 "$area"
    if id "$username" >/dev/null 2>&1; then return 2; fi
    sudo -n useradd -M -U -d "$home" -s /usr/sbin/nologin "$username"
    active_user=$username
    mkdir -m 755 "$src"
    "${gitclean[@]}" init -q --bare "$meta"
    timeout --kill-after=5s 120s "${gitclean[@]}" "--git-dir=$meta" fetch -q --no-tags --depth=1 \
        https://github.com/turrope13/DALVETER.git "$source" >"$shadow.fetch.log" 2>&1
    [[ "$("${gitclean[@]}" "--git-dir=$meta" rev-parse --verify FETCH_HEAD)" == "$source" ]]
    check_source_config
    (umask 022; "${gitclean[@]}" "--git-dir=$meta" "--work-tree=$src" checkout -q --detach "$source") \
        >"$shadow.checkout.log" 2>&1
    chmod -R a-w,go+rX "$meta"
    sudo -n chown -hR "$username:$username" "$src"
    sudo -n chown "$username:$username" "$area"
    sudo -n install -d -o "$username" -g "$username" -m 700 \
        "$home" "$home/tmp" "$home/android-user" "$home/xdg"
    sudo -n "${worker[@]}" /bin/sh -eu -c '
        test -r "$1/app/build.gradle.kts"; test ! -e "$1/app/build"; test ! -L "$1/app/build"
        test ! -e "$1/.gradle"; test ! -L "$1/.gradle"; test ! -e "$2/gradle"; test ! -L "$2/gradle"
    ' sh "$src" "$home"
    integrity
    inputs

    stage=warm_prerequisites
    limit=$("${py[@]}" budget "$w" "$begin" 650)
    printf '%s\n' DV_WARM_STAGE_BEGIN DV_WARM_STAGE_ARGV_OK >"$shadow.warm.log"
    tick=$SECONDS
    rc=0
    sudo -n /bin/sh -eu -c 'cd "$1"; shift; exec "$@"' sh "$src" /usr/bin/timeout --kill-after=5s "${limit}s" \
      /usr/bin/python3 -I "$w/lint_warm_bridge.py" \
      launch "$(id -u)" "$(id -g)" "${worker[@]}" "${shared[@]}" DV_LINT_MODE=warm "$w/gradle-8.9/bin/gradle" \
      "-Dhttps.proxyHost=127.0.0.1" "-Dhttps.proxyPort=__DV_PORT__" \
      "-Dhttp.proxyHost=127.0.0.1" "-Dhttp.proxyPort=__DV_PORT__" \
      "${args[@]}" :app:dalveterPrepareLintDebug </dev/null >>"$shadow.warm.log" 2>&1 || rc=$?
    waitwarm=$((SECONDS-tick))
    stage_seconds=$waitwarm
    stop_user "$username"
    if [[ "$rc" == 124 || "$rc" == 137 ]]; then stage=warm_timeout; return 2; fi
    (( waitwarm > 0 && waitwarm <= limit + 10 ))
    /usr/bin/python3 -I "$w/lint_warm_trace.py" "$shadow.warm.log" "$rc" >"$shadow.warm.proof"
    integrity
    inputs
    sudo -n "${py[@]}" absent "$src"
    sudo -n "${worker[@]}" /bin/sh -eu -c '
        for p; do test ! -e "$p"; test ! -L "$p"; done
    ' sh "$area/selected.json" "$area/engine-inputs.json"
    sudo -n "${py[@]}" cache "$cache" >"$shadow.cache-before"
    if [[ "$arm" == current ]]; then cmp -s "$vault/baseline.cache-before" "$shadow.cache-before"; fi

    stage=offline_lint
    limit=$("${py[@]}" budget "$w" "$begin" 710)
    started=$(/usr/bin/python3 -I -c 'import time;print(time.time_ns())')
    tick=$SECONDS
    rc=0
    sudo -n /bin/sh -eu -c 'cd "$1"; shift; exec "$@"' sh "$src" /usr/bin/timeout --kill-after=5s "${limit}s" \
      /usr/bin/unshare --net --pid --fork --kill-child=KILL \
      -- /bin/sh -ec '
        links=$(/usr/sbin/ip -o link show) || exit 2
        [ "$(printf "%s\n" "$links" | wc -l)" -eq 1 ] || exit 2
        case "$links" in *": lo: "*) ;; *) exit 2 ;; esac
        ipv4=$(/usr/sbin/ip -4 route show) || exit 2
        ipv6=$(/usr/sbin/ip -6 route show) || exit 2
        [ -z "$ipv4" ] && [ -z "$ipv6" ] || exit 2
        /usr/sbin/ip link set lo up || exit 2
        umask 077
        printf "%s\n" DV_TZ03_LOOPBACK_ONLY
        exec "$@"
      ' sh "${worker[@]}" "${shared[@]}" DV_LINT_MODE=runtime "DV_TZ03_SELECTED_PATH=$area/selected.json" "DV_TZ03_WORKER_PATH=$area/engine-inputs.json" \
      "$w/gradle-8.9/bin/gradle" --offline "${args[@]}" -I "$w/lint-selected-graph.init.gradle" \
      -I "$w/lint-worker-classpath.init.gradle" :app:lintDebug </dev/null >"$log" 2>&1 || rc=$?
    ended=$(/usr/bin/python3 -I -c 'import time;print(time.time_ns())')
    waitlint=$((SECONDS-tick))
    stage_seconds=$waitlint
    stop_user "$username"
    if [[ "$rc" == 124 || "$rc" == 137 ]]; then stage=offline_timeout; return 2; fi
    (( waitlint > 0 && waitlint <= limit + 10 ))
    [[ "$rc" == 0 || "$rc" == 1 ]]

    stage=offline_receipt
    integrity
    inputs
    sudo -n "${py[@]}" cache "$cache" >"$shadow.cache-after"
    cmp -s "$shadow.cache-before" "$shadow.cache-after"
    (set -o noclobber; sudo -n "${py[@]}" copy "$src" "$started" "$ended" >"$shadow.xml")
    digest=$("${py[@]}" attest "$shadow.xml" "$log" "$rc")
    [[ "$digest" =~ ^[a-f0-9]{64}$ ]]
    printf '%s\n' "$digest" >"$shadow.sha256"
    (set -o noclobber; sudo -n "${py[@]}" selected-copy "$area/selected.json" "$started" "$ended" >"$shadow.selected")
    (set -o noclobber; sudo -n "${py[@]}" worker-copy "$area/engine-inputs.json" "$started" "$ended" >"$shadow.engine")
    case "$arm" in
      baseline) printf -v arm_base 'tz03_arm=baseline sha=%s tree=%s warm_seconds=%d offline_seconds=%d gradle_exit=%d report_sha256=%s' "$source" "$tree" "$waitwarm" "$waitlint" "$rc" "$digest" ;;
      current) printf -v arm_current 'tz03_arm=current sha=%s tree=%s warm_seconds=%d offline_seconds=%d gradle_exit=%d report_sha256=%s' "$source" "$tree" "$waitwarm" "$waitlint" "$rc" "$digest" ;;
      *) return 2 ;;
    esac
    stage=retire_arm
    forget_user "$username"
    active_user=
    sudo -n rm -rf --one-file-system -- "$area" "$meta"
    [[ ! -e "$area" && ! -L "$area" && ! -e "$meta" && ! -L "$meta" ]]
}

run_arm baseline "$baseline" "$baseline_tree" dvltbase
run_arm current "$current" "$current_tree" dvltcur
arm=pair
stage=selected_comparability
selection=$("${py[@]}" selected-pair "$vault/baseline.selected" "$vault/current.selected")
case "$selection" in
    DECLARED_SELECTION_EQUAL|DECLARED_SELECTION_DIFFERENT|DECLARED_SELECTION_INCOMPLETE) ;;
    *) exit 2 ;;
esac
engine=$("${py[@]}" worker-pair "$vault/baseline.engine" "$vault/current.engine")
case "$engine" in
    ENGINE_ORDERED_EQUAL|ENGINE_ORDERED_DIFFERENT|ENGINE_ORDERED_INCOMPLETE) ;;
    *) exit 2 ;;
esac
# The engine input vector does not attest AGP's transformed analysis-model views.
printf -v result 'tz03_lint=BLOCKED coverage=PARTIAL_PUBLIC_VARIANT_CONFIGURATIONS selected=%s worker=%s inventory=EXACT_MATCH comparator=NOT_RUN' "$selection" "$engine"
exit 2
