# 03 · 让驱动和地址在开机后自己回来

[目录](README.zh-CN.md) · [客户端与挂载](04-clients.md) · [只读巡检](07-runbook.md)

第一次成功只持续到系统重启。碰到了两个不同的问题。手动 `insmod` 在下次启动后消失。后来即使解决了驱动加载，DSM 也会在网卡出现前清掉 `ifcfg-eth2`。最终把恢复顺序写进两个启动脚本。

## 现场基线

| 项目 | 实际值 |
|---|---|
| DSM | 7.4.1 build 90080 Update 2，内核 4.4.302+，geminilake |
| 原管理网口 | eth1，R2S DHCP 保留 192.0.2.4/24，默认网关 192.0.2.1 |
| 高速口 | eth2，0000:05:00.0，10ec:8126，静态 192.0.2.5/24 |
| 地址规划 | 当时 DHCP 池 .100–.249，.5 无租约、保留或重复地址应答 |
| 驱动 | 第三方 r8126 10.017.00-NAPI-RSS，未安装整个 SPK |
| LAN 专用表 | 优先级和表号均为 8126，只处理源 .5、目的 192.0.2.0/24 |

## 第一阶段，恢复驱动

DSM 的 `pkg-rclocal.service` 通过 `/usr/syno/lib/systemd/scripts/pkg-rclocal.sh` 调用 `/usr/local/etc/rc.d/*.sh start`。该启动器忽略脚本退出值，因此要核对本轮 boot ID、日志和真实接口状态。

| 存档 | NAS 绝对路径 | 身份与权限 |
|---|---|---|
| [校验值](data/driver.sha256)中第二行对应的 r8126.ko | `/usr/local/lib/lab-nas-r8126/r8126.ko` | root，0600，父目录 0700 |
| [S98 源文件](scripts/ds920-r8126-boot.sh) | `/usr/local/etc/rc.d/S98lab-nas-r8126.sh` | root，0700 |
| [S99 源文件](scripts/ds920-r8126-ipv4.sh) | `/usr/local/etc/rc.d/S99r8126-ipv4.sh` | root 专用，恢复时用 0700 |

S98 先加锁，再检查平台、内核、DSM 主次版本和 build、PCI ID 以及模块 SHA-256。有其他驱动占用便退出。确认加载版本后等待 eth2 出现，核对 MAC 再置 UP。允许没插线时启动。12 月 13 日 21:54:30 重启日志记录 `OK loaded r8126 0000:05:00.0 eth2 up`，2500 Full，T5810 Ping 30/30，平均 0.179 ms，原管理口和阵列正常。此时尚未为 eth2 分配 IPv4。

## 第二阶段，同网段双口

`synonet --manual` 单独配地址后，从 .5 发回客户端的数据曾经走 eth1。目的网段相同，默认的选路不能保证回包走新卡。S99 在 S98 之后运行，复核设备、驱动和 MAC，仅在必要时恢复地址。已有配置若不一致就退出，有载波时先用 ARP 探测冲突。它还检查规则和表号是否被占用，重复启动不会重复加规则。

以下显示**预期状态**，由脚本维护，日常无需手工叠加。

```text
eth1  192.0.2.4/24
eth2  192.0.2.5/24
default via 192.0.2.1 dev eth1 src 192.0.2.4
8126: from 192.0.2.5 to 192.0.2.0/24 lookup 8126
192.0.2.0/24 dev eth2 scope link src 192.0.2.5    (table 8126)
```

```sh
ip -4 rule show
ip -4 route show table 8126
ip -4 route get 192.0.2.222 from 192.0.2.5
ip -4 route get 192.0.2.222 from 192.0.2.4
ip -4 route show default
```

分别期待 eth2、eth1 和默认 eth1。规则要求源地址为 .5，NAS 主动发起连接时若未绑定源地址仍需检查实际路由。

**流量验证。** ThinkCentre 分别向两个 IP 用 SSH 来回传输各 8 MiB，两地址都 Ping 10/10、SSH 主机密钥匹配、TCP 445 可达。下表为接口计数器增量，含协议开销和背景流量，单位 B。

| 目标 | eth1 RX / TX | eth2 RX / TX |
|---|---:|---:|
| .4 | 8,818,289 / 8,477,003 | 229 / 197 |
| .5 | 0 / 0 | 8,728,226 / 8,848,200 |

**独立关机再开机验证。** 23:07:24 DSM 清理网口配置 → 23:07:53 S98 加载驱动 → 23:08:06 S99 恢复 .5/24 和专用路由。未手工重载。两地址可用，.5 协商 2500 Full、Ping 10/10、SSH 和 SMB 445 通过。12 月 24 日再次核对在机模块哈希与原提取文件相同。

## 故障恢复顺序

以下仅用于同一机器恢复遗失的文件。先从 .4 登录，备份当前状态。更换硬件或 DSM 后先核实兼容性。脚本保留了测试时的 PCI 位置，MAC 和网段已改为示例值。请先按实机修改，升级 DSM 小版本后也应复核。不要删除版本保护强行加载。

1. 先核对 [公开版文件校验和](SHA256SUMS)，再按本机情况修改两个脚本。用 [02](02-link.md) 的步骤提取并核对驱动。在可信、root 独占的暂存目录放入 r8126.ko、修改后的两个脚本和 driver.sha256。核对 `ip link`、空闲地址、规则和路由表。确认没有其他人在使用 .5。
2. 在 NAS 的 root shell 进入暂存目录，按需恢复。以下为重建示例，防止覆盖已有文件。历史安装分两阶段完成。不要在业务中途重复部署。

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

3. 确认驱动、链路、网络规划都匹配，管理地址仍可用后再恢复 S99。若 S98 报错，先移出有问题的启动文件，停止后续步骤。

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

4. 使用 [巡检脚本](scripts/check-nas.sh) 比较部署前后状态。安排维护窗口正常重启，再核对 boot ID、两段日志、路由与实际传输。示例未在生产环境重放。

## 回退

先停止到 .5 的拷贝，在 T5810 退出挂载目录，按 [客户端章节](04-clients.md) 解除使用。内网 DNS 和 T5810 SSH 先切回 .4 并验证。始终从 .4 管理。

- **仅撤销 .5**。移出 `S99r8126-ipv4.sh`，保存当前 ifcfg。修改前的备份路径示例为 `/root/eth2-backup-example`。核对备份存在及内容，按原状恢复 ifcfg-eth2。只在路由仍与上方完全一致时删除本次新增项，保留 S98。
- **停用驱动自启**。完成上一步后再把 S98 移出启动目录。脚本的 stop 分支不会卸载驱动。正常关机或重启后生效，不在线强制卸载，断电后才能拆卡。

```sh
# 以下为分步回退命令，逐行核对。先备份，再从 .4 的 root 会话操作。
mv -n /usr/local/etc/rc.d/S99r8126-ipv4.sh /usr/local/lib/lab-nas-r8126/disabled-ipv4
# 确认原脚本确实已移出，以下只删除此前匹配的三项
ip -4 rule del pref 8126 from 192.0.2.5/32 to 192.0.2.0/24 lookup 8126
ip -4 route del 192.0.2.0/24 dev eth2 scope link src 192.0.2.5 table 8126
ip -4 addr del 192.0.2.5/24 dev eth2
# 仅完全停用新卡时执行下一行
mv -n /usr/local/etc/rc.d/S98lab-nas-r8126.sh /usr/local/lib/lab-nas-r8126/disabled-hook
```
