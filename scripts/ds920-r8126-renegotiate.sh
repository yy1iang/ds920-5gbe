#!/bin/sh
# Runtime diagnostics for the new RTL8126 only; no address/route changes.
set -eu
[ "$(id -u)" = 0 ] || { echo 'Run with sudo.' >&2; exit 1; }
[ "$(cat /proc/sys/kernel/syno_hw_version)" = DS920+ ] || exit 1
dev=/sys/bus/pci/devices/0000:05:00.0
[ "$(cat "$dev/vendor")" = 0x10ec ] || exit 1
[ "$(cat "$dev/device")" = 0x8126 ] || exit 1
[ "$(basename "$(readlink -f "$dev/driver")")" = r8126 ] || exit 1
set -- "$dev"/net/*
[ "$#" -eq 1 ] && [ -e "$1" ] || exit 1
iface=$(basename "$1")
[ "$iface" = eth2 ] || { echo 'Unexpected interface; stopping.' >&2; exit 1; }
tool=/usr/bin/ethtool

wait_link() {
    i=0
    while [ "$i" -lt 12 ]; do
        [ "$(cat "/sys/class/net/$iface/carrier" 2>/dev/null || true)" = 1 ] && return 0
        i=$((i + 1)); sleep 1
    done
    return 1
}

echo 'BASELINE'
"$tool" "$iface"
eee_before=$("$tool" --show-eee "$iface" 2>&1 || true)
printf '%s\n' "$eee_before"
ip route show

echo 'PHASE_1_RESTART_AUTONEG'
"$tool" -r "$iface" || echo 'Auto-negotiation restart was not accepted.'
if wait_link; then
    "$tool" "$iface"
    echo 'RESULT: link established after restarting auto-negotiation; EEE unchanged.'
    exit 0
fi

case "$eee_before" in
    *'EEE status: enabled'*) ;;
    *) echo 'RESULT: still no carrier; EEE not known enabled, so no EEE setting changed.'; exit 2;;
esac

restore_eee=0
cleanup() {
    if [ "$restore_eee" -eq 1 ]; then
        echo 'RESTORING_EEE_ON'
        "$tool" --set-eee "$iface" eee on || return 1
        restore_eee=0
        "$tool" -r "$iface" || true
    fi
}
trap cleanup EXIT
trap 'exit 130' INT TERM HUP

echo 'PHASE_2_EEE_OFF'
# Set rollback intent first in case the command partially changes the state.
restore_eee=1
"$tool" --set-eee "$iface" eee off
"$tool" -r "$iface" || true
if wait_link; then
    restore_eee=0
    "$tool" "$iface"
    "$tool" --show-eee "$iface"
    echo 'RESULT: link established with EEE off; EEE remains off for this runtime test.'
    exit 0
fi

cleanup
"$tool" "$iface"
"$tool" --show-eee "$iface"
echo 'RESULT: no carrier in either phase; original EEE-on setting restored.'
exit 2
