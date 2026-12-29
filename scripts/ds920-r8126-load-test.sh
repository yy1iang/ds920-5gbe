#!/bin/sh
# One-time RTL8126 module/link test. No IP, route, boot or stock-driver changes.
set -eu

[ "$(id -u)" = 0 ] || { echo 'Run with sudo.' >&2; exit 1; }
[ "$(cat /proc/sys/kernel/syno_hw_version)" = 'DS920+' ] || exit 1
[ "$(uname -r)" = '4.4.302+' ] || exit 1
[ "$(/bin/get_key_value /etc/synoinfo.conf platform_name)" = geminilake ] || exit 1
[ "$(/bin/get_key_value /etc.defaults/VERSION majorversion)" = 7 ] || exit 1
[ "$(/bin/get_key_value /etc.defaults/VERSION minorversion)" = 4 ] || exit 1

dev=/sys/bus/pci/devices/0000:05:00.0
[ "$(cat "$dev/vendor")" = 0x10ec ] || exit 1
[ "$(cat "$dev/device")" = 0x8126 ] || exit 1

cd "$(CDPATH= cd -- "$(dirname -- "$0")" && pwd -P)"
printf '%s\n' 'c9b021457a8d337201a1cca59979129a19dfaf63fc40b443ea6d922f86337600  r8126.ko' | sha256sum -c -
echo 'Original management interface before load:'
ip -4 addr show dev eth1
ip route show default

if [ -L "$dev/driver" ]; then
    [ "$(basename "$(readlink -f "$dev/driver")")" = r8126 ] || {
        echo 'Device already belongs to another driver; stopping.' >&2; exit 1;
    }
else
    [ ! -d /sys/module/r8126 ] || {
        echo 'r8126 is already loaded but has not bound the device; stopping.' >&2; exit 1;
    }
    /usr/sbin/insmod ./r8126.ko
fi

[ "$(basename "$(readlink -f "$dev/driver")")" = r8126 ] || exit 1
set -- "$dev"/net/*
[ "$#" -eq 1 ] && [ -e "$1" ] || {
    echo 'Expected exactly one interface on the new NIC.' >&2; exit 1;
}
iface=$(basename "$1")
case "$iface" in eth0|eth1|lo|docker0) echo 'Unexpected interface; stopping.' >&2; exit 1;; esac
ip link set dev "$iface" up

echo "New interface: $iface"
/usr/bin/ethtool -i "$iface"
attempt=0
while [ "$attempt" -lt 10 ]; do
    [ "$(cat "/sys/class/net/$iface/carrier" 2>/dev/null || true)" = 1 ] && break
    attempt=$((attempt + 1))
    sleep 1
done
/usr/bin/ethtool "$iface"
ip -4 addr show dev "$iface"
echo 'Original management interface after load:'
ip -4 addr show dev eth1
ip route show default
echo 'Runtime test complete. No persistent boot configuration was installed.'
