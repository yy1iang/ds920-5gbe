#!/bin/sh
# New-NIC-only speed-advertisement diagnostic for the DSM 4.4 kernel.
# Realtek README: pre-4.10 2.5G advertise mask is 0x802f; 1G is 0x002f.
# Pass an explicit valid speed too: on link-down, older driver code can merge
# old advertisements back in when ethtool passes SPEED_UNKNOWN with the mask.
set -eu
[ "$(id -u)" = 0 ] || exit 1
[ "$(cat /proc/sys/kernel/syno_hw_version)" = DS920+ ] || exit 1
[ "$(uname -r)" = '4.4.302+' ] || exit 1
dev=/sys/bus/pci/devices/0000:05:00.0
[ "$(cat "$dev/vendor")" = 0x10ec ] || exit 1
[ "$(cat "$dev/device")" = 0x8126 ] || exit 1
[ "$(basename "$(readlink -f "$dev/driver")")" = r8126 ] || exit 1
[ -e "$dev/net/eth2" ] || exit 1

log="$(dirname "$0")/$(basename "$0" .sh).log"
echo "Writing diagnostic output to $log (up to about 45 seconds)."
umask 022
exec >"$log" 2>&1
tool=/usr/bin/ethtool
wait_link() {
    i=0
    while [ "$i" -lt 12 ]; do
        [ "$(cat /sys/class/net/eth2/carrier)" = 1 ] && return 0
        i=$((i+1)); sleep 1
    done
    return 1
}
snapshot() {
    date
    "$tool" eth2
    cat /proc/net/r8126/eth2/debug/eth_phy
}
set_advertisement() {
    requested_speed=$1
    requested_mask=$2
    "$tool" -s eth2 speed "$requested_speed" duplex full autoneg on advertise "$requested_mask"
    vars=$(cat /proc/net/r8126/eth2/debug/driver_var)
    printf '%s\n' "$vars" | grep -E '^(speed|advertising|autoneg)[[:space:]]'
    actual_speed=$(printf '%s\n' "$vars" | awk '$1 == "speed" { print $2 }')
    actual_mask=$(printf '%s\n' "$vars" | awk '$1 == "advertising" { print $2 }')
    # Ignore non-speed flags such as TP/autoneg, but reject any old 5G bit.
    [ "$actual_speed" = "$requested_speed" ] &&
        [ "$((actual_mask & 0x100000000803f))" -eq "$((requested_mask))" ] || {
        echo 'SETTING_VERIFICATION_FAILED: requested advertisement was not applied.'
        return 1
    }
}
restore_2500=0
cleanup() {
    if [ "$restore_2500" -eq 1 ]; then
        echo RESTORE_MAX_2500
        set_advertisement 2500 0x802f
        restore_2500=0
    fi
}
trap cleanup EXIT
trap 'exit 130' INT TERM HUP

echo BASELINE
snapshot
echo PHASE_MAX_2500
set_advertisement 2500 0x802f
if wait_link; then
    snapshot
    echo 'RESULT: link established with maximum 2.5G advertisement.'
    exit 0
fi
snapshot

echo PHASE_MAX_1000
restore_2500=1
set_advertisement 1000 0x2f
if wait_link; then
    echo 'CONTROL_RESULT: link established with maximum 1G advertisement.'
else
    echo 'CONTROL_RESULT: no carrier with maximum 1G advertisement.'
fi
snapshot
cleanup
wait_link || true
echo FINAL_MAX_2500
snapshot
echo ORIGINAL_MANAGEMENT
ip -4 addr show dev eth1
ip route show
echo 'RESULT: diagnostic finished; new NIC left advertising at most 2.5G. No IP/routes/boot settings changed.'
