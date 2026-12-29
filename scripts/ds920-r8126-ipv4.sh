#!/bin/sh
# Run after S98lab-nas-r8126.sh. DSM removes ifcfg-eth2 before the late driver loads.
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
exec 9>/usr/local/lib/lab-nas-r8126/ipv4.lock
flock -n 9 || exit 0
fail() {
    logger -t lab-nas-r8126 "IPv4 ERROR $*" || :
    echo "$*" >&2
    exit 1
}
dev=/sys/bus/pci/devices/0000:05:00.0
[ "$(cat /proc/sys/kernel/syno_hw_version)" = DS920+ ] &&
    [ "$(readlink -f "$dev/driver")" = /sys/bus/pci/drivers/r8126 ] &&
    [ "$(cat "$dev/net/eth2/address")" = 02:00:00:00:00:05 ] ||
    fail 'Expected RTL8126 missing'
addr=192.0.2.5
lan=192.0.2.0/24
cfg=/etc/sysconfig/network-scripts/ifcfg-eth2
addresses() {
    ip -o -4 addr show dev eth2 | awk '{print $4}'
}
if [ -z "$(addresses)" ]; then
    if [ -f "$cfg" ]; then
        [ "$(get_key_value "$cfg" BOOTPROTO)" = static ] || fail 'Protocol changed'
        saved=$(get_key_value "$cfg" IPADDR || :)
        [ -z "$saved" ] || [ "$saved" = "$addr" ] || fail 'Address changed'
    fi
    ip -o -4 addr show | grep -Fq " $addr/" && fail 'Address already assigned'
    i=0
    while [ "$(cat "$dev/net/eth2/carrier")" != 1 ] && [ "$i" -lt 8 ]; do
        sleep 1
        i=$((i+1))
    done
    if [ "$(cat "$dev/net/eth2/carrier")" = 1 ]; then
        arping -D -c 2 -w 3 -I eth2 "$addr" >/dev/null || fail 'Address conflict or ARP check failed'
    fi
    if [ -z "$(addresses)" ]; then
        (umask 022 && /usr/syno/sbin/synonet --manual eth2 "$addr" 255.255.255.0) ||
            fail 'Cannot restore eth2 IPv4'
    fi
fi
[ "$(addresses)" = "$addr/24" ] || fail 'Unexpected eth2 IPv4 configuration'

# Only LAN replies from this address. Never replace a DSM route or add a gateway.
table=8126
routes=$(ip -4 route show table "$table")
rules=$(ip -4 rule show | awk -v p="$table:" '$1==p {$1=$1; print}')
if [ -n "$rules" ] && [ "$rules" != "$table: from $addr to $lan lookup $table" ]; then
    fail 'Rule priority occupied'
fi
if [ -z "$routes" ]; then
    ip -4 route add "$lan" dev eth2 scope link src "$addr" table "$table"
elif [ "$(echo "$routes" | awk '{$1=$1; print}')" != "$lan dev eth2 scope link src $addr" ]; then
    fail 'Routing table occupied'
fi
if [ -z "$rules" ]; then
    ip -4 rule add pref "$table" from "$addr/32" to "$lan" lookup "$table"
fi
ip -4 route get 192.0.2.3 from "$addr" | grep -qw eth2 || fail 'Unexpected LAN route'
logger -t lab-nas-r8126 "OK eth2 $addr/24 LAN routes ready"
