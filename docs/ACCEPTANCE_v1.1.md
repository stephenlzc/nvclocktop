# 验收记录:v1.1(home 磁盘占用、运行日志、硬盘读写速度、网速单位澄清)

- 项目:nvclocktop(gpu-clock)
- 验收方:Quick
- 验收日期:2026-11-27
- 需求依据:`docs/REQUIREMENTS_v1.1_disk_log_io.md`(FR-3、FR-4、FR-5、FR-6,AC-25~AC-52);`docs/REQUIREMENTS_ip_traffic.md` 的 AC-20 修订版(提交 `560805b`)
- 测试依据:`docs/TEST_REPORT_v1.1.md` 第一轮~第三轮复测(Codex)
- 被验收版本:分支 `feature/v1.1-disk-log-io`,提交 `de4fb15`
- 提交链:`6e17b2b` feat(v1.1) → `e798cc8` fix 第二轮 → `560805b` docs AC-20 → `de4fb15` fix 第三轮
- 基线:标签 `baseline-v1.0` → `a4e172b`;v1.0 收尾提交 `36bf528`(分支 `feature/network-ip-traffic`);`main` → `bad703b`

## 1. 结论

**有条件通过(Accepted with known limitations)。**

由用户决定在第三轮复测后验收。AC-37 在 Codex 新构造的日志边界样本下失败,前两轮的反例均已修复,记为已知限制,不阻塞本版本。

## 2. 验收依据摘要(第三轮)

| 项目 | 结果 |
| --- | --- |
| AC-25~AC-52 | 27 通过 / 1 失败(AC-37,边界样本) |
| AC-20(新标准) | 通过:610 拍,Network P95 3.647 ms,最大 5.271 ms |
| AC-49 | 通过:Disk 单拍最大 3.613 ms;10 分钟 Log 启动 68 次,均为 `--last 10s`;缓存命中时 0 次子进程;线程 3–4;RSS 峰值 66.44 MiB |
| v1.0 回归 | AC-1、AC-16、AC-17、AC-18、AC-20、AC-23 均通过 |
| pytest | 干净树 `de4fb15`:304 passed;工作区:504 passed |
| ruff | 两处均 All checks passed |
| 布局 | 140×40、100×30、100×28、90×24、80×40、70×40、60×40、54×48 下行数均不超过终端高度;Disk 六字段齐全或整块隐藏,数值无截断 |
| 与 v1.0 一致性 | `--no-disk --no-log` 时 8 种尺寸与 `baseline-v1.0` 逐字节一致(0.4 B/s 样本仅有已批准的 `0 B/s` → `1 B/s` 差异) |
| 隐私 | 日志只读、仅本地终端显示、不落盘、不外发 |
| 依赖 | 无新增必需依赖 |
| 范围 | 提交未混入用户的未提交改动 |

## 3. 已拍板的开放问题与需求修订

| 编号 | 决定 |
| --- | --- |
| Q-8 | Use% 显示一位小数 |
| Q-9 | 不递归统计 home 目录大小,只用 `psutil.disk_usage` |
| Q-10 | Log 缓存 TTL 8 秒,无数据显示 `N/A`(dim) |
| Q-11 | `--no-disk` 同时关闭硬盘读写速度 |
| Q-12 | 硬盘读写速度按全盘合计 |
| Q-13 | Disk / Log 放在 CPU/Network/GPU 下方第二行,Disk : Log = 1 : 2;高度不足时 Disk 改两栏变体或整块隐藏 |
| Q-14 | Disk 和 Log 面板默认开启 |
| Q-15 | 大于 0 且小于 1 B/s 的速率显示 `1 B/s` |
| Q-16 | Log 面板不显示来源平台或命令名 |
| AC-20 修订 | 由「每拍 < 10 ms」改为「P95 < 10 ms 且最大值 < 50 ms(≥600 拍实机采样)」,经用户批准(提交 `560805b`) |
| macOS 日志 | `log show` 不支持 `--limit`;先查 `--last 10s`,不足 10 条再回退 `--last 1m` |

## 4. 已知限制(本版本不修)

| 编号 | 级别 | 说明 |
| --- | --- | --- |
| AC-37 边界 | 中 | 以 ISO 或 RFC3164 日期开头的缩进续行会被拆成新记录;journal 的 `-- Boot … --` 分隔行会混入上一条正文 |
| SIGTERM 残留 | 中 | 直接 SIGTERM 结束应用(非按 Q / 非 `--once`)时,正在运行的 `log show` 可能残留,约 2 秒后因超时自行结束。只读进程,不误杀无关进程 |
| 尾部边界 | 低 | 单条日志超过 64 KiB 回看范围,或 Linux 文件尾 64 KiB 恰好从时间戳开头时,该条可能丢失 |
| 矮屏/窄屏 | 低 | 90×24、100×28、54 列等尺寸下 Disk(及部分情况下 Log)按规则隐藏 |
| 日志级别 | 低 | macOS 只采集 default/error 级别;级别靠关键词识别,无法识别时用默认色 |
| Use% | 低 | 按 `used/total` 计算,与 `df` 显示值因 APFS 保留空间略有差异 |
| 主线程子进程 | 低 | v1.0 之前就有的 CPU/GPU 采集仍每拍在主线程调用 `sysctl` / `system_profiler`,不在本版本范围 |
| v1.0 遗留 | — | R5-1、R5-2(VPN 口误判在线)、R5-3、R4-6 仍然有效,见 `docs/ACCEPTANCE_network_v1.0.md` |

## 5. 需人工验证

- Linux 真机上的 journalctl / syslog 集成(目前只通过离线替身覆盖)。
- v1.0 遗留:AC-6 固定出口公网 IP 对照、AC-10 受控下载、AC-11 受控上传。

## 6. 后续事项

1. 提交 `docs/TEST_REPORT_v1.1.md` 与本验收记录。
2. 由用户决定是否打 `v1.0`、`v1.1` 标签,以及是否将分支合并到 `main`。
3. 用户的未提交改动(`theme.py`、`test_theme.py`、`glyph_probe.py`、`render_readme_assets.py`、`RELEASE_NOTES.md`、`test_layout.py` 字形部分)另行单独提交。
4. 建议后续优先处理:R5-2(VPN 口误判在线)、AC-37 日志记录边界、SIGTERM 时清理子进程。
