# 需求文档:v1.1 Disk / Log / Disk-IO 与网速单位澄清

- 项目:nvclocktop(gpu-clock)
- 文档版本:v1.1
- 基线文档:`docs/REQUIREMENTS_ip_traffic.md`(下称 **v1.0**,Network 模块已实现:`src/gpu_clock/net.py`,AC-1…AC-24)
- 状态:待开发(MiniMax)→ 测试(Codex)→ 验收(Quick)
- 本文档仅为需求,不包含实现代码;开发时不得修改本需求之外的既有行为。
- **不得修改** `docs/REQUIREMENTS_ip_traffic.md`;本文件为 v1.1 独立增量需求。

---

## 1. 变更说明与对 v1.0 的关系

### 1.1 基线

v1.0 Network 模块已交付并覆盖:

| 能力 | 实现位置 | 相关 AC |
| --- | --- | --- |
| 内网/公网 IP(主网卡、IPv4/IPv6、Public) | `src/gpu_clock/net.py` | AC-1…AC-9 |
| 实时上行/下行速率、累计流量 | 同上 | AC-10…AC-15 |
| `--no-network`、布局集成、compact | `cli.py` / `layout.py` / `app.py` | AC-16…AC-24 |
| 单位换算(1024 进制,KB/MB/GB) | `format_bytes` / `format_rate` | AC-12、Q-5 已定 |

### 1.2 v1.1 增量一览

| 增量 | FR | 对 v1.0 的关系 | 是否改 v1.0 代码 |
| --- | --- | --- | --- |
| A. 网速单位规则澄清 | **FR-5** | **澄清**,不新增功能;明确 0 值与 `< 1 KB/s` 的显示 | **否**(现网 `format_rate` 已满足;若测试发现偏差再最小修复,见 FR-5.5) |
| B. home 目录空间占用 | **FR-3** | **新增** Disk 容量面板 | 新增 `disk.py`,改 `layout.py`/`app.py`/`cli.py` |
| C. 本机运行 log 最新 10 条 | **FR-4** | **新增** Log 面板 | 新增 `syslog.py`,改 `layout.py`/`app.py`/`cli.py` |
| D. 硬盘读写实时速度 | **FR-6** | **新增**,可与 B 同面板 | 优先并入 `disk.py` |

### 1.3 范围边界

- **范围内**:FR-3/4/5/6、UI、CLI 开关 `--no-disk` / `--no-log`、AC-25 起、测试要点、开放问题 Q-8 起。
- **范围外**:v1.0 Network 行为变更;磁盘历史曲线;目录树浏览;log 搜索/过滤/翻页/落盘/上传;Windows 支持;新增必需第三方依赖;中文 UI 文案。
- 开发建议顺序:FR-5 文档澄清(无代码)→ FR-3+FR-6(Disk 面板)→ FR-4(Log 面板);接入点同为 `layout.py` / `app.py` / `cli.py`。

---

## 2. 功能需求

### 2.1 FR-5 网速单位规则澄清(增量 A,对 v1.0 的澄清)

**FR-5.1 适用对象**  
本条仅澄清 v1.0 已实现的 **Up / Down 实时速率** 的单位与显示规则;不改变 FR-2.1 的差分算法、刷新节奏、首拍策略。

**FR-5.2 单位自动切换(1024 进制)**  
速率值按 **1024** 换算,单位文案沿用 v1.0 的 `KB` / `MB` / `GB`(与 Q-5「已定」一致,内部仍是 1024 进制):

| 条件(单位:字节/秒) | 显示 |
| --- | --- |
| 值为 `None`(首拍无基准、计数器回退、采集失败) | `N/A` + `dim` 样式 |
| `value == 0` | `0 B/s`(**不是** `N/A`,不是空白) |
| `0 < value < 1024` | 整数 `N B/s`,如 `856 B/s` |
| `1024 ≤ value < 1024²` | 一位小数 `N.N KB/s`,如 `1.2 KB/s` |
| `1024² ≤ value < 1024³` | 一位小数 `N.N MB/s` |
| `value ≥ 1024³` | 一位小数 `N.N GB/s` |

**FR-5.3 小于 1 KB/s 的明确规则**  
- 只要 `0 < value < 1024`,**一律用 B/s 整数**,禁止显示 `0.0 KB/s` 或 `0 KB/s`。  
- 例:`0.5 B/s` 若因浮点出现,按 `max(value, 0)` 后若 `< 1` 且 `> 0`,可显示 `1 B/s` 或保留 `0 B/s` 前先 clamp——**实现必须固定一种**,推荐:**`< 1 B/s` 的正值显示为 `1 B/s`**(避免 `0 B/s` 被误读为完全无流量);`value == 0` 仍显示 `0 B/s`。  
- 速率附 `/s` 后缀;累计流量(若涉及)无 `/s`。

**FR-5.4 是否需要改 v1.0 代码**  
- **默认结论:不需要改 `net.py` 的采集逻辑。**  
- 现状对照(以 `format_bytes` / `format_rate` 为准):  
  - `None` → `N/A` ✓  
  - `0` → `0 B` → 输出 `0 B/s` ✓  
  - `< 1024` → `N B/s` ✓  
  - 其余按 1024 升档 ✓  
- **允许的最小修复范围**(仅当单测或验收证明偏差时):仅改 `format_rate`/`format_bytes` 的边界分支与 `< 1 B/s` 规则,**禁止**改 `_RateTracker` 差分、TTL、CLI 默认值或 UI 结构。修复后须补 AC-25、AC-26。

**FR-5.5 与 FR-2.4 的关系**  
FR-2.4(v1.0)继续有效;本 FR-5 以更细的边界表覆盖其显示规则的歧义点。冲突时以 **FR-5** 为准(仅限 Up/Down 显示,不扩展到新面板)。

---

### 2.2 FR-3 home 目录所在卷空间占用(增量 B)

**FR-3.1 指标**  
必须展示 home 所在卷的:

| 标签建议 | 含义 | 来源 |
| --- | --- | --- |
| `Total` | 卷总容量 | `psutil.disk_usage(path).total` |
| `Used` | 已用 | `.used` |
| `Avail` | 可用(非特权用户可用空间) | `.free` |
| `Use%` | 使用率 | `used / total * 100`,一位小数或整数(见 Q-8) |

- `path`:`Path.home()`(或 `os.path.expanduser("~")`)。  
- 采集失败/`disk_usage` 抛错:对应面板整块或该行 `N/A`,不崩溃。

**FR-3.2 范围说明(卷,非递归目录)**  
- 默认统计对象是 **home 所在卷(volume)的容量占用**,不是 `du` 式的 home 目录递归字节数。  
- 理由:递归扫描 home 在 macOS/Linux 上可能秒级到分钟级、触发权限错误与大量 IO,不适合每拍 `--refresh` 主循环。

**FR-3.3 是否统计 home 目录自身大小(评估结论)**  

| 方案 | 优点 | 缺点 | 结论 |
| --- | --- | --- | --- |
| 仅 `disk_usage(home)` | 毫秒级、稳定、无额外权限 | 不等于「home 下文件总和」(卷上还有系统/其他用户) | **推荐默认** |
| 递归统计 home 目录大小 | 语义直观「我的目录多大」 | 极慢;需后台线程+超时+长 TTL;权限不足需降级;可能与 `Used` 不一致引发困惑 | **默认关闭**;若开放问题 Q-9 拍板开启,按下述约束 |

**FR-3.4 递归统计的强制约束(仅当 Q-9 开启时)**  
1. **后台线程**执行,禁止在 `collect_*` 主路径同步递归。  
2. **单次超时**建议 5 s;超时丢弃本次结果,保留旧缓存或显示 `N/A`。  
3. **TTL 缓存**建议 ≥ 3600 s(1 小时);TTL 内只读缓存。  
4. **权限不足**(`PermissionError`/`OSError`):跳过不可读子树,已得结果标注为下限或直接 `N/A`(见 Q-9 默认)。  
5. **不阻塞**下一拍 UI;线程数同一时刻 ≤ 1(合并过期请求)。

**FR-3.5 展示与标签**  
- 常规模式:`Total` / `Used` / `Avail` / `Use%` 四行;容量用 1024 进制 `GB`/`MB`(与 `format_bytes` 一致)。  
- 使用率可复用 `_status_bar` 风格(有百分比时),无基准时纯文本亦可。  
- 缺值统一 `N/A` + `dim`。

**FR-3.6 聚合语义**  
- **推荐:home 所在卷合计**(单卷),不做多卷汇总、不做 APFS 快照差异解释。  
- 若 home 为 symlink/挂载点:`disk_usage` 跟随目标路径解析(与系统 `df` 语义一致)。

---

### 2.3 FR-4 本机运行 log,仅最新 10 条(增量 C)

**FR-4.1 行为总览**  
- 展示 **本机** 最近 **10** 条系统/应用运行日志行。  
- **只读**;**不落盘**;**不上传**;仅内存缓存供渲染。

**FR-4.2 数据源(按平台优先级)**  

| 平台 | 首选 | 备选 | 备注 |
| --- | --- | --- | --- |
| macOS | `log show --last 2m --style compact --limit 10`(或等价近 1–2 分钟窗口) | 无则降级 `N/A` | 须 `subprocess` + `timeout` + 异常捕获 |
| Linux | `journalctl -n 10 -o short-iso --no-pager` | `/var/log/syslog` 末 10 行 | journal 不存在/无权限再试 syslog |

- 具体参数允许实现微调,但必须:最多约 10 条有效行、带 `timeout`、不阻塞主循环超过缓存策略(见 FR-4.5)。  
- **不**使用需要 root 且无降级的强制路径作为唯一路径。

**FR-4.3 权限与不可用降级**  

| 场景 | 显示 |
| --- | --- |
| 命令超时 / 非零退出 / 无 journal / 无 syslog | 整面板或列表区 `N/A` + `dim`,或单行 `Log N/A` |
| 部分行不可读 | 显示可读的最近至多 10 条 |
| 权限不足(如 syslog 不可读) | 降级 `N/A`,**禁止**尝试提权、sudo、写文件 |
| 任意异常 | 捕获后降级,不冒泡到渲染循环(对齐 `GpuInfo.error` 模式) |

**FR-4.4 单条截断与级别着色**  
- **截断**:单条超长按列宽截断(建议最大 120 字符或面板可用宽),尾部 `…`;禁止换行撑破面板。  
- **级别着色**(能识别时):  
  - error / err / critical → **红**(`bold red` 或 `red`)  
  - warning / warn → **黄**(`yellow`)  
  - info / notice → 默认白/正常  
  - debug / 省略 → 可 dim  
- 无法识别级别:默认样式,不强制猜。  
- 标签列可选:`Time` + 消息,或单行「时间 消息」;具体见 UI。

**FR-4.5 缓存(避免每拍重命令)**  
- **禁止**每个 `--refresh` tick 都执行 `log show` / `journalctl`。  
- 缓存 TTL 默认建议 **5–10 s**(与刷新解耦;见 Q-10)。  
- TTL 内直接读缓存;过期后:  
  - **推荐:后台线程**拉取,主循环立即用旧缓存渲染(对齐 `_PublicIPCache`);或  
  - 同步拉取但仅当 TTL 过期,且 `subprocess timeout ≤ 2 s`,超时保留旧值。  
- 无旧值且拉取中:显示 `N/A` 或「Loading」风格 dim 占位(见 Q-10)。

**FR-4.6 隐私**  
- **只读**:不修改系统日志、不 `rm`/`truncate`/`write` 任何日志文件。  
- **不落盘**:不写入项目目录或临时目录持久化 log 内容(进程内内存缓存允许)。  
- **不上传**:禁止任何网络请求携带 log 内容。  
- UI 仅本地终端渲染;异常信息不得把整段 log 打到外部服务。

**FR-4.7 刷新与条数**  
- 固定 **最新 10 条**;不足 10 条显示实际条数。  
- 跟随全局 `--refresh` 只影响「是否允许用缓存重绘」;实际 log 拉取频率由 TTL 控制,不与 tick 1:1 绑定。

---

### 2.4 FR-6 硬盘读写实时速度(增量 D)

**FR-6.1 指标**  
展示:

| 标签建议 | 含义 |
| --- | --- |
| `Read` | 磁盘读取速率 |
| `Write` | 磁盘写入速率 |

单位与 **FR-5** 相同:KB/s 或 MB/s **自动切换(1024)**;`0` → `0 B/s` / `0 KB/s` 按表;首拍/失败 → `N/A`。

**FR-6.2 数据来源与算法**  
1. `psutil.disk_io_counters()`(默认全盘合计,见 FR-6.5)。  
2. 取 `read_bytes` / `write_bytes`。  
3. 相邻两次采集差分 ÷ `time.monotonic()` 差。  
4. 与网络速率相同的 tracker 模式:模块内保存上一次基准(可复用思路,独立字段即可)。

**FR-6.3 边界与降级**  

| 场景 | 行为 |
| --- | --- |
| 首拍(无基准) | `Read`/`Write` 均为 `N/A` |
| `disk_io_counters()` 返回 `None` 或抛错 | `N/A`,面板不崩溃,下一拍恢复 |
| 计数器回退(重启/重置) | 本拍作废基准,速率 `N/A` 一拍,再恢复;**不得为负** |
| 时间差 ≤ 0 | `N/A`,不除零 |

**FR-6.4 与 B 的关系**  
- B(FR-3)= **空间占用**(容量/已用/可用/使用率)。  
- D(FR-6)= **IO 吞吐**(读/写速度)。  
- 可同属 **Disk** 面板;CLI 可用同一 `--no-disk` 整面板关闭,或拆分(见 Q-11;默认整面板)。

**FR-6.5 聚合范围(全盘 vs home 所在盘)与推荐**  

| 选项 | 含义 | 优点 | 缺点 |
| --- | --- | --- | --- |
| **全盘合计**(推荐) | `disk_io_counters()` 默认所有物理设备合计 | 与 psutil 默认一致、跨平台、实现简单、覆盖系统盘+外置盘 IO | 不能区分「哪块盘」 |
| 仅 home 所在盘 | 需按设备名过滤(部分平台支持 `disk_io_counters(perdisk=True)` 再映射) | 与 Disk 容量面板语义更近 | 映射复杂、部分平台 perdisk 不可用、多分区易漏 |

- **推荐默认:全盘合计。**  
- **理由**:速度指标反映「本机磁盘子系统繁忙程度」,与容量面板的「home 卷占用」问题域不同;全盘合计避免 perdisk 在 macOS/Linux 的差异导致 `N/A` 或漏计;用户若只关心 home 卷,可看 Use% 而非 IO。  
- 是否改为「home 所在盘」见 **Q-12**;默认建议:合计。

**FR-6.6 标签与面板**  
- 常规:与 `Total/Used/Avail/Use%` 同面板,建议顺序:`Total` → `Used` → `Avail` → `Use%` → `Read` → `Write`。  
- compact:优先保留 `Use%`、`Read`、`Write`(或 `Used`+`Use%`,见 UI)。

---

## 3. UI 展示方案

### 3.1 与现有布局集成

当前底部为 `CPU(ratio) + Network + GPU` 的 `Table.grid`(`layout.py::build_snapshot`)。v1.1:

1. **新增 `Disk` 面板**(FR-3 + FR-6)与 **`Log` 面板**(FR-4)。  
2. **常规宽度(≥ 100 列且高度 ≥ 28)**:建议第二行或扩展列布局,避免四面板横向挤爆;推荐:  
   - **行 1**:`CPU | Network | GPU`(v1.0 不变)  
   - **行 2**:`Disk | Log`(比例约 `1 : 1` 或 `1 : 2`)  
   - 若高度不足,允许 Disk/Log 与现有一行合并策略见 Q-13。  
3. **样式**:沿用 `Panel(..., title=..., box=box.SQUARE, height=...)`。  
4. **缺值**:统一 `N/A` + `dim`(对齐 `_metric_value` / `_network_row` 行为)。  
5. **标签**:`Text(label, style="bold dim")` + 值样式;不新增按键;帮助面板可不加条目。

### 3.2 常规模式草案

```text
┌─ Disk ─────────────────┐  ┌─ Log ──────────────────────────────┐
│ Total 1.0 TB           │  │ 12:01:02  error  sshd: Failed…     │
│ Used  742.3 GB         │  │ 12:00:58  warn   mds: busy…        │
│ Avail 257.7 GB         │  │ 12:00:51  info   nvclock: start    │
│ Use%  ▓▓▓▓▓░  72.5%    │  │ …(共 ≤10 条,单条截断)           │
│ Read  1.2 MB/s         │  │                                    │
│ Write 340 KB/s         │  │                                    │
└────────────────────────┘  └────────────────────────────────────┘
```

### 3.3 compact 模式(width < 100 或 height < 28)

| 面板 | 折叠规则 |
| --- | --- |
| Disk | 优先:`Use%`、`Read`、`Write`;仍不够则仅 `Use%` + `Read`;高度对齐 `_panel_height(compact)`(9)或 stacked 规则 |
| Log | 显示至多 `可用高度 - 2` 条(优先最新);单条更短截断;放不下则整面板 hidden 或 `Log N/A` 单行(见 Q-13) |
| Network / CPU / GPU | **行为与 v1.0 一致**,不得因本增量截断或改比例 |

- compact 下 Disk/Log 允许与 v1.0 Network 一样 **stacked 全宽**(参考 `_network_is_stacked` / `_stacked_network_height`),以 **无横向截断、无高度溢出错乱** 为准。  
- 与 AC-16 相同判定:不出现列被裁切导致标签与值不可读。

### 3.4 异常显示速查

| 场景 | Disk | Log | 网速(FR-5) |
| --- | --- | --- | --- |
| 首拍 | 容量可有;Read/Write `N/A` | 缓存未就绪 `N/A` | Up/Down `N/A` |
| 采集失败 | 行或面板 `N/A` | `N/A` | `N/A` |
| 0 速率/0 空间增量 | `0 B/s` | — | `0 B/s` |
| 无 log 权限 | — | `N/A` | — |

---

## 4. 非功能需求

**NFR-9 性能与资源(增量)**  
- `disk_usage` + `disk_io_counters` 单拍本地耗时 **< 5 ms**(不含可选递归 du)。  
- 同步 `log` 子命令 **不得**每拍执行;TTL 内 0 次子进程;过期时 `timeout ≤ 2 s`(后台)且不阻塞渲染超过 1 拍。  
- 常驻内存:Disk+Log 缓存合计 **< 2 MB**;不新增必需第三方依赖(仅 `psutil` + 标准库)。  
- 10 分钟运行:线程数稳定(公共 IP + log + 可选 du 后台线程,不泄漏)。

**NFR-10 隐私与安全(增量)**  
- 见 FR-4.6;额外:禁止以 root 运行作为设计前提;禁止网络传输 log/磁盘路径以外的用户内容。  
- `subprocess` 一律 `shell=False`、参数列表、带 `timeout`、捕获 `SubprocessError`/`OSError`/`TimeoutError`。

**NFR-11 跨平台**  
- 主验收:**macOS Apple Silicon**;Linux 同等路径(psutil + journal/syslog 分支)。  
- 单位与百分比格式不随平台变化。

**NFR-12 代码风格与一致性**  
- 采集:`collect_disk_info()` / `collect_log_lines()` 返回 frozen dataclass(`DiskInfo`、`LogInfo`),字段可空 + `error`,对齐 `NetworkInfo`/`GpuInfo`。  
- 布局纯函数;渲染不做 IO。  
- ruff:line-length 100、py310;`from __future__ import annotations`。  
- 单测 monkeypatch psutil/subprocess,不依赖真实 root journal。

**NFR-13 CLI(增量)**  
- `--no-disk`:隐藏 Disk 面板(含 Read/Write,若同面板)。  
- `--no-log`:隐藏 Log 面板。  
- 语义对齐 `--no-cpu` / `--no-network`;**默认开启** Disk 与 Log(Q-14 可改)。  
- `--once`:行为与常驻一致;首拍 IO/日志允许 `N/A`。

**NFR-14 依赖**  
- 不修改 `pyproject.toml` 依赖,除非开放问题获批(对齐 AC-24 精神)。

---

## 5. 技术方案建议

### 5.1 推荐库与系统接口

| 需求 | 推荐实现 | 备注 |
| --- | --- | --- |
| home 路径 | `Path.home()` | 失败则 `N/A` |
| 卷容量 | `psutil.disk_usage(str(home))` | total/used/free |
| 磁盘 IO | `psutil.disk_io_counters()` | read_bytes/write_bytes |
| 速率差分 | 两次采样 ÷ `time.monotonic()` 差 | 模块级 tracker,回退不为负 |
| macOS log | `subprocess.run(["log","show",...], timeout=..., capture_output=True, text=True)` | 见 FR-4 |
| Linux log | `journalctl -n 10 ...` → 读 `/var/log/syslog` | 降级链 |
| 单位格式 | 复用 `net.format_bytes` / `format_rate` 或抽公共 `_units` | 保证 FR-5 一致 |
| 递归 home 大小(可选) | `os.scandir` 后台线程 + 超时 + TTL | 默认关 |

### 5.2 模块划分与文件位置

```text
src/gpu_clock/
  disk.py            # 新增:DiskInfo + collect_disk_info()
                     #   disk_usage 卷指标 + disk_io 差分速率(Read/Write)
  syslog.py          # 新增:LogInfo + collect_log_lines()
                     #   平台分支、TTL 缓存、后台拉取、截断、级别识别
  layout.py          # 修改:build_snapshot() 增加 _disk_panel() / _log_panel()
                     #   常规双行与 compact/stacked 规则
  app.py             # 修改:按 no_disk / no_log 分支采集(对齐 no_network)
  cli.py             # 修改:--no-disk、--no-log 与 help
  net.py             # 原则上不改;仅 FR-5.4 允许的 format_* 最小修复
tests/
  test_disk.py       # 单位、差分、回退、disk_usage 降级
  test_syslog.py     # 源选择、timeout、降级、截断、着色、TTL
  test_layout_disk_log.py  # 面板子串、compact
  test_cli.py        # 增补 --no-disk / --no-log(不改旧断言语义)
docs/
  REQUIREMENTS_v1.1_disk_log_io.md  # 本文档
```

### 5.3 数据流

```text
app.py tick
  ├─ collect_network_info()          # v1.0,不变
  ├─ collect_disk_info()             # 每拍 psutil;IO 差分
  │    └─ (可选) background home du  # 默认关闭
  ├─ collect_log_lines()             # TTL 内缓存;过期后台 subprocess
  └─ layout.build_snapshot(..., disk_info=..., log_info=...)
       ├─ _disk_panel()
       └─ _log_panel()
```

### 5.4 CLI 开关

| 参数 | 作用 |
| --- | --- |
| `--no-disk` | 不采集/不渲染 Disk 面板 |
| `--no-log` | 不采集/不渲染 Log 面板 |
| 既有 | `--no-cpu` / `--no-network` / `--no-processes` / `--once` / `--refresh` 不变 |

---

## 6. 验收标准(AC)

> 供 Quick 逐条验收;每条可独立验证。默认环境:macOS Apple Silicon,`nvclocktop` 默认参数,终端 ≥ 100×30,除非步骤另有说明。  
> **编号从 AC-25 起;AC-1…AC-24 仍以 v1.0 文档为准,本表不重复、不改号。**

| 编号 | 验收项 | 验证步骤与判定 |
| --- | --- | --- |
| AC-25 | FR-5 零速率显示 | 单测或注入:速率 0 → 文本恰为 `0 B/s`,不是 `N/A`、不是空。 |
| AC-26 | FR-5 小于 1 KB/s | 注入 512 → `512 B/s`;注入 0.4(若允许 float)→ 按 FR-5.3 固定规则(推荐 `1 B/s`);**不得**出现 `0.0 KB/s`。 |
| AC-27 | FR-5 单位升档 | 注入 2048 → `2.0 KB/s`;5×1024² → `5.0 MB/s`;与 v1.0 AC-12 一致。 |
| AC-28 | FR-5 无需改采集 | 阅读/测试确认:未改 `_RateTracker` 差分与首拍 `N/A` 策略(或修复 diff 仅含 format 边界)。 |
| AC-29 | Disk 面板出现 | 默认运行出现 `Disk` 面板,含 Total/Used/Avail/Use%(或文档允许的标签)。 |
| AC-30 | 容量与系统一致 | 面板 `Total`/`Avail` 与 `df -h ~` 同卷量级一致(允许单位换算差 ≤ 1% 相对误差或显示差)。 |
| AC-31 | 使用率 | `Use%` 与 `used/total*100` 一致(允许 0.1% 舍入);进度条有则 0–100 夹紧。 |
| AC-32 | 非递归默认 | 默认配置下无持续高 IO 的递归扫描(可用活动监视器/`fs_usage` 短观察:主循环期间无大量遍历 home 的行为);文档/实现标明默认只用 `disk_usage`。 |
| AC-33 | Read/Write 首拍 | 冷启动第一拍 `Read`/`Write` 为 `N/A`,第二拍起为数值或 `0 B/s`。 |
| AC-34 | Read/Write 非负 | 单测注入计数回退:出现一拍 `N/A` 后恢复,**任何时刻字符串不含负号速率**。 |
| AC-35 | IO 量级 | 运行中执行 `dd if=/dev/zero of=/tmp/nvclock_io_test bs=1m count=512 && rm /tmp/nvclock_io_test`(注意磁盘空间),1–2 拍内 `Write` 明显 > 0 且单位为 KB/s 或 MB/s。 |
| AC-36 | IO 范围为合计 | 文档与实现注释/帮助不宣称「仅 home 盘」;值 ≥ 单盘写入时的合理量级(Q-12 默认合计)。 |
| AC-37 | Log 面板条数 | 默认运行 `Log` 面板至多 10 行消息;不足 10 则显示实际条数;无 11 行消息体。 |
| AC-38 | macOS log 源 | 正常权限下 `log show --last 2m --style compact --limit 10`(或实现等价命令)结果与面板同源量级;面板有时间或消息文本。 |
| AC-39 | log 缓存不每拍执行 | `--refresh 1` 运行 30 s,用 `ps`/日志计数:`log show`/`journalctl` 启动次数 ≪ 30(建议 ≤ 5 次,TTL 5–10 s)。 |
| AC-40 | log 超时与降级 | monkeypatch 或 PATH 包装让 log 命令 `sleep 30`:面板不冻结超过约定 timeout,显示 `N/A` 或旧缓存,进程不退出、无 traceback。 |
| AC-41 | log 无权限降级 | 使 `/var/log/syslog` 不可读且无 journal:显示 `N/A`,不提权、不写文件,程序继续。 |
| AC-42 | 单条截断 | 构造/注入超长单行:面板行数不增加,单行不撑破宽度,超长以 `…` 结尾。 |
| AC-43 | 级别着色 | 注入含 `error` 与 `warning` 的样本:error 为红系、warning 为黄系(终端无真彩时至少色码/样式可区分或文档记录降级);info 不强制红黄。 |
| AC-44 | log 隐私 | 检查代码与运行:无对 log 的写操作;无将 log 内容发往网络的调用;进程退出后项目目录无新增 log 缓存文件。 |
| AC-45 | `--no-disk` | `nvclocktop --no-disk` 不渲染 Disk 面板;CPU/Network/GPU 行为与基线一致。 |
| AC-46 | `--no-log` | `nvclocktop --no-log` 不渲染 Log 面板;不执行 log 子命令(可 monkeypatch 断言)。 |
| AC-47 | compact 布局 | 终端 90×24 运行:Disk/Log 无横向截断、无高度溢出错乱;按 §3.3 折叠;v1.0 AC-16 仍通过。 |
| AC-48 | `--once` | `nvclocktop --once` 含 Disk/Log 相关输出(或显式 N/A),退出码 0。 |
| AC-49 | 性能 | 默认刷新下单拍 Disk 采集 < 5 ms;Log 缓存命中时单拍无 subprocess;10 分钟线程数稳定。 |
| AC-50 | 测试与回归 | `pytest` 全绿(新增 disk/syslog 测试);`ruff check src tests` 无错误;v1.0 既有测试保持通过。 |
| AC-51 | 依赖 | `pyproject.toml` dependencies 未新增必需包。 |
| AC-52 | FR-5 实现声明 | `net.py` 或测试明确覆盖 FR-5.2/5.3 表;若改代码,仅限 format 边界。 |

---

## 7. 测试要点(供 Codex)

1. **单位表(FR-5)**:`format_rate` 边界:None、0、1、1023、1024、1024²−1、1024²、极大值;断言无 `0.0 KB/s`、无负值。  
2. **IO 差分**:fake `disk_io_counters` + 可控 `monotonic`:首拍 None、正常差分、回退、elapsed≤0。  
3. **disk_usage 降级**:monkeypatch `disk_usage` 抛 `OSError` → `N/A` 不冒泡。  
4. **log 源分支**:platform=Darwin/Linux 走不同命令;Linux 上 journal 失败再读 syslog;全部失败 → `N/A`。  
5. **subprocess 契约**:断言调用带 `timeout=`、`shell=False`;抛 `TimeoutError`/`CalledProcessError` 被捕获。  
6. **TTL 缓存**:伪造时间,TTL 内不调用 subprocess,过期后调用一次;并发只允许一个 in-flight。  
7. **截断与着色**:长字符串;`error`/`warning`/`info` 样式函数或 rich Text 分段。  
8. **隐私**:grep 测试源无 `open(..., "w")` 写 log、无 `urllib` 传 log body。  
9. **布局快照**:固定 `DiskInfo`/`LogInfo` → `build_snapshot` 子串(`Disk`、`Use%`、`Read`、`Log`、`N/A`);compact/常规各一。  
10. **CLI**:`build_parser()` 解析 `--no-disk`、`--no-log`;与 `--no-network` 并存。  
11. **递归 du(若 Q-9 开)**:超时丢弃、TTL、单线程、PermissionError 降级。  
12. **回归**:不改 v1.0 AC-1…24 相关断言语义;`test_net.py` 仅在 FR-5.4 允许范围内改 format 断言。

测试原则:不依赖外网、不依赖真实 root、不修改既有无关测试。

---

## 8. 开放问题

| 编号 | 问题 | 建议默认 | 需要谁拍板 |
| --- | --- | --- | --- |
| Q-8 | Use% 显示一位小数还是整数? | 一位小数(`72.5%`) | Quick |
| Q-9 | 是否默认递归统计 home 目录自身大小? | **否**;仅卷 `disk_usage` | Quick |
| Q-10 | Log 拉取 TTL 与无缓存占位文案? | TTL 8 s;占位 `N/A` dim | Quick |
| Q-11 | `--no-disk` 是否同时关闭 Read/Write? | 是,同面板整关 | Quick |
| Q-12 | IO 为全盘合计还是 home 所在盘? | **全盘合计** | Quick |
| Q-13 | 常规模式 Disk/Log 放第二行还是挤进第一行?;compact 是否 stacked? | 第二行;compact stacked(高度允许时) | MiniMax 定,Quick 按 AC-47 |
| Q-14 | Disk/Log 默认开启还是默认关闭? | 默认开启 | Quick |
| Q-15 | `< 1 B/s` 正值显示 `1 B/s` 还是 `0 B/s`? | `1 B/s`(仅正值) | MiniMax 可定,须写入测试 |
| Q-16 | Log 面板是否显示来源平台/命令名? | 不显示,只显示消息行 | Quick |

---

## 9. 交付物清单

- [ ] `src/gpu_clock/disk.py`(新增:卷容量 + IO 速率)
- [ ] `src/gpu_clock/syslog.py`(新增:log 读取与缓存)
- [ ] `layout.py` / `app.py` / `cli.py` 最小改动接入(`--no-disk`、`--no-log`)
- [ ] `net.py` 仅在 FR-5.4 必要时做 format 最小修复(默认无 diff)
- [ ] `tests/test_disk.py`、`tests/test_syslog.py` 及布局/CLI 增补
- [ ] 不改 `docs/REQUIREMENTS_ip_traffic.md`;不新增必需依赖
- [ ] Codex:测试报告(AC-25…AC-52 逐条结果)
- [ ] Quick:按 §6 验收并签署;关闭或接受 Q-8…Q-16
