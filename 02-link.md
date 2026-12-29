# 02 · 从 PCI 枚举到 2.5G 链路

[目录](README.zh-CN.md) · [开机自动恢复](03-deployment.md)

## 12 月 11 日，决定用哪一个驱动

目标为 DS920+，平台 `geminilake`，DSM 7.4.1-90080 Update 2，Linux `4.4.302+`，x86-64。选卡当天 SSH 曾返回 `No route to host`。那时只能离线匹配模块，12 月 13 日重新读到目标版本后才做加载。

- 使用 [RROrg/syno-driver 26.8.1](https://github.com/RROrg/syno-driver/releases/tag/26.8.1) 的 [syno-network_noarch-dsm7_1.0-12.spk](https://github.com/RROrg/syno-driver/releases/download/26.8.1/syno-network_noarch-dsm7_1.0-12.spk)。属于第三方预编译模块，未自行交叉编译。
- 检查过发布资产 SHA-256、`INFO` 中 package.tgz 校验值，以及[同标签单独模块](https://github.com/RROrg/syno-driver/blob/26.8.1/src/spk/syno-network/src/modules/geminilake-7.4-4.4.302/r8126.ko)与包内模块的字节一致性。校验和只证明文件一致。
- 套件脚本涉及多种网络驱动、强制卸载和系统规则。为保留原管理网口，只提取 `r8126.ko`。已有正确平台的成品，重打 SPK 也不会重新编译驱动。如果将来出现 ABI 或内核符号不匹配，需重新找匹配的模块或该版 DSM 的内核源码、配置及工具链。

### 离线复核（Linux 工作站）

请从上方链接下载 SPK，保存到仓库根目录。在该目录执行以下命令，将模块提取到临时目录。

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

```text
version:  10.017.00-NAPI-RSS
alias:    pci:v000010ECd00008126sv*sd*bc*sc*i*
depends:
vermagic: 4.4.302+ SMP mod_unload
```

这是与本卡有关的摘录。`alias` 匹配 `10ec:8126`。DSM 7.4.1 在包内按 7.4 选目录。完整哈希见 [driver.sha256](data/driver.sha256)。

## 12 月 13 日，管理口先上线

DS920+ 内部有 synoboot 引导设备，完整 DSM 环境依赖内置盘的系统分区。无盘上电或外接 USB 移动硬盘不能复现这里的 DSM、SSH、驱动和存储池环境。保留原有成员盘，先用原装 eth1 从 `192.0.2.4` 登录。只接新口时曾失联，路由器里的 `.155` 也是后续 Ubuntu Live 留下的旧租约，不能用来判断 DSM 已联网。

```sh
cat /proc/sys/kernel/syno_hw_version
get_key_value /etc/synoinfo.conf platform_name
cat /etc.defaults/VERSION
uname -rm
lspci -nnk -s 05:00.0
ip -br link
ip -4 route show default
```

先看到 `05:00.0 Class [0200]: Device [10ec:8126] (rev 01)`。PCIe 能枚举，但尚无驱动接管。将 [临时加载脚本](scripts/ds920-r8126-load-test.sh)和已核对的 `r8126.ko` 放在 NAS 同一私有目录，核对版本及脚本后在该目录操作。以下是首次装机用法，平时检查无需执行。

```sh
sudo /bin/sh ./ds920-r8126-load-test.sh
lspci -nnk -s 05:00.0
ethtool -i eth2
ethtool eth2
ip -s link show dev eth2
sudo dmesg | grep -Ei 'r8126|eth2'
```

脚本检查机型、平台、内核、DSM 主次版本、设备 ID 和文件摘要，按 PCI 路径发现接口再启用它。首次加载内核报告未签名模块及 taint，随后驱动成功绑定。保留原装 `r8168`，未配新地址和开机任务。

```text
Kernel driver in use: r8126
driver: r8126
version: 10.017.00-NAPI-RSS
bus-info: 0000:05:00.0
Speed: Unknown!
Link detected: no
```

## 排障日志

| 顺序 | 实际做了什么 | 结果与决定 |
|---|---|---|
| 1 | 升起接口、查 PHY、等待自动协商，比较交换机灯和 T5810 | eth2 有 UP、无 LOWER_UP，T5810 自己的 10G 链路正常。灯的观察曾有变化，改以双方链路信息为准 |
| 2 | 换网线、换另一只 2.5G 电口、重新协商 | 仍无载波。IP、网关和 DNS 在这个阶段都无法恢复物理链路 |
| 3 | 第一版只传 advertise 掩码 | 目标千兆阶段仍通告 2.5G，该轮作废。无链路时驱动可能合并旧通告，配置值 5000 也不代表已连上 5G |
| 4 | 显式传 speed、duplex 和掩码，保持自动协商，再读回实际设置 | 最高 2.5G 和最高 1G 两轮都无载波。重启后先重新加载临时模块再测 |
| 5 | 两次接交换机，另两次拔掉远端，查四对线 | 1–2、3–6、4–5、7–8 都显示 `short 2m`，远端状态改变也没变。检查方向包括 FPC 朝向、插入深度、锁扣、RJ45 小板和诊断误报 |
| 6 | 把同一张卡放到另一台机器，跨系统试验 | Ubuntu Live 正常通信。返回 NAS 再测，避免凭一次诊断报废硬件 |
| 7 | 回 NAS 后保留管理接入，后台记录，单线在 NAS 端临时换口 | eth2 实际连上千兆，恢复原线后管理地址可用 |
| 8 | 单独测面板延长线，再把新增口接到多速率交换机 | 延长线千兆对照通过，新增口随后协商 2500 Full 并通过双向测试 |

[重新协商脚本](scripts/ds920-r8126-renegotiate.sh) · [修正后的限速诊断](scripts/ds920-r8126-speed-test.sh) · [重启后复查包装脚本](scripts/ds920-r8126-recheck.sh)。包装脚本当时使用同目录的 `load-and-link.sh` 和 `speed-test-v2.sh`，分别对应本目录的 load-test 和 speed-test 文件，内部有固定校验和。诊断脚本会改变 eth2 通告并可能中断连接，结束时可能只通告到 2.5G。仅用于复盘，不能拿它做 5G 验收或开机脚本。`0x802f` 和 `0x2f` 是这版驱动在旧内核下用过的值。

## 交叉验证，逐步缩小问题范围

1. **ThinkCentre。** 唯一 M.2 被系统盘占用，选用 Ubuntu 26.04.1 LTS Live USB。首次写到 62.1% 超时掉盘，原 PVE 内容已部分覆盖。前面板重新识别后复核序列号、容量和新设备号，续写到 100%，全盘镜像范围回读 SHA-256 通过，核对 UEFI 分区和驱动固件。正常停止业务、关机断电，暂时取下系统 NVMe 装网卡，F12 从 U 盘选 Try Ubuntu。用户在另一设备反馈千兆全双工，经该口 SSH 成功，Ping 无丢包，收发错误 0。现场是千兆对端。
2. **NAS 单线试验。** 临时驱动重载后，交换机端不动，后台轮询 `ethtool eth2`。网线从 eth1 移到新口约 40 秒再移回。记录中 `1000Mb/s Full`、收 375 包、发 21 包、错误 0。最初无法协商的单一根因仍不明。
3. **延长线隔离。** 在原装千兆口串接延长线。ThinkCentre → NAS 838.8 Mbit/s，反向 941.1 Mbit/s，合计 1 GiB 校验通过。Ping 100 次无丢包，平均 1.073 ms，无新增 CRC、重传和掉线。这一项只证明当时的千兆工况。
4. **双机 2.5G。** T5810 原千兆断开后，通过 `.222` 登录，确认 Intel 82599ES SFP+ 的 ens1f0 以 10G 全双工连接。NAS 的 eth1 仍接千兆，eth2 单独接同一多速率交换机。此时还没配 `.5`，用 IPv6 链路本地地址走 eth2，MTU 1500，每方向先做 64 MiB CRC32，再顺序测 3 GiB 单 TCP 流。

| 方向 | 第一轮 Mbit/s | 第二轮 Mbit/s |
|---|---:|---:|
| NAS → T5810 | 2320.72 | 2321.15 |
| T5810 → NAS | 2320.06 | 2321.11 |

协商为 2500 Mb/s 全双工，空载平均 0.417 ms。两方向分时测试，未对整个 3 GiB 做 CRC。T5810 发往 NAS 的两轮分别有 83 和 99 次 TCP 重传，第二轮另见 rx_mac_missed 增 6。到这一步才开始处理重启持久化。

### 跑满带宽时的延迟异常

第一轮满包 Ping 收到 150/150，但最慢 6579.872 ms。第二轮 NAS 发送时，短窗口结束只收到 1/48。反向 48/48。为区分丢包与延迟，随后在两个独立连接上各发 2 GiB，延长观察窗口，并在各自连接上对照应用限速。

| 对照 | 第一次峰值 | 第二次峰值 |
|---|---:|---:|
| NAS 不限速发送 | 1.457 ms | 7303.178 ms |
| 应用临时限制 2.1 Gbit/s | 0.996 ms | 1.030 ms |

四次延长观察均收到 53/53，其中一次有回复集中抵达。短窗口来不及收到的包不能全部认定永久丢失。异常根因未查明，未留下全局限速。今后需要边拷贝边交互时，应同时测延迟和吞吐。第一次延迟对照 · 第二次
