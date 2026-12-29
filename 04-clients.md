# 04 · 谁用哪个口，日常怎样访问

[目录](README.zh-CN.md) · [存储对照](05-storage.md) · [传输数据](06-transfer.md)

## 改名、DNS 和服务

DSM 主机名从 `lab-nas` 改成 `media-nas-01`。如需再次改名，在 DSM 控制面板的网络常规设置中改服务器名称，另核对各客户端的 SSH 别名。历史脚本名和日志标签中的 lab-nas 保留，便于启动器、锁文件和排障命令继续对应。

| 使用场景 | 实际路径或判断条件 |
|---|---|
| ThinkCentre 管理 | `ssh media-nas-01` → .4。两机初次改名时都保留管理地址，后来只把 T5810 切到 .5 |
| T5810 拉取 | `ssh media-nas-01`、SCP、NFS → .5，客户端为 .222，vmbr0 经 ens1f0 |
| Mac | `smb://192.0.2.5` → eth2，曾观察到实际上传流量。直接指定 .4 则走管理口 |
| 家中 Synology Photos、群晖管家 | 取决于登录地址。内网 `nas.example.com` 已在 R2S 的 LAN DNS 与 OpenClash 从 .4 切到 .5，解析、HTTPS 200、证书验证都通过。须使用家庭 DNS 并刷新旧缓存 |
| 远程服务 | 当时观察到 QuickConnect 后台和 remote-relay 反向 SSH 隧道从 .4 经默认路由出去。手机走该中继时沿用此路径，未捕获持续的 Photos 上传，不能推断每次 App 直连路径 |
| Home Assistant 网络卡片 | 后续合并 eth1 与 eth2 的收发量，展示 MB/s。总量无法判断某次传输走哪一口，按口看计数器 |

这次内网解析调整保留外网中继。可在家中客户端执行以下命令验证解析和实际目的地址。

```sh
nslookup nas.example.com 192.0.2.1
curl -sS -o /dev/null -w '%{remote_ip} HTTP %{http_code}\n' https://nas.example.com/
ssh -G media-nas-01 | grep -E '^(hostname|user|ciphers|compression) '
```

T5810 的 `~/.ssh/config` 关键项如下。沿用原密钥和主机密钥验证。若在 ThinkCentre 上用同名别名，预期地址是 .4。

```sshconfig
Host media-nas-01
    HostName 192.0.2.5
    User mediauser
    Ciphers aes128-gcm@openssh.com
    Compression no
```

在 **T5810** 终端从 NAS 拉文件，普通交互式 `scp` 默认显示速度。`-O` 选择当时使用的传统 SCP 模式。示例文件须换成真实源，目的使用空目录，避免覆盖。进度条结束时可能还有待刷盘数据。

```bash
dst=$(mktemp -d /array/scp-test.XXXXXXXX) &&
scp -O -o Compression=no -c aes128-gcm@openssh.com \
  'media-nas-01:/volume1/homes/mediauser/Drive/example.mov' "$dst/"
```

### 为什么 Mac 只有 12.5 MB/s

截图显示发送 12.5 **MB/s**，约 100 **Mbit/s**。当时 5 GHz、802.11ac、80 MHz、2 空间流、RSSI −60 dBm、噪声 −93 dBm，Tx Rate 175 Mbit/s。仅换算物理发送速率也只有 21.875 MB/s，实际还要扣除共享空口和协议开销。NAS 当时确实走 eth2。Wi-Fi 上行符合现象，未用同一台 Mac 有线对照，无法量化各段损耗。T5810 拉取的成绩不能套到 Mac 上传。Mac NFS 仅讨论过单独授权子目录的方案，未开放。

## 12 月 16 日，T5810 自动挂载

NAS 逻辑路径 `/var/services/homes/mediauser` 指向 `/volume1/homes/mediauser`。授权范围明确为单个客户端 .222 读写。DSM 的 [exports 条目](config/t5810-mediauser.exports) 存在 `/etc/exports.d/t5810-mediauser.exports`，NFS 启动时重读导出。保留原文件权限。

**信任边界。** NFSv3 AUTH_SYS 不加密且依赖客户端传递身份。这里 root 被映射到 1026:100，T5810 管理员仍能读取这个家目录的敏感内容。不要照搬为全网段共享。机器或 IP 变更时要同步复核导出与访问控制。

| 当时安装在 T5810 上的路径 | 文件内容与作用 |
|---|---|
| `/etc/systemd/system/media\x2dnas\x2d01.automount` | [按需挂载单元](config/media-nas-01.automount.txt)，开机启用，首次访问触发 |
| `/etc/systemd/system/media\x2dnas\x2d01.mount` | [挂载单元](config/media-nas-01.mount.txt)，NFSv3 TCP，hard、lock、nconnect=1、读写块 128 KiB、nosuid/nodev/noexec |
| `/etc/systemd/system/nas-mediauser-readahead.service` | [预读服务](config/nas-mediauser-readahead.service)，跟随 mount 单元 |
| `/usr/local/libexec/nas-mediauser-readahead` | [可执行脚本](config/nas-mediauser-readahead)，复核导出源，只写本挂载 BDI 的 read_ahead_kb=4096 |

单元文件在此处使用可移植的 .txt 存档名。恢复时以 `systemd-escape --path /media-nas-01` 得到的单元前缀为准。NAS 端先查 `sudo exportfs -v`，T5810 已安装时只需访问挂载点，避免再手工叠一层 mount。

```bash
# 在 T5810 上检查。第一行访问会触发按需挂载
ls -ld /media-nas-01/.
unit=$(systemd-escape --path /media-nas-01)
systemctl is-enabled "$unit.automount"
systemctl is-active "$unit.automount" "$unit.mount" nas-mediauser-readahead.service
findmnt -rn -M /media-nas-01 -t nfs -o SOURCE,TARGET,OPTIONS
dev=$(findmnt -rn -M /media-nas-01 -t nfs -o MAJ:MIN)
cat "/sys/class/bdi/$dev/read_ahead_kb"
nfsstat -m
```

期望源为 `192.0.2.5:/volume1/homes/mediauser`，预读 4096 KiB。已做主动卸载后再触发、锁、写、fsync、改名、NAS 端独立摘要，128 MiB 临时文件清理，4 GiB 读取 201.93 MB/s、无 READ 重试。12 月 18 日再次访问唤起原挂载，写入 4096 B、fsync、读回及清理通过。确认了单元启用和按需重挂，未为该项专门重启 T5810。挂载只提供访问路径，未配置自动同步或删除源文件。

如需撤回授权，先退出目录、确认无任务占用，再停 automount 与 mount 并禁用 automount。核实已无活动挂载后，在 NAS 只撤回本条导出并重新加载导出表。DSM 更新后检查 `exportfs -v` 与实际客户端访问。

## 大批素材的日常命令

在 T5810 root 终端操作，Mac 也可 SSH 登录后发起。示例中的 `项目名` 需替换，目标父目录须存在。

```bash
# 按原来的 NFS 路径浏览
ls /media-nas-01/Drive/00_Footage/
# 12/23 添加的入口，目标是已有目录时保留源名
nas-cp --verify 'Drive/00_Footage/项目名/RAW' /array/footages/
# 12/18 测速所用的旧入口，第二个参数要写全新目标名。二选一
nas-copy --verify '/media-nas-01/Drive/00_Footage/项目名/RAW' '/array/footages/项目名_RAW'
```

两者通过 SSH 启动一次性发送端，数据在 NAS 与 T5810 之间直接走 TLS。`nas-cp` 还支持 Photos、data、多个源和当前目录。复制后预留至少 32 GiB 或源大小 10% 中较大者。两者均拒绝覆盖、合并、符号链接和特殊文件，不提供续传。复制已停止修改的文件，保留 mtime，不迁移 ACL、原属主或扩展属性。

`--verify` 额外回读不纳入速率。旧版 nas-copy 在发布后回读，新版 nas-cp 在发布前回读。旧入口 `--test` 只测临时副本，结束删除该副本。普通 `cp` 没有被替换。
