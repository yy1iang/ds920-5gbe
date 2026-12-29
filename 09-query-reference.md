# 09 · 查询与复现命令补充

[目录](README.zh-CN.md) · [开机检查](07-runbook.md) · [测试结果](06-transfer.md)

下面按用途重建当时使用的查询方式，省去私有临时目录、认证材料和重复采样。实际历史输出与重建示例分开保存。命令应在标注的主机上运行。

## NAS · 设备与接口的对应关系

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

驱动内部的 proc 路径会随版本变动。若没有匹配项，用 `find /proc/net/r8168 /proc/net/r8126 -name driver_var` 核对。PCI 树以 `/sys/class/net` 的 device 符号链接为准。两块板载 NIC 的 ID 一致，仅靠 PCI ID 无法区分 eth0 与 eth1。

## NAS · 排查载波、路由和服务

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

route get 只查询内核选路。看服务路径时，让客户端建立一次新连接，匹配本地地址、对端和端口，再比较 RX/TX 增量。后台隧道与手机发起的局域网直连是两种情况。最初线缆诊断来自 `/proc/net/r8126/eth2/test/cdt`，当时驱动已开启相应诊断能力。读取测试节点可能触发 PHY 诊断，日常巡检不访问它。

## NAS · 硬盘缓存及负载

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

这版 DSM 缺少部分常见的 queue/write_cache 节点，用 SCSI cache_type、ATA IDENTIFY 和 SMART 交叉检查。查询可能唤醒休眠盘。`write back` 表示写回策略，不能据此判断是否有断电保护。diskstats 要取两次计数差和真实时间差。关注缓存时同时看可用内存、换入换出增量和磁盘实际读量。

## T5810 · 同一份目录的复测方法

下面是可独立执行的简化版本。先验证挂载源和池，确认有足够空间。顺序执行各项，避免多个测试互相争抢带宽。

```bash
findmnt -T /media-nas-01/Drive -o SOURCE,TARGET,FSTYPE,OPTIONS
zpool status -x array
zfs get recordsize,sync,compression,available array
src='/media-nas-01/Drive/00_Footage/02_Videos/example-shoot/RAW'
```

**完整目录读到 /dev/null。** 把下方输入改为 NAS 本地 `/volume1/homes/mediauser/Drive/…` 并在 NAS 上运行，可对比本地路径。示例对每个普通文件用 128 KiB 读，丢弃输出，遇到错误退出。校验读取字节数和大小、mtime，未做全量摘要。若有缓存命中，还要对照 mountstats 或实际 md2 读量。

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

**写到阵列。** 以下会留下真实副本，历史目录大小约 31 GB。确认 `/array` 是已挂载的目标 ZFS 池，素材不再变动。示例用全新目录，先显示普通 cp 所需时间，再显示包含刷盘的结果。更详细的 NFS 重传统计、抽样与清理步骤不在这个简化示例中。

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

若源是单个大文件，可用 `time dd if="$file" of=/dev/null bs=1048576` 测 NFS 读路径。早期 WGBS 使用的是临时单客户端导出，该导出已移除。请在已获授权且能访问的路径上选文件。
