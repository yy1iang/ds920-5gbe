# 01 · 为什么保留原装子板

[返回目录](README.zh-CN.md) · [下一步，驱动和排障](02-link.md)

## 从最初的 2.5G 方案开始

目标是让照片、视频和大文件通过局域网更快地传到 T5810，同时保留 DSM 管理入口。12 月 9 日记录的试验材料如下。价格含该条目已记运费，后续候选卡截图价格不计入这张表。

| 初始材料 | 金额（元） | 当初的用法 |
|---|---:|---|
| RTL8125BG 单口 2.5G，PCIe 2.1 ×1 卡 | 45.90 | 替换原有 NVMe 子板 |
| PCIe 3.0 ×1 公母延长线，10 cm，180° | 32.00 | 抬高卡体，避开邻近 USB 线 |
| CAT6 面板式 RJ45 延长线，30 cm | 8.53 | 将插座引到机箱后部 |
| 合计 | **86.43** | 试验材料费用，未统计最终改装总成本 |

### 查询主板究竟引出了几条 PCIe

12 月 11 日普通 SSH 能读到桥和设备树，`lspci -vv` 返回 `Capabilities: <access denied>`。当时可以确定槽号与总线，但速率和宽度还要靠管理员输出。见 [第一次查询和 stdout](data/topology.json)。在 DSM 上执行以下只读命令。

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

```text
/proc/device-tree/nvme_slot@1/pcie_root  00:14.1
/proc/device-tree/nvme_slot@2/pcie_root  00:14.0
```

| 根端口 | 下游总线 | LnkCap | 两槽空闲时 LnkSta | 安装后 LnkSta |
|---|---|---|---|---|
| 00:14.0，Port #1 | 04，槽 2 | 5 GT/s ×1 | 2.5 GT/s，×0 | ×0，无端点 |
| 00:14.1，Port #2 | 05，槽 1 | 5 GT/s ×1 | 2.5 GT/s，×0 | 5 GT/s ×1，05:00.0 |

`Width x0` 和 `DLActive-` 表示没有建立有效链路。空槽显示的 2.5 GT/s 不能拿来算带宽。`Slot #0/#1` 和桥的 Port 编号都不能直接当作机壳槽号。两条独立 ×1 各有自己的根端口，单卡只能用所在的那条。普通被动一分二板无法把这两条通道合并给一张卡。

## 机械外形的陷阱

原装蓝板为 **DS_M2_BP V1.1，P/N 08-04DM2BPC1**。正面标了 SLOT1/J2 和 SLOT2/J1。U1 丝印可读作 9DB403DGLF，符合参考时钟缓冲器的用途。两路 PCIe 的判断依据是设备树和桥拓扑，单看芯片无法确认。

| [原装子板正面](images/backplane-front.jpg) | [原装子板背面](images/backplane-back.jpg) |
|---|---|
| <img src="images/backplane-front.jpg" width="320" alt="原装双 M.2 子板及 U1"> | <img src="images/backplane-back.jpg" width="320" alt="背面短段整片金手指"> |

[主板插座与 USB 线](images/socket.jpg) · [插座触点近照](images/socket-detail.jpg)

下图左侧蓝色为原装子板，右侧黑色为标准延长线。缺口对得上，但蓝板短段可见连续铜面，黑板同一位置有独立触点。标准 ×1 对应位置还承载高速差分信号。即使标准 ×4 槽能接 ×1 网卡，也无法据此推断这只定制插座能安全供电。

<img src="images/riser.jpg" width="390" alt="蓝板左，标准 PCIe 延长线右，比较短段触点">

### 通断测试原始观察

[打开逐针示意图](pinout.html) · [当时查阅的标准针脚表](https://en.wikipedia.org/wiki/PCI_Express#Pinout)。上半为标准接口，下半为子板实测与推测。

断电并拆下子板。德力西 DEM11 黑笔接 COM，红笔接 VΩ，选蜂鸣档。表笔短接响、分开 OL。下表的上排、下排沿用当时观察方向，与标准 PCIe A/B 面没有校准对应关系。

| 当时的测点 | 观察 | 能确认的范围 |
|---|---|---|
| 测点 1，背面同一整片金色区两端 | 蜂鸣，其余最初三点报 OL | 同一铜面内部导通 |
| 背面整片铜区到 U1 | 5 脚响，显示 0，4 脚 OL | 背面与 5 脚低阻相连 |
| 翻到有 M.2 槽的正面，短段到 U1 | 4 脚响，5 脚 OL | 换面后接到另一网络 |
| 主板短段上排 1 对下排 2～7 | 重新确认蜂鸣档，全部 OL | 此前“1.6 几”档位不清，弃用 |

按 U1 脚位推测两面分别接供电和地。万用表通断没有测出实际电压、每个触点的功能或允许电流。故未将普通 riser 直插主板通电，也没有绘制未经验证的改线表。仅凭外观、蜂鸣或 `PowerLimit 10W` 都不足以确认兼容。

### 当时查过的改装案例

- [NASCompares 的 DS920+ 内部插槽讨论](https://ask.nascompares.com/showthread.php?pid=17538&tid=10936)提出了相同问题。后续 DS1520+ 成功案例用 M.2 转接，机型和路径都有差异。
- [DS920 万兆改装记录](https://post.smzdm.com/p/azz534o5/)与 [Reddit 的 DS920+ 讨论](https://www.reddit.com/r/synology/comments/1gtsgue/10gbe_nic_on_ds920/)提供了 M.2 引出方向的参考。

这是当时检索的线索。未找到同板号拆掉子板后用通用延长线直连且有完整验证的记录。

## 选卡与安装

M.2 是机械规格，Key 表示缺口，PCIe 是总线，NVMe 是存储协议。这里网卡直接充当 PCIe 端点。B+M 卡多一个 B 缺口，M 缺口仍可对齐 M-Key 槽。选购时还要核实 PCIe 通道、板长、固定孔、卡扣高度和排线方向。

| 候选方案 | 决定 |
|---|---|
| 双 M-Key、M+E 或双 NGFF 板 | 已有两槽，用一个就够，无需再分叉 |
| MS81G A+E 2230、Mini PCI-E | 接口不匹配，排除 |
| M-Key 转标准 PCIe 再接现有 RTL8125BG | 取决于转接方向、供电和空间，尤其要核对 12 V。未实施 |
| RTL8125BG 带线套件及 B+M 商品标注 | ¥65，符合原始 2.5G 目标，备选 |
| RTL8126 方案图及 B+M 单电口版本 | ¥95 截图价，选定。确认有 DSM 候选驱动后实施 |

## 后面板开孔与内部走线

**1. 选位置。** 从机箱背面看，原装双千兆口在左下方，蓝色 USB 口在右下方。新增网口选在**蓝色 USB 口左侧、风扇下方**的空白区域。下图是改造前的后面板，点击各张照片可查看原图。

[<img src="images/rear-before.png" width="560" alt="改造前的 DS920+ 后面板，原装双网口和蓝色 USB 口之间有一段空白">](images/rear-before.png)

**2. 拆下后面板，对照内外两面定位。** 正常关机、拔掉电源后取下后面板。从内侧把面板式 RJ45 插座放到预定位置，确认安装耳、插座尾部和线缆能避开加强筋与 USB 接头。用手上的插座标出矩形开口和两侧螺丝孔中心。照片没有比例尺，开孔尺寸和孔距要以实物为准。

| 内侧 · 核对加强筋位置 | 外侧 · 沿矩形轮廓切割 |
|---|---|
| [<img src="images/rear-ribs.png" width="350" alt="拆下的 ABS 后面板内侧，USB 开口旁有网格状加强筋">](images/rear-ribs.png) | [<img src="images/rear-cutout.png" width="350" alt="USB 开口旁已切出四条边，中间的塑料片尚未取下">](images/rear-cutout.png) |

**3. 修边、试装并固定插座。** 在拆下的面板上沿标线内侧切割，取下中间的塑料片，逐步锉平毛边。试插网线，确认水晶头能扣紧、按下卡扣后能拔出。左图能看到插座两侧各有一颗固定螺丝。装回机箱前清理塑料碎屑。

| 面板网口与两侧固定螺丝 | 原装 M.2 子板与机内走线 |
|---|---|
| [<img src="images/rear-jack.png" width="350" alt="新增 RJ45 插座位于 USB 开口左侧，两侧用螺丝固定">](images/rear-jack.png) | [<img src="images/internal-routing.png" width="350" alt="蓝色子板右侧槽 1 装入 RTL8126，白色排线连接网口小板，黑色延长线从小板引出">](images/internal-routing.png) |

**4. 接好排线和网口延长线。** 看右图，原装蓝色子板右侧的 **SLOT1** 装着绿色 RTL8126，左侧 **SLOT2** 仍空闲。白色排线把网卡接到旁边的绿色 RJ45 小板，黑色网口延长线插进小板上的插座，绕向后面板。图中左上角的小插座是 USB。

检查 M.2 尾部固定扣、排线方向、插入深度和两端锁扣，确认小板与金属机架之间有绝缘。线缆转弯处留出余量，合壳时确认机壳边缘不会夹线，线缆也碰不到风扇。

**5. 装回机壳，接入两条网线。** 黑线接原装 LAN 2（`eth1`）保留管理通道，蓝线从新增网口（`eth2`）接入 2.5G 交换机。开机后按[驱动与链路检查](02-link.md)确认实际协商速率。

| 完工后的后面板 | 管理口和数据口同时接入 |
|---|---|
| [<img src="images/rear-finished.png" width="350" alt="新增的金属 RJ45 插座位于蓝色 USB 口左侧，左下方保留原装双千兆口">](images/rear-finished.png) | [<img src="images/rear-connected.png" width="350" alt="黑线接原装 LAN 2 管理口，蓝线接新增数据口">](images/rear-connected.png) |

## 装好后的 19 个 PCI 功能

详见 [设备与驱动枚举](data/pci.txt) 和 [实际链路](data/links.txt)。`00:14.1` 分别表示总线 00、设备 14、功能 1，均用十六进制。

| 地址 | 设备或去向 |
|---|---|
| 00:00.0、00:02.0、00:0f.0 | J4125 主桥、核显 i915、管理引擎通信接口 |
| 00:12.0 | Intel AHCI → sata1、sata2 |
| 00:13.0 → 01:00.0 | 5 GT/s ×2 → Marvell 88SE9235 → sata3、sata4 |
| 00:13.2 → 02:00.0 | 2.5 GT/s ×1 → eth1，原管理口 |
| 00:13.3 → 03:00.0 | 2.5 GT/s ×1 → eth0，备用 |
| 00:14.0、00:14.1 → 05:00.0 | 两个根端口，仅后者接卡 |
| 00:15.0、00:16.0 | xHCI USB、LPSS I²C |
| 00:18.0、00:18.2 | LPSS UART 串口 |
| 00:1f.0、00:1f.1 | LPC/ISA 桥、i801 SMBus |

两个板载口均为 `10ec:8168 rev 15`，驱动报告 RTL8168H/8111H，`r8168 8.045.12-NAPI`。未拆芯片核对具体丝印。板载口端点最高 2.5 GT/s，桥上显示 downgraded 符合预期。
