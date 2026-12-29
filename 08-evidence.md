# 08 · 证据、版本和复核

[返回目录](README.zh-CN.md)

## 公开版包含哪些资料

- [12 张硬件实拍和写入速度曲线](images/)，照片已移除 EXIF。商品截图、私人诊断记录和驱动二进制未收录。驱动来源与校验方法见[驱动章节](02-link.md)。
- [插槽映射](data/slot-map.txt)、[PCIe 速率](data/links.txt)、[新网口状态](data/eth2.txt)和[原装网卡](data/onboard.txt)。
- [阵列读取](data/results.json)、[32 GiB 写入](data/write32.json)、[写入汇总](data/write32-summary.json)和[模拟照片](data/photos.csv)。
- [TCP](data/tcp.csv)、[大文件](data/wgbs.csv)、[素材目录](data/footage.json)、[NFS 参数](data/nfs.csv)和[拷贝对比](data/copy.csv)。保留实测速率，去掉了内部记录编号和个人路径。

### 脚本属于三个阶段

- **首次排障。** [load-test](scripts/ds920-r8126-load-test.sh)、[renegotiate](scripts/ds920-r8126-renegotiate.sh)、[speed-test](scripts/ds920-r8126-speed-test.sh)、[recheck](scripts/ds920-r8126-recheck.sh) 会操作真实网卡。限速、重新协商、EEE 排查都不属于日常启动流程。
- **长期部署。** [S98](scripts/ds920-r8126-boot.sh)、[S99](scripts/ds920-r8126-ipv4.sh) 是开机加载和地址配置脚本的脱敏版本。另附 [NFS 客户端配置和导出示例](config/)。
- **验证与使用。** [只读巡检](scripts/check-nas.sh) 为本次整理新增，未在 DSM 实机执行。[TCP](scripts/ds920-t5810-tcp-test.sh) 与 [照片](scripts/photos.py) 会产生实际负载。[复制程序](scripts/nas-copy.py) 和 [本地测试](scripts/test_nas_copy.py) 是 12 月 23 日版，入口名决定采用哪套参数。速度成绩使用 12 月 18 日在机旧版，其哈希与新版不同。

校验清单针对本仓库内的脱敏文件。脚本中的网段、MAC、主机名和账号均为示例，公开版只做了离线验证。

早期记录中“未加载”“尚未分配地址”只代表当时状态。选型时的论坛线索、万用表读数、Ubuntu Live 结果、延长线对照、后一次冷启动时间、DNS 和客户端操作有部分来自现场反馈或当时的会话记录，未为这些部分补造逐条 stdout。初次无载波、满载延迟尖峰和偶发 NFS EACCES 仍缺少确定根因。

## 离线复核

在本目录执行。校验文件列出除它自身以外的存档内容。复制测试使用本地临时目录，无需接触 NAS。`scripts/verify.py` 会核对链接、数据与命令脚本。

```bash
sha256sum -c SHA256SUMS
python3 -B scripts/verify.py
python3 -B scripts/test_nas_copy.py
```
