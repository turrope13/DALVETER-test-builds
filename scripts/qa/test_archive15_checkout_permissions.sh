#!/bin/bash
# Real local Git checkout and mode test; synthetic files only, no sudo or network.
set -euo pipefail
umask 077
export PATH=/usr/bin:/bin LC_ALL=C
source_file=${1:-"$(dirname -- "${BASH_SOURCE[0]}")/run_archive15.sh"}
[[ $# -le 1 ]]
checkout=$(awk '
  /^# Similar to Lint G: separate read-only Git metadata; checkout test user can never update it\.$/ {
    if (opened || closed) invalid=1
    opened=1
    next
  }
  /^chmod -R a-w,go\+rX "\$w\/meta.git"$/ {
    if (!opened || closed) invalid=1
    closed=1
    next
  }
  opened && !closed { print }
  END { if (invalid || !opened || !closed) exit 2 }
' "$source_file")
[[ -n "$checkout" ]]
w=$(mktemp -d /tmp/dalveter-archive15-permissions.XXXXXXXX)
trap 'rm -rf -- "$w"' EXIT
clean=(/usr/bin/env -i PATH=/usr/bin:/bin GIT_CONFIG_NOSYSTEM=1 GIT_CONFIG_GLOBAL=/dev/null GIT_TERMINAL_PROMPT=0 /usr/bin/git
    -c core.hooksPath=/dev/null -c core.fsmonitor=false)
"${clean[@]}" init -q "$w/fixture"
mkdir -p "$w/fixture/app/src/nested"
printf '%s\n' 'synthetic public source' >"$w/fixture/app/src/nested/data.txt"
printf '%s\n' '#!/bin/sh' 'exit 0' >"$w/fixture/app/src/nested/tool"
chmod 700 "$w/fixture/app/src/nested/tool"
"${clean[@]}" -C "$w/fixture" add -- app
"${clean[@]}" -C "$w/fixture" -c user.name=Fixture -c user.email=fixture@example.invalid commit -qm fixture
"${clean[@]}" init -q --bare "$w/meta.git"
"${clean[@]}" --git-dir="$w/meta.git" -c protocol.file.allow=always fetch -q --no-tags "$w/fixture" HEAD
mkdir -m 755 "$w/src"
printf '%s\n' 'synthetic private input' >"$w/controller-private"
# Execute the actual checkout block, not a second implementation of it.
W="$w" CHECKOUT="$checkout" /bin/bash -ec '
    set -u
    umask 077
    w=$W
    gitclean=(/usr/bin/env -i PATH=/usr/bin:/bin GIT_CONFIG_NOSYSTEM=1 GIT_CONFIG_GLOBAL=/dev/null GIT_TERMINAL_PROMPT=0 /usr/bin/git
        -c core.hooksPath=/dev/null -c core.fsmonitor=false)
    eval "$CHECKOUT"
    printf "%s\n" "synthetic after checkout" >"$w/after-checkout-private"
'
passed=0
failed=0
check_mode() {
    local relative=$1 expected=$2 actual
    actual=$(stat -c '%a' "$w/$relative")
    if [[ "$actual" == "$expected" ]]; then
        passed=$((passed + 1))
    else
        failed=$((failed + 1))
        printf 'FAIL %s expected=%s actual=%s\n' "$relative" "$expected" "$actual"
    fi
}
# These exact bits guarantee read/traverse after chown to a disjoint worker UID;
# checkout source, logs, controller data and metadata all remain non-world-writable.
check_mode src 755
check_mode src/app 755
check_mode src/app/src 755
check_mode src/app/src/nested 755
check_mode src/app/src/nested/data.txt 644
check_mode src/app/src/nested/tool 755
check_mode source-checkout.log 600
check_mode controller-private 600
check_mode after-checkout-private 600
check_mode meta.git 700
printf 'archive15_checkout_permissions_pass=%d fail=%d\n' "$passed" "$failed"
[[ $failed == 0 ]]
