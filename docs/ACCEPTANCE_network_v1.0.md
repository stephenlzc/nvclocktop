# 验收记录:Network 模块 v1.0(当前 IP + Internet Traffic)

- 项目:nvclocktop(gpu-clock)
- 验收方:Quick
- 验收日期:2026-11-27
- 需求依据:`docs/REQUIREMENTS_ip_traffic.md` v1.0(FR-1、FR-2、NFR-1~NFR-8、AC-1~AC-24)
- 测试依据:`docs/TEST_REPORT_network.md` 第一轮~第五轮复测(Codex)
- 被验收版本:分支 `feature/network-ip-traffic`,提交 `a4e172b`(含 `5936474` fix(cpu))
- 基线:标签 `baseline-pre-network` → `bad703b`

## 1. 结论

**有条件通过(Accepted with known limitations)。**

由用户决定在第五轮复测后验收。AC-3、AC-15 两项在 Codex 离线构造的边界输入下失败,真机常规使用中未复现,记为已知限制,不阻塞本版本。

## 2. 验收依据摘要(第五轮)

| 项目 | 结果 |
| --- | --- |
| AC 结果 | 19 通过 / 2 失败(AC-3、AC-15,边界输入) / 3 需人工(AC-6、AC-10、AC-11) |
| pytest | 干净树 `a4e172b`:193 passed;工作区:393 passed |
| ruff | 两处均 All checks passed |
| 默认启动 | 干净树不带 `--no-cpu`,140×40 / 120×40 / 100×40 / 90×24 下 `--once` 均退出 0,CPU / Network / GPU 三栏齐全,边框对齐 |
| 性能 | 3 分钟 181 拍:冷启动 2.153 ms,P95 5.101 ms,最高 5.980 ms;公网请求 1 次;结束线程数 1 |
| 隐私 | 公网查询仅 HTTPS GET + 固定 UA,无本机标识;违规重定向(HTTP、外域、非 443 端口、未配置路径)不发起第二次请求 |
| 依赖 | `pyproject.toml` 相对基线无变化 |
| 范围 | 提交未混入用户的未提交改动(时钟字形配色等) |

## 3. 已拍板的开放问题

| 编号 | 决定 |
| --- | --- |
| Q-1 | 公网 IPv6 有则显示,无则省略 |
| Q-2 | 流量按全网卡合计 |
| Q-3 | 速率为纯文本数值,不加进度条 |
| Q-4 | Network 面板默认开启,`--no-network` 关闭 |
| Q-5 | 单位文案 KB/MB/GB,内部按 1024 换算 |
| Q-6 | 公网端点顺序 ipify → ifconfig.me → cloudflare trace,均为 HTTPS |
| Q-7 | 宽度 ≥100 列三栏;<100 列 Network 整宽下置并按优先级折叠 |
| 在线判定 | 网卡 up、非回环、非虚拟,且有 IPv4 或非 fe80::/10 的 IPv6 才算在线(只有 fe80:: 的口如 en4/en5 不显示) |

## 4. 已知限制(本版本不修)

| 编号 | 级别 | 说明 |
| --- | --- | --- |
| R5-1(AC-3) | 中 | 默认路由快速变化(en0 → en7 → 无结果)后,权威探测得到新口时,对外仍可能显示旧口 |
| R5-2(AC-15) | 中 | 有 IPv4 但缺少状态记录的接口,以及默认路由走 UP 的虚拟口(如 VPN `utun8`)时,可能被判在线并显示旧公网 IP 与速率。**使用 VPN 时可能遇到,建议后续优先修复** |
| R5-3 | 低 | 高度不足时 `Pub6` 行可能被整行省略,以 `…` 提示 |
| R4-6 | 低 | `--once` 快速退出后,自有的慢路由子进程最多残留约 0.9 秒;不会误杀无关进程 |
| 链路本地 | 低 | 仅有 fe80:: 地址的口不视为在线,属设计取舍 |

## 5. 需人工验证(未在自动测试中完成)

- AC-6:在固定单一出口下,对照面板 Public 与独立 ipify 查询(本机出口 IP 会轮换)。
- AC-10:受控下载时 `Down` 在 1–2 拍内 > 0(第一轮真实下载已通过,后续轮次未重做)。
- AC-11:向自有接收端做受控上传,`Up` 在 1–2 拍内 > 0。

## 6. 后续事项

1. 由用户决定是否在 `a4e172b` 打 `v1.0` 标签,并合并 `feature/network-ip-traffic` 到 `main`。
2. 用户的未提交改动(`theme.py`、`test_theme.py`、`glyph_probe.py`、`render_readme_assets.py`、`RELEASE_NOTES.md`、`test_layout.py` 字形部分)另行单独提交。
3. `docs/TEST_REPORT_network.md` 第五轮追加内容与本验收记录尚未提交。
4. v1.1(`docs/REQUIREMENTS_v1.1_disk_log_io.md`:网速单位澄清、home 目录空间占用、最新 10 条运行 log、硬盘读写速度)可开始开发。
