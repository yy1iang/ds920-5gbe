# 05 · 把存储、缓存与网络分开测

[目录](README.zh-CN.md) · [网络与端到端对照](06-transfer.md)

NAS 是四块 4 TB Seagate IronWolf ST4000VN008-2DR166，md2 RAID 5，64 KiB chunk，三块数据宽度合计 192 KiB，卷上为 Btrfs。12 月 16 日 `smartctl`、`hdparm`、SCSI cache_type 和内核启动记录交叉确认四块都开着写回缓存，阵列 [4/4] [UUUU]。未修改 NAS 硬盘缓存。

## 12 月 14 日，找出机械盘读取上限

按[单盘规格书](https://www.seagate.com/files/www-content/product-content/ironwolf/en-us/docs/100807039k.pdf#page=11)的最高顺序速度 180 MB/s，三份数据宽度粗估 540 MB/s。实际取决于逻辑位置、请求大小、条带和并发负载。这里对整个 md 块设备做**只读**顺序测试。它覆盖了 RAID 层，绕开文件系统和普通文件的页缓存。

```sh
# NAS 管理员。先核实 md2 身份，阵列健康、空闲时才进行
cat /proc/mdstat
/usr/bin/fio --readonly --allow_file_create=0 --name=mdread \
  --filename=/dev/md2 --ioengine=libaio --rw=read --direct=1 \
  --bs=1536k --iodepth=8 --size=3072m --offset=239750086656 \
  --eta=never --output-format=json
```

“前 2%”指从 md2 逻辑地址空间约 2% 的位置开始，英文可写作 *at a 2% offset into the array*。这次只读取往后的 3 GiB，5.988 秒。不能由此定位某个文件的物理盘片。不同阵列要重新计算偏移。

| 读取长度 | 逻辑起点 → 平均 MB/s |
|---|---|
| 3 GiB | 2% → **537.95**，50% → 489.03，95% → 190.44 |
| 1.5 GiB | 80% → 287.92，95% → 276.74，97% → 256.71 |

同一位置也有波动。[原始偏移及各盘读量](data/results.json)中保留了两轮结果。**不要在 /dev/md2 上运行写测试。**

### 普通文件对照

在 `/volume1/@tmp` 建不同 6 GiB 临时文件，1.5 MiB 请求，无预分配，写入末尾 fsync，读取 CRC32C 校验。Direct 用 libaio，缓存路径用 psync，读取前仅对测试文件建议回收缓存。

| I/O 路径 | 写 MB/s | 读 MB/s |
|---|---:|---:|
| Direct，QD8 | 68.19 | 286.82 |
| Direct，QD1 | 未测 | 252.62 |
| Buffered，QD1 | 244.16，含进程及刷盘 240.88 | 294.08 |

不同文件和队列深度会影响结果。Direct 写入的数值不能直接套到 Finder 或普通文件复制上。

## 32 GiB 持续写入及峰值

![应用层和阵列逐秒写入曲线](images/write32.png)

[逐秒样本与实际参数](data/write32.json) · [窗口计算](data/write32-summary.json)

| 统计口径 | 结果 |
|---|---:|
| 应用首秒，包含脏页缓存 | 631.24 MB/s |
| md2 最高 1 秒，107–108 秒 | **502.52 MB/s** |
| md2 最快 / 最慢 / 最后 30 秒 | 373.20 / 202.69 / 347.50 MB/s |
| fio 文件写入平均 | 270.26 MB/s |
| 额外 fsync | 2.924 秒 |
| 写入加刷盘 | 约 130.06 秒，**估算 264.18 MB/s** |

md2 每秒写量由 `/proc/diskstats` 的第 10 列写扇区数增量 × 512 ÷ 实际秒数计算，含同设备其他业务，末尾 fsync 单列。应用写速来自 fio 的 KiB/s 日志。可从样本直接重算峰值，无需再次写盘。

```bash
python3 - <<'PY'
import json
with open('data/write32.json') as f:
    r = json.load(f)
i = r['seconds_fields'].index('md2_wr_MBps')
print(max(row[i] for row in r['seconds']), 'MB/s')
PY
```

以下按原参数替换临时路径，在 NAS 本机的空闲时段运行。会实际写入 32 GiB 并留下测试目录。先核实余量、配额和阵列健康。此命令只测写阶段，原来的独立观察进程没有包含在内。若仅想测一次整体写入，可将 `--end_fsync=0` 改为 `1`，计时口径随之改变。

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

**原测量的限制。** fio 替换了预建文件，原监测器跟踪的 inode 失效，舍弃其文件大小采样。另一进程持有真实文件描述符，在达到 34,359,738,368 字节时 fsync。写阶段和这段等待相加得到估算值，未做全文件回读。原临时目录已清理，阵列健康。刷盘在这里指等待文件系统将待写数据提交到底层设备，结果还依赖设备对缓存刷新请求的正确响应。易失性写缓存断电会丢失未提交的数据。

## 12 月 24 日，模拟拍摄后的照片批次

单进程、100 个独立文件，每个 50,000,000 B，总共 5 GB。复用一份随机载荷，每文件替换 4 KiB 头。各一次写入，批量同步文件和目录。每轮读之前逐文件 DONTNEED，顺序和打乱顺序都是**整文件**读取。复查大小和头尾各 4 KiB。未做全文件哈希，也未模拟照片解码、生成缩略图、Photos 索引或网络传输。

| 工况 | 秒 | MB/s | 文件/秒 | 每文件 I/O P95 毫秒 |
|---|---:|---:|---:|---:|
| 写入含最后同步 | 24.608 | 203.19 | 4.064 | 312.66 |
| 顺序读 | 22.871 | 218.62 | 4.372 | 545.13 |
| 打乱顺序读 | 23.172 | 215.77 | 4.315 | 501.62 |

单独写入 248.62 MB/s，批量刷盘另耗 4.497 秒，P95 只统计单文件 I/O。两轮 md2 读取约 5.02 GB。脚本要求 md2 健康空闲且临时卷空闲超过 25 GB，正常结束自动清理。不要用 `python -O` 关闭断言。

```bash
# ThinkCentre，在本目录执行。会产生真实 I/O，历史结果直接看下方附件
ssh -T media-nas-01 'python3 -I -u -' < scripts/photos.py
```

[测试程序](scripts/photos.py) · [照片 CSV](data/photos.csv) · [JSON 与清理记录](data/photos.json)

## 接收端 T5810 的变化

12 月 14 日是**九盘 RAIDZ2**，另有三块盘并发验盘，共用 HBA。12 月 16 日另一个存储维护任务重新创建十二盘 RAIDZ2，12 月 18 日素材测试使用后者。两批测量不能合并成同一个基准。

| 12 月 14 日临时数据集 recordsize | 写 MB/s | 读 MB/s |
|---|---:|---:|
| 128K | 250.9 | 629.2 |
| 256K | 252.0 | 175.1 |
| 512K | 246.7 | 454.6 |
| 1M | 334.1 | 490.0 |

每档两次 8 GiB，1 MiB 顺序请求、末尾 fsync 和 CRC32C 读校验。5400 rpm WD 紫盘在一次顺序读里忙碌 89.7%、平均等待 5.78 ms，写入时证据不足以认定它是瓶颈。1M 本地写更快，但两轮真实 SCP 含刷盘在 128K / 1M 分别为 225.12 / 215.70（6 GiB）、153.27 / 135.62（12 GiB）。回退 128K，保留 sync=standard。

随后经授权临时打开当时六块 SAS 的易失写缓存，保留 ZFS 刷盘，校验通过。8 GiB 普通写约 436 → 566 MB/s，读 697 → 674，2 GiB Direct 写 62 → 374，6 GiB SCP 含刷盘 193 → 234。该次只改到复位或断电。后续十二盘重建另行设置了持久缓存，不能将这一轮提速比例套给新池。整个过程未用关闭同步写的方式提速。
