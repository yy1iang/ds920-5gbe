# Adding a 5GbE NIC to a Synology DS920+

**Installation report and maintenance guide** · 9–24 December 2026 · [简体中文](README.zh-CN.md)

The DS920+ negotiated **2.5 Gbit/s full duplex** with a Realtek RTL8126A in M.2 slot 1. Both the driver and the dedicated IPv4 address survived a full shutdown and power-up. The original Gigabit Ethernet port remained available for management.

| Finished rear panel | Both links connected |
|---|---|
| [<img src="images/rear-finished.png" width="350" alt="The new metal RJ45 jack sits just left of the blue USB port. Both built-in LAN ports remain on the left.">](images/rear-finished.png) | [<img src="images/rear-connected.png" width="350" alt="Black cable in LAN 2 for management and blue cable in the new port for data">](images/rear-connected.png) |

The **blue cable** connects the new port (`eth2`) to the 2.5GbE switch. The **black cable** keeps management on LAN 2 (`eth1`). [See how the jack fits and the cables run inside](#rear-panel-and-internal-wiring).

The practical goal was to move camera footage to a Dell Precision T5810 at more than 200 MB/s. Transferring 123 files totaling 30.98 GB took **113.45 seconds at 273.05 MB/s** with `nas-copy`, including the destination ZFS sync. A standard `cp` over NFS took 164.52 seconds at 188.30 MB/s for the same directory.

**What the 5GbE label means.** The controller supports 5GbE. Every multi-gigabit test used a 2.5GbE switch port. Negotiation with a 5GBASE-T peer remains untested. The NAS provides PCIe 2.0 ×1, whose 500 MB/s per-direction ceiling after encoding falls below the 625 MB/s required for full 5GbE line rate.

| Question | Measured result | What the timer covered |
|---|---:|---|
| How fast was one TCP stream? | 294.21 MB/s | iperf3 receiver, memory to memory |
| How fast could the NAS read the footage locally? | 316.08 MB/s | Local files to `/dev/null` |
| How fast was the first complete NFS read? | 215.54 MB/s | Same files to `/dev/null` on T5810 |
| How fast was a normal copy? | 188.30 MB/s | NFSv3, `cp` and ZFS sync |
| How fast was the dedicated copy tool? | 273.05 MB/s | Connection setup, TLS transfer, block digests and ZFS sync. Full readback timed separately |
| How fast could the NAS write locally? | ≈264.18 MB/s | 32 GiB sequential file, including an estimated flush interval |

Rates use decimal MB/s. Multiply by eight for Mbit/s. GiB and MiB denote binary sizes. All figures are historical measurements from this system.

[Hardware photos](images/) · [Scripts](scripts/) · [Configuration templates](config/) · [Benchmark data](data/)

> **Before running any script**
>
> The examples use `192.0.2.0/24`, `02:00:00:00:00:05` and sample account and host names. Replace them with your own values. Check the DSM build, kernel, PCI path, interface names and routing tables. Keep a working connection through a built-in port. Some examples install root startup hooks or create large files.

### Contents

1. [Hardware selection and PCIe mapping](#1-hardware-selection-and-pcie-mapping)
2. [Driver and link diagnosis](#2-driver-and-link-diagnosis)
3. [Boot persistence and routing](#3-boot-persistence-and-routing)
4. [Clients and file services](#4-clients-and-file-services)
5. [Storage benchmarks](#5-storage-benchmarks)
6. [Network and transfer benchmarks](#6-network-and-transfer-benchmarks)
7. [Maintenance and future testing](#7-maintenance-and-future-testing)
8. [Evidence and version history](#8-evidence-and-version-history)
9. [Command reference](#9-command-reference)

```text
media-nas-01 (formerly lab-nas)
DS920+ | Intel Celeron J4125 | 4 GB RAM | DSM 7.4.1-90080 Update 2
│
├─ eth0   03:00.0    Built-in 1GbE, spare
├─ eth1   02:00.0    192.0.2.4 ── 1GbE switch ── R2S 192.0.2.1
│                                                 Default gateway and relay traffic
└─ Factory DS_M2_BP daughterboard
   ├─ Slot 2   00:14.0 ── Bus 04, empty
   └─ Slot 1   00:14.1 ── PCIe Gen2 ×1 ── 05:00.0 RTL8126A
                                          eth2 192.0.2.5
                                              │ Ribbon cable → RJ45 breakout
                                              │ Panel extension → rear jack
                                              │ 2.5GBASE-T
                                        Multi-gigabit switch
                                              │ 10GbE DAC
                                        T5810 ens1f0 / vmbr0
                                        192.0.2.222 → /array
```

> **Before servicing the NAS**, keep eth1 connected and confirm that SSH works through 192.0.2.4. The ThinkCentre SSH alias uses that address. The same alias on T5810 uses 192.0.2.5. The boot scripts check the PCI address, OS build, MAC and network. Adapt the example values before use.

## 1. Hardware selection and PCIe mapping

### The original plan

The first design replaced the NVMe daughterboard with a full-size PCIe NIC on a short riser. The riser would clear the adjacent USB cable. A panel-mount extension would bring the network socket to the back of the chassis.

| Pilot parts recorded on 9 December | Cost in CNY |
|---|---:|
| RTL8125BG single-port 2.5GbE PCIe 2.1 ×1 card, including shipping | 45.90 |
| 10 cm PCIe 3.0 ×1 male-to-female riser, straight ends | 32.00 |
| 30 cm Cat 6 RJ45 panel extension with mounting ears | 8.53 |
| **Pilot subtotal** | **86.43** |

The subtotal covers the pilot parts only. The later candidate prices came from listing screenshots.

### Identify both M.2 slots

On 11 December, an unprivileged SSH session exposed the PCI tree, but PCI capabilities returned `<access denied>`. The [initial inventory](data/topology.json) established the mapping. Administrator output then confirmed the link speeds and widths. Run the following on DSM. The endpoint and eth2 commands apply after installation.

```sh
lspci -t
lspci -nnk
for f in /proc/device-tree/nvme_slot@*/pcie_root; do
    printf '%s  ' "$f"
    tr -d '\000' < "$f"
    echo
done
sudo lspci -vv -s 00:14 | grep -E '^00:14|LnkCap:|LnkSta:'
sudo lspci -vv -s 05:00.0 | grep -E '^05:|LnkCap:|LnkSta:|driver in use'
readlink -f /sys/class/net/eth2/device
```

The DSM device tree returned these two entries.

```text
/proc/device-tree/nvme_slot@1/pcie_root  00:14.1
/proc/device-tree/nvme_slot@2/pcie_root  00:14.0
```

| Root port | Downstream bus and physical slot | Host capability | Both slots empty | After installation |
|---|---|---|---|---|
| 00:14.0, port 1 | 04, slot 2 | 5 GT/s ×1 | 2.5 GT/s ×0 | ×0, no endpoint |
| 00:14.1, port 2 | 05, slot 1 | 5 GT/s ×1 | 2.5 GT/s ×0 | 5 GT/s ×1, endpoint 05:00.0 |

`LnkCap` describes capability and `LnkSta` shows the trained link. Width ×0 with `DLActive-` means no active link. Ignore the speed field when calculating usable bandwidth for an empty slot. Use the DSM slot mapping because root-port numbers and chassis slot numbers differ. Each slot has its own ×1 root port. A passive splitter cannot pool the two links for one NIC.

### Why the original daughterboard stayed

The blue board is a **DS_M2_BP V1.1**, part **08-04DM2BPC1**, marked SLOT1/J2 and SLOT2/J1. U1 appears to read 9DB403DGLF, consistent with a clock buffer. The PCI tree and device tree provide the evidence for two independent links.

| [Front of the factory board](images/backplane-front.jpg) | [Back of the factory board](images/backplane-back.jpg) |
|---|---|
| <img src="images/backplane-front.jpg" width="300" alt="Two M.2 sockets and U1"> | <img src="images/backplane-back.jpg" width="300" alt="Continuous gold area on the short section"> |

[Motherboard connector and USB clearance](images/socket.jpg) · [Contact detail](images/socket-detail.jpg) · [Pin diagram in Chinese, open locally](pinout.html)

<img src="images/riser.jpg" width="360" alt="Factory board on the left, standard PCIe riser on the right">

The notches line up. On the short section the factory board has a continuous gold area where the riser has individual contacts. A standard ×1 edge uses some of these positions for high-speed signals. A standard ×4 slot accepts a ×1 card, but that fact alone cannot establish compatibility with this motherboard connector.

With power disconnected and the board removed, a DELIXI DEM11 was set to continuity mode, black lead in COM and red in VΩ. Touching the probes together produced a beep. Separating them produced OL.

| Probe positions | Reading | Interpretation |
|---|---|---|
| Opposite ends of the same large rear pad | Beep. Three other preliminary points read OL | The pad is continuous |
| Rear pad to U1 | Pin 5 beeped at 0 Ω. Pin 4 read OL | Low resistance to pin 5 |
| Front pad on the M.2 side to U1 | Pin 4 beeped. Pin 5 read OL | The two sides connect to different nets |
| Motherboard short section, upper position 1 to lower positions 2–7 | OL throughout in continuity mode | The earlier “1.6” readings had no reliable range or unit |

The working interpretation was VDD on the rear and ground on the front, based on U1. The probe positions were never aligned with standard PCIe sides A and B. Continuity did not establish voltage, current capacity or a complete pinout. **The standard riser was never powered directly from this connector.** The firmware's 10 W slot limit provided no pinout guarantee.

The [NASCompares discussion](https://ask.nascompares.com/showthread.php?pid=17538&tid=10936) raised the same question. A later success report concerned a DS1520+ using an M.2 adapter. The [DS920 upgrade account](https://post.smzdm.com/p/azz534o5/) and [Reddit discussion](https://www.reddit.com/r/synology/comments/1gtsgue/10gbe_nic_on_ds920/) also explored the M.2 path. The original search found no documented success with a generic riser plugged directly into this revision of the motherboard.

### Choosing and fitting the NIC

M.2 specifies a form factor, keying controls the mechanical fit, PCIe carries data and NVMe is a storage protocol. A PCIe NIC uses the slot as a PCIe endpoint. A B+M card retains the M notch, so it fits an M-key socket when the electrical interface and mounting dimensions match.

| Candidate | Decision |
|---|---|
| Dual-socket adapters | The factory board already supplied two slots |
| MS81G A+E 2230 and Mini PCIe | Incompatible connectors |
| M-key to full-size PCIe adapter plus existing RTL8125BG | Would require clearance and a check of the card's power rails, especially 12 V |
| RTL8125BG breakout with B+M keying | CNY 65 alternative for the original 2.5GbE goal |
| RTL8126 breakout, single-port B+M version | Selected after locating a candidate DSM driver. Listed at CNY 95 |

### Rear panel and internal wiring

**1. Choose the position.** Viewed from the back, the two factory LAN ports sit on the left. The new jack fits in the blank strip immediately **left of the blue USB port**, below the fans. The photo shows the stock panel. Select any photo to see it at full resolution.

[<img src="images/rear-before.png" width="560" alt="Stock DS920+ rear panel with two LAN ports on the left and a blue USB port on the right">](images/rear-before.png)

**2. Check both faces before cutting.** Shut down the NAS, unplug it and remove the rear panel. Hold the panel jack against the inside to check clearance around the molded ribs, mounting ears and USB connector. Mark the opening and both screw centers using the actual jack. The photos have no scale for the cutout or hole spacing.

| Inside face · reinforcement ribs | Outside face · first cuts |
|---|---|
| [<img src="images/rear-ribs.png" width="350" alt="Ribs on the inside of the detached ABS panel near the USB opening">](images/rear-ribs.png) | [<img src="images/rear-cutout.png" width="350" alt="Four cuts outline the jack opening beside the USB cutout, with the center still in place">](images/rear-cutout.png) |

**3. Fit the jack.** Cut inside the outline on the detached panel, then file the edges a little at a time. Test the fit with an Ethernet plug and check that the latch releases. The close-up shows a screw on each side of the jack. Clear away the plastic shavings before reassembly.

| Panel jack and mounting screws | M.2 card and internal cabling |
|---|---|
| [<img src="images/rear-jack.png" width="350" alt="Panel jack secured by two screws next to the USB cutout">](images/rear-jack.png) | [<img src="images/internal-routing.png" width="350" alt="RTL8126 in SLOT1 on the right, empty SLOT2 on the left, white ribbon to the breakout and black Ethernet extension">](images/internal-routing.png) |

**4. Follow the cable path.** In the right-hand photo, the green RTL8126 sits in **SLOT1** on the original blue daughterboard. **SLOT2** remains empty. The white ribbon runs to a separate green RJ45 board. The black Ethernet extension plugs into that board and loops toward the rear panel. The small socket at the upper left is USB.

Check the M.2 retainer, ribbon orientation and both connector latches. Keep the breakout insulated from the metal frame. Leave slack at the bends and keep the cables clear of the fans and case edges. Reconnect the built-in management port before checking `eth2`.

[Finished panel and connected cables](images/rear-connected.png) · [Driver and link checks](#2-driver-and-link-diagnosis)

### All 19 PCI functions

[PCI inventory](data/pci.txt) · [Link status](data/links.txt) · [Endpoint path](data/eth2.txt) · [Slot map](data/slot-map.txt)

| PCI address | Function or downstream path |
|---|---|
| 00:00.0, 00:02.0, 00:0f.0 | Host bridge, integrated graphics and management engine interface |
| 00:12.0 | Intel AHCI → sata1 and sata2 |
| 00:13.0 → 01:00.0 | 5 GT/s ×2 → Marvell 88SE9235 → sata3 and sata4 |
| 00:13.2 → 02:00.0 | 2.5 GT/s ×1 → eth1, management |
| 00:13.3 → 03:00.0 | 2.5 GT/s ×1 → eth0, spare |
| 00:14.0, 00:14.1 → 05:00.0 | Two M.2 root ports. Only 00:14.1 has an endpoint |
| 00:15.0, 00:16.0 | xHCI USB and LPSS I²C |
| 00:18.0, 00:18.2 | LPSS UARTs |
| 00:1f.0, 00:1f.1 | LPC/ISA bridge and i801 SMBus |

Both built-in ports report `10ec:8168 rev 15`. The [driver inventory](data/onboard.txt) identifies them as RTL8168H/8111H using `r8168 8.045.12-NAPI`. The physical chip markings were not inspected. Their 2.5 GT/s endpoint limit explains the host bridges' downgraded status.

## 2. Driver and link diagnosis

### Match the module to the actual DSM build

The target was a DS920+ on the `geminilake` platform, DSM 7.4.1-90080 Update 2, x86-64 Linux `4.4.302+`. SSH initially returned `No route to host`, so the 11 December checks were offline. A live system check on 13 December confirmed the version before the first module load.

The driver came from [RROrg/syno-driver release 26.8.1](https://github.com/RROrg/syno-driver/releases/tag/26.8.1). The [network package](https://github.com/RROrg/syno-driver/releases/download/26.8.1/syno-network_noarch-dsm7_1.0-12.spk) contained a prebuilt third-party module for this platform. Only `r8126.ko` was extracted. Installing the full package could have replaced other network modules and changed system rules. The built-in ports kept their original driver.

The release asset digest, the embedded package checksum in INFO and the [separately published module](https://github.com/RROrg/syno-driver/blob/26.8.1/src/spk/syno-network/src/modules/geminilake-7.4-4.4.302/r8126.ko) agreed with the downloaded files. These checks establish file identity. The module still needed a live binding test. No cross-compilation was necessary. Repackaging an SPK does not rebuild a kernel module.

On a Linux workstation, download the linked SPK into the repository root and run the following commands there.

```bash
set -eu
manifest="$PWD/data/driver.sha256"
pkg=syno-network_noarch-dsm7_1.0-12.spk
work=$(mktemp -d)
cp "$pkg" "$work/"
cd "$work"
head -n 1 "$manifest" | sha256sum -c -
tar -xOf "$pkg" package.tgz | tar -xzOf - ./modules/geminilake-7.4-4.4.302/r8126.ko > r8126.ko
sha256sum -c "$manifest"
modinfo ./r8126.ko | grep -E '^(version|vermagic|alias|depends):'
```

Relevant output from `modinfo` follows.

```text
version:  10.017.00-NAPI-RSS
alias:    pci:v000010ECd00008126sv*sd*bc*sc*i*
depends:
vermagic: 4.4.302+ SMP mod_unload
```

The module directory uses DSM major and minor versions, hence `7.4`. The [checksum file](data/driver.sha256) pins the package and module. If a future kernel rejects the module, obtain a matching build or compile against that DSM kernel's sources, configuration and toolchain.

### First boot and temporary load

The internal synoboot device starts the boot process. The full DSM environment used in these tests depends on system partitions on the internal drives. A diskless boot or external USB hard drive would not reproduce the test environment.

Keep the member disks installed and connect eth1 first. During troubleshooting, the router still showed a `.155` lease from Ubuntu Live. That lease did not establish that DSM was online. Use the management address `192.0.2.4`.

```sh
cat /proc/sys/kernel/syno_hw_version
get_key_value /etc/synoinfo.conf platform_name
cat /etc.defaults/VERSION
uname -rm
lspci -nnk -s 05:00.0
ip -br link
ip -4 route show default
```

PCI enumerated `05:00.0 Class [0200]: Device [10ec:8126] (rev 01)` before a driver claimed it. Place the [one-time loader](scripts/ds920-r8126-load-test.sh) and verified `r8126.ko` together in a protected directory on DSM. Review the script and run these commands from that directory only for initial bring-up.

```sh
sudo /bin/sh ./ds920-r8126-load-test.sh
lspci -nnk -s 05:00.0
ethtool -i eth2
ethtool eth2
ip -s link show dev eth2
sudo dmesg | grep -Ei 'r8126|eth2'
```

The script checks the model, platform, DSM major/minor, kernel, PCI identity and digest. It discovers the interface by PCI path and enables it. The kernel logged a signature warning and marked itself tainted because the module was unsigned. Binding succeeded. This step did not assign an IP address, change routes or install a boot service.

```text
Kernel driver in use: r8126
driver: r8126
version: 10.017.00-NAPI-RSS
bus-info: 0000:05:00.0
Speed: Unknown!
Link detected: no
```

### Diagnosing the missing carrier

| Stage | Observation and decision |
|---|---|
| Initial state | The interface was administratively up but lacked LOWER_UP. Switch light reports varied. The T5810's own 10GbE link was healthy. |
| Physical checks | Replacing the cable, changing the switch port and restarting negotiation left eth2 without carrier. IP settings could wait. |
| Invalid first control | Changing only the advertising mask left 2.5G advertised during the intended 1G trial. The driver could preserve previous bits when speed was unknown. The trial was discarded. |
| Corrected control | The second diagnostic supplied speed, full duplex and a mask with autonegotiation enabled. It read back the settings. Neither the 2.5G maximum nor the 1G maximum established a link. |
| Cable diagnostics | Pairs 1–2, 3–6, 4–5 and 7–8 all returned `short 2m` twice with the switch connected and twice with its end unplugged. The ribbon cable, latches, breakout and diagnostic accuracy were all considered. |
| Independent control | The same card passed a Gigabit Ethernet test on another machine. A subsequent DSM test also linked successfully. The original failure remains unexplained. |

Cable samples connected A, connected B, disconnected A and disconnected B show why the reported distance alone could not locate a fault.

The [renegotiation script](scripts/ds920-r8126-renegotiate.sh), [corrected speed test](scripts/ds920-r8126-speed-test.sh) and [post-reboot wrapper](scripts/ds920-r8126-recheck.sh) are historical diagnostics. The wrapper expected the loader as `load-and-link.sh` and the speed test as `speed-test-v2.sh` with pinned digests. The masks `0x802f` and `0x2f` were specific to this driver and kernel. These tests can interrupt eth2 and leave its maximum advertisement at 2.5G. Keep them out of startup and future 5GbE acceptance tests.

### Independent checks and first multi-gigabit link

1. **ThinkCentre with Ubuntu Live.** Its only M.2 slot held the system disk. Writing Ubuntu 26.04.1 LTS to USB stopped at 62.1% when the drive disconnected, partially overwriting the old PVE image. After reconnecting at the front panel, the device identity and capacity were checked again. The write completed, the image range passed SHA-256 readback and the UEFI partition and driver files were checked. After a clean shutdown, the NIC temporarily replaced the NVMe disk. The owner selected Try Ubuntu from the F12 boot menu and reported 1 Gbit/s full duplex, working SSH through the card, no ping loss and zero RX/TX errors. The Live driver version and raw output were not independently captured.
2. **Single cable on DSM.** A local recorder kept running during the SSH interruption. The user moved the NAS end of the cable from eth1 to eth2 and back. The log shows 1000 Mb/s full duplex from 21:25:53 to 21:26:51, 375 received packets, 21 transmitted packets and no errors. Management access returned on eth1.
3. **Panel extension on the factory port.** ThinkCentre → NAS reached 838.8 Mbit/s and the reverse direction reached 941.1 Mbit/s. A combined 1 GiB passed integrity checks. All 100 pings returned at 1.073 ms average with no new CRC errors, retransmissions or disconnects. This isolated test covered Gigabit Ethernet.
4. **Both NAS links connected.** T5810 used its Intel 82599ES SFP+ interface at 10 Gbit/s full duplex. NAS eth1 stayed on the Gigabit switch. The new eth2 joined the multi-gigabit switch shared with T5810. Before assigning `.5`, the hosts used IPv6 link-local addresses with MTU 1500. Each direction had a 64 MiB CRC32 check followed by a separately timed 3 GiB single-stream transfer.

| Direction, tested sequentially | Trial 1 | Trial 2 |
|---|---:|---:|
| NAS → T5810 | 2320.72 Mbit/s | 2321.15 Mbit/s |
| T5810 → NAS | 2320.06 Mbit/s | 2321.11 Mbit/s |

The final link state was 2500 Mb/s full duplex. Idle ping averaged 0.417 ms. T5810 recorded 83 and 99 retransmissions while sending. One vendor-specific receive-missed counter rose by six in the repeat.

**Latency under load.** The first trial returned 150/150 full-size pings, but one took 6579.872 ms. A short probe during the next NAS send received only 1/48 before its deadline. The reverse direction returned 48/48. Two further 2 GiB sends used longer observation windows.

| NAS transmit mode | First peak | Second peak |
|---|---:|---:|
| Unpaced | 1.457 ms | 7303.178 ms |
| Application temporarily paced at 2.1 Gbit/s | 0.996 ms | 1.030 ms |

All four extended probes received 53/53 replies. Some replies arrived in a burst. The short window therefore could not distinguish delayed packets from permanent loss. The cause remains open. No permanent rate limit was applied.

## 3. Boot persistence and routing

Two failures required separate fixes. A manual module load disappeared after reboot. DSM also removed `ifcfg-eth2` before the late-loading driver created the interface. Two ordered startup hooks now handle these tasks.

| Component | Installed path | Ownership and mode |
|---|---|---|
| Verified driver | `/usr/local/lib/lab-nas-r8126/r8126.ko` | root, 0600 in a 0700 directory |
| [S98 driver hook](scripts/ds920-r8126-boot.sh) | `/usr/local/etc/rc.d/S98lab-nas-r8126.sh` | root, 0700 |
| [S99 IPv4 hook](scripts/ds920-r8126-ipv4.sh) | `/usr/local/etc/rc.d/S99r8126-ipv4.sh` | root only, restore with 0700 |

### S98 loads the driver

DSM's `pkg-rclocal.service` invokes executable hooks through `/usr/syno/lib/systemd/scripts/pkg-rclocal.sh` with the argument `start`. The launcher ignores individual exit statuses. Compare the current boot ID with `/run/lab-nas-r8126.log` and inspect the live interface.

S98 acquires a lock and checks the platform, kernel, DSM build, PCI device and module hash. It refuses to displace another driver. After binding, it checks the loaded version, interface name and MAC before bringing eth2 up. A disconnected cable does not block startup.

The 13 December reboot logged `OK loaded r8126 0000:05:00.0 eth2 up` at 21:54:30. The link returned at 2500 Full. T5810 received 30/30 ping replies averaging 0.179 ms. Management and RAID remained healthy. At this point eth2 still had no dedicated IPv4 address.

### S99 restores the independent address

R2S reserved `.4` for eth1. The DHCP pool covered `.100–.249`. The new static address `.5` was outside it, with no matching reservation, lease or duplicate-address response during setup.

Using `synonet --manual` alone initially allowed replies sourced from .5 to exit eth1. S99 restores the address after checking the card and existing configuration. With carrier present it probes for duplicates. It checks rule priority and table ownership before installing a source-specific LAN route. Repeated starts left one rule.

Expected state, shown here as a summary of separate commands.

```text
eth1  192.0.2.4/24
eth2  192.0.2.5/24
default via 192.0.2.1 dev eth1 src 192.0.2.4
8126: from 192.0.2.5 to 192.0.2.0/24 lookup 8126
192.0.2.0/24 dev eth2 scope link src 192.0.2.5    (table 8126)
```

Check the return paths on the NAS.

```sh
ip -4 rule show
ip -4 route show table 8126
ip -4 route get 192.0.2.222 from 192.0.2.5
ip -4 route get 192.0.2.222 from 192.0.2.4
ip -4 route show default
```

Traffic from .5 to T5810 should exit eth2. Traffic from .4 and the default gateway should use eth1. A NAS-initiated connection without a bound source can still use the default route.

ThinkCentre transferred 8 MiB in each direction over SSH to each IP. Both addresses passed 10/10 pings, SSH host-key validation and TCP port 445 checks. Interface counters include protocol overhead and background traffic.

| Target | eth1 RX / TX bytes | eth2 RX / TX bytes |
|---|---:|---:|
| .4 | 8,818,289 / 8,477,003 | 229 / 197 |
| .5 | 0 / 0 | 8,728,226 / 8,848,200 |

**Cold-start verification.** DSM cleaned the interface configuration at 23:07:24. S98 loaded the driver at 23:07:53. S99 restored .5/24 and the LAN route at 23:08:06. Both addresses returned without intervention. The new link passed 2500 Full, 10/10 pings, SSH and port 445. On 24 December the installed driver still matched the archived digest.

### Restoring missing files on this same NAS

The following is a reconstruction for recovery. It has not been replayed on the production NAS. Use a root session through .4, back up the current configuration and recheck all hardware and version guards. Replacing a NIC or moving slots changes assumptions in both scripts.

1. Verify the [archive](SHA256SUMS) and the module as described above. Place `r8126.ko`, `driver.sha256` and both reviewed and locally adapted scripts in a trusted root-only staging directory. Check the current IPs, rules and route tables before continuing.
2. From that staging directory, restore the driver and S98 only if the destination files are missing. The example stops on preexisting files.

```sh
(
  set -eu
  umask 077
  base=/usr/local/lib/lab-nas-r8126
  rc=/usr/local/etc/rc.d
  test "$(id -u)" = 0
  tail -n 1 driver.sha256 | sha256sum -c -
  test -d "$rc"
  for dst in "$base/r8126.ko" "$rc/S98lab-nas-r8126.sh" "$rc/S99r8126-ipv4.sh"; do
    test ! -e "$dst" && test ! -L "$dst" || exit 1
  done
  install -d -m 0700 "$base"
  install -m 0600 r8126.ko "$base/r8126.ko"
  install -m 0700 ds920-r8126-boot.sh "$rc/S98lab-nas-r8126.sh"
  "$rc/S98lab-nas-r8126.sh" start
  ethtool -i eth2
  ethtool eth2
)
```

3. Check the driver, carrier, available address and management path before running S99. If S98 fails, move the failed hook out of the startup directory and investigate first.

```sh
(
  set -eu
  hook=/usr/local/etc/rc.d/S99r8126-ipv4.sh
  test ! -e "$hook" && test ! -L "$hook" || exit 1
  install -m 0700 ds920-r8126-ipv4.sh "$hook"
  "$hook" start
  ip -4 route get 192.0.2.222 from 192.0.2.5
)
```

4. Compare [read-only checks](scripts/check-nas.sh) before and after a planned maintenance reboot. Verify the new boot ID, hook logs, routes and actual traffic.

### Rollback

Stop transfers, exit the mounted directory on T5810 and release the mount as described below. Move LAN DNS and the T5810 SSH alias back to .4 and test access first. Work through .4 throughout the rollback.

For an address-only rollback, move S99 aside, save the current ifcfg and check your pre-change backup, for example `/root/eth2-backup-example`. Restore the original ifcfg-eth2 state. Delete only the exact rule, route and address shown above. Keep S98 if the driver should remain available.

```sh
# Review each rollback step separately. Back up first and connect as root via .4.
mv -n /usr/local/etc/rc.d/S99r8126-ipv4.sh /usr/local/lib/lab-nas-r8126/disabled-ipv4
# Check that S99 was moved. Remove only the three matching entries.
ip -4 rule del pref 8126 from 192.0.2.5/32 to 192.0.2.0/24 lookup 8126
ip -4 route del 192.0.2.0/24 dev eth2 scope link src 192.0.2.5 table 8126
ip -4 addr del 192.0.2.5/24 dev eth2
# Use this last line only to disable driver autoload as well.
mv -n /usr/local/etc/rc.d/S98lab-nas-r8126.sh /usr/local/lib/lab-nas-r8126/disabled-hook
```

The stop action leaves the running module loaded. For complete removal, disable S98 after S99, reboot normally and confirm management access. Shut down and unplug the NAS before removing hardware.

## 4. Clients and file services

### Name resolution and traffic paths

DSM was renamed from `lab-nas` to `media-nas-01`. The old name remains in boot paths and log tags so existing hooks and diagnostics still match. A future DSM name change should be followed by separate checks of each client's SSH configuration.

| Client or service | Path at the time of testing |
|---|---|
| ThinkCentre | `ssh media-nas-01` uses .4 for administration |
| T5810 | The same alias uses .5 for SSH and SCP. NFS also uses .5. T5810 owns .222 on vmbr0, backed by ens1f0 |
| Mac | `smb://192.0.2.5` used eth2 during the observed upload. Connecting to .4 selects the management address |
| Synology Photos and mobile management at home | R2S LAN DNS and OpenClash changed `nas.example.com` from .4 to .5. LAN resolution, HTTPS 200 and certificate validation passed. The phone needs the home resolver and a refreshed DNS cache |
| Remote access | QuickConnect background connections and the remote-relay reverse SSH tunnel used .4 via the default route. No sustained mobile Photos upload was captured. A direct app connection may take another path |
| Home Assistant | The network card later combined eth1 and eth2 in MB/s. Use per-interface counters to identify a specific transfer |

Run on a LAN client to check DNS, the HTTPS peer and the local SSH alias.

```sh
nslookup nas.example.com 192.0.2.1
curl -sS -o /dev/null -w '%{remote_ip} HTTP %{http_code}\n' https://nas.example.com/
ssh -G media-nas-01 | grep -E '^(hostname|user|ciphers|compression) '
```

The relevant T5810 SSH settings were as follows. Keep the original identity file and host-key checking. ThinkCentre should still resolve the alias to .4.

```sshconfig
Host media-nas-01
    HostName 192.0.2.5
    User mediauser
    Ciphers aes128-gcm@openssh.com
    Compression no
```

To pull a file from the NAS, run this on T5810 and substitute an existing source. Interactive SCP displays progress by default. The `-O` option selects the legacy SCP protocol used in the tests. The progress meter may finish before storage has flushed pending writes.

```bash
dst=$(mktemp -d /array/scp-test.XXXXXXXX) &&
scp -O -o Compression=no -c aes128-gcm@openssh.com \
  'media-nas-01:/volume1/homes/mediauser/Drive/example.mov' "$dst/"
```

### The Mac upload at 12.5 MB/s

Activity Monitor showed **12.5 MB/s**, or about **100 Mbit/s**. The Mac reported 802.11ac on 5 GHz, an 80 MHz channel, two spatial streams, RSSI −60 dBm, noise −93 dBm and a transmit rate of 175 Mbit/s. That physical rate converts to 21.875 MB/s before shared airtime and protocol overhead. The NAS received this transfer on eth2. The Wi-Fi uplink was a plausible limit. No wired comparison isolated the exact penalty on that Mac. A separate macOS NFS export was discussed but never enabled.

### Persistent NFS access from T5810

On 16 December, the NAS home path `/var/services/homes/mediauser` resolved to `/volume1/homes/mediauser`. The [export](config/t5810-mediauser.exports) was installed at `/etc/exports.d/t5810-mediauser.exports` for read/write access from 192.0.2.222 alone. DSM rereads exports at NFS startup. Existing file permissions were preserved.

**Access control matters.** NFSv3 AUTH_SYS sends file traffic without encryption and trusts client-supplied identities. This configuration maps root to UID 1026 and GID 100. The T5810 administrator can still access sensitive home files. Keep the export limited to the trusted client and revisit permissions if either machine or address changes.

| Installed T5810 file | Purpose |
|---|---|
| `/etc/systemd/system/media\x2dnas\x2d01.automount` | [Automount unit](config/media-nas-01.automount.txt) enabled at boot, triggered by first access |
| `/etc/systemd/system/media\x2dnas\x2d01.mount` | [Mount unit](config/media-nas-01.mount.txt) using NFSv3 TCP, hard, lock, nconnect=1, 128 KiB reads/writes, nosuid, nodev and noexec |
| `/etc/systemd/system/nas-mediauser-readahead.service` | [Service](config/nas-mediauser-readahead.service) bound to the mount |
| `/usr/local/libexec/nas-mediauser-readahead` | [Helper](config/nas-mediauser-readahead) verifies the export and sets this mount's read_ahead_kb to 4096 |

The archive gives the mount units portable .txt names. Use `systemd-escape --path /media-nas-01` to reconstruct the unit prefix. Check `sudo exportfs -v` on DSM. On T5810, let the existing automount handle access to the directory.

```bash
# On T5810, this first access triggers the mount.
ls -ld /media-nas-01/.
unit=$(systemd-escape --path /media-nas-01)
systemctl is-enabled "$unit.automount"
systemctl is-active "$unit.automount" "$unit.mount" nas-mediauser-readahead.service
findmnt -rn -M /media-nas-01 -t nfs -o SOURCE,TARGET,OPTIONS
dev=$(findmnt -rn -M /media-nas-01 -t nfs -o MAJ:MIN)
cat "/sys/class/bdi/$dev/read_ahead_kb"
nfsstat -m
```

The expected source is `192.0.2.5:/volume1/homes/mediauser`. Verification covered unmount and automatic remount, locking, writing, fsync, rename and an independent digest on the NAS. A temporary 128 MiB file was removed. A 4 GiB read reached 201.93 MB/s with no NFS READ retries. On 18 December, first access again triggered the mount and a 4096-byte write, fsync, readback and cleanup passed. The test verified enablement and remounting without a dedicated T5810 reboot. Mounting provides access only. It does not mirror or delete source files.

To withdraw access, finish transfers, exit the directory, check for open files, stop the automount and mount units, then disable the automount. Verify that the client has released the filesystem before withdrawing this specific NAS export and reloading the export table. Recheck exports after DSM updates.

### Daily footage transfers

Use a root shell on T5810. A Mac can start the job over SSH without carrying the data. Replace `ProjectName` and ensure the destination parent exists. Choose one copy command.

```bash
# Browse over NFS.
ls /media-nas-01/Drive/00_Footage/
# Dec 23 entry point. An existing destination directory keeps the source name.
nas-cp --verify 'Drive/00_Footage/ProjectName/RAW' /array/footages/
# Alternative Dec 18 command. Specify a new destination name.
nas-copy --verify '/media-nas-01/Drive/00_Footage/ProjectName/RAW' '/array/footages/ProjectName_RAW'
```

Both tools start a one-time sender over authenticated SSH and transfer data directly from NAS to T5810 over TLS. The newer `nas-cp` accepts Photos and data paths, multiple sources and existing destination directories. Leave at least 32 GiB or 10% of the input size free after the copy, whichever is greater.

Use completed files. Neither tool takes a source snapshot, resumes an interrupted file, merges directories or overwrites existing targets. Both reject symbolic links and special files. They preserve file modification times. Ownership, ACLs and extended attributes are outside the copy scope.

Optional `--verify` adds a local readback that can hit the ZFS cache. The original `nas-copy` reads back after publication. The newer `nas-cp` reads back before publication. Their displayed transfer rates exclude this extra readback. The old command's `--test` option removes its temporary copy. Standard `cp` remains unchanged.

## 5. Storage benchmarks

The DS920+ held four 4 TB Seagate IronWolf ST4000VN008-2DR166 drives in md2 RAID 5 with Btrfs. The 64 KiB chunks give a full data stripe of 192 KiB. On 16 December, SMART, ATA IDENTIFY, SCSI cache type and boot messages agreed that write-back caching was enabled on all four drives. RAID reported `[4/4] [UUUU]`. No NAS disk cache settings were changed.

### Raw array reads on 14 December

Three data drives at the [specified maximum of 180 MB/s per drive](https://www.seagate.com/files/www-content/product-content/ironwolf/en-us/docs/100807039k.pdf#page=11) suggest an idealized 540 MB/s sequential read. The actual rate varies by logical position, request size, alignment and concurrent workload.

**Only use read-only operations on the live array device.** This historical fio 3.33 invocation bypassed Btrfs and the usual page cache while retaining the RAID layer.

```sh
# NAS administrator. Confirm the identity of md2 and a healthy, idle array first.
cat /proc/mdstat
/usr/bin/fio --readonly --allow_file_create=0 --name=mdread \
  --filename=/dev/md2 --ioengine=libaio --rw=read --direct=1 \
  --bs=1536k --iodepth=8 --size=3072m --offset=239750086656 \
  --eta=never --output-format=json
```

The starting point was approximately 2% into the logical address space of md2. The test read the next 3 GiB in 5.988 seconds. It did not scan the first 2% of capacity or establish the physical platter location of any file. Recalculate offsets for a different array.

| Read size | Offset and average throughput |
|---|---|
| 3 GiB | 2% → **537.95 MB/s**, 50% → 489.03, 95% → 190.44 |
| 1.5 GiB | 80% → 287.92 MB/s, 95% → 276.74, 97% → 256.71 |

The [exact offsets and disk counters](data/results.json) show variation even at the same offset.

### File-level comparison

Separate 6 GiB temporary files on `/volume1/@tmp` used 1.5 MiB requests, no preallocation, final fsync and CRC32C read verification. Direct I/O used libaio. Buffered I/O used psync and file-specific DONTNEED advice before reading.

| Method | Write MB/s | Read MB/s |
|---|---:|---:|
| Direct, queue depth 8 | 68.19 | 286.82 |
| Direct, queue depth 1 | Unmeasured | 252.62 |
| Buffered, queue depth 1 | 244.16, or 240.88 including process overhead and flush | 294.08 |

Different files and queue depths limit the comparison. Finder and standard file copies can follow a different caching path from direct writes.

### Sustained write test with a 32 GiB file

![32 GiB sequential write on the DS920+. Application writes reached 631.2 MB/s in the first second and RAID writes peaked at 502.5 MB/s.](images/write32-en.svg)

[Per-second samples and fio arguments](data/write32.json) · [Window calculations](data/write32-summary.json)

| Metric | Result |
|---|---:|
| First application second, including page cache | 631.24 MB/s |
| Fastest md2 second, 107–108 s | **502.52 MB/s** |
| Best, worst and final 30-second md2 windows | 373.20 / 202.69 / 347.50 MB/s |
| Average file write rate | 270.26 MB/s |
| Additional fsync | 2.924 s |
| Estimated write plus flush | **264.18 MB/s** over about 130.06 s |

The md2 series uses the change in field 10 of `/proc/diskstats` multiplied by 512 bytes and divided by elapsed seconds. It includes other activity on the device. Application rates came from fio's KiB/s log. Recalculate the one-second md2 peak offline from this directory.

```bash
python3 - <<'PY'
import json
with open('data/write32.json') as f:
    r = json.load(f)
i = r['seconds_fields'].index('md2_wr_MBps')
print(max(row[i] for row in r['seconds']), 'MB/s')
PY
```

The original wrapper tracked a precreated inode that fio replaced. Its file-size samples were discarded. A separate observer held the actual file open and called fsync when it reached 34,359,738,368 bytes. Adding that interval to the fio write duration gives an estimate. There was no full readback. The original temporary directory was removed and the array remained healthy.

The following reproduction uses a fresh path. **It writes 32 GiB and leaves the test directory for inspection.** Confirm free space, quota and RAID health first. This reproduces the write stage only. The separate observer is absent. Setting `--end_fsync=1` measures a different combined interval.

```sh
df -h /volume1/@tmp
cat /proc/mdstat
(
  set -eu
  umask 077
  cd "$(mktemp -d /volume1/@tmp/seq-write32-XXXXXXXX)"
  pwd
  /bin/fio --name=seq32 --filename="$PWD/data.bin" --size=32g --bs=1m \
    --ioengine=psync --thread=1 --rw=write --direct=0 --iodepth=1 --numjobs=1 \
    --fallocate=none --refill_buffers=1 --end_fsync=0 --unlink=0 --disk_util=0 \
    --eta=never --output-format=json --output=stats.json --write_bw_log=app \
    --log_avg_msec=1000 --log_entries=4096
)
```

A flush waits for pending writes to be committed through the storage stack. Durability depends on the devices honoring flush requests. Volatile drive cache can lose uncommitted data after power loss.

### Simulating a batch of photographs on 24 December

One process wrote 100 separate files of 50,000,000 bytes each, totaling 5 GB. Each file used a shared random payload and its own 4 KiB header. A batch fsync covered files and directory. Each read pass used file-specific DONTNEED advice, then read each complete file in sequential or shuffled order. Validation checked file sizes and the first and last 4 KiB. This measured local file I/O only, excluding image decoding, thumbnails, Synology Photos indexing and networking.

| Workload | Seconds | MB/s | Files/s | Per-file I/O p95 in ms |
|---|---:|---:|---:|---:|
| Write including final sync | 24.608 | 203.19 | 4.064 | 312.66 |
| Sequential read | 22.871 | 218.62 | 4.372 | 545.13 |
| Shuffled read | 23.172 | 215.77 | 4.315 | 501.62 |

Writes before sync averaged 248.62 MB/s. The final sync took 4.497 seconds and is outside the per-file percentiles. Each pass read about 5.02 GB from md2. The [script](scripts/photos.py) requires a healthy idle array and over 25 GB free. It cleans up after normal completion. Keep Python assertions enabled.

```bash
# From this directory on ThinkCentre. This generates real disk I/O.
ssh -T media-nas-01 'python3 -I -u -' < scripts/photos.py
```

[Photo results CSV](data/photos.csv) · [Detailed results and cleanup](data/photos.json)

### Changes to the receiving array

On 14 December T5810 had a **nine-disk RAIDZ2** with three other disks being tested on the same HBA. The pool was recreated on 16 December as a **twelve-disk RAIDZ2**. The 18 December footage runs used the latter pool. Keep these baselines separate.

| ZFS recordsize on 14 December | Write MB/s | Read MB/s |
|---|---:|---:|
| 128K | 250.9 | 629.2 |
| 256K | 252.0 | 175.1 |
| 512K | 246.7 | 454.6 |
| 1M | 334.1 | 490.0 |

Each setting had two 8 GiB runs with 1 MiB sequential requests, a final fsync and CRC32C verification. The 5400 RPM WD Purple was 89.7% busy with 5.78 ms average latency in one read test. The evidence did not establish it as the write bottleneck.

The 1M setting improved local writes, but SCP including flush favored 128K in both actual file tests. The 6 GiB result was 225.12 versus 215.70 MB/s and the 12 GiB result was 153.27 versus 135.62 MB/s. The final configuration returned to 128K and retained `sync=standard`.

A separate authorized trial temporarily enabled volatile write caching on six SAS drives. The 8 GiB buffered write rate rose from about 436 to 566 MB/s, reads changed from 697 to 674, 2 GiB direct writes rose from 62 to 374 and 6 GiB SCP including flush rose from 193 to 234. Flush and verification checks passed. Those settings lasted until reset or power loss. The later twelve-drive rebuild configured persistent cache settings separately. The observed gains apply to the earlier pool.

## 6. Network and transfer benchmarks

### Memory-to-memory baseline

The IPv6 tests on 13 December reached about 290 MB/s in each direction. On 18 December, iperf3 3.19.1 measured IPv4 from `.5` to `.222` with MTU 1500, MSS 1448, a 3-second warm-up and 20 seconds of measurement. The rates below come from the receiver. The temporary binaries and listener were removed afterward.

| TCP streams | Receiver MB/s | Sender retransmissions |
|---:|---:|---:|
| [1](data/iperf3/result1.json) | 294.208 | 0 |
| [4](data/iperf3/result4.json) | 294.203 | 43 |
| [8](data/iperf3/result8.json) | 294.209 | 0 |

T5810's physical interface recorded one additional rx_dropped packet per run. NIC error counters stayed at zero and NAS eth2 recorded no drops. The interface counters include other traffic. Short boundary intervals in the multistream JSON should be excluded from peak-rate comparisons.

On 24 December a separate Python TCP test ran for about 18 seconds per trial. The rate uses a 15-second window after roughly 2 seconds of warm-up. Retransmission counts cover the full run.

| Direction | 1 stream MB/s | Retransmissions | 4 streams MB/s | Retransmissions |
|---|---:|---:|---:|---:|
| NAS → T5810 | 293.79 | 5 | 294.21 | 6 |
| T5810 → NAS | 294.12 | 400 | 294.22 | 4,147 |

The reverse direction showed substantially more retransmissions despite similar average throughput. NAS counters showed no new drops or errors. T5810 again recorded one additional rx_dropped packet in each receiving trial. See the [combined TCP results](data/tcp.csv) and [December 24 samples](data/tcp-20261224.jsonl).

### SCP, encryption and cache state

The first file comparison used four 512 MiB synthetic files, with SHA-256 verification outside the transfer timer. Each 2 GiB run requested file-specific cache eviction. The warm trial pre-read two files.

| Mode | Transfer MB/s | Including destination fsync MB/s |
|---|---:|---:|
| AES128-CTR, first single stream | 68.42 | 67.48 |
| AES128-GCM, single stream | 213.96 | 180.43 |
| AES128-GCM, four streams | 169.14 | 146.23 |
| CTR, single-stream repeat | 204.76 | 170.52 |
| GCM, single-stream repeat | 213.96 | 177.08 |
| GCM, single stream, 1 GiB warm | 270.28 | 187.38 |

The first run generated about 6.23 GB of physical reads for 2 GiB of requested data. That makes the first result unsuitable for isolating cipher cost. Another local sequential read reached 177.5 MB/s. Repeated GCM results favored keeping a single connection.

A separate 1 GiB comparison found local reads of 206.01 MB/s cold and 4,113.95 MB/s warm. SCP into T5810 RAM reached 157.16–240.01 MB/s cold and 260.38–277.30 warm. SCP to ZFS reached 150.59–239.99 cold and 273.73 warm. The warm result fell to 209.16 MB/s including fsync. Available NAS memory stayed above roughly 2.1 GiB. Total NAS CPU load during transfers was about 23–44%, with more I/O wait on cold reads. The measurements implicate cache state and storage waits, while leaving open the possibility of individual busy CPU threads.

### Two 3 GiB file comparisons

The first experiment tested application read-ahead. Local reads averaged 326.63 MB/s. SSH setup was included. All eight destination copies passed independent SHA-256 verification.

| Method | Transfer MB/s | Including flush MB/s |
|---|---:|---:|
| SCP -O, two runs | 230.17 / 203.23 | 218.86 / 186.53 |
| SSH dd at 2 MiB / two-stage dd | 215.51 / 224.56 | 202.63 / 201.20 |
| SSH Python read-ahead at 32 / 128 MiB | 251.82 / 261.03 | 241.16 / 199.51 |
| [Early nas-pull helper](scripts/nas-pull.py), 32 MiB, two runs | 264.29 / 248.00 | 204.15 / 139.21 |

The helper itself checked length and modification time. The benchmark supplied the additional hash verification.

The second experiment compared NFS and SCP. Local reads averaged 332.23 MB/s. A temporary, single-client read-only NFS export negotiated 128 KiB read requests over TCP. The timer excluded mounting but included SSH setup. All six written files passed digest checks.

| Method | Transfer MB/s | Including flush MB/s | NAS CPU |
|---|---:|---:|---:|
| NFSv3, one connection | 219.97 | 200.75 | 15.8% |
| NFSv4.1, one connection | 217.73 | 207.22 | 15.5% |
| NFSv4.1, four connections | 186.12 | 178.78 | 15.5% |
| NFSv4.1 direct I/O | 236.97 | 157.92 | 16.5% |
| NFSv4.1 standard cp | 254.71 | 238.86 | 17.7% |
| SCP GCM | 246.92 | 231.18 | 31.4% |

Three NFSv4.1 reads to `/dev/null` reached 226.06, 230.19 and 211.98 MB/s. The [nine trials](data/nfs-t5810.json) show lower CPU cost for NFS in this workload. Longer directory copies produced different results.

### The 36.68 GB WGBS file

The same compressed file, 36,679,935,548 bytes, read locally at 399.07 MB/s. The temporary export was limited to T5810 and removed after testing. The first two rows wrote to ZFS and passed MD5 verification. The last three used `dd bs=1048576 of=/dev/null` and checked the amount read.

| Path | Seconds | MB/s | With flush MB/s |
|---|---:|---:|---:|
| SCP AES128-GCM | 175.43 | 209.09 | 207.02 |
| NFSv3 cp, four connections | 184.63 | 198.67 | 197.94 |
| NFSv3 to null, four connections, 128 KiB read-ahead | 178.95 | 204.98 | — |
| NFSv3 to null, four connections, 4 MiB read-ahead | 147.19 | 249.20 | — |
| NFSv3 to null, one connection, 4 MiB read-ahead | 142.58 | **257.27** | — |

The [WGBS results](data/wgbs.csv) motivated the production choice of one connection and 4 MiB read-ahead. A subsequent request to copy this same file to the array with that setting has no complete result in the archive. **257.27 MB/s applies only to the read-and-discard test.** The following footage trial measures actual writes with that configuration.

### Real camera footage on 18 December

The source directory was `Drive/00_Footage/02_Videos/example-shoot/RAW`. Its 123 files totaled 30,978,696,215 bytes. T5810 now used the twelve-drive RAIDZ2 with 128K records and `sync=standard`.

| Path | Seconds | MB/s | Checks |
|---|---:|---:|---|
| NFSv3, one connection, 4 MiB read-ahead, cp to /array | 163.981 | 188.92 | Sizes, modification times and 357 sampled ranges |
| Same copy including ZFS sync | 164.518 | **188.30** | 0.537 seconds extra, zero NFS READ retries |
| NFSv3 with the same settings to /dev/null | 143.727 | 215.54 | 236,417 READ calls and matching byte counts |
| Local NAS read to /dev/null | 98.008 | 316.08 | 31,019,044,864 bytes read at md2 |

Both discard tests used a serial reader with 128 KiB requests and per-file DONTNEED advice. Ten-second windows ranged from 143.37 to 253.09 MB/s over NFS and 289.30 to 360.61 locally. Three incomplete NFS attempts ended with EACCES and were excluded. The successful NFS discard run was 14.47% faster than the synced copy, still below the TCP baseline. Separate trials and different programs prevent an exact allocation of the gap between source reads, protocol overhead and destination writes.

[Five recorded paths](data/footage.json) · [Reproduction commands](#9-command-reference)

### NFS version, connection count and read-ahead

Temporary read-only mounts isolated the tests from the production mount. Actual transports, per-connection activity, read-ahead and server byte counts were checked. The v3 trials used nolock and temporary port mapping for additional connections to avoid sharing the existing production connection. An early pilot used the wrong transport counter and was excluded. All results below discarded the output.

| nconnect | Read-ahead MiB | NFSv3 MB/s | NFSv4.1 MB/s |
|---:|---:|---:|---:|
| 1 | 1 | 240.09, repeat 226.33 | 223.59 |
| 1 | 4 | 236.48 | 234.10 |
| 4 | 4 | 220.98 | 233.06 |
| 8 | 4 | 222.73 | 228.53 |
| 1 | 16 | 226.39 | 220.86 |

The [matrix](data/nfs.csv) covers 11 complete runs across 10 settings, all with zero NFS READ retransmissions. Four additional v3 attempts ended with EACCES, once at 4/4, twice at 8/4 and once at 1/1. No such interruption occurred in the v4.1 sample. The best complete run reached about 81.6% of the TCP baseline, with variation on repeat. The existing production configuration stayed in place. Test mounts and mappings were removed.

### Standard cp over SMB3

A temporary, read-only SMB 3.1.1 mount used strict caching, 4 MiB requests and 16 MiB read-ahead. Removing a trailing newline from the in-memory credential input resolved the initial authentication failure. The test stored no new credentials.

SMB hid six `@eaDir` metadata files totaling 7,278 bytes. The 117 media files totaled 30,978,688,937 bytes. Path and size checks passed. Copying took 190.095 seconds plus 0.716 seconds for ZFS sync, averaging **162.35 MB/s**. For two videos totaling 8,535,761,168 bytes, request/read-ahead combinations of 256 KiB/4 MiB, 1 MiB/8 MiB and 8 MiB/32 MiB produced 199.83, 195.50 and 194.01 MB/s including sync. Temporary mounts and copies were removed.

### The production transfer tool

The ordinary NFS mount remains available for browsing. For bulk copies, SSH authenticates the NAS and delivers temporary credentials for a single TLS connection from .5 to .222. The sender and receiver hash each 1 MiB block with SHA-256 and hash the ordered sequence of digests. The tool checks the file list and publishes the staged result without overwriting an existing target. No persistent sender daemon was installed. ZFS synchronous writes remain enabled.

| Same 123 files | Seconds including sync | Sync seconds | MB/s |
|---|---:|---:|---:|
| NFSv4.1, two workers | 164.818 | 0.784 | 187.96 |
| TLS, sequential digest calculation | 120.650 | 0.629 | 256.77 |
| TLS, larger buffer | 120.512 | 0.677 | 257.06 |
| TLS, parallel digest calculation | 115.582 | 0.670 | 268.02 |
| Installed nas-copy in normal mode | **113.454** | **0.707** | **273.05** |

The [final trial](data/copy.csv) delivered 92.81% of single-stream TCP throughput and about 45% more throughput than the synced NFS cp baseline. Full readback passed. Including that optional check brought elapsed time to about 280 seconds. Separate tests checked a single video, modification times and refusal to overwrite.

An earlier observation window recorded one CRC increment on T5810. During the final transfer and validation window, CRC stayed unchanged while rx_missed_errors rose by 459. The full SMB run saw an increase of 4,302. These are interface-wide counters. Their association with the individual transfers remains unresolved.

## 7. Maintenance and future testing

### Checks after a reboot

From ThinkCentre in this directory, run `ssh -T media-nas-01 'sh -s' < scripts/check-nas.sh`. For privileged PCI and log access, review the [read-only script](scripts/check-nas.sh), place it in a trusted NAS directory and run `sudo /bin/sh ./check-nas.sh` there. It reports observations. Its exit code alone is insufficient for acceptance.

| Check | Expected result | If it fails |
|---|---|---|
| Management | .4/24 on eth1, gateway .1 | Check the management cable, DHCP reservation and SSH target |
| `lspci -t` | 14.1-[05] with endpoint 00.0 | Power down and inspect seating and the retaining clip. The Ethernet cable does not control PCI enumeration |
| `ethtool -i eth2` | r8126, 10.017.00-NAPI-RSS, 05:00.0 | Check DSM build, S98 log, module hash and card identity |
| `ethtool eth2` | 2500 Mb/s, Full, link detected | Check both peers. Bypass extensions, then change one cable or switch port at a time |
| IPv4 and rules | .5/24, one rule 8126, route from .5 to .222 via eth2 | Check S99 logs, duplicates, ifcfg and table conflicts |
| `/media-nas-01` | Export from .5, 4096 KiB read-ahead | Check export permissions, client address and automount units |
| Low throughput | Compare TCP, NAS local read, remote discard and synced copy | Compare retries, interface deltas, disk traffic and sync time |

### PCIe and USB availability

```sh
sudo lspci -vv -s 00:14 | grep -E '^00:14|LnkCap:|LnkSta:'
for f in /proc/device-tree/usb_slot@*/usb[23]/usb_port; do
    printf '%s ' "$f"
    tr -d '\000' < "$f"
    echo
done
lsusb -i
ls -1 /sys/bus/usb/devices/
```

This DSM build supports `lsusb -i`. Its `-t` option was unavailable. On 24 December USB slot 1, paths 1-1 / 2-1, was empty. USB slot 2, paths 1-2 / 2-2, had an APC UPS on 1-2. The internal synoboot device used 1-4. The paired paths describe the USB 2 and USB 3 sides of each physical socket. The numbering alone did not establish front or rear placement.

### Watch a transfer

```sh
# DSM. Divide byte deltas by elapsed seconds and 1,000,000 for MB/s.
for i in 1 2 3 4 5; do
    date +%s
    awk '/eth[12]:/ {print $1, "rx", $2, "tx", $10}' /proc/net/dev
    sleep 1
done
ethtool -S eth2 | grep -Ei 'error|drop|miss|crc'
```

```sh
# T5810 network errors, pool I/O and NFS options.
ethtool ens1f0 | grep -E 'Speed:|Duplex:|Link detected:'
ethtool -S ens1f0 | grep -Ei 'rx_missed|crc|drop'
zpool iostat -v array 1 5
nfsstat -m
```

The first `zpool iostat` line includes historical averages. Avoid summing a bridge and its underlying physical interface. For application throughput divide the total source bytes by elapsed time and record whether that interval includes the final sync and any readback.

### Repeat the TCP baseline

The [dual-direction test](scripts/ds920-t5810-tcp-test.sh) runs from ThinkCentre or T5810 and requires Python 3, SSH aliases and trusted host keys. It binds the .5 and .222 addresses. It occupies the link for four trials of about 18 seconds each without creating large files. Schedule it for a quiet period.

```bash
bash scripts/ds920-t5810-tcp-test.sh
```

Alternatively, install an appropriate iperf3 binary on both hosts. Start a one-shot server on T5810 before each trial and run the client on the NAS. The temporary listener used in the historical benchmark was closed afterward.

```bash
# T5810. Start once per trial, bound to the LAN address.
iperf3 -s -1 -B 192.0.2.222 -p 45261
```

```sh
# NAS. Repeat with -P 1, 4 and 8. Add -R for reverse traffic.
iperf3 -c 192.0.2.222 -B 192.0.2.5 -p 45261 -P 1 -O 3 -t 20
```

### What to expect with a 5GBASE-T switch

| Interface | Raw signaling or line rate | One-way budget | Practical interpretation |
|---|---:|---:|---|
| 1GbE | 1 Gbit/s | 125 MB/s | One built-in port |
| 2.5GbE | 2.5 Gbit/s | 312.5 MB/s | Measured TCP payload about 294.21 MB/s |
| PCIe 2.0 ×1 | 5 GT/s | 500 MB/s | 8b/10b encoding, before PCIe packet overhead |
| 5GbE | 5 Gbit/s | 625 MB/s | Requires a peer supporting 5GBASE-T |
| USB 3.0 | 5 Gbit/s signaling | About 500 MB/s | After encoding, before USB protocol overhead. No USB NIC comparison was run |

The NIC supports 8 GT/s ×1. The host root port tops out at 5 GT/s ×1. Both negotiated the host maximum. The endpoint therefore reports `downgraded`. The [RTL8126A driver variables](data/rtl8126.txt) show a configured speed of 5000. Use `ethtool eth2` to determine what the Ethernet PHY actually negotiated. The original choice of PCIe relied on a dedicated slot and demonstrated driver support. USB performance on this NAS remains unmeasured.

1. Keep eth1 online. Confirm explicit 5GBASE-T support on the switch's RJ45 port and at least 5 Gbit/s on the far-side uplink. A 10GbE SFP+ DAC on T5810 cannot directly serve as a 5GBASE-T copper peer.
2. Check supported, advertised and partner-advertised modes with `ethtool eth2`. Rule out any leftover diagnostic speed cap. Verify 5000 Full at both ends before testing TCP in both directions. Track retransmissions, errors and latency under load.
3. Repeat the same file workload. Compare local RAW reads at 316.08 MB/s and estimated local synced writes at 264.18 MB/s with the expected improvement. Even if 5G negotiation works, PCIe and storage constrain the useful rate.

**Aggregation.** Two 1GbE members can provide 2 Gbit/s of aggregate capacity per direction. Two 2.5GbE members could theoretically provide 5 Gbit/s in aggregate. LACP requires compatible interfaces, DSM and switch configuration, and flows distributed across members. A single TCP flow normally stays on one member. Even several flows between two hosts can hash to the same link. SMB Multichannel is a separate mechanism. No bond, second add-in card or SMB Multichannel configuration was tested here.

**Terminology.** Link rate describes the negotiated speed. Bandwidth often describes capacity. Throughput describes measured transfer rate, and goodput describes useful application payload. In hosting plans a figure in TB often denotes a monthly data transfer allowance.

## 8. Evidence and version history

The repository includes twelve hardware photos, a write-speed chart, selected measurements and sanitized scripts. The [manifest](SHA256SUMS) covers these public files. Section 2 links to the upstream driver package and provides checksums. The package and private diagnostic logs are excluded.

The **273.05 MB/s** result was measured with the 18 December version of `nas-copy`. The [source](scripts/nas-copy.py) and [tests](scripts/test_nas_copy.py) here come from 23 December. The executable name selects the interface. The inspection script and sanitized templates have only been checked offline.

Early observations such as an unbound driver or missing IPv4 describe intermediate states. The continuity readings, Ubuntu Live result, panel extension check, cold-start timestamps and some DNS and client operations rely partly on field reports or contemporaneous notes. The original carrier failure, latency spikes and occasional NFS EACCES errors remain unresolved.

### Offline verification

Run from the guide directory. The manifest lists every archived file except itself. The checks cover local links, command syntax, configuration digests, recorded results and local copy-tool tests. They do not connect to the NAS.

```bash
sha256sum -c SHA256SUMS
python3 -B scripts/verify.py
python3 -B scripts/test_nas_copy.py
```

## 9. Command reference

These examples reconstruct the queries and comparisons without the original temporary paths or authentication material. Run each block on the named host. Diagnostic commands and write benchmarks have different effects.

### NAS device mapping

```sh
lspci -nnk
for dev in eth0 eth1 eth2; do
    echo "$dev"
    readlink -f "/sys/class/net/$dev/device"
    ethtool -i "$dev"
    ethtool "$dev" | grep -E 'Speed:|Duplex:|Link detected:'
done
for disk in sata1 sata2 sata3 sata4; do
    readlink -f "/sys/block/$disk/device"
done
for f in /proc/net/r8168/eth*/debug/driver_var /proc/net/r8126/eth*/debug/driver_var; do
    test -r "$f" || continue
    echo "$f"
    grep -E '^(chipset_name|speed|autoneg|advertising)[[:space:]]' "$f"
done
```

Driver-specific proc paths can change. If a glob finds nothing, try `find /proc/net/r8168 /proc/net/r8126 -name driver_var`. Resolve the interface's device symlink to distinguish the two identical built-in PCI IDs.

### NAS link, route and service checks

```sh
cat /sys/class/net/eth2/carrier
cat /sys/class/net/eth2/carrier_changes
ethtool --show-eee eth2
ethtool -S eth2
ip -br -4 addr
ip -4 rule list
ip -4 route show table 8126
ip -4 route get 192.0.2.222 from 192.0.2.5
ip -4 route get 1.1.1.1
netstat -nt | grep -E '192\.0\.2\.(4|5):'
```

A route lookup asks the kernel which path it would choose. To check a real service, open a fresh client connection, match its local address, peer and port, and compare per-interface byte deltas. The original cable diagnostic read `/proc/net/r8126/eth2/test/cdt` while the driver had diagnostics enabled. Accessing that node can trigger a PHY test, so it is excluded from the routine inspection script.

### NAS cache and load checks

```sh
cat /proc/mdstat
cat /sys/block/md2/md/level /sys/block/md2/md/chunk_size
grep -E '^(MemTotal|MemAvailable|Cached|Dirty|Writeback|SwapFree):' /proc/meminfo
grep -E '^pswp(in|out) ' /proc/vmstat
awk '$3 ~ /^(md2|sata[1-4])$/ {print $3,$6*512,$10*512}' /proc/diskstats
for d in sata1 sata2 sata3 sata4; do
    echo "$d"
    cat /sys/block/"$d"/device/scsi_disk/*/cache_type
    sudo hdparm -I "/dev/$d" | grep -i 'write cache'
    sudo smartctl -g wcache "/dev/$d"
done
```

This DSM kernel omits some common queue/write_cache entries. Cross-check SCSI cache type, ATA IDENTIFY and SMART. Queries can wake sleeping disks. Write-back caching alone gives no assurance of power-loss protection. Sample diskstats twice and use the actual elapsed time. Compare available memory, swap deltas and physical reads.

### Reproduce the footage comparison on T5810

The following examples use the actual source directory name. Keep the same shell for the blocks that use `$src`. Verify the mount, destination pool and free space first. Run tests sequentially.

```bash
findmnt -T /media-nas-01/Drive -o SOURCE,TARGET,FSTYPE,OPTIONS
zpool status -x array
zfs get recordsize,sync,compression,available array
src='/media-nas-01/Drive/00_Footage/02_Videos/example-shoot/RAW'
```

**Read the complete directory and discard output.** For a local NAS comparison, set `src` to the corresponding directory under `/volume1/homes/mediauser/Drive/` and run the Python block there. This simplified reader uses 128 KiB requests, checks file sizes and modification times, and exits on error. Compare mountstats or md2 read deltas to identify cache hits. It does not hash every file.

```bash
python3 - "$src" <<'PY'
import os, stat, sys, time
from pathlib import Path
base = Path(sys.argv[1])
if not base.is_dir():
    raise SystemExit("source missing")
def fail(error):
    raise error
paths = []
for root, dirs, files in os.walk(base, onerror=fail):
    for name in files:
        p = Path(root) / name
        if not stat.S_ISREG(p.lstat().st_mode):
            raise SystemExit("unexpected file type")
        paths.append(p)
paths.sort()
if not paths:
    raise SystemExit("empty source")
buf = bytearray(128 * 1024)
total = 0
start = time.monotonic()
with open('/dev/null', 'wb', buffering=0) as sink:
    for p in paths:
        with p.open('rb', buffering=0) as f:
            s = os.fstat(f.fileno())
            os.posix_fadvise(f.fileno(), 0, 0, os.POSIX_FADV_DONTNEED)
            count = 0
            while True:
                n = f.readinto(buf)
                if not n:
                    break
                sink.write(memoryview(buf)[:n])
                count += n
            if count != s.st_size or p.stat().st_mtime_ns != s.st_mtime_ns:
                raise SystemExit("source changed")
            total += count
seconds = time.monotonic() - start
print(len(paths), total, seconds, total / seconds / 1e6, "MB/s")
PY
```

**Copy to the array.** The next block creates a real, retained copy of approximately 31 GB. Run it only on T5810 with the original `/media-nas-01` source, an idle source directory and enough space. It checks the mount sources and uses a fresh destination. It reports both the cp rate and the rate including pool sync. The full historical procedure also inspected NFS retries and sampled content.

```bash
(
  set -eu
  test -d "$src"
  test "$(findmnt -rn -M /array -o SOURCE)" = array
  test "$(findmnt -rn -T "$src" -o SOURCE)" = 192.0.2.5:/volume1/homes/mediauser
  dst=$(mktemp -d /array/nas-cp-bench.XXXXXXXX)
  echo "$dst"
  python3 - "$src" "$dst" <<'PY'
import subprocess, sys, time
from pathlib import Path
src, dst = map(Path,sys.argv[1:])
def size(path):
    return int(subprocess.check_output(['du','-sb',str(path)]).split()[0])
print('Source apparent size including directories',size(src))
start = time.monotonic()
subprocess.run(['cp','-R','--reflink=never','--sparse=never','--',str(src),str(dst)],check=True)
copied = time.monotonic()
subprocess.run(['zpool','sync','array'],check=True)
end = time.monotonic()
n = sum(f.stat().st_size for f in (dst/src.name).rglob('*') if f.is_file())
print(n, 'bytes', n/1e6/(copied-start), 'MB/s cp', n/1e6/(end-start), 'MB/s with sync')
PY
)
```

For one large file, set `file` to an authorized path and run `time dd if="$file" of=/dev/null bs=1048576`. The temporary WGBS export used in the original tests has been removed.
