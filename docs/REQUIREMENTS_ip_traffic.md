# 需求文档:当前 IP 与 Internet Traffic 模块

- 项目:nvclocktop(gpu-clock)
- 文档版本:v1.1
- 状态:待开发(MiniMax 实现)→ 测试(Codex)→ 验收(Quick)
- 本文档仅为需求,不包含实现代码;开发时不得修改本需求之外的既有行为。

## v1.1 变更说明(增量,供开发方识别)

v1.0 内容(Network 模块:FR-1、FR-2、AC-1…AC-24)保持不变,MiniMax 可按原范围继续开发。v1.1 **仅追加/扩展**以下增量:

| 增量 | 位置 | 说明 |
| --- | --- | --- |
| 磁盘占用 | 新增 **FR-3**、§4.4/§4.5、NFR-9、AC-25…、§6.1/§6.2/§6.3、`--no-disk`、测试要点 11–14、Q-8…Q-10、交付物 | home 所在卷容量/已用/可用/使用率;递归目录大小的评估与推荐方案 |
| 运行日志 | 新增 **FR-4**、§4.6/§4.7、NFR-10、AC 起续、§6.1/§6.2/§6.3、`--no-log`、测试要点 15–18、Q-11…Q-13、交付物 | 最新 10 条本机 log,来源/权限/降级/着色/缓存/隐私 |
| 范围与目标 | §1.2、§2.1、§2.2 | 追加上述两项 |
| UI | §4.1、§4.2 | 追加 Disk/Log 面板位置与常规/compact 布局 |
| 验收 | §7 | **仅新增 AC-25 起**;AC-1…AC-24 编号与内容不变 |

开发建议顺序:v1.0 Network(AC-1…24)→ v1.1 Disk/Log(AC-25 起);两者可并行,接入点同为 `layout.py` / `app.py` / `cli.py`。

---

## 1. 背景与目标

### 1.1 背景

`nvclocktop` 是一个全屏终端时钟与状态仪表盘,已有模块:

| 模块 | 文件 | 职责 |
| --- | --- | --- |
| CPU | `src/gpu_clock/cpu.py` | `collect_cpu_info()` 返回 frozen dataclass `CpuInfo` |
| GPU | `src/gpu_clock/gpu.py` | `collect_gpu_info()` 返回 `GpuInfo`,不可用时带 `error` 字段 |
| 布局 | `src/gpu_clock/layout.py` | `build_snapshot()` 用 rich 组装时钟头 + 底部面板 |
| 入口 | `src/gpu_clock/app.py` | 按 `--refresh` 间隔循环采集并刷新 `Live` |
| CLI | `src/gpu_clock/cli.py` | argparse 参数,已有 `--no-cpu`、`--no-processes` 等开关 |

技术栈:Python ≥ 3.10,`psutil`、`rich`、`pyfiglet`,pytest + ruff,macOS 与 Linux 双平台。

用户希望在同一仪表盘中看到**当前 IP 地址**与 **Internet Traffic(网络流量)**,以便把终端当作常驻状态屏时一并掌握网络状况。

### 1.2 目标

1. 新增网络模块,展示当前本机 IP(内网 IPv4/IPv6、网卡名;公网 IPv4/IPv6 可选)。
2. 新增网络流量展示:实时上行/下行速率、累计流量。
3. (v1.1)新增 home 目录磁盘占用展示:所在卷总容量/已用/可用/使用率;评估并明确是否统计 home 目录自身递归大小。
4. (v1.1)新增本机运行 log 展示:仅最新 10 条,含来源选择、权限降级、截断与级别着色、缓存与隐私约束。
5. 与现有面板在视觉、刷新节奏、异常处理、CLI 开关上保持一致。
6. 不引入新的必需第三方依赖(优先 `psutil` + 标准库)。
7. 附带可逐条验证的验收标准(AC)与测试要点,供 Codex 测试、Quick 验收。

---

## 2. 范围与非目标

### 2.1 范围内

- 本机各网卡的 IPv4 / IPv6 地址与网卡名展示。
- 默认路由对应网卡(主网卡)的识别与优先展示。
- 公网 IP(IPv4 为主,IPv6 可选)的查询、缓存与失败降级。
- 实时上行/下行速率、开机以来累计流量。
- 单位自动换算(B/KB/MB/GB)。
- (v1.1)home 目录所在磁盘卷的总容量/已用/可用/使用率;home 目录递归大小的评估(推荐方案见 FR-3.5)。
- (v1.1)本机最新 10 条运行日志的读取、截断、级别着色与降级显示。
- 布局集成(常规模式 + compact 模式)、异常/无网络显示。
- CLI 开关与帮助文案、单元测试。

### 2.2 非目标(本版本不做)

- 历史流量曲线、持久化存储、导出 CSV/JSON。
- 按进程/按连接的流量拆分。
- 流量告警、限额提醒、计费统计。
- IPv6 公网地址的强制展示(有则显示,无则省略,见 FR-2)。
- (v1.1)磁盘历史趋势、目录树浏览、按文件类型的占用拆分。
- (v1.1)log 的持久化落盘、上传、远程采集;log 搜索/过滤/翻页交互。
- Windows 原生终端支持(项目本身不支持)。
- Web UI、配置文件、鼠标交互。
- 修改现有 CPU/GPU 面板的行为或视觉。
- 中文 UI 文案(沿用项目英文 UI 约定)。

---

## 3. 功能需求

### 3.1 当前本机 IP(FR-1 组)

**FR-1.1 内网 IPv4**
系统必须展示默认路由网卡(下称"主网卡")的内网 IPv4 地址(若存在),格式如 `192.168.1.23`。

**FR-1.2 网卡名**
必须展示主网卡名称(如 macOS 的 `en0`、`en0`/`en7`,Linux 的 `eth0`、`wlp3s0`、`enp0s31f6`)。展示顺序:主网卡优先,其余非回环、非虚拟活跃网卡次之;回环 `lo`/`lo0` 一律排除。

**FR-1.3 IPv6(内网)**
- 主网卡存在全局或链路本地 IPv6 时展示;仅展示一个(优先全局地址,其次 `fe80::` 链路本地,链接本地展示时标注后缀,如 `fe80::1%en0` 可简化为 `fe80::1`)。
- 无 IPv6 时该行显示 `N/A`(dim 样式),与现有 `CpuInfo` 缺值处理一致。

**FR-1.4 公网 IPv4**
- 必须支持查询公网 IPv4,结果单独一行展示,标签 `Public`。
- 查询方式见 NFR-6;失败时显示 `N/A`,不得显示空白或抛异常。

**FR-1.5 公网 IPv6**
- 本机具备公网 IPv6 时展示,无则省略该行(不是 `N/A`)。
- 是否默认开启见开放问题 Q-1;默认建议:与公网 IPv4 同一开关控制,有则显示。

**FR-1.6 多网卡**
- 面板内最多列出 3 个网卡(主网卡 + 2 个),超出部分以 `+N more` 省略,避免撑破布局。
- 每个网卡一行:`网卡名 + IPv4 (+ IPv6 同行或折叠)`;具体排布由布局实现按列宽决定,但信息不得丢失主网卡。

**FR-1.7 数据来源一致性**
内网 IP 采集必须来自本机系统接口(psutil 或等价系统接口),不得通过外部服务获取内网地址。

### 3.2 Internet Traffic(FR-2 组)

**FR-2.1 实时速率**
- 展示当前上行速率(`Up`)与下行速率(`Down`)。
- 计算方式:相邻两次采集之间 `bytes_sent` / `bytes_recv` 的增量 ÷ 时间差(以 `time.monotonic()` 计)。
- 首次采集(无上一次基准)时速率显示 `N/A`,第二次采集起显示数值。

**FR-2.2 累计流量**
- 展示自系统启动以来的累计发送/接收字节数(`psutil.net_io_counters()` 的 `bytes_sent`/`bytes_recv`,全网卡合计)。
- 标签:`Sent` / `Recv`。
- 说明:计数器随重启清零,UI 不需标注,但文档与测试需知悉。

**FR-2.3 刷新间隔**
- 流量速率与 IP 展示跟随全局 `--refresh`(默认 1.0s,下限 0.1s,与 `app.py::_refresh_interval` 现有逻辑一致)。
- 公网 IP 查询不随每拍执行:缓存 TTL ≥ 300 秒(建议 600 秒),TTL 内直接用缓存;过期后异步或同步刷新,失败保留旧值并显示,无旧值则 `N/A`。

**FR-2.4 单位自动换算**
- 速率与累计流量均按 1024 进制自动选择单位:`B`、`KB`、`MB`、`GB`(文案遵循用户指定的 KB/MB/GB 命名,实际按 1024 换算,与现有 GiB/MiB 数值习惯一致)。
- 规则:`< 1024` 显示 `N B`(整数);`< 1024²` 显示 `N.N KB`;`< 1024³` 显示 `N.N MB`;否则 `N.N GB`。速率附 `/s` 后缀,如 `1.2 MB/s`、`856 B/s`。
- 0 速率显示 `0 B/s`,不得显示 `N/A`。

**FR-2.5 计数异常**
- 采集失败或 `net_io_counters()` 返回 `None`:速率与累计均显示 `N/A`,面板不崩溃,下一拍自动恢复。
- 计数器回退(重启/异常)时,以本拍为新基准,速率显示 `N/A` 一拍后恢复,不得出现负速率。

**FR-2.6 聚合范围**
- 速率与累计默认为**全网卡合计**(与 `net_io_counters()` 默认一致)。是否按主网卡过滤见开放问题 Q-2;默认建议:合计,实现简单且符合"Internet Traffic"总量语义。

---

## 4. UI 展示方案

### 4.1 与现有界面集成

- 位置:底部面板行。当前 `layout.py::build_snapshot` 为 `CPU(ratio=1) + GPU(ratio=2)` 的 `Table.grid`。新增 `Network` 面板,作为第三列;比例建议 `CPU 1 / Net 1 / GPU 2`,在常规宽度(≥ 100 列)下三列并排。
- 样式:沿用 `Panel(..., title="Network", box=box.SQUARE, height=_panel_height(compact))`,高度与 CPU/GPU 面板一致(常规 14 行,compact 9 行)。
- 行标签风格与现有一致:`Text("Up", style="bold dim")` + 值 `Text(..., style="bold green")` 等;缺值统一 `N/A` + `dim`。
- 颜色建议(不强制,验收只查可读性):Up `magenta`、Down `green`、IP `cyan`、累计 `white`、异常 `dim`。
- 时钟头部、帮助面板(`H`)不变;帮助面板可不加网络相关快捷键(无新按键)。

### 4.2 布局草案(常规模式)

```text
┌─ Network ─────────────────────┐
│ If     en0                    │
│ IPv4   192.168.1.23           │
│ IPv6   2001:db8:...:1a2b          │
│ Public 203.0.113.7            │
│ Up     ▓▓▓▓░░░░  1.2 MB/s     │
│ Down   ▓▓▓▓▓▓░░  5.6 MB/s     │
│ Sent   12.3 GB                 │
│ Recv   104.5 GB                │
└───────────────────────────────┘
```

说明:

- 速率行可复用现有 `_status_bar` / `_metric_bar` 风格进度条(需要参考基准,见开放问题 Q-3);若无基准,首版允许纯文本数值,不强制进度条。
- compact 模式(width < 100 或 height < 28):仅保留 `If`、`IPv4`、`Up`、`Down` 四行(公网与 IPv6 折叠);若三列放不下,允许 Network 面板在 compact 下改为与 CPU 同列上下排列或隐藏公网行——以不出现横向截断/换行错乱为准。

### 4.3 异常与无网络显示

| 场景 | 显示 |
| --- | --- |
| 网线/Wi-Fi 断开、无活跃网卡 | `If N/A`,IP 行 `N/A`,速率 `0 B/s` 或 `N/A`,累计仍显示系统计数 |
| 内网 IP 获取失败 | 对应行 `N/A`,面板其余行正常 |
| 公网 IP 查询失败(断网/超时/被墙) | `Public N/A`;有缓存则显示缓存值;**不得**阻塞刷新循环超过 1 次 tick |
| 无 IPv6 | IPv6 行 `N/A` 或省略(FR-1.3/FR-1.5) |
| 采集抛出任意异常 | 捕获后返回空/`N/A` 数据,与 `collect_gpu_info` 失败返回 `error` 的模式一致,禁止冒泡到渲染循环 |

---

## 5. 非功能需求

**NFR-1 性能与资源占用**
- 内网 IP + 流量采集每拍耗时:P95 < 10 ms,且最慢一拍 < 50 ms(psutil 本地调用)。(2026-11-27 修订:原「每拍 < 10 ms」因操作系统调度偶发超阈无法保证,经用户批准改为本标准。)
- 公网 IP 查询超时 ≤ 2 s,且不阻塞主循环(见 NFR-4)。
- 不引入除 `psutil`/标准库外的必需运行时依赖;不得新增重量级 HTTP 客户端库(用 `urllib.request` 即可)。
- 常驻内存增量可忽略(目标 < 5 MB)。

**NFR-2 刷新频率**
- 跟随 `--refresh`;默认 1 s 一拍时,速率应平滑无明显抖动到不可读;0.1 s 极端刷新下不得累积线程/连接泄漏。

**NFR-3 跨平台 / macOS 兼容**
- 主开发与验收平台:**macOS(Apple Silicon 优先)**;Linux 为同等实现路径(psutil 跨平台)。
- 网卡命名差异(en0 vs eth0)、`net_if_addrs()` 地址族差异(AF_INET/AF_INET6)必须兼容。
- 默认路由识别需同时支持 macOS 与 Linux(见技术方案)。

**NFR-4 隐私与公网 IP 查询**
- 仅发起 HTTPS GET 到返回明文 IP 的端点,不上传任何本机标识、主机名、内网 IP、MAC。
- User-Agent 使用固定值(如 `nvclocktop/<version>`),不携带额外头。
- 任一端点失败自动切换下一个;全部失败则降级 `N/A` 或沿用缓存。
- 公网查询结果仅存内存缓存,不写磁盘、不记日志(日志若存在也不得打印完整公网 IP 以外的敏感信息;公网 IP 本身允许显示)。
- 禁止在 UI 或异常信息中回显内网 IP 到外部服务。

**NFR-5 不依赖不可靠第三方**
- 至少配置 2 个以上独立公网 IP 端点(建议:Cloudflare `https://cloudflare.com/cdn-cgi/trace` 的 `ip=` 字段、`https://api.ipify.org`、`https://ifconfig.me/ip` 三选二以上),顺序故障转移。
- 端点列表集中在一处常量,便于替换。
- 任一端点不可用时整体功能仍可用;全部不可用时功能降级但程序不退出。

**NFR-6 公网 IP 查询方式(规范)**
- 协议:HTTPS(不得用 HTTP 明文)。
- 解析:响应体去空白后须能通过 `ipaddress` 模块校验为合法 IP,否则视为该端点失败。
- 缓存:TTL 默认 600 s(可接受 300–900 s 区间)。
- 降级顺序:缓存有效 → 端点逐个尝试 → `N/A`。

**NFR-7 代码风格与一致性**
- 采集函数:`collect_network_info(...)` 返回 frozen dataclass(如 `NetworkInfo`),字段全部可空/带 `available` 或 `error`,对齐 `GpuInfo` 模式。
- 布局纯函数化:渲染不直接做 IO。
- ruff:line-length 100、target py310;类型标注齐全(`from __future__ import annotations`)。
- 单测不依赖真实网络(公网查询可 monkeypatch)。

**NFR-8 CLI**
- 新增开关:`--no-network`(隐藏 Network 面板),语义对齐 `--no-cpu`。
- `--once` 模式下网络模块行为与常驻模式一致(单次采集,速率 `N/A` 可接受)。
- 不新增必填参数;默认开启网络面板(开放问题 Q-4 可改默认值)。

---

## 6. 技术方案建议

### 6.1 推荐库与系统接口

| 需求 | 推荐实现 | 备注 |
| --- | --- | --- |
| 内网 IP + 网卡名 | `psutil.net_if_addrs()` | 过滤 `AF_INET`/`AF_INET6`,排除 loopback |
| 网卡活跃状态 | `psutil.net_if_stats()` | 过滤 down 的网卡 |
| 主网卡识别 | ① 默认路由:macOS/Linux 读系统路由;② 兜底:UDP connect 技巧 | 见下 |
| 流量计数 | `psutil.net_io_counters()` | `bytes_sent`/`bytes_recv` |
| 速率 | 两次采集差分 ÷ `time.monotonic()` 差 | 模块内保存上一次基准 |
| 公网 IP | `urllib.request.urlopen(url, timeout=2)` | 标准库,多端点故障转移 |
| IP 合法性 | `ipaddress.ip_address()` | 标准库校验 |

**主网卡识别建议(按优先级):**

1. Linux:解析 `/proc/net/route` 找目的 `00000000` 的接口;或 `ip route`。
2. macOS:`subprocess.run(["route", "-n", "get", "default"], timeout=1)` 解析 `interface:` 行(项目已有 `sysctl`/`system_profiler` 子进程先例,须带 timeout 与异常捕获)。
3. 兜底:创建 UDP socket `connect(("8.8.8.8", 80))` 后 `getsockname()` 取本地 IPv4(不发包),再反查网卡名。
4. 全部失败:取第一个非 loopback、状态 up、有 IPv4 的网卡。

### 6.2 模块划分与文件位置

```text
src/gpu_clock/
  net.py            # 新增:NetworkInfo dataclass + collect_network_info()
                    #   内网 IP、主网卡、流量计数、公网 IP(带缓存)、速率差分
  layout.py         # 修改:build_snapshot() 增加 _network_panel();CLI 开关接入
  app.py            # 修改:采集处按 args.no_network 分支(对齐 no_cpu)
  cli.py            # 修改:--no-network 参数与 help 文案
tests/
  test_net.py       # 新增:单位换算、差分速率、降级、路由解析(monkeypatch)
docs/
  REQUIREMENTS_ip_traffic.md  # 本文档
```

- `net.py` 内部建议再拆私有函数:`_default_interface()`、`_local_addresses()`、`_public_ip()`、`_format_rate()`、`_format_bytes()`,便于单测。
- 公网缓存放模块级或 `collect_network_info` 持有的可变缓存对象(注意 frozen dataclass 只冻结果,不冻缓存容器);并发方面:单线程 tick 模型下无需锁,若用后台线程拉公网 IP 则需 `threading.Lock` 保护缓存。

### 6.3 数据流

```text
app.py tick
  └─ collect_network_info(prev_snapshot?, refresh_interval?)
       ├─ psutil net_if_addrs / net_if_stats / net_io_counters   (每拍,本地)
       ├─ _default_interface()                                   (每拍或缓存 30s)
       └─ _public_ip()                                           (TTL 600s,失败转移)
  └─ layout.build_snapshot(..., network_info=...)
       └─ _network_panel() → rich Panel
```

---

## 7. 验收标准(AC)

> 供 Quick 逐条验收;每条须可独立验证。默认环境:macOS Apple Silicon,`nvclocktop` 默认参数,终端 ≥ 100×30。

| 编号 | 验收项 | 验证步骤与判定 |
| --- | --- | --- |
| AC-1 | Network 面板出现 | 运行 `nvclocktop`,底部出现标题为 `Network` 的面板,与 CPU、GPU 并排,`box.SQUARE` 风格一致。 |
| AC-2 | 内网 IPv4 正确 | 面板显示的 IPv4 与 `ifconfig`/`ipconfig getifaddr en0` 一致;格式为点分四段。 |
| AC-3 | 网卡名正确 | 显示的接口名与系统默认路由接口一致(macOS 执行 `route -n get default` 对比)。 |
| AC-4 | 排除回环 | 面板任何位置不出现 `127.0.0.1`、`::1`、接口 `lo`/`lo0`。 |
| AC-5 | IPv6 展示/降级 | 本机有 IPv6 时显示一串合法 IPv6;无 IPv6 时对应行为 `N/A` 或省略,不显示空白。 |
| AC-6 | 公网 IPv4 | 断网以外状态下,`Public` 行与访问 `https://api.ipify.org` 的结果一致;或显示缓存值/`N/A`(见 AC-8)。 |
| AC-7 | 公网查询不阻塞 | 断网时启动程序,主循环仍按 `--refresh` 正常刷新时钟与其它面板,无卡死、无 traceback;`Public` 显示 `N/A`。 |
| AC-8 | 公网失败降级 | 阻断全部公网端点(如 hosts 屏蔽或断网):首次显示 `N/A`;网络恢复且 TTL 过期后自动变为有效 IP;全程程序不退出。 |
| AC-9 | 公网缓存 TTL | 正常网络下连续观察 10 分钟,公网 IP 端点请求次数 ≤ 2 次(10 分钟 / 600s + 首次);可用代理或日志计数验证。 |
| AC-10 | 下行速率非零 | 运行期间执行 `curl -o /dev/null https://example.com` 大文件下载,随后 1–2 拍内 `Down` 显示 > 0 且带 `/s`。 |
| AC-11 | 上行速率非零 | 运行期间执行上传(如 `curl -F a=@大文件 https://httpbin.org/post` 或本地局域网传输),`Up` 显示 > 0。 |
| AC-12 | 速率单位换算 | 单元测试覆盖:0 → `0 B/s`;512 → `512 B/s`;2048 → `2.0 KB/s`;5×1024² → `5.0 MB/s`;3×1024³ → `3.0 GB/s`。 |
| AC-13 | 累计流量 | `Sent`/`Recv` 数值 ≥ 0,与 `netstat -ib` 或 `net_io_counters()` 量级一致(允许单位换算差异);重启程序不清零(系统计数)。 |
| AC-14 | 首拍速率 | 冷启动后第一拍 `Up`/`Down` 为 `N/A` 或 `0 B/s`(二选一,实现定一种并写入测试),第二拍起为数值;不得出现负数。 |
| AC-15 | 无网络显示 | 关闭 Wi-Fi/网线:面板不崩溃,IP 行 `N/A`,速率 `N/A` 或 `0 B/s`,恢复网络后 2 拍内自动恢复显示。 |
| AC-16 | compact 布局 | 终端调到 90×24 运行:无横向截断、无面板高度溢出导致的错乱;Network 面板按 §4.2 折叠或隐藏次要行。 |
| AC-17 | `--no-network` | `nvclocktop --no-network` 不渲染 Network 面板;CPU/GPU 行为与基线一致。 |
| AC-18 | `--once` | `nvclocktop --once` 输出包含 Network 信息且进程退出码 0。 |
| AC-19 | `--refresh` 跟随 | `nvclocktop --refresh 0.5` 时流量数值约每 0.5 s 变化;`--refresh 2` 时约每 2 s 变化。 |
| AC-20 | 性能 | 默认刷新下,单拍采集 `collect_network_info()` 耗时 **P95 < 10 ms 且最大值 < 50 ms**(至少 600 拍实机采样;pytest 计时或临时打点);无每拍新建未关闭的 socket/线程泄漏(跑 10 分钟后线程数稳定)。(2026-11-27 修订,经用户批准;原标准为每拍 < 10 ms。) |
| AC-21 | 隐私 | 抓包或代理确认:公网查询仅 HTTPS、仅目标 IP 端点、请求体/头不含内网 IP、主机名、MAC。 |
| AC-22 | 测试与静态检查 | `pytest` 全绿(含新增 `tests/test_net.py`);`ruff check src tests` 无错误。 |
| AC-23 | 回归 | 既有 `tests/test_app.py`、`test_cli.py`、`test_cpu.py`、`test_gpu.py`、`test_layout.py`、`test_theme.py`、`test_figlet.py` 全部保持通过;`--no-cpu`、`--no-processes`、`H` 帮助、`Q` 退出行为不变。 |
| AC-24 | 依赖 | `pyproject.toml` 的 `dependencies` 未新增必需包(仅允许原本已有的 psutil/rich/pyfiglet;若确需新增须先更新本文档开放问题并获批)。 |

---

## 8. 测试要点(供 Codex)

1. **单位换算表驱动测试**:`_format_bytes` / `_format_rate` 边界值(1023、1024、1024²−1、1024²、极大值)。
2. **速率差分**:注入两次 fake counters + 可控时间,验证公式、首拍 `N/A`、计数回退不产生负速率。
3. **公网降级**:monkeypatch `urllib.request.urlopen` 依次抛 `TimeoutError` / 返回非法体 / 返回合法 IP,验证故障转移顺序与最终 `N/A`/缓存。
4. **TTL 缓存**:伪造时间戳,验证 TTL 内不再发起请求、过期后重新请求。
5. **主网卡解析**:macOS `route -n get default` 输出样本、Linux `/proc/net/route` 样本、全部失败时的兜底分支(monkeypatch `subprocess.run` / 文件读取)。
6. **地址过滤**:mock `net_if_addrs` 含 lo0、down 网卡、IPv6-only 网卡,验证过滤与排序(主网卡优先、最多 3 个)。
7. **布局快照**:给定固定 `NetworkInfo` 调 `build_snapshot`,断言关键子串出现(`Network`、`Up`、`N/A` 等);compact/非 compact 各一。
8. **CLI**:`build_parser()` 解析 `--no-network`;`--once` 退出码 0。
9. **异常注入**:collect 内各 psutil 调用 monkeypatch 抛 `OSError`,断言不冒泡、返回降级对象。
10. **手动/端到端**(可选):真实 macOS 上按 AC-10/AC-11 造流量,肉眼核对速率量级。

测试原则:不依赖真实外网;时钟类测试沿用现有 monkeypatch 风格;不修改既有测试的断言。

---

## 9. 开放问题

| 编号 | 问题 | 建议默认 | 需要谁拍板 |
| --- | --- | --- | --- |
| Q-1 | 公网 IPv6 是否默认展示? | 默认展示(有则显示,无则省略) | Quick |
| Q-2 | 流量按全网卡合计还是仅主网卡? | 全网卡合计 | Quick |
| Q-3 | 速率是否必须带进度条? | 首版纯文本即可;有可靠基准后再加条 | MiniMax 实现时定,Quick 验收按 AC 允许两者 |
| Q-4 | Network 面板默认开启还是默认关闭? | 默认开启,`--no-network` 可关 | Quick |
| Q-5 | 单位文案用 KB/MB/GB(1024 进制)还是 KiB/MiB/GiB? | 按需求原文 KB/MB/GB,内部 1024 进制 | 已定:KB/MB/GB |
| Q-6 | 公网 IP 端点具体清单与顺序? | cloudflare trace → api.ipify.org → ifconfig.me | MiniMax 实现时定,须 ≥ 2 个且 HTTPS |
| Q-7 | compact 下三列放不下时:隐藏 Network、折叠行、还是改为第 2 行? | 优先折叠行;仍不够则 compact 隐藏 IPv6/公网 | MiniMax 定,验收按 AC-16 只查不截断 |

---

## 10. 交付物清单

- [ ] `src/gpu_clock/net.py`(新增)
- [ ] `layout.py` / `app.py` / `cli.py` 最小改动接入
- [ ] `tests/test_net.py`(新增,覆盖 §8)
- [ ] `pyproject.toml` 仅在获批时变更依赖
- [ ] Codex:测试报告(AC-1…AC-24 逐条结果)
- [ ] Quick:按 §7 验收并签署
