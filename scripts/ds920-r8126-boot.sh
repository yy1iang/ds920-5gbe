#!/bin/sh
# DSM pkg-rclocal calls this with "start". Keep the stock NICs and routes intact.
set -eu
PATH=/usr/sbin:/usr/bin:/sbin:/bin
export PATH
case "${1:-start}" in
    start|restart) ;;
    stop) exit 0 ;;
    *) exit 2 ;;
esac
[ "$(id -u)" = 0 ] || exit 1
umask 077
base=/usr/local/lib/lab-nas-r8126
module=$base/r8126.ko
digest=c9b021457a8d337201a1cca59979129a19dfaf63fc40b443ea6d922f86337600
dev=/sys/bus/pci/devices/0000:05:00.0
boot=$(cat /proc/sys/kernel/random/boot_id)
log() {
    printf '%s %s %s\n' "$(date '+%F %T')" "$boot" "$*" >>/run/lab-nas-r8126.log
    logger -t lab-nas-r8126 "$*" || :
}
fail() {
    log "ERROR $*"
    exit 1
}
exec 9>"$base/load.lock"
flock -n 9 || exit 0
[ "$(cat /proc/sys/kernel/syno_hw_version)" = DS920+ ] || fail 'Unexpected model'
[ "$(/bin/get_key_value /etc/synoinfo.conf platform_name)" = geminilake ] || fail 'Unexpected platform'
[ "$(uname -r)" = 4.4.302+ ] || fail 'Kernel changed, check module compatibility'
[ "$(/bin/get_key_value /etc.defaults/VERSION majorversion)" = 7 ] &&
    [ "$(/bin/get_key_value /etc.defaults/VERSION minorversion)" = 4 ] &&
    [ "$(/bin/get_key_value /etc.defaults/VERSION buildnumber)" = 90080 ] ||
    fail 'DSM build changed, check module compatibility'
[ -d "$dev" ] || fail 'PCI device absent'
[ "$(cat "$dev/vendor")" = 0x10ec ] && [ "$(cat "$dev/device")" = 0x8126 ] ||
    fail 'Unexpected PCI device'
printf '%s  %s\n' "$digest" "$module" | sha256sum -c - >/dev/null ||
    fail 'Module checksum mismatch'
action=already-bound
if [ ! -L "$dev/driver" ]; then
    [ ! -d /sys/module/r8126 ] || fail 'r8126 already present but unbound'
    /usr/sbin/insmod "$module" || fail 'insmod failed'
    action=loaded
fi
[ "$(readlink -f "$dev/driver")" = /sys/bus/pci/drivers/r8126 ] ||
    fail 'Another driver owns this device'
[ "$(cat /sys/module/r8126/version)" = 10.017.00-NAPI-RSS ] ||
    fail 'Unexpected loaded driver version'
i=0
while [ ! -e "$dev/net/eth2/address" ] && [ "$i" -lt 8 ]; do
    sleep 1
    i=$((i+1))
done
[ -e "$dev/net/eth2/address" ] && [ "$(cat "$dev/net/eth2/address")" = 02:00:00:00:00:05 ] ||
    fail 'Expected RTL8126 interface or MAC missing'
flags=$(cat "$dev/net/eth2/flags")
if [ "$((flags & 1))" -eq 0 ]; then
    /usr/bin/ip link set dev eth2 up || fail 'Could not enable eth2'
fi
flags=$(cat "$dev/net/eth2/flags")
[ "$((flags & 1))" -eq 1 ] || fail 'eth2 still administratively down'
log "OK $action r8126 0000:05:00.0 eth2 up"
