# 07 · 快速检查和复测

[目录](README.zh-CN.md) · [驱动与回退](03-deployment.md) · [证据目录](08-evidence.md)

## 先做只读检查

在 ThinkCentre 从本目录运行 `ssh -T media-nas-01 'sh -s' < scripts/check-nas.sh`。普通用户看不到某些日志和链路能力时，把[脚本](scripts/check-nas.sh)放到 NAS 可信目录，登录后运行 `sudo /bin/sh ./check-nas.sh`。脚本按顺序显示信息，不负责修复。它的退出码不能替代下表的核对。

| 观察 | 正常结果 | 异常时先查什么 |
|---|---|---|
| 原装口与路由 | .4/24 经 eth1，网关 .1 | 确认原管理线、路由租约和 SSH 目的地址 |
| `lspci -t` | 14.1-[05] 下有 00.0 | 缺失时正常关机断电，核对槽位、卡扣和接触。网线不会影响枚举 |
| `ethtool -i eth2` | r8126、10.017.00-NAPI-RSS、05:00.0 | 查 DSM 版本、S98 日志、模块哈希、是否改槽或换卡 |
| `ethtool eth2` | 2500Mb/s、Full、Link detected yes | 先看两端协商和交换机端口，逐段去掉延长线，用已知好的网线和对端对照 |
| `ip -4 addr`、rule、table 8126 | .5/24 且一条 8126 规则，.5 到 .222 经 eth2 | 查 S99 日志、重复 IP、改过的 ifcfg、表号冲突 |
| `/media-nas-01` | 源 .5，挂载时 4096 KiB 预读 | 从 T5810 查导出、客户端 IP、自动挂载单元和权限 |
| 速度偏慢 | 先看 TCP，再看同一份文件本地、网络丢弃和落盘 | 对照重传、接口增量、NAS 磁盘和 ZFS 同步等待 |

### 只看 00:14 和 USB 空闲情况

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

本机 DSM 的 lsusb 支持 -i，未支持 -t。12 月 24 日 usb_slot@1 的 1-1 / 2-1 空闲，usb_slot@2 的 1-2 / 2-2 中 1-2 接 APC UPS。1-4 是内部 synoboot。两个总线号对应同一插口的 USB 2 和 USB 3 路径，不能据此数成四个物理端口，也没有按编号推定前后位置。

### 传输期间观察

```sh
# DSM，比较间隔内 RX/TX 字节差，除以实际间隔和 1,000,000 得 MB/s
for i in 1 2 3 4 5; do
    date +%s
    awk '/eth[12]:/ {print $1, "rx", $2, "tx", $10}' /proc/net/dev
    sleep 1
done
ethtool -S eth2 | grep -Ei 'error|drop|miss|crc'
```

```sh
# T5810，分别检查网络错误、磁盘池和 NFS
ethtool ens1f0 | grep -E 'Speed:|Duplex:|Link detected:'
ethtool -S ens1f0 | grep -Ei 'rx_missed|crc|drop'
zpool iostat -v array 1 5
nfsstat -m
```

zpool iostat 首行包含历史平均。物理口计数含其他服务，BRIDGE 与底层接口不要相加。看拷贝实际平均速度要用源字节数除以总用时，另记是否含刷盘。

## 纯网络复测

当前已有脚本从 ThinkCentre 或 T5810 发起，依赖双方 Python 3 和已信任的 SSH 别名。会占满网络约四轮各 18 秒，不读写大文件。空闲时从本目录执行。

```bash
bash scripts/ds920-t5810-tcp-test.sh
```

[脚本](scripts/ds920-t5810-tcp-test.sh)绑定 .5 和 .222，确认不是本机环回。另一种做法是在两端具备 iperf3 后，T5810 先启动一次性服务，NAS 再发起测试。每轮重启一次性服务。历史端口 45261 已关闭。

```bash
# T5810，每轮一次，仅绑定 LAN
iperf3 -s -1 -B 192.0.2.222 -p 45261
```
```sh
# NAS，-P 分别设置为 1、4、8。加 -R 可另测反向
iperf3 -c 192.0.2.222 -B 192.0.2.5 -p 45261 -P 1 -O 3 -t 20
```

## 如果以后接到 5G 交换机

| 接口 | 名义速率 | 单向换算 | 解释 |
|---|---:|---:|---|
| 1GbE | 1 Gbit/s | 125 MB/s | 原装单口 |
| 2.5GbE | 2.5 Gbit/s | 312.5 MB/s | 本次单流 TCP 接收约 294.21 MB/s |
| PCIe 2.0 ×1 | 5 GT/s | 500 MB/s | 5 × 8/10 ÷ 8 GB/s，仍有 PCIe 包开销 |
| 5GbE | 5 Gbit/s | 625 MB/s | 只能用支持 5G 的实际对端验证协商 |
| USB 3.0 | 5 Gbit/s 信号速率 | 8b/10b 后约 500 MB/s | 还要扣 USB 协议开销，没做 USB 网卡对比 |

`LnkCap` 为能力，`LnkSta` 为当前链路。网卡最高 8 GT/s ×1，主机只支持 5 GT/s ×1。两端协商 5 GT/s ×1 已到主机上限，卡端 downgraded 正常。[驱动变量](data/rtl8126.txt)中 RTL8126A 的 speed=5000 只是配置值，实际以 `ethtool eth2` 为准。USB 也能做多千兆，是否更快取决于控制器、共享负载和驱动。本机选 PCIe 的依据是有独立槽位和已验证的驱动与速度。

1. 保持 eth1 管理线。确认交换机该 RJ45 口明确支持 5GBASE-T，另一侧链路至少 5G，协商开启。T5810 的 10G SFP+ DAC 不能直接当作 5G RJ45 对端。
2. 核对 `ethtool eth2` 的本端支持、通告和对端通告，避免停在以前的限速诊断状态。两端显示 5000 Full 后再运行上面的正反向测试，记录重传与错误增量。
3. 比较本机 RAW 316.08 MB/s 和含刷盘约 264.18 MB/s，再决定是否值得换交换机。即使网口协商 5G，PCIe 也限制可用带宽。没有 5G 对端时无法测出该卡的 5GbE 实际峰值。

**多个口怎么用。** 两个千兆做 LACP 的单向总容量理论 2 Gbit/s，两张 2.5G 理论合计 5 Gbit/s。要有兼容网卡、DSM 和交换机配置，且多条流经哈希分配到不同成员。单条 TCP 通常仍限于一个成员，同一对主机开多流也可能落到同一口。SMB Multichannel 是另一种多连接机制。本机没有配置聚合、第二张卡或 SMB 多通道。

**单位速记。** 链路速率可写 link rate，链路容量可写 bandwidth，实际吞吐写 throughput，应用有效载荷可写 goodput。MB/s 乘 8 得 Mbit/s。VPS 套餐按 TB 标出的 bandwidth 通常指周期内可传输的流量额度，例如 monthly data transfer allowance。
