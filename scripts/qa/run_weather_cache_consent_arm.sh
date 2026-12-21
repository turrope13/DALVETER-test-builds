#!/bin/bash
# Called only by the independently admitted held workflow, once for each exact scope.
set -euo pipefail
umask 022
[[ $# == 2 && "$1" =~ ^/tmp/p0-weather-cache-consent\.[[:alnum:]]{8}$ ]]
shared=$1
phase=$2
case "$phase" in
  RED)
    sha=16963715bcba8b2b393991e0fe1822e4e4c64341
    tree=0e192d6618e4d575d51718b78df4182880806fc6
    worker=weatherconsentredjvm
    screen=b1f03e38c46c473c4a622e7a27ad5d6b7e3d93a1
    repo=9b372d0510eca320bc069266a6ee8b9825524a2e
    expected_count=1 ;;
  GREEN)
    sha=1e7e9e679f00f26177e311464e749340e4b8a3e0
    tree=fd56487b6de136b2cbd766ac8476166719411179
    worker=weatherconsentgreenjvm
    screen=089037525a03f0c6889a94bafda5c3506258bd44
    repo=e33d62930e69ba06497c00662cc58b15014e1a72
    expected_count=12 ;;
  *) exit 2 ;;
esac
[[ -d "$shared" && ! -L "$shared" ]]
root="$shared/$phase"
mkdir "$root" # Refuse reuse, including symlinks or interrupted old runs.
home="/home/$worker"
"$shared/pin-weather-consent"
if [[ "$phase" == GREEN ]]; then
  [[ -f "$shared/RED/receipt-accepted" && ! -L "$shared/RED/receipt-accepted" ]]
fi
if id "$worker" >/dev/null 2>&1 || [[ -e "$home" || -L "$home" ]]; then
  echo "weather_consent_worker=BLOCKED_PREEXISTING"
  exit 2
fi
sudo -n useradd -m -s /usr/sbin/nologin "$worker"
uid=$(id -u "$worker")
stop_worker() {
  local rc
  [[ "$(id -u "$worker")" == "$uid" ]] || return 2
  if sudo -n pgrep -u "$uid" >/dev/null; then
    sudo -n pkill -KILL -u "$uid" || [[ $? == 1 ]] || return 2
  else
    [[ $? == 1 ]] || return 2
  fi
  for _ in {1..20}; do
    if sudo -n pgrep -u "$uid" >/dev/null; then
      sleep .1
    else
      rc=$?
      [[ "$rc" == 1 ]] || return 2
      return 0
    fi
  done
  return 2
}
blocked_stage=ARM_SETUP
on_exit() {
  rc=$?
  trap - EXIT
  if [[ ! -f "$root/worker-cleaned" ]]; then
    if ! stop_worker; then
      echo "weather_consent_worker=BLOCKED_PROCESS_REMAINS"
      rc=2
    fi
  fi
  if [[ "$rc" != 0 && ! -f "$root/receipt-produced" ]]; then
    echo "weather_consent_arm=$phase status=BLOCKED_PRECONDITION_OR_RUNTIME phase=$blocked_stage"
    rc=2
  fi
  exit "$rc"
}
trap on_exit EXIT
trap 'exit 124' TERM INT
sudo -n chmod 700 "$home"
mkdir "$root/src"
git init -q --bare "$root/meta.git"
env -i PATH=/usr/bin:/bin GIT_CONFIG_NOSYSTEM=1 GIT_CONFIG_GLOBAL=/dev/null GIT_TERMINAL_PROMPT=0 timeout 90s \
  git --git-dir="$root/meta.git" -c credential.helper= -c http.followRedirects=false fetch -q --no-tags --depth=1 https://github.com/turrope13/DALVETER.git "$sha"
[[ "$(git --git-dir="$root/meta.git" rev-parse --verify FETCH_HEAD)" == "$sha" ]]
git --git-dir="$root/meta.git" --work-tree="$root/src" -c core.hooksPath=/dev/null checkout -q --detach FETCH_HEAD
chmod -R a-w,go+rX "$root/meta.git"
sudo -n chown -hR "$worker:$worker" "$root/src"
user=(/usr/bin/setpriv "--reuid=$worker" "--regid=$worker" --init-groups --no-new-privs)
g=(sudo -n "${user[@]}" /usr/bin/env -i PATH=/usr/bin:/bin "HOME=$home" GIT_CONFIG_NOSYSTEM=1 GIT_CONFIG_GLOBAL=/dev/null GIT_OPTIONAL_LOCKS=0
   /usr/bin/git --no-optional-locks "--git-dir=$root/meta.git" "--work-tree=$root/src"
   -c "safe.directory=$root/src" -c core.fsmonitor=false -c core.hooksPath=/dev/null)
integrity() {
  local stage=$1
  [[ "$("${g[@]}" rev-parse --verify HEAD)" == "$sha" ]]
  [[ "$("${g[@]}" rev-parse --verify 'HEAD^{tree}')" == "$tree" ]]
  [[ ! -e "$root/src/local.properties" && ! -L "$root/src/local.properties" ]]
  local changes
  changes=$("${g[@]}" status --porcelain=v1 --untracked-files=all)
  [[ -z "$changes" ]]
  local expected path
  while read -r expected path; do
    [[ -f "$root/src/$path" && ! -L "$root/src/$path" ]]
    [[ "$("${g[@]}" hash-object --no-filters "$root/src/$path")" == "$expected" ]]
  done <<PINS
$screen app/src/main/java/ru/dikora/app/ui/screens/WeatherScreen.kt
$repo app/src/main/java/ru/dikora/app/data/weather/WeatherRepository.kt
dbdf65b384c3b13c514d118046de26392234669a app/src/test/java/ru/dikora/app/ui/WeatherExplicitRecheckUiTest.kt
a50c64f9a1ff8df0f70e955208f0d2c9c533fe99 app/src/test/java/ru/dikora/app/ui/WeatherForecastClockRollbackUiTest.kt
dec2ec87642a3e807e6cfa51db0ed4471514f207 app/build.gradle.kts
2f142da706b7b0564e3fdc180b80f0a82896203b gradle/verify-no-packaging.init.gradle
2c21fe28cb4b247bb0f49a2387386541f857ff60 scripts/diagnostic/robolectric-lock.json
PINS
  if [[ "$phase" == GREEN ]]; then
    [[ "$("${g[@]}" hash-object --no-filters "$root/src/app/src/test/java/ru/dikora/app/ui/WeatherForecastFallbackUiTest.kt")" == 7c2c15188ad6e0797702290310ba7f58a2a107b2 ]]
    [[ "$("${g[@]}" hash-object --no-filters "$root/src/app/src/test/java/ru/dikora/app/ui/WeatherMapRefreshUiTest.kt")" == 1c00a75864d923fda8bdbbbe8cd6c8269930d214 ]]
  fi
  sudo -n /usr/bin/python3 -I - "$shared" "$home" <<'PACKAGES'
import os, stat, sys
def fail(err):
    raise err
for root in sys.argv[1:]:
    if not stat.S_ISDIR(os.lstat(root).st_mode):
        raise SystemExit(2)
    for _, dirs, files in os.walk(root, onerror=fail, followlinks=False):
        if any(name.lower().endswith((".apk", ".aab")) for name in dirs + files):
            raise SystemExit(2)
PACKAGES
  echo "weather_consent_arm=$phase integrity=$stage source=$sha tree=$tree tracked_clean=YES apk_aab_count=0"
}
verify_inputs() {
  "$shared/pin-weather-consent"
  (cd "$shared/gradle-8.9" && sha256sum --check --status "$shared/gradle-files.lock")
  printf '%s  %s\n' 'd725d707bfabd4dfdc958c624003b3c80accc03f7037b5122c4b1d0ef15cecab' "$shared/gradle.zip" | sha256sum --check --status
  (cd "$shared/sdks" && sha512sum --check --status "$shared/robo-files.lock")
}
blocked_stage=INTEGRITY_BEFORE
integrity before
touch "$root/integrity-before-ok"
blocked_stage=INPUT_VERIFICATION
verify_inputs
touch "$root/sdk-ok"
blocked_stage=EXACT_SCOPE
parser="$shared/verify_weather_cache_consent.py"
python3 -I "$parser" scope "$phase" - > "$root/scope.txt"
mapfile -t picks < "$root/scope.txt"
[[ "${#picks[@]}" == "$expected_count" ]]
filters=()
classes=()
declare -A picked=() class_seen=()
for case_name in "${picks[@]}"; do
  [[ "$case_name" =~ ^ru[.]dikora[.]app[.]ui[.]Weather[A-Za-z]+UiTest[.][a-z][A-Za-z]+$ ]]
  [[ -z "${picked[$case_name]:-}" ]]
  picked[$case_name]=1
  filters+=(--tests "$case_name")
  class="${case_name%.*}"
  if [[ -z "${class_seen[$class]:-}" ]]; then
    class_seen[$class]=1
    classes+=("$class")
  fi
done
# This runner-owned scope file is checked by the pinned Gradle API before any task executes.
chmod 644 "$root/scope.txt"
cd "$root/src"
rungradle() {
  local mode=$1 limit
  local -a modeargs
  case "$mode" in
    graph) limit=300; modeargs=(--dry-run) ;;
    warm) limit=900; modeargs=(--test-dry-run) ;;
    offline) limit=720; modeargs=(--rerun) ;;
    *) return 2 ;;
  esac
  local -a gradle=("$shared/gradle-8.9/bin/gradle" --no-daemon --no-build-cache --no-configuration-cache
                   --no-parallel --max-workers=1 --console=plain -Pkotlin.compiler.execution.strategy=in-process
                   -PdalveterNativeAi=false -Pandroid.builder.sdkDownload=false
                   -I gradle/verify-no-packaging.init.gradle -I "$shared/sdks.gradle")
  local -a clean=(/usr/bin/env -i "PATH=$JAVA_HOME_17_X64/bin:/usr/bin:/bin" "HOME=$home" "JAVA_HOME=$JAVA_HOME_17_X64"
                  "ANDROID_HOME=$ANDROID_HOME" "ANDROID_SDK_ROOT=$ANDROID_HOME" "GRADLE_USER_HOME=$home/gradle"
                  DALVETER_CI_MAVEN_MIRROR=1 "DV_ROBOLECTRIC_DIR=$shared/sdks" "DV_WEATHER_FILTERS=$root/scope.txt" LC_ALL=C.UTF-8)
  local -a task=(:app:testDebugUnitTest "${filters[@]}" "${modeargs[@]}")
  if [[ "$mode" == offline ]]; then
    sudo -n /usr/bin/timeout --kill-after=5s "${limit}s" /usr/bin/unshare --net --pid --fork --kill-child=KILL -- /bin/sh -ec '
      links=$(ip -o link show) || exit 2
      [ "$(printf "%s\n" "$links" | wc -l)" -eq 1 ] || exit 2
      case "$links" in *": lo: "*) ;; *) exit 2 ;; esac
      ip link set lo up || exit 2
      ipv4=$(ip route show) || exit 2
      [ -z "$ipv4" ] || exit 2
      ipv6=$(ip -6 route show) || exit 2
      [ -z "$ipv6" ] || exit 2
      umask 022
      printf "%s\n" DV_WEATHER_CONSENT_OFFLINE_NET_OK
      exec "$@"
    ' sh "${user[@]}" "${clean[@]}" "${gradle[@]}" --offline "${task[@]}"
  else
    sudo -n /usr/bin/timeout --kill-after=5s "${limit}s" /usr/bin/python3 -I "$shared/lint_warm_bridge.py" launch "$(id -u)" "$(id -g)" \
      "${user[@]}" "${clean[@]}" "${gradle[@]}" \
      -Dhttps.proxyHost=127.0.0.1 -Dhttps.proxyPort=__DV_PORT__ -Dhttp.proxyHost=127.0.0.1 -Dhttp.proxyPort=__DV_PORT__ "${task[@]}"
  fi
}
j="$root/src/app/build/test-results/testDebugUnitTest"
[[ ! -e "$j" && ! -L "$j" ]]
blocked_stage=GRAPH_COMMAND
(umask 077; rungradle graph > "$root/graph.log" 2>&1)
blocked_stage=GRAPH_PROOF
python3 -I "$parser" proof graph "$root/graph.log"
touch "$root/graph-ok"
echo "weather_consent_arm=$phase graph=READY tests_executed=0"
blocked_stage=WARM_COMMAND
echo "weather_consent_arm=$phase warm=ATTEMPT tests_executed=0"
warm_rc=0
(umask 077; rungradle warm > "$root/warm.log" 2>&1) || warm_rc=$?
# Record finite evidence only. This observer never writes a marker or approves the warm gate.
python3 -I "$shared/diagnose_weather_cache_warm.py" "$phase" "$warm_rc" "$root/warm.log"
if [[ "$warm_rc" != 0 ]]; then
  exit "$warm_rc"
fi
blocked_stage=WARM_SEAL_PROOF
python3 -I "$parser" proof warm "$root/warm.log"
echo "weather_consent_arm=$phase warm_seal=VERIFIED tests_executed=0"
blocked_stage=WARM_XML_QUARANTINE
for component in src src/app src/app/build src/app/build/test-results; do
  [[ ! -L "$root/$component" ]]
done
[[ ! -L "$j" ]]
if [[ -e "$j" ]]; then
  [[ -d "$j" && ! -e "$root/quarantined-warm-xml" && ! -L "$root/quarantined-warm-xml" ]]
  sudo -n mv -T -- "$j" "$root/quarantined-warm-xml"
fi
[[ ! -e "$j" && ! -L "$j" ]]
echo "weather_consent_arm=$phase warm_xml=QUARANTINED_OR_ABSENT"
blocked_stage=WARM_COMPILE_PREREQUISITES
python3 -I - "$root/src/app/build" "${classes[@]}" <<'COMPILED'
import pathlib, sys
build = pathlib.Path(sys.argv[1])
def good(path):
    return path.is_file() and not path.is_symlink() and path.stat().st_size > 0
if not any(good(path) for path in (build / "intermediates").rglob("R.jar")):
    raise SystemExit("weather_consent_warm=BLOCKED_MISSING_R_JAR")
print("weather_consent_warm_r_jar=FOUND")
for cls in sys.argv[2:]:
    entry = cls.replace(".", "/") + ".class"
    if not any(good(path) and path.relative_to(build).as_posix().endswith("/" + entry)
               for path in build.rglob(cls.split(".")[-1] + ".class")):
        raise SystemExit("weather_consent_warm=BLOCKED_MISSING_TEST_CLASS")
print("weather_consent_warm_selected_classes=" + str(len(sys.argv) - 2))
COMPILED
touch "$root/warm-ok"
echo "weather_consent_arm=$phase warm=READY actual_prerequisites=READY test_bodies=NOT_RUN"
blocked_stage=PRE_OFFLINE_INTEGRITY
integrity pre-offline
verify_inputs
touch "$root/integrity-pre-offline-ok"
[[ ! -e "$j" && ! -L "$j" ]]
blocked_stage=OFFLINE_RUNTIME
umask 077
set -o noclobber
: > "$root/started"
rc=0
# Explicitly capture command status; this status never decides the receipt alone.
rungradle offline > "$root/test.log" 2>&1 || rc=$?
printf '%s\n' "$rc" > "$root/exit"
blocked_stage=WORKER_CLEANUP
stop_worker
touch "$root/worker-cleaned"
blocked_stage=POST_OFFLINE_INTEGRITY
integrity after
verify_inputs
touch "$root/integrity-after-ok"
echo "weather_consent_arm=$phase gradle_exit=$rc exact_scope_cases=$expected_count"
blocked_stage=OFFLINE_RECEIPT
result=0
python3 -I "$parser" receipt "$phase" "$root" || result=$?
touch "$root/receipt-produced"
if [[ "$result" == 0 ]]; then
  touch "$root/receipt-accepted"
fi
exit "$result"
