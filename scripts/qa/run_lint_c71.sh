#!/bin/bash
# Called only by the guarded workflow. Its stdout vocabulary is fixed.
set -euo pipefail
umask 077
export PATH=/usr/bin:/usr/sbin:/bin LC_ALL=C.UTF-8
readonly w="$PWD"
readonly vault="$w/private"
[[ "$w" =~ ^/tmp/dv-lint-c71\.[A-Za-z0-9]{8}$ && -d "$w" && ! -L "$w" &&
   -d "$vault" && ! -L "$vault" && "$(stat -c '%u:%a' "$vault")" == "$(id -u):700" ]]
readonly tools="$w/toolchain" archive="$vault/archives"
readonly java="$tools/jdk-17" sdk="$tools/android-sdk"
readonly recovery=5663feafab15b6242bfd1efef04b11f2318aa01a
[[ "$#" == 0 ]]

readonly source=c71a3b3de99e96f2ec9c251ac5a991e7ac23b606
readonly tree=7967917ebdbdbd4e990e1729a296f6c952ddaed4
readonly begin="$(/usr/bin/python3 -I -c 'import time;print(time.monotonic_ns())')"
py=(/usr/bin/python3 -I "$w/lint_c71_receipt.py")
gitclean=(/usr/bin/env -i PATH=/usr/bin:/bin GIT_CONFIG_NOSYSTEM=1 GIT_CONFIG_GLOBAL=/dev/null GIT_TERMINAL_PROMPT=0 /usr/bin/git --no-replace-objects -c credential.helper= -c http.followRedirects=false -c core.hooksPath=/dev/null -c core.fsmonitor=false)
stage=toolchain
checkout_step=NOT_STARTED
checkout_tick=$SECONDS
checkout_mark() { checkout_step=$1; checkout_tick=$SECONDS; }
active_user=
result=
stage_seconds=0
offline_phase=NOT_ENTERED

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
    if [[ -n "$result" && ( "$rc" == 0 || "$rc" == 1 ) ]]; then
        printf '%s\n' "$result"
        exit "$rc"
    fi
    local checkout_seconds=0
    if [[ "$checkout_step" != READY ]]; then checkout_seconds=$((SECONDS-checkout_tick)); fi
    printf 'tz03_lint=BLOCKED stage=%s seconds=%d checkout_step=%s checkout_step_seconds=%d offline_phase=%s comparator=NOT_RUN\n' \
        "$stage" "$stage_seconds" "$checkout_step" "$checkout_seconds" "$offline_phase"
    exit 2
}
trap finalize EXIT
trap 'exit 143' TERM
trap 'exit 130' INT

# Same exact portable installer/lock and four authorized official archives used
# by the successful clean-offline compilation. Never mutate the runner image.
checkout_mark HOST_PREFLIGHT
for bin in /usr/bin/unshare /usr/bin/setpriv /usr/bin/timeout /usr/sbin/ip; do [[ -x "$bin" ]]; done
"${py[@]}" budget "$w" "$begin" 650 >/dev/null
mkdir -m 700 "$archive" "$vault/recovery"
checkout_mark TOOLCHAIN_RECOVERY_FETCH
"${gitclean[@]}" init -q --bare "$vault/recovery.git"
timeout --kill-after=5s 120s "${gitclean[@]}" "--git-dir=$vault/recovery.git" fetch \
    -q --no-tags --no-recurse-submodules --depth=1 https://github.com/turrope13/DALVETER.git "$recovery" \
    >"$vault/toolchain-fetch.log" 2>&1
[[ "$("${gitclean[@]}" "--git-dir=$vault/recovery.git" rev-parse --verify FETCH_HEAD)" == "$recovery" ]]
checkout_mark TOOLCHAIN_PINS
for name in dalveter_verify_toolchain.py dalveter-linux-x64-toolchain.lock.json; do
    "${gitclean[@]}" "--git-dir=$vault/recovery.git" cat-file blob "$recovery:scripts/local/$name" >"$vault/recovery/$name"
done
(cd "$vault/recovery"; sha256sum --check --status <<'TOOLS'
c30ed177b57eb92a5e970bbe810e72cf58aa9ded02f78e35d9fb6d6c0b20aba9  dalveter_verify_toolchain.py
e962e86be842c0035ddf3b0176343709ff884298330d836cb5e9c3619187b562  dalveter-linux-x64-toolchain.lock.json
TOOLS
)
checkout_mark TOOLCHAIN_ARCHIVES
timeout --kill-after=5s 550s /usr/bin/python3 -I "$vault/recovery/dalveter_verify_toolchain.py" \
    --archives "$archive" --download >"$vault/toolchain-download.log" 2>&1
grep -Fxq 'PASS archive download 4/4; archive layout, install, AGP, Robolectric, tests and packaging NOT RUN' \
    "$vault/toolchain-download.log"
checkout_mark TOOLCHAIN_INSTALL
timeout --kill-after=5s 170s /usr/bin/python3 -I "$vault/recovery/dalveter_verify_toolchain.py" \
    --archives "$archive" --install "$tools" >"$vault/toolchain-install.log" 2>&1
grep -Fxq 'PASS isolated install 4/4; AGP, Robolectric, tests and packaging NOT RUN' "$vault/toolchain-install.log"
checkout_mark TOOLCHAIN_SEAL
chmod -R a-w,go+rX "$tools"
"${py[@]}" tools "$tools" >"$vault/toolchain.lock"
[[ "$("$java/bin/javac" -version 2>&1)" == 'javac 17.0.21.1' ]]
[[ "$("$sdk/build-tools/34.0.0/aapt2" version 2>&1)" == 'Android Asset Packaging Tool (aapt) 2.19-10229193' ]]
[[ -s "$sdk/platforms/android-35/android.jar" && -x "$tools/gradle-8.9/bin/gradle" ]]

inputs() {
    "${py[@]}" tools "$tools" >"$vault/toolchain.recheck"
    cmp -s "$vault/toolchain.lock" "$vault/toolchain.recheck"
    (cd "$w"; sha256sum --check --status "$vault/controllers.lock")
    sudo -n "${worker[@]}" /bin/sh -eu -c '
        for p; do test -r "$p"; test ! -w "$p"; done
    ' sh "$tools/gradle-8.9" "$tools/gradle-8.9/bin/gradle" "$java" "$java/bin/java" "$sdk" \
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
0b8c8f077e1223adf51bf48f69fa4cae69140c85 app/src/main/AndroidManifest.xml
fca4f9ee021953df5d876622444f31905cd5cd98 app/src/debug/AndroidManifest.xml
CONFIG
}

run_exact() {
    local username=dvltc71 area="$w/current" src="$w/current/src" home="$w/current/home" meta="$w/meta-current.git"
    local shadow="$vault/current" log="$vault/current.runtime.log" cache="$w/current/home/gradle/caches/modules-2/files-2.1"
    local started ended tick rc limit waitwarm waitlint proof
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
    checkout_mark WORKER_ACCOUNT
    mkdir -m 700 "$area"
    if id "$username" >/dev/null 2>&1; then return 2; fi
    sudo -n useradd -M -U -d "$home" -s /usr/sbin/nologin "$username"
    active_user=$username
    checkout_mark SOURCE_REPOSITORY_INIT
    mkdir -m 755 "$src"
    "${gitclean[@]}" init -q --bare "$meta"
    checkout_mark SOURCE_FETCH
    timeout --kill-after=5s 120s "${gitclean[@]}" "--git-dir=$meta" fetch -q --no-tags --no-recurse-submodules --depth=1 \
        https://github.com/turrope13/DALVETER.git "$source" >"$shadow.fetch.log" 2>&1
    [[ "$("${gitclean[@]}" "--git-dir=$meta" rev-parse --verify FETCH_HEAD)" == "$source" ]]
    checkout_mark SOURCE_PINS
    [[ "$("${gitclean[@]}" "--git-dir=$meta" rev-parse --verify "$source^{tree}")" == "$tree" ]]
    check_source_config
    checkout_mark SOURCE_MATERIALIZE
    (umask 022; "${gitclean[@]}" "--git-dir=$meta" "--work-tree=$src" checkout -q --detach "$source") \
        >"$shadow.checkout.log" 2>&1
    checkout_mark WORKER_TREE
    chmod -R a-w,go+rX "$meta"
    sudo -n chown -hR "$username:$username" "$src"
    sudo -n chown "$username:$username" "$area"
    sudo -n install -d -o "$username" -g "$username" -m 700 \
        "$home" "$home/tmp" "$home/android-user" "$home/xdg"
    sudo -n "${worker[@]}" /bin/sh -eu -c '
        test -r "$1/app/build.gradle.kts"; test ! -e "$1/app/build"; test ! -L "$1/app/build"
        test ! -e "$1/.gradle"; test ! -L "$1/.gradle"; test ! -e "$2/gradle"; test ! -L "$2/gradle"
    ' sh "$src" "$home"
    checkout_mark SOURCE_INTEGRITY
    integrity
    checkout_mark RUNNER_INPUTS
    inputs
    checkout_mark READY

    stage=warm_prerequisites
    limit=$("${py[@]}" budget "$w" "$begin" 650)
    printf '%s\n' DV_WARM_STAGE_BEGIN DV_WARM_STAGE_ARGV_OK >"$shadow.warm.log"
    tick=$SECONDS
    rc=0
    sudo -n /bin/sh -eu -c 'cd "$1"; shift; exec "$@"' sh "$src" /usr/bin/timeout --kill-after=5s "${limit}s" \
      /usr/bin/python3 -I "$w/lint_warm_bridge.py" \
      launch "$(id -u)" "$(id -g)" "${worker[@]}" "${shared[@]}" DV_LINT_MODE=warm "$tools/gradle-8.9/bin/gradle" \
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
    stage=warm_catalog_seal
    sudo -n "${py[@]}" cache "$cache" >"$shadow.cache-before"

    stage=offline_lint
    limit=$("${py[@]}" budget "$w" "$begin" 1120)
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
      ' sh "${worker[@]}" "${shared[@]}" DV_LINT_MODE=runtime \
      "$tools/gradle-8.9/bin/gradle" --offline "${args[@]}" :app:lintDebug </dev/null >"$log" 2>&1 || rc=$?
    ended=$(/usr/bin/python3 -I -c 'import time;print(time.time_ns())')
    waitlint=$((SECONDS-tick))
    stage_seconds=$waitlint
    stop_user "$username"
    offline_phase=$("${py[@]}" phase "$log") || offline_phase=UNRECOGNIZED
    case "$offline_phase" in
      UNPROVEN_SETUP|OFFLINE_ENTERED|MAIN_ANALYSIS_DONE|REPORT_STARTED|REPORT_DONE|FINAL_STARTED|FINAL_UNATTESTED|UNRECOGNIZED) ;;
      *) offline_phase=UNRECOGNIZED ;;
    esac
    if [[ "$rc" == 124 || "$rc" == 137 ]]; then stage=offline_timeout; return 2; fi
    (( waitlint > 0 && waitlint <= limit + 10 ))
    [[ "$rc" == 0 || "$rc" == 1 ]]

    stage=offline_receipt
    integrity
    inputs
    sudo -n "${py[@]}" cache "$cache" >"$shadow.cache-after"
    cmp -s "$shadow.cache-before" "$shadow.cache-after"
    (set -o noclobber; sudo -n "${py[@]}" copy "$src" "$started" "$ended" >"$shadow.xml")
    proof=$("${py[@]}" attest "$shadow.xml" "$log" "$rc")
    [[ "$proof" =~ ^(PASS|FAIL)\ ([0-9]{1,5})\ ([0-9]{1,5})\ ([0-9]{1,5})\ ([0-9]{1,5})\ ([a-f0-9]{64})\ ([A-Za-z0-9:,]{1,2300})$ ]]
    local disposition=${BASH_REMATCH[1]} fatal=${BASH_REMATCH[2]} error=${BASH_REMATCH[3]}
    local warning=${BASH_REMATCH[4]} info=${BASH_REMATCH[5]} digest=${BASH_REMATCH[6]} bins=${BASH_REMATCH[7]}
    [[ ( "$rc" == 0 && "$disposition" == PASS ) || ( "$rc" == 1 && "$disposition" == FAIL ) ]]
    stage=retire
    forget_user "$username"
    active_user=
    sudo -n rm -rf --one-file-system -- "$area" "$meta"
    [[ ! -e "$area" && ! -L "$area" && ! -e "$meta" && ! -L "$meta" ]]
    printf -v result 'tz03_lint=%s scope=EXACT_DEBUG sha=%s tree=%s warm_seconds=%d offline_seconds=%d gradle_exit=%d fatal=%d error=%d warning=%d informational=%d report_sha256=%s integrity=3/3 egress=LOOPBACK_ONLY packages=0 comparator=NOT_RUN historical_comparison=HOLD issue_bins_policy=AGP873_BUILTINS_V1 issue_bins=%s' \
        "$disposition" "$source" "$tree" "$waitwarm" "$waitlint" "$rc" "$fatal" "$error" "$warning" "$info" "$digest" "$bins"
    return "$rc"
}

run_exact
