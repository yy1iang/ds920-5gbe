#!/bin/sh
# Reload the runtime-only test after reboot and leave an existing link alone.
set -eu
[ "$(id -u)" = 0 ] || { echo 'Run with sudo.' >&2; exit 1; }
cd "$(CDPATH= cd -- "$(dirname -- "$0")" && pwd -P)"
printf '%s\n' \
    'f94a511036e727c5d6e611bc6a72ee37ed8947a220467180ed2e28668272c79a  load-and-link.sh' \
    'bc22b0f320dc9ec1296db088f0dca66d3307698be88ae18ee3274ed4e56e2d98  speed-test-v2.sh' | sha256sum -c -
echo 'Loading RTL8126 and waiting for link...'
/bin/sh ./load-and-link.sh
[ -e /sys/bus/pci/devices/0000:05:00.0/net/eth2 ] || exit 1
status=0
if [ "$(cat /sys/class/net/eth2/carrier)" = 0 ]; then
    /bin/sh ./speed-test-v2.sh || status=$?
    if [ "$status" -ne 0 ]; then
        tail -n 8 ./speed-test-v2.log
    fi
fi
echo 'Final eth2 link status:'
/usr/bin/ethtool eth2 | grep -E 'Speed:|Duplex:|Link detected:'
exit "$status"
