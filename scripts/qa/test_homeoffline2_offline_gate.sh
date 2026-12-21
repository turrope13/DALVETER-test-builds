#!/bin/bash
# Runs only the controller's actual inner /bin/sh program with synthetic ip commands.
# No controller bootstrap, sudo, namespace creation, real network or Gradle is used.
set -euo pipefail
export LC_ALL=C
source_file=${1:-"$(dirname -- "${BASH_SOURCE[0]}")/run_homeoffline2.sh"}
[[ $# -le 1 ]]
program=$(awk '
  /^sudo .*\/usr\/bin\/unshare .* -- \/bin\/sh -ec .$/ {
    if (opened || closed) invalid=1
    opened=1
    next
  }
  /^. sh "\$\{shared\[@\]\}" DV_HOMEOFFLINE2_MODE=runtime / {
    if (!opened || closed) invalid=1
    closed=1
    next
  }
  opened && !closed { print }
  END { if (invalid || !opened || !closed) exit 2 }
' "$source_file")
[[ -n "$program" ]]

mock=$(cat <<'SH'
ip() {
    case "$*" in
        "-o link show")
            printf "%s\n" LINKS >&2
            case "$SCENARIO" in
                links_error_empty) return 7 ;;
                links_empty) return 0 ;;
                links_other) printf "%s\n" "2: eth0: <BROADCAST>"; return 0 ;;
                links_two) printf "%s\n" "1: lo: <LOOPBACK>" "2: eth0: <BROADCAST>"; return 0 ;;
            esac
            printf "%s\n" "1: lo: <LOOPBACK>"
            case "$SCENARIO" in links_error_partial) return 7 ;; esac
            ;;
        "route show")
            printf "%s\n" IPV4 >&2
            case "$SCENARIO" in
                ipv4_error_empty) return 7 ;;
                ipv4_error_stderr) printf "%s\n" PROBE_ERROR >&2; return 7 ;;
                ipv4_error_partial) printf "%s\n" "default dev eth0"; return 7 ;;
                ipv4_route) printf "%s\n" "default dev eth0" ;;
            esac
            ;;
        "-6 route show")
            printf "%s\n" IPV6 >&2
            case "$SCENARIO" in
                ipv6_error_empty) return 8 ;;
                ipv6_error_stderr) printf "%s\n" PROBE_ERROR >&2; return 8 ;;
                ipv6_error_partial) printf "%s\n" "default dev eth0"; return 8 ;;
                ipv6_route) printf "%s\n" "default dev eth0" ;;
            esac
            ;;
        "link set lo up")
            printf "%s\n" LINK_UP >&2
            case "$SCENARIO" in link_up_error) return 9 ;; esac
            ;;
        *) printf "%s\n" UNEXPECTED_IP_ARGUMENTS >&2; return 99 ;;
    esac
    return 0
}
SH
)

passed=0
failed=0
run_case() {
    local scenario=$1 expected_rc=$2 expected_trace=$3 actual rc=0
    actual=$(SCENARIO="$scenario" /bin/sh -ec "$mock"$'\n'"$program" sh /bin/echo BODY_RAN 'argument with spaces' 2>&1) || rc=$?
    if [[ "$rc" == "$expected_rc" && "$actual" == "$expected_trace" ]]; then
        passed=$((passed + 1))
        printf 'PASS %s\n' "$scenario"
    else
        failed=$((failed + 1))
        printf 'FAIL %s expected_rc=%s actual_rc=%s\n' "$scenario" "$expected_rc" "$rc"
        printf 'expected trace: %q\nactual trace:   %q\n' "$expected_trace" "$actual"
    fi
}
run_case happy 0 $'LINKS\nIPV4\nIPV6\nLINK_UP\nDV_HOMEOFFLINE2_OFFLINE_NET_OK\nBODY_RAN argument with spaces'
for scenario in links_empty links_other links_two links_error_empty links_error_partial; do
    run_case "$scenario" 2 LINKS
done
for scenario in ipv4_route ipv4_error_empty ipv4_error_partial; do
    run_case "$scenario" 2 $'LINKS\nIPV4'
done
run_case ipv4_error_stderr 2 $'LINKS\nIPV4\nPROBE_ERROR'
for scenario in ipv6_route ipv6_error_empty ipv6_error_partial; do
    run_case "$scenario" 2 $'LINKS\nIPV4\nIPV6'
done
run_case ipv6_error_stderr 2 $'LINKS\nIPV4\nIPV6\nPROBE_ERROR'
run_case link_up_error 2 $'LINKS\nIPV4\nIPV6\nLINK_UP'
printf 'homeoffline2_offline_gate_pass=%d fail=%d\n' "$passed" "$failed"
[[ $failed == 0 ]]
