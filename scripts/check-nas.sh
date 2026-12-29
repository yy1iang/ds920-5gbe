#!/bin/sh
# Read-only DS920+ inventory. Run locally on DSM. Root sees PCI capabilities and logs.
PATH=/usr/sbin:/usr/bin:/sbin:/bin
export PATH
if [ "$(cat /proc/sys/kernel/syno_hw_version 2>/dev/null)" != DS920+ ]; then
    echo 'Expected DS920+. No checks run.' >&2
    exit 1
fi
section() { printf '\n=== %s ===\n' "$1"; }
section "Platform"
hostname
uname -rm
get_key_value /etc/synoinfo.conf platform_name
grep -E '^(majorversion|minorversion|productversion|buildnumber|smallfixnumber)=' /etc.defaults/VERSION
section "Slot map"
for f in /proc/device-tree/nvme_slot@*/pcie_root /proc/device-tree/usb_slot@*/usb[23]/usb_port; do
    [ -r "$f" ] || continue
    printf '%s  ' "$f"
    tr -d '\000' < "$f"
    echo
done
lspci -t
lspci -vv -s 00:14 | grep -E '^00:14|LnkCap:|LnkSta:'
lspci -vv -s 05:00.0 | grep -E '^05:|LnkCap:|LnkSta:|driver in use'
section "Ethernet"
for iface in eth0 eth1 eth2; do
    printf '\n%s\n' "$iface"
    if [ ! -e "/sys/class/net/$iface" ]; then echo 'interface absent'; continue; fi
    readlink -f "/sys/class/net/$iface/device"
    ethtool -i "$iface" | grep -E '^(driver|version|bus-info):'
    ethtool "$iface" | grep -E 'Speed:|Duplex:|Link detected:|Auto-negotiation:'
    ip -s link show dev "$iface"
done
section "IPv4"
ip -br -4 addr
ip -4 route show default
ip -4 rule show
ip -4 route show table 8126
for src in 192.0.2.4 192.0.2.5; do
    ip -4 route get 192.0.2.222 from "$src"
done
section "Boot"
cat /proc/sys/kernel/random/boot_id
if [ -r /run/lab-nas-r8126.log ]; then tail -n 8 /run/lab-nas-r8126.log; fi
if [ -r /var/log/messages ]; then grep -F lab-nas-r8126 /var/log/messages | tail -n 8; fi
sha256sum /usr/local/lib/lab-nas-r8126/r8126.ko \
    /usr/local/etc/rc.d/S98lab-nas-r8126.sh /usr/local/etc/rc.d/S99r8126-ipv4.sh
section "RAID"
cat /proc/mdstat
