# Network v1.0 独立测试报告

**结论：17 项通过、6 项失败、1 项需人工。** 发现 7 个缺陷或确定的边界风险（1 高、6 中）。其中 AC-6 的独立参考地址不一致是实测未过项，尚未归因为实现缺陷。建议修复后复验，不以 297 项单测全绿代替验收。

- 日期：2026-11-26（Asia/Singapore）。环境：macOS Apple Silicon（Apple M5 Pro），项目 `.venv`，Python 3.12.13、pytest 9.2.0。对照为 Git `HEAD` `bad703b`，被测对象为当前工作树（含未跟踪的新模块及测试）。
- 范围：FR-1、FR-2、§4、NFR-1～8、AC-1～24 和 §8。**不测试或评级 v1.1 的磁盘占用、运行日志、FR-3/4 和 AC-25 起。**
- 判定：实际结果优先；可控故障替身能直接证明程序缺陷，但不等同于物理断网、Linux 真机或线上的抓包结果。截图式代码块取自实际终端输出，去掉重复边框、部分填充与时钟字形，IP 脱敏。所有端到端测试加 `--no-cpu`；需要 CPU 同屏时注入固定 `CpuInfo`，不改仓库代码。
- 操作边界：真实外网只做现有公网 IP 查询和受控 HTTPS 下载；没有上传文件、切换接口、修改代理或路由，也没有提交或发布。pytest/Ruff 之外的探针以内联 Python 执行。

## 1. 验收结果

| AC | 结论 | 证据 |
|---|---|---|
| 1 | 通过 | 140×40 实机 Network 与 GPU 并排；固定 CPU/GPU fixture 为 `CPU / Network / GPU` 同一行，`box.SQUARE`，14 行面板。 |
| 2 | 通过 | 实际 `IPv4` 与 `ipconfig getifaddr en0` 相同，点分四段。 |
| 3 | 通过 | 本机 `route -n get default` 输出 `interface: en0`，与 `If en0` 一致。Linux 多默认路由反例另见 D5，不外推此本机结果。 |
| 4 | 通过 | 真机面板无回环；注入 `lo0`/`127.0.0.1`/`::1` 后被排除；`tests/test_net.py:384`。 |
| 5 | 失败 | 本机 `--no-cpu` 能显示合法链路本地 IPv6；无 IPv6 fixture 显示 `N/A`。但 140×40 三栏中合法长 IPv6 被 `…` 截断，无法作为合法地址读取（D2）。 |
| 6 | 失败 | 冷启动实际取到 ipify 的 IPv4，显示与该次响应逐字一致；但随后两次独立对照连接分别比对不等。按独立参考值验收未通过；未证实是代码缺陷，需固定出口复验（§3、§7）。 |
| 7 | 通过 | 伪终端依次模拟 3 个端点各超时 2 秒。2 秒刷新采集戳 `0.501→2.583→4.583 s`，`Public N/A`，无 traceback，`Q` 退出 0。故障注入未关闭网卡。 |
| 8 | 通过 | 假时钟+替身：三端点全超时后 `N/A`，过期后第二端点成功，下一轮全失败保留成功缓存。真实物理恢复未执行（D3/§7）。 |
| 9 | 通过 | 真实网络前 600 秒内 1 次请求；第二次在 601.003 秒，602.006 秒内共 2 次，无重定向事件。 |
| 10 | 通过 | 真机下载 2,097,152 B、HTTP 200；开始后第 1/2 拍 `Down` 均非零，另做真实 CLI 渲染对照，见 §4。 |
| 11 | 无法自动验证（需人工） | 下载带来的 ACK/背景 `Up` 不构成受控上传验收。按用户限制未上传文件；见 §7。 |
| 12 | 通过 | 要求的五组速率均匹配；边界和真实计数范围内极大值见 §5。 |
| 13 | 通过 | `psutil.net_io_counters()` 实际读数 5,254,455,296 / 6,231,747,584 B，对应面板 4.9 / 5.8 GB；独立进程再次渲染仍为系统累计。 |
| 14 | 通过 | 三个冷启动样本首拍 `Up/Down N/A`；实际常驻第二次采集为数值；回退替身复位一拍，无负速率。 |
| 15 | 失败 | 无可用网卡替身仍显示已缓存公网 IP，且当聚合计数变化时给出正速率；默认路由缓存还可滞后 30 秒（D3）。未物理断网。 |
| 16 | 通过 | 实际 90×24 输出 24 行、最大 90 列，Network 下置独占一行，只保留 `If/IPv4/Up/Down`；伪终端有可见的底边和完整 Network 行。Rich 实时居中可左右留边。 |
| 17 | 失败 | 开关确实禁用渲染、采集及等待；短 GPU 名固定输入与 HEAD 字节一致，但 90×24 长标题改变，即使关闭 Network（D1）。 |
| 18 | 通过 | 真实 `--once --no-cpu` 宽屏和 compact 均有 Network、退出码 0；挂起请求替身也在 1.887 秒进程墙钟时间内退出 0。 |
| 19 | 通过 | `--refresh 0.5` 稳定段间隔约 0.43–0.56 s；`--refresh 2` 稳定段为 2.082 / 2.000 s。启动采集、H 切换产生的额外采样另计。 |
| 20 | 通过 | 默认 1 s 真机 603 拍均 <10 ms（最大 9.538 ms）；600 秒时命名 worker 为 0，峰值 1。短测无 FD 累积；同步慢路由仍有边界风险 D7。 |
| 21 | 失败 | 三个初始请求目标均为 HTTPS；实测应用层 GET、固定 UA、无请求体。但生产默认重定向策略接受转往 HTTP 或名单外主机，未限制最终目的地（D4）；没有声称做了线级抓包。 |
| 22 | 通过 | `297 passed in 0.26s`；`All checks passed!`；两项退出码均为 0。 |
| 23 | 失败 | 全部既有测试通过；`H/Q` 和 `--no-cpu/--no-processes` 实际运行。CPU/GPU 采集文件无 diff，但 GPU 显示逻辑确有修改且 `--no-network` 可复现回归（D1）。 |
| 24 | 通过 | `git diff HEAD -- pyproject.toml` 无输出，status 未列出该文件，`dependencies` 未改。 |

## 2. pytest 和 Ruff 实际输出

命令：`PYTHONDONTWRITEBYTECODE=1 .venv/bin/pytest -p no:cacheprovider`；`.venv/bin/ruff check src tests`。第一次 pytest 在只读沙箱无法创建捕获用临时文件；以下是获准后真实运行的输出。`-p no:cacheprovider` 不改变测试收集范围，不写 `.pytest_cache`。

```text
============================= test session starts ==============================
platform darwin -- Python 3.12.13, pytest-9.2.0, pluggy-1.7.0
rootdir: /Users/cong/Documents/AI_Project/gpu-clock
configfile: pyproject.toml
testpaths: tests
collected 297 items

tests/test_app.py ...                                                    [  1%]
tests/test_cli.py ..                                                     [  1%]
tests/test_cpu.py ..                                                     [  2%]
tests/test_figlet.py .                                                   [  2%]
tests/test_gpu.py ...                                                     [  3%]
tests/test_layout.py ................................................... [ 20%]
...............................                                          [ 31%]
tests/test_net.py ...................................................... [ 49%]
....                                                                     [ 50%]
tests/test_theme.py .................................................... [ 68%]
........................................................................ [ 92%]
......................                                                   [100%]

============================= 297 passed in 0.26s ==============================
pytest_rc=0
All checks passed!
ruff_rc=0
```

## 3. 终端与本机对照

真实命令：

```sh
COLUMNS=140 LINES=40 .venv/bin/python -m gpu_clock --once --no-cpu
COLUMNS=90 LINES=24 .venv/bin/python -m gpu_clock --once --no-cpu
COLUMNS=140 LINES=40 .venv/bin/python -m gpu_clock --once --no-cpu --no-network
COLUMNS=90 LINES=24 .venv/bin/python -m gpu_clock --refresh 0.5 --no-cpu --no-processes
COLUMNS=140 LINES=40 .venv/bin/python -m gpu_clock --refresh 2 --no-cpu
route -n get default
ipconfig getifaddr en0
```

前三种 `--once` 都退出 0、stderr 0 B、无 traceback、无负值，均输出 24 行。最大显示宽分别为 140、90、140；纯空白行分别位于 `[7,10]`、`[6,9]`、`[7,10]`，对应时钟/日期/面板间留白；常规固定高度的面板内部另有填充，不是缺值。关键渲染行：

```text
# 140×40，原始面板行节选；IP 已脱敏
┌───────────────────── Network ──────────────────────┐┌─────────────────────────────────────── GPU ────────────────────────────────────────┐
│ If     en0                                         ││ Device    GPU 0  Apple M5 Pro                                                      │
│ IPv4   [内网 IPv4]                                 │
│ IPv6   [链路本地 IPv6]                             │
│ Public [公网 IPv4]                                 │
│ Up     N/A                                         │
│ Down   N/A                                         │
│ Sent   4.9 GB                                      │
│ Recv   5.8 GB                                      │

# 90×24，GPU 在前，Network 下置
┌─────────────────────────────────────── Network ────────────────────────────────────────┐
│ If   en0                                                                               │
│ IPv4 [内网 IPv4]                                                                       │
│ Up   N/A                                                                               │
│ Down N/A                                                                               │
└────────────────────────────────────────────────────────────────────────────────────────┘

# 140×40，--no-network，只剩 GPU 栏（节选）
┌────────────────────────────────────────────────────────────────── GPU ───────────────────────────────────────────────────────────────────┐
│ Device    GPU 0  Apple M5 Pro                                                                                                            │
│ Cores     20 GPU cores                                                                                                                   │

# 90×24，--refresh 0.5，第 7.025 s 的伪终端渲染节选
         ┌────────────────────────────── Network ───────────────────────────────┐
         │ If   en0                                                             │
         │ IPv4 [内网 IPv4]                                                      │
         │ Up   10.0 KB/s                                                       │
         │ Down 34.0 KB/s                                                       │

# 140×40，--refresh 2，三端点超时替身（节选）
│ Public N/A                                         │
│ Up     17.0 KB/s                                   │
│ Down   26.0 KB/s                                   │
```

本机原始 `psutil.cpu_freq()` 先报 `RuntimeError: invalid CPU frequency data`，随后抛 `SystemError: <built-in function cpu_freq> returned a result with an exception set`。在同一解释器加载 `git show HEAD:src/gpu_clock/app.py`，以不启用 Network 的 HEAD `run_app(--once)` 重现同一个 `SystemError`；当前 `run_app(--once --no-network)` 同样复现。**不是本次 Network 新缺陷**。

短名称对照冻结日期、CPU/GPU 数据，比较普通文本与 truecolor ANSI。140×40 / 90×24、有/无 CPU 共 **8/8** 字节一致。有 `CPU` 的 ANSI 哈希前缀：`439c77e10782` / `bd3571c34a2f`；无 `CPU`：`0ef9dd425e92` / `7e81bf2e6574`。使用长 GPU 名的相同输入有反例，见 D1。禁用 Network 后用抛错替身保护采集与等待，两者均未被调用。

真机 PTY：`H` 打开帮助、再按 `H` 回到 Network，`Q` 返回 0；进入和退出备用屏幕序列均可见。macOS PTY 退出后的 `c_lflag` 读取相对初始值有相同差异（`1483→536872395`），HEAD 也同样，未判为新增。`--no-processes` 一起运行可正常刷新，GPU 调用 `include_processes=False` 在 HEAD 和当前一致。

公网 IP 独立对照：首次正常 `--once` 后用同一请求实现重新访问 ipify，得到 `independent ipify equal False both literal IPv4 True`。复测记录应用实际 `_request_body()` 只访问 `https://api.ipify.org`，再用 `curl --proto '=https' --max-time 5 -fsS https://api.ipify.org` 比对：`exit 0`、`display equals captured origin True`、`curl exit 0`、`display equals fresh curl False`、`reference version 4`。因此已证实应用显示的是该次 ipify 实际响应，不是 UI 解析把该响应改错；但未证实为什么不同连接返回不同地址，不归因为已知代理或实现 Bug。报告不记录原始地址。

## 4. 真机流量、刷新与线程

下载命令：`curl --proto '=https' --max-time 12 --limit-rate 512k -sS -o /dev/null -w 'download status=%{http_code} bytes=%{size_download}\n' 'https://speed.cloudflare.com/__down?bytes=2097152'`。结果：`download status=200 bytes=2097152`，退出 0；第 2 秒开始，随后约第 1/2 个采样点为 `57,215.55` / `1,315,128.66 B/s`，约 `55.9 KB/s` / `1.3 MB/s`。真实 CLI 的第二次对照在 `--refresh 0.5` 下启动 1 MiB 下载，`http=200 bytes=1048576 rc 0`；捕获的 `Down` 变化序列包含 `35.5 KB/s → 621.6 KB/s → 1.1 MB/s → 389.4 KB/s`，CLI 退出 0，无 traceback。全网卡聚合受后台流量和采样窗口影响，不用应用显示值倒推下载大小。

公网端点表 `src/gpu_clock/net.py:70`：`https://api.ipify.org` → `https://ifconfig.me/ip` → `https://cloudflare.com/cdn-cgi/trace`，三个独立 HTTPS 初始地址。实测 `GET`、`User-agent: nvclocktop/1.0.2`、`data=None`；替身验证每个调用参数 `timeout=2.0`。这不等于整个故障转移链两秒完成：三个超时累加约六秒。常驻首拍正常输出，挂起期每次采集最多 1 个命名 daemon，第三次模拟超时后变回 0。`--once` 不会留下运行中的进程，但确实主动等至多 1.5 s（`src/gpu_clock/app.py:26`），不是零等待；故障下在请求仍阻塞时进程退出。

长测：每秒调用当前 `collect_network_info()`，应用层统计请求和线程；受控采样器对重定向加目的地护栏，未改生产实现，未观察到任何重定向。第 10～600 秒的抽样点 OS 线程数为 2、命名 Network worker 为 0；第 601、602 秒第二次刷新有 1 个 worker，采样结束时它仍在执行，未观察其完成。独立三段超时替身已观察到 worker 回落，不把第二次正常开始的工作记为泄漏。数据：

```text
request (0.005, 'https://api.ipify.org') GET [('User-agent', 'nvclocktop/1.0.2')] body None
sample 599 public_version 4 worker 0 os_threads 2 req_count 1
sample 600 public_version 4 worker 0 os_threads 2 req_count 1
request (601.003, 'https://api.ipify.org') GET [('User-agent', 'nvclocktop/1.0.2')] body None
sample 602 public_version 4 worker 1 os_threads 3 req_count 2
FINAL 603 elapsed 602.006 request_count 2 p50/p95/max ms 1.887 3.097 9.538 over_10ms 0 workers_max 1 os_threads_max 4 rss_delta -2048000
```

以上截掉了与该段结论无关的每拍速率和并发输出交错。RSS 仅是同一采样进程的首末差，不代表独立 A/B 差值。另以 0.1 s 重跑 81 拍（8.0 s），三段超时全处理后，worker 数首拍/峰值/末拍为 `1/1/0`，文件描述符首拍/最小/峰值/末拍为 `3/3/3/3`，`Public=None`。短测的 `urlopen` 为替身，不等同实际 HTTP 连接全部失败时的 socket 长测。另有真实 CLI PTY 短测；未把 Rich 自身线程归为 Network 线程。

## 5. 边界与输入替身

| 输入 | `format_bytes` | `format_rate` |
|---:|---|---|
| 0 | `0 B` | `0 B/s` |
| 512 | `512 B` | `512 B/s` |
| 1023 | `1023 B` | `1023 B/s` |
| 1024 | `1.0 KB` | `1.0 KB/s` |
| 2048 | `2.0 KB` | `2.0 KB/s` |
| 1,048,575 | `1024.0 KB` | `1024.0 KB/s` |
| 1,048,576 | `1.0 MB` | `1.0 MB/s` |
| 5,242,880 | `5.0 MB` | `5.0 MB/s` |
| 3,221,225,472 | `3.0 GB` | `3.0 GB/s` |
| `2**63-1` | `8589934592.0 GB` | `8589934592.0 GB/s` |

- `1024²−1` 先选 KB 再按一位小数舍入；这与需求明确的 `<1024²` 阈值一致。任意精度 `10**400` 因 `float(value)` 抛 `OverflowError`；不是可出现的系统计数范围，作为健壮性观察，不计作 AC-12 失败。
- `_RateTracker` 输入 `(sent,recv,t)=[(100,200,1),(130,260,2),(90,250,3),(110,290,5),(110,290,6)]`，结果为 `[(None,None),(30,60),(None,None),(10,20),(0,0)]`。
- 公网缓存用 `_PublicIPCache.start_refresh(t)` 和 `urlopen` 替身：`t=1000→无值/3请求`，`1029→无新增`，`1600→第 1 家非法响应、第 2 家有效/累计 5`，`1601、2199→无新增`，`2200→三家失败/累计 8，保留旧值`。合成请求均为 GET、无 body、超时 2.0。
- 强制 `net_if_addrs()` 和 `net_io_counters()` 抛 `OSError`，采集返回 `available=False`、速率/计数/地址均为空，异常未外抛；无 IPv6 时渲染显式 `N/A`。计数 `100→None→200` 时，`(速率缺失, 累计)` 依次为 `(True,100)→(True,None)→(False,200)`。
- 主接口排序 fixture：`en0` 优先，排除 `lo0`、down `en1`、`utun1`、`docker0`、`br-lab`；返回 `en0,en2,en3`，余 1 个。只保留 `en0` 和 IPv6-only `en4` 时结果只有 `en0`。`tailscale0` 不被前缀规则识别。默认路由上的隧道允许显示是合理取舍；按名字推断类型对副网卡并不完备（D5）。
- 路由单测覆盖 Darwin 的 `route` 输出、Linux 单默认路由、缺失文件和 UDP 本地地址兜底，见 `tests/test_net.py:308`。`socket.connect()` 是无数据报连接，不调用 `send`，在 `finally` 关闭（`src/gpu_clock/net.py:459`）。
- 本地采集中，首次/每 30 秒路由重测是同步 `subprocess.run`。仅注入 40 ms 子进程延迟即可把单拍变为 **42.34 ms**；生产超时 1 s（`src/gpu_clock/net.py:424`）。

## 6. 缺陷与复现

| ID | 严重程度 | 复现与影响 |
|---|---|---|
| D1 | 中 | **关闭 Network 仍改变 GPU 标题。** 把 `git show HEAD:src/gpu_clock/layout.py` 加载为临时模块，冻结 `datetime.now()`，当前和基线用同一 theme、`90×24`、`network_info=None`、`--no-cpu --no-network`，注入 GPU 名 `NVIDIA GeForce RTX 4090 Laptop Graphics Accelerator Hardware Edition`。HEAD 标题换成两行（哈希前缀 `47ab7307adc6`）；当前截断于 `Accele…`（`9ffc8bf75db3`）。140×40 此 fixture 相同。`_gpu_title(..., squeeze=bar_width is not None)` 也走禁用分支；`src/gpu_clock/layout.py:333`、`:406`。AC-17、23。 |
| D2 | 中 | **合法长 IPv6 被省略号截断。** 140×40 三栏 CPU 固定输入，`NetworkInfo` 主地址和 `Pub6` 均设 `2001:4860:abcd:1234:5678:abcd:5678:1234`，输出 `2001:4860:abcd:1234:5678:a…`。100×40 更短，且 CPU 的 Use/RAM 数值也显示 `…`。`src/gpu_clock/layout.py:119`、`:244`。AC-5、§4。 |
| D3 | 中 | **无网卡仍有公网 IP 和正流量，路由切换有滞后。** 预填公网缓存，令 `net_if_addrs/net_if_stats` 返回空、默认路由为 `None`，两拍聚合计数由 `100/100` 增到 `150/160`：结果 `interfaces=()`，但 `public_ipv4` 非空、速率为正。另用 `en0→en7` 和假时钟，在 `+1/+2/+29.9` 仍取 `en0`，`+30` 才用 `en7`；有旧接口仍活跃时不能保证两拍内换主接口。`src/gpu_clock/net.py:216`、`:224`、`:394`。AC-15、§4.3。 |
| D4 | 高（隐私策略） | **HTTPS/目标限制没有覆盖重定向。** 不发包：对标准库默认 `HTTPRedirectHandler.redirect_request()` 输入初始 HTTPS 请求与 302 `Location: http://example.invalid/`，返回该 HTTP URL 的请求对象；生产 `net._request_body()` 使用未加限制的默认 `urlopen`，也没有域名 allowlist 检查。测试只证明允许这条路径，不代表观察到真实泄露。`src/gpu_clock/net.py:365`。AC-21、NFR-4/6。 |
| D5 | 中 | **副网卡与 Linux 默认路由过滤不完整。** mock `_collect_interfaces()`：UP 的物理副网卡只有 IPv6 时不展示也不计入 `+N more`；UP 且有 IPv4 的 `tailscale0` 未命中虚拟名前缀。Linux `/proc/net/route` fixture 头两项分别为 `eth9 00000000 … 0000 … 900` / `eth0 00000000 … 0003 … 100`，函数直接选 `eth9`，未核对 Flags 或 Metric。`src/gpu_clock/net.py:46`、`:293`、`:444`。FR-1.2/1.6、NFR-3。 |
| D6 | 中 | **公网 IPv4 校验未限定地址族或整段明文返回。** `_parse_public_ip('2001:4860::1','plain')` 返回 IPv6，能被缓存进 `public_ipv4`；`_parse_public_ip('198.51.100.1\nnot-an-ip','plain')` 返回第一行而不是判失败。`src/gpu_clock/net.py:374`。FR-1.4、NFR-6；与某次真机不同连接返回不同出口 IP 不作因果归因。 |
| D7 | 中 | **路由探测能同步拖慢采集。** 清空路由缓存，替换 Darwin `subprocess.run` 为 sleep 40 ms 后输出 `interface: en0`；采集耗时 42.34 ms，超过 NFR-1 的每拍 10 ms。生产路由调用允许等待至 1 s；公网查找不阻塞常驻线程，并不消除此本地同步路径。`src/gpu_clock/net.py:394`、`:424`。 |

**NFR 核对：**NFR-1：本机长测见 §4；同步慢路由超标，公网 2 s 是单端点而不是整链，内存仅测进程内增量，不等同严格 A/B。NFR-2：0.5/2 s 跟随；0.1 s 做了短测。NFR-3：macOS 真机主路径可用，Linux 有样本测试和错误路由反例。NFR-4/6：GET/UA/内存缓存路径成立，重定向和明文解析有缺陷。NFR-5：三端点顺序故障转移成立。NFR-7：`NetworkInfo` 是 frozen dataclass，布局不发 IO，单测可用替身，Ruff 无报错。NFR-8：默认开启、关闭可禁采，`--once` 退出行为正常，但等待与常驻不同且关闭时 GPU 标题有回归。

## 7. 人工复验

1. **AC-11（未判定）**：另行获准后，在隔离测试网络向自有接收端发送合成数据，和下载分开操作；盯 `--refresh 0.5` 的 `Up`，记录操作前后两拍及接收端字节数。本轮不上传。
2. **AC-7/8/15（真机物理补证）**：在不影响日常连接的隔离 macOS 主机，分别做冷启动断网、已有缓存后拔网、恢复同网卡与切换到另一张网卡。记录 `route -n get default`、`If/IPv4/Public` 和两拍内恢复情况；验证公网 TTL 到期后能刷新。当前 AC-15 已有可复现缺陷，不因缺少物理测试改为通过。
3. **AC-21（线级补证）**：在隔离抓包网卡或经同意的本地调试代理中观察真实目标和 TLS；只有会话端或受控解密代理能核对 HTTPS 请求头/体。用本地替身回放 HTTPS→HTTP 和 HTTPS→非白名单 HTTPS，确保修复后零越界连接。本轮没有抓包或安装 CA；已有代码和无网络重定向反例足以判失败。
4. **AC-6（独立出口对照）**：在已知单一、稳定出口下，从同一测试主机先确认两次独立 ipify 查询一致，再在同一时段与冷启动 `Public` 比对。不要把新一次不同连接的响应当成应用那次响应。
5. **Linux/硬件补证**：在 Linux 实机针对多默认路由、不同 metric、IPv6-only 物理网卡与 Tailscale 验收；在可正常调用 `cpu_freq` 的平台用真实 CPU/GPU 复查三列和长 GPU 名，特别是 `--no-network`。

## 8. Git 范围与清单外改动

`git diff HEAD -- pyproject.toml src/gpu_clock/cpu.py src/gpu_clock/gpu.py` 为空，`git diff --check` 无项目补丁告警。`layout.py` 中 CPU 面板函数体没有改动；GPU 采集未改，但已有 GPU 渲染逻辑确实变更（动态条宽及名称 no-wrap/ellipsis），是 Network 布局集成的一部分，禁用路径被波及，不能声称「CPU/GPU 面板逻辑完全没有改动」。

| 清单外文件 | diff / 内容 | 与 Network 的关系 / 归因 |
|---|---|---|
| `src/gpu_clock/theme.py` | +42/−12；按 FIGlet 字符格套色，支持各主题、跨行统一颜色，新增 `_palette_index`。 | 不依赖 Network；若属本轮则越界。 |
| `tests/test_layout.py` | +51/−14；固定时间，使用 glyph helper 参数化字体/主题/窗口，把替身调用检查改为逐字形颜色断言。 | 本文件变化检查时钟，不检查 Network；若属本轮则越界。 |
| `tests/test_theme.py` | +91/−23；扩充主题/字体/时间组合、单字形/跨行/纯文本色彩用例。 | 不依赖 Network；若属本轮则越界。 |
| `tests/glyph_probe.py` | 未跟踪；新增 FIGlet 渲染树、字符格颜色和 style span 探针。 | 服务上述时钟测试，不依赖 Network；若属本轮则越界。 |
| `scripts/render_readme_assets.py` | +3/−3；改用 `render_time_cells` 并传入 `cell_widths`。 | README 时钟配色资产脚本，不依赖 Network；若属本轮则越界。 |
| `docs/RELEASE_NOTES.md` | +10/−0；增加 v1.0.2 时钟逐字配色说明。 | 不描述 Network；若属本轮则越界。 |

这些文件与 Network 无直接关系，形成一组独立的 FIGlet/配色工作。工作树未提交、没有 MiniMax 写入日志或开工前快照，**不能从 diff 或 mtime 确定作者，也不能确定是前置改动还是 MiniMax 越界修改**。初始已存在的未跟踪 `docs/REQUIREMENTS_ip_traffic.md` 是本次验收输入，未修改。复查期间 status 另外出现未跟踪 `docs/REQUIREMENTS_v1.1_disk_log_io.md`；本轮未创建、读取或修改该超范围文件，也不计为缺陷。测试人员仓库交付仅本报告。

## 附录 A：三组 `--once` 完整帧

下列为同一轮复捕的实际 CLI stdout。只删除行尾填充，并用等显示宽的 `x` 遮盖 Network 地址；数字及面板边框保留。

### 140×40，启用 Network

```text
                             ██╗      ██████╗    ███████╗ ███████╗    ██████╗  ██████╗   ██████╗    ███╗   ███╗
                            ███║     ██╔═████╗██╗██╔════╝ ╚════██║ ██╗╚════██╗ ╚════██╗  ██╔══██╗   ████╗ ████║
                            ╚██║     ██║██╔██║╚═╝███████╗     ██╔╝ ╚═╝ █████╔╝  █████╔╝  ██████╔╝   ██╔████╔██║
                             ██║     ████╔╝██║██╗╚════██║    ██╔╝  ██╗ ╚═══██╗  ╚═══██╗  ██╔═══╝    ██║╚██╔╝██║
                             ██║     ╚██████╔╝╚═╝███████║    ██║   ╚═╝██████╔╝ ██████╔╝  ██║        ██║ ╚═╝ ██║
                             ╚═╝      ╚═════╝    ╚══════╝    ╚═╝      ╚═════╝  ╚═════╝   ╚═╝        ╚═╝     ╚═╝

                                                        November 26, 2026 | Thursday
                                                              Q Quit | H Help

┌───────────────────── Network ──────────────────────┐┌─────────────────────────────────────── GPU ────────────────────────────────────────┐
│ If     en0                                         ││ Device    GPU 0  Apple M5 Pro                                                      │
│ IPv4   xxxxxxxxxxxxx                               ││ Cores     20 GPU cores                                                             │
│ IPv6   xxxxxxxxxxxxxxxxxxxxxxxxx                   ││ GPU                                                         N/A                    │
│ Public xxxxxxxxxxxxxx                              ││ Unified                                                     48987 / 65536 MiB      │
│ Up     N/A                                         ││ Temp                                                        N/A                    │
│ Down   N/A                                         ││ Power                                                       N/A                    │
│ Sent   5.0 GB                                      ││ Fan                                                         N/A                    │
│ Recv   5.9 GB                                      ││ Metal     Metal                                                                    │
│                                                    ││                                                                                    │
│                                                    ││                                                                                    │
│                                                    ││                                                                                    │
│                                                    ││                                                                                    │
└────────────────────────────────────────────────────┘└────────────────────────────────────────────────────────────────────────────────────┘
```

### 90×24，启用 Network

```text
          _        ___       ____    _____      _____   _  _     ____     __  __
         / |      / _ \   _ | ___|  |___  |  _ |___ /  | || |   |  _ \   |  \/  |
         | |     | | | | (_)|___ \     / /  (_)  |_ \  | || |_  | |_) |  | |\/| |
         | |     | |_| |  _  ___) |   / /    _  ___) | |__   _| |  __/   | |  | |
         |_|      \___/  (_)|____/   /_/    (_)|____/     |_|   |_|      |_|  |_|

                               November 26, 2026 | Thursday
                                     Q Quit | H Help

┌───────────────────────────────────────── GPU ──────────────────────────────────────────┐
│ Device    GPU 0  Apple M5 Pro                                                          │
│ Cores     20 GPU cores                                                                 │
│ GPU                                                             N/A                    │
│ Unified                                                         47.8/64.0 GiB          │
│ Metal     Metal                                                                        │
│                                                                                        │
│                                                                                        │
└────────────────────────────────────────────────────────────────────────────────────────┘
┌─────────────────────────────────────── Network ────────────────────────────────────────┐
│ If   en0                                                                               │
│ IPv4 xxxxxxxxxxxxx                                                                     │
│ Up   N/A                                                                               │
│ Down N/A                                                                               │
└────────────────────────────────────────────────────────────────────────────────────────┘
```

### 140×40，关闭 Network

```text
                             ██╗      ██████╗    ███████╗ ███████╗    ██████╗  ██╗  ██╗  ██████╗    ███╗   ███╗
                            ███║     ██╔═████╗██╗██╔════╝ ╚════██║ ██╗╚════██╗ ██║  ██║  ██╔══██╗   ████╗ ████║
                            ╚██║     ██║██╔██║╚═╝███████╗     ██╔╝ ╚═╝ █████╔╝ ███████║  ██████╔╝   ██╔████╔██║
                             ██║     ████╔╝██║██╗╚════██║    ██╔╝  ██╗ ╚═══██╗ ╚════██║  ██╔═══╝    ██║╚██╔╝██║
                             ██║     ╚██████╔╝╚═╝███████║    ██║   ╚═╝██████╔╝      ██║  ██║        ██║ ╚═╝ ██║
                             ╚═╝      ╚═════╝    ╚══════╝    ╚═╝      ╚═════╝       ╚═╝  ╚═╝        ╚═╝     ╚═╝

                                                        November 26, 2026 | Thursday
                                                              Q Quit | H Help

┌────────────────────────────────────────────────────────────────── GPU ───────────────────────────────────────────────────────────────────┐
│ Device    GPU 0  Apple M5 Pro                                                                                                            │
│ Cores     20 GPU cores                                                                                                                   │
│ GPU                                                                                                               N/A                    │
│ Unified                                                                                                           48947 / 65536 MiB      │
│ Temp                                                                                                              N/A                    │
│ Power                                                                                                             N/A                    │
│ Fan                                                                                                               N/A                    │
│ Metal     Metal                                                                                                                          │
│                                                                                                                                          │
│                                                                                                                                          │
│                                                                                                                                          │
│                                                                                                                                          │
└──────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────┘
```

## 第二轮复测

日期：2026-11-26（Asia/Singapore），macOS Apple Silicon，Python 3.12.13，Git 基线 `bad703b008a7f04557604ddd2f41db7221c8a563`。仅复测 Network v1.0；真实外部访问仅限程序既有公网 IP 端点，不额外下载、不上传；未关闭网卡、未改路由/代理。重定向异常使用内存传输替身，不连接目标。以下为本轮独立结果，第一轮原文不改。

**结论：18 项通过、3 项失败、3 项需人工。** 仍有 6 个缺陷或边界风险（1 高、4 中、1 低）。D1、D6 已修；D2 的主 IPv6 截断、D5 的三条原反例及 D7 的单拍阻塞通过，但各有额外问题；D3、D4 只部分修复。AC-6 本轮依约改为需人工，不计失败。

### 1. 测试运行与差异范围

命令：`PYTHONDONTWRITEBYTECODE=1 .venv/bin/pytest -p no:cacheprovider`、`.venv/bin/ruff check src tests`。开始时复现开发方的 323 项结果；测试期间出现额外 CPU 改动，因而在最终工作树重跑。Ruff 两次退出 0。

```text
============================= test session starts ==============================
platform darwin -- Python 3.12.13, pytest-9.2.0, pluggy-1.7.0
rootdir: /Users/cong/Documents/AI_Project/gpu-clock
configfile: pyproject.toml
testpaths: tests
collected 323 items

tests/test_app.py ...                                                    [  0%]
tests/test_cli.py ..                                                     [  1%]
tests/test_cpu.py ..                                                     [  2%]
tests/test_figlet.py .                                                   [  2%]
tests/test_gpu.py ...                                                    [  3%]
tests/test_layout.py ................................................... [ 19%]
...............................                                          [ 28%]
tests/test_net.py ...................................................... [ 45%]
..............................                                           [ 54%]
tests/test_theme.py .................................................... [ 70%]
........................................................................ [ 93%]
......................                                                   [100%]

============================= 323 passed in 0.81s ==============================
pytest_rc=0
All checks passed!
ruff_rc=0
```

```text
============================= test session starts ==============================
platform darwin -- Python 3.12.13, pytest-9.2.0, pluggy-1.7.0
rootdir: /Users/cong/Documents/AI_Project/gpu-clock
configfile: pyproject.toml
testpaths: tests
collected 324 items

tests/test_app.py ...                                                    [  0%]
tests/test_cli.py ..                                                     [  1%]
tests/test_cpu.py ...                                                    [  2%]
tests/test_figlet.py .                                                   [  2%]
tests/test_gpu.py ...                                                    [  3%]
tests/test_layout.py ................................................... [ 19%]
...............................                                          [ 29%]
tests/test_net.py ...................................................... [ 45%]
..............................                                           [ 54%]
tests/test_theme.py .................................................... [ 70%]
........................................................................ [ 93%]
......................                                                   [100%]

============================= 324 passed in 0.85s ==============================
pytest_rc=0
All checks passed!
ruff_rc=0
```

使用 `git diff HEAD --numstat`、`git status --short --untracked-files=all` 和第一轮执行时记录的 SHA-256 比较：

| 上轮 §8 文件 | 上轮→本轮增/删 | SHA-256 对照 |
|---|---|---|
| `src/gpu_clock/theme.py` | `42/12 → 42/12` | 一致 |
| `tests/test_layout.py` | `51/14 → 51/14` | 一致 |
| `tests/test_theme.py` | `91/23 → 91/23` | 一致 |
| `scripts/render_readme_assets.py` | `3/3 → 3/3` | 一致 |
| `docs/RELEASE_NOTES.md` | `10/0 → 10/0` | 一致 |
| `tests/glyph_probe.py` | 两轮均 `??`；普通 Git diff 不统计未跟踪文件 | 一致，`b80efd2e1fd5…` |

**数量差异：**预检的 5 指有 Git diff 行数、且开发方点名的 5 个已跟踪文件；上轮 §8 的 6 还包括未跟踪的 `tests/glyph_probe.py`。本轮也按字节核对了第 6 个，确认 **6/6 未变**，不是漏查。

- 三个声明的 Network 文件均有变更：`layout.py` 的 `HEAD` diff 从 `218/6` 变为 `324/6`；未跟踪的 `net.py` 哈希前缀 `ed44aad3d0a3→a984896c95be`、`tests/test_net.py` 为 `f14855b90e1b→2d16ccf973ee`。已知既有的 `app.py`、`cli.py` 哈希未变。
- 但**最终整个工作树不只改了这三项**：在 323 项运行后观察到额外的 `src/gpu_clock/cpu.py`（`+5/−1`，捕获 `cpu_freq()` 异常）和 `tests/test_cpu.py`（`+13/−1`，新增相应用例），后续套件变成 324 项。未改动或还原这些文件，不能归因为 MiniMax。`git diff HEAD -- pyproject.toml src/gpu_clock/gpu.py` 为空，`git diff HEAD --check` 退出 0；需求文档 SHA-256 保持 `b73c5bf14a9a…`。

### 2. AC-1～AC-24 验收

| AC | 结论 | 本轮证据 |
|---|---|---|
| 1 | 失败 | 真机短值在 140×40 三栏同排且为方框；120×40、100×40 的常规宽度改为堆叠，长值在 140×40 也堆叠，不符合 §4.1 的常规三栏规则（R2-4）。 |
| 2 | 通过 | 原生 140×40、90×24 的 IPv4 与 `ipconfig getifaddr en0` 一致，点分四段。 |
| 3 | 通过 | 稳定网络下 `If` 与 `route -n get default` 一致，均为 `en0`；动态切换见 AC-15。 |
| 4 | 通过 | 原生面板无回环；混合地址替身排除 `lo0`、`127.0.0.1` 和 `::1`。 |
| 5 | 通过 | 四组指定窗口均含完整合法主 IPv6；无 IPv6 时 `N/A`。100×30 缺独立 `Pub6` 行是 FR-1.5 的额外问题（R2-5）。 |
| 6 | 需人工 | 真实查询获得可解析 IPv4，未重新做不同连接的出口一致性对照；按约定在固定出口复验。 |
| 7 | 通过 | 伪终端注入三段 2 秒超时，2 秒刷新节奏不中断，`Public N/A`，无 traceback。 |
| 8 | 通过 | 假时钟和全部失败替身：首轮 3 次均失败、显示 `N/A`；到期后故障转移成功，后续再失败保留有效旧值。 |
| 9 | 通过 | 真机 603.006 秒内仅两次，`t=0.004/600.008 s`，前 600 秒一次。 |
| 10 | 需人工 | 本轮注入计数器增量后 `Down` 非零、带 `/s`；上一轮真下载通过。本轮禁止额外下载，不把旧真机结果记成本轮实测。 |
| 11 | 需人工 | 本轮未上传；不能用下载 ACK 或背景流量代替受控上行。 |
| 12 | 通过 | 五个规定值及 `1023/1024/1024²−1/1024²/2**63−1` 匹配预期。 |
| 13 | 通过 | 实机独立进程显示 `Sent 5.2 GB / Recv 3.9 GB`，同一时段系统计数换算一致；应用重启不清零。 |
| 14 | 通过 | 真实冷启动首拍 `N/A`；后续可见数值，计数回退采样变为 `N/A`，随后恢复且无负数。 |
| 15 | 失败 | 空接口采集已降级，但 `--once` 重新显示缓存；仅留无物理链路的 en4/en5 时常驻仍显示缓存和正速率；旧口仍 UP 的换路需约 5 秒。 |
| 16 | 通过 | 原生 90×24 正好 24 行、最宽 90 列，Network 下置、四条优先行完整；无 traceback。 |
| 17 | 通过 | `--no-network` 无 Network、不调用采集或等待；长 GPU 名同主题冻结对照 8/8 字节一致。全局导入副作用另见 AC-21。 |
| 18 | 通过 | 原生两组 `--once --no-cpu` 均退出 0、有 Network、stderr 0；人工挂起替身也正常退出。 |
| 19 | 通过 | PTY 稳态 0.5 秒间隔约 0.50 秒、2 秒间隔约 2.00 秒；帮助切换引入额外采样，不计入稳态。 |
| 20 | 通过 | 1 s 真机 604 拍，最大 7.060 ms；另以 0.5 s 验证两类 worker 峰值各 1、602 秒末均为 0；早退出子进程风险见 R2-6。 |
| 21 | 失败 | 原始默认 opener 已拦两类违规 302；导入会覆盖调用进程 opener，且后续替换可绕开出站前的限制；同主机任意端口/路径允许。 |
| 22 | 通过 | 初始 323 项、最终 324 项全绿；两次 Ruff `All checks passed!`，均 0。 |
| 23 | 通过 | Network 禁用路径与 `HEAD` 字节对照通过；PTY 验证 `--no-cpu`、`--no-processes`、H、Q。另有工作树 CPU 容错改动，不称整体 CPU 代码未变。 |
| 24 | 通过 | `pyproject.toml` 无 diff，依赖未改。 |

### 3. D1～D7 独立复现与判定

**D1 已修。** 用 `git show HEAD:src/gpu_clock/layout.py` 与当前模块渲染固定 `2026-11-26 12:34:56`，同一 theme、`network_info=None`、GPU 名 `NVIDIA GeForce RTX 4090 Laptop Graphics Accelerator Hardware Edition`。组合为 90×24 或 140×40、CPU 有/无、普通或 truecolor ANSI，共 8/8 逐字节一致。以无 CPU 的普通输出为例，HEAD/当前哈希前缀均为 `47ab7307adc6`（90×24）、`5e4db161d3c4`（140×40）。`--no-network` 的 collector 和 wait 均用会抛错的替身守护，命令仍退出 0、无 Network。

**D2 主 IPv6 截断已修，新增布局问题。** 用 `NetworkInfo` 含 `2001:4860:abcd:1234:5678:abcd:5678:1234` 主 IPv6 与 `Pub6`、另含长副 IPv6，固定 CPU/GPU 比对：

| 窗口 | 完整主 IPv6 | `Pub6` 单独行 | 长副 IPv6 | 行数/最大列宽 |
|---|---|---|---|---|
| 140×40 | 有 | 有 | 有 | 38/140 |
| 120×40 | 有 | 有 | 有 | 38/120 |
| 100×40 | 有 | 有 | 有 | 38/100 |
| 100×30 | 有 | **无** | 无 | 30/100 |

四个主 IPv6 都没有 `…`；所有长值场景另起行。额外探测：100×28（仍是常规宽高）只剩 `If/IPv4/IPv6/Public`；速率与累计全消失。正常宽度只改一拍的数值格式也可使布局反复跳：112×40、两主面板都启用、主地址固定 `10.0.0.2`、无 IPv6，交替 `Down 9.9 KB/s` / `10.0 KB/s` 得三栏→堆叠→三栏→堆叠，不需要改尺寸或接口。原先有地址长度变化的两组 fixture 门槛是 114 和 144 列；23/24 行之间也发生策略切换。固定尺寸、固定数据可保持稳定；缺陷是普通采样值变化也会重排整屏。

**D3 仅部分修。** 注入无接口、预填 `198.51.100.42` 公网缓存，聚合计数上涨：`collect_network_info()` 的公网地址、上/下速率均为 `None`，累计值仍保留；但同一 fixture 运行 `--once`，`If N/A` 后又显示 `Public 198.51.100.42`，退出 0（`app.py:35` 重新把等待返回值写回）。路由假时钟：缓存 `en0`，系统改选 `en7` 而两口仍 UP，`+1/+2/+4.99 s` 仍为 `en0`，`+5 s` 才是 `en7`；若旧口 DOWN，在下次 `+1 s` 采样即返回 `en7`。恢复后第一拍重立基线，第二拍已有数值。

**D4 仅部分修。** 不调用真实 HTTP socket：用 `urllib` 的 `HTTPHandler/HTTPSHandler` 内存替身返回 302，记录请求链并封锁实际连接。全局 opener 未被替换时，`HTTPS→HTTP` 和 `HTTPS→白名单外 HTTPS` 各只有原始请求，目标调用均为 0；白名单为 `api.ipify.org / ifconfig.me / cloudflare.com`。但：

1. 导入 `gpu_clock.net` 替换测试者已经安装的全局 opener。无关应用的同域 HTTPS 重定向在导入前成功（2 次调用），导入后只剩 1 次调用并抛 `HTTPError 302`。CLI 即使带 `--no-network` 也先经 `app.py:20` 导入模块。
2. 另一组件若导入后恢复普通全局 opener，重复两类违规 302 都实际走到测试传输替身的第二次调用；`_request_body()` 在收到返回后丢结果，为时已晚。这个测试不代表任何真实外部请求被发出。
3. 检查只比较 scheme/hostname，不限制端口或 endpoint 路径。配置列表未包含的 `https://api.ipify.org:8443/unconfigured` 在替身中仍发生第二次调用并接受 IPv4。正常 GET 证据为固定 `nvclocktop/1.0.2` User-Agent、`data=None`；未做线级头部抓包。

**D5 原三项通过，链路状态仍不合格。** `tailscale0` 被过滤；Linux `/proc/net/route` 测试套入 `0000/0001/0002` 低 metric 干扰行和两个 `0003` 有效网关（metric 900、100），选出 metric 100 的 `eth0`；IPv6-only 副网卡可出现并参与最多三口、`+N more` 限制。真实 Linux 路由仍未测。链路状态问题见 §5。

**D6 已修。** 实测纯文本 IPv6 和 `IPv4\nnot-an-ip` 均返回 `None`；带空白的合法单行 IPv4 被接受。Cloudflare trace 允许自身元数据，但 IPv6 的 `ip=` 值仍返回 `None`。

**D7 40 ms 阻塞已修，退出清理尚有问题。** 每次用新 resolver、替换 Darwin 路由为 40 ms 的 `subprocess.run`；20 拍中位 **2.044 ms**、最大 **3.025 ms**。路由在 `nvclocktop-default-interface` daemon 内执行，参数超时 0.2 s，等待替身结束后 worker 数 0。刻意在真实 `subprocess.run` 的超时机制下用本地 `/bin/sleep 0.7` 替代 `route`，确保启动后立即结束 CLI：`--once` 0.081 s 退出 0，常驻按 Q 0.083 s 退出 0；两个进程退出当刻 worker 仍在运行、各自子进程 PID 仍存在，再等 0.8 s 均已消失。普通路径未见永久 worker 泄漏，但早退出绕过了 0.2 s 的子进程清理，不能保证无残留子进程（R2-6）。

### 4. 真机、刷新与十分钟观测

- 原生 `COLUMNS=140 LINES=40 .venv/bin/python -m gpu_clock --once --no-cpu`、90×24 同命令、140×40 加 `--no-network`：三组退出 0、stderr 0、各 24 行；最宽 140/90/140 列。140×40 可见两副口，关闭后没有 Network。CPU 额外变更后，公网用替身、以真实 CPU/GPU 再跑，140×40 三栏同排，120×40/100×40/100×30 均堆叠，90×24 仍刚好 24 行。
- 伪终端分别用 `--refresh 0.5/2`、`--no-cpu`（0.5 秒也带 `--no-processes`）。0.5 秒稳态戳如 `4.103→4.605→5.104→5.607→6.111 s`；2 秒稳态 `2.015→4.015→6.020 s`。H 显示帮助、再 H 返回，Q 退出 0，备用屏幕正常退出。三次模拟超时后普通运行返回只剩 `MainThread`。
- 计数替身验证首拍 `Down N/A`、第二拍为正、回退 `N/A`、再恢复。0.5 秒帧捕捉 `Down N/A / 100.0 KB/s / 3.8 MB/s / 9.0 KB/s / 4.0 KB/s`，并非对外下载结果。实机的 `Sent/Recv` 与 `psutil.net_io_counters()` 同为 `5.2 GB/3.9 GB`；复测命令没有上传或额外下载。
- 速率换算：`0→0 B/s`、`512→512 B/s`、`1023→1023 B/s`、`1024→1.0 KB/s`、`2048→2.0 KB/s`、`1024²−1→1024.0 KB/s`、`1024²→1.0 MB/s`、`5×1024²→5.0 MB/s`、`3×1024³→3.0 GB/s`、`2**63−1→8589934592.0 GB/s`。

**真机网络，1 s × 604 拍：**公网仅对现有端点，2 次请求均为 `https://api.ipify.org`，应用层 `GET`、固定 UA、无请求体；未记录 IP 原值。OS 线程和 FD 在两次刷新后回落；结束时 `threading.enumerate()` 只余 `MainThread`。该采样器对公网线程计数有效；路由线程字段用了 `route` 子串，而真实线程名是 `nvclocktop-default-interface`，所以不以那列的 0 证明路由无泄漏；下面独立长测按完整线程名计数。

```text
request (0.004, 'https://api.ipify.org')
request (600.008, 'https://api.ipify.org')
settled public True current workers [('MainThread', False)]
FINAL 604 elapsed 603.006 p50/p95/max_ms 3.095 5.436 7.06 ge10 0
```

**同机 0.5 s × 1,205 拍，公网完全替身、本机真实路由：**采样 602.006 秒；实际启动 route/public worker `110/2`，峰值各 `1`，末次检查均无存活，所有 worker 均 daemon。FD 频次 `3:1095 拍，5:1 拍，6:109 拍`，第 600 秒和结束均为 3，未见积累。两轮是真实采集循环，不等同于十分钟完整终端会话；完整 CLI 的线程和退出另有上述 PTY 测试。

### 5. en4/en5 是否应该显示

**判断：本机的 en4/en5 当前不应计入「活跃」副网卡；不建议按设备名一刀切。** `networksetup -listallhardwareports` 将两口均列为 `Ethernet Adapter (en4/en5)`；没有据此确认物理总线类型。两口 `ifconfig` 均为 `media: none`、`status: inactive`，各仅有 `fe80::`；但 `psutil.net_if_stats()` 对两个 `isup=True`。因此现实现把管理状态 UP 当作链路活跃，与 FR-1.2「活跃」不符，也占用 FR-1.6 最多两个副口名额。只保留实际采集到的两口地址/状态作 fixture（无默认路由、缓存有效、聚合计数上涨），代码把 `en4` 升为主口，并继续显示公网缓存和正速率。未实际拔网线。

推荐产品口径：**可靠链路状态为 inactive 的口不显示；链路确实 active 的 IPv6-only 实体口可以显示**，即使只有链路本地地址，无路由可用时不得仅因此视为 Internet 在线。若副口名额有限，优先正常有全局/路由地址的活跃口，其次有链路本地地址的活跃口。无需屏蔽所有 Thunderbolt 或 `en4/en5`。

### 6. 仍存在的缺陷和边界风险

| ID | 严重程度 | 复现、现象与位置 |
|---|---|---|
| R2-1 | 高 | **公网重定向约束依赖全局 opener。** 在离线内存传输下先安装调用者 opener，再导入 Network；无关同域 HTTPS 302 由成功变成失败。导入后恢复普通 opener，重放 HTTP / 非白名单 302 均已有第二次请求才丢响应；白名单也允许同主机未配置端口/路径。`src/gpu_clock/net.py:91`、`:124`、`:496`。 |
| R2-2 | 中 | **断网时 `--once` 恢复已抑制的公网缓存，换路可超两拍。** 空接口、预填 cache、运行 `--once` 得 `If N/A`＋非空 Public；时钟替身下，旧口仍 UP，`en0→en7` 约 5 s。`src/gpu_clock/app.py:35`、`src/gpu_clock/net.py:266`。 |
| R2-3 | 中 | **无物理链路的副口被当在线，甚至升为主口。** 只给 collector 本机实际 en4/en5 的 inventory，均 `media:none/status:inactive` 但 psutil UP；结果主口 `en4`、仍显示缓存和正速率。`src/gpu_clock/net.py:380`。 |
| R2-4 | 中 | **普通采样即可触发整屏跳变。** 固定 112×40、固定 CPU/GPU 和 IP，交替 `9.9/10.0 KB/s`，Network 在三栏/堆叠之间每拍翻转。120×40 实机也已提前堆叠；固定行需求见 §4.1。`src/gpu_clock/layout.py:185`、`:266`。 |
| R2-5 | 中 | **常规窗口容量不足时静默丢核心字段。** 100×30 下主 IPv6 完整但独立 `Pub6` 消失；将窗口降至 100×28，给定有效速率和累计数据，`Up/Down/Sent/Recv` 四项均不渲染。`src/gpu_clock/layout.py:294`、`:363`。 |
| R2-6 | 低 | **慢路由子进程可短暂晚于 CLI 退出。** 用本地 `/bin/sleep 0.7` 替代 `route`，保留 0.2 s 超时；在 `--once` 结束或立即按 Q 后检查 PID，仍存在，0.8 s 后消失。只是受控复现，未观测到真实 route 残留或长期泄漏。`src/gpu_clock/net.py:294`、`:549`。 |

### 7. 人工复验及交付边界

1. AC-6：固定单一出口，先验证独立 ipify 请求彼此一致，再与 CLI `Public` 对照。
2. AC-10/11：另行获准后分别做受控下载和到自有接收端的上行；本轮只用计数替身，上一轮真实下载不替代本轮。禁止上传继续生效。
3. AC-7/8/15、AC-21：隔离主机物理断链/双网卡切换并记录两拍；修复后可经授权在隔离网络观察重定向与请求头。另用实际 Linux 多网关复验，不把 `/proc/net/route` fixture 当真机。
4. 按 §5 确认副网卡展示口径；不须改变本机网卡即可拍板。本轮只追加本节；原报告前 37,048 字节 SHA-256 应保持 `a23a8495fbf8ebcbe7cc6925e7d1845facdb1bb883bac009498bc9eed1061ee3`。

## 第三轮复测

**2026-11-26，macOS / Apple Silicon，范围为 v1.0。结论：不建议 Quick 验收通过。** AC 共 **17 通过／4 失败／3 需人工**。356 项测试和 Ruff 都通过；仍存在退出钩子误杀无关进程、非 443 端口边界未封死、部分断网／恢复场景错误，以及常规窗口未三栏。真实网络仅查询现有公网 IP 端点；未进行额外下载、任何上传或物理断网。离线用文档示例地址和替身，不把替身结果当真实网络吞吐或抓包结果。

### 1. 真实测试输出与范围核对

执行 `PYTHONDONTWRITEBYTECODE=1 .venv/bin/pytest -p no:cacheprovider` 与 `.venv/bin/ruff check src tests`：

```text
============================= test session starts ==============================
platform darwin -- Python 3.12.13, pytest-9.2.0, pluggy-1.7.0
rootdir: /Users/cong/Documents/AI_Project/gpu-clock
configfile: pyproject.toml
testpaths: tests
collected 356 items

tests/test_app.py ...                                                    [  0%]
tests/test_cli.py ..                                                     [  1%]
tests/test_cpu.py ...                                                    [  2%]
tests/test_figlet.py .                                                   [  2%]
tests/test_gpu.py ...                                                    [  3%]
tests/test_layout.py ................................................... [ 17%]
.............................................                            [ 30%]
tests/test_net.py ...................................................... [ 45%]
................................................                         [ 58%]
tests/test_theme.py .................................................... [ 73%]
........................................................................ [ 93%]
......................                                                   [100%]

============================= 356 passed in 0.93s ==============================
pytest_rc=0
All checks passed!
ruff_rc=0
```

- `git rev-parse HEAD` → `bad703b008a7f04557604ddd2f41db7221c8a563`。`git status --short` 的路径集合与第二轮结束一致，不能仅凭此判断哪些内容有变化；用 SHA-256 比对旧快照。`git diff HEAD --check` 退出 0；`git diff HEAD -- pyproject.toml src/gpu_clock/gpu.py` 为空。
- 四个声明文件确有变化：`net.py` `a984896c95be→c15c3956c23b`、`layout.py` `8c129f3fd163→effd55b0334d`、`tests/test_net.py` `2d16ccf973ee→a6601ab9be4f`、`tests/test_layout.py` `b7074e01a2c1→93c682427b68`。`layout.py` 相对 HEAD `+324/−6→+373/−6`，`tests/test_layout.py` `+51/−14→+183/−14`。未跟踪文件用哈希而非普通 Git diff。
- **`tests/test_layout.py` 不是严格只在末尾追加。** 在内存剥离新增末尾测试块，撤除开头新增的 `io`、`Console`、`CpuInfo`、Network 导入及既有 `GpuInfo` 行新增的 `GpuSummary`，复原空行后得到 2,256 字节，SHA-256 恰为上轮 `b7074e01a2c142466602908f8262cce3e32ebbab2ec12f20a9ed9b4544b7187b`。原有测试内容未变；额外变化仅是为新增测试服务的导入。没有实际编辑或复原文件。
- `app.py` `9b5a20f1b8e2`、`cli.py` `e0b46c0ba8ca`、`cpu.py` `30b416fb6909`、`theme.py` `4c67f8d58e73`、`tests/test_cpu.py` `882c26a7c003` 均与第二轮结束记录一致；CPU 异常兜底和对应测试是第二轮已见的工作区变化，不是本轮新增。`tests/test_theme.py`、`scripts/render_readme_assets.py`、`docs/RELEASE_NOTES.md`、未跟踪的 `tests/glyph_probe.py` 也与旧快照一致。验前需求 SHA-256 为 `b73c5bf14a9a27383e7e896afa5627452a097fd0f5af857054013ce930c4ff7a`。
- 本次唯一有意写入为报告末尾。验前报告 **56,702 字节**，SHA-256 `a363435a56542c402da52cb912b49382dbc8205330fb938f2b056eca93607349`，作为写后原文前缀校验值。

### 2. AC-1～AC-24 验收

| AC | 结论 | 第三轮证据 |
|---|---|---|
| AC-1 | 失败 | 真机 `--once`：140×40 三标题同一行；120×40、100×40 即使短 IPv6 仍整宽另行。§4.1 明定常规 ≥100 列三栏，且 §7 默认验收环境 ≥100×30。保全 IPv6 和 CPU/GPU 的取舍可提请改需求，**不等于满足现行 AC-1**。 |
| AC-2 | 通过 | 真机面板 IPv4 与 `/usr/sbin/ipconfig getifaddr <默认口>` 一致。 |
| AC-3 | 通过 | 真机 `If` 与 `/sbin/route -n get default` 一致；稳定切换另见 §3。 |
| AC-4 | 通过 | 真机帧无 `lo0`、`127.0.0.1`、`::1`；单测验证排除回环。 |
| AC-5 | 失败 | 长主 IPv6 在 140×40、120×40、100×40、100×30 均完整；但 140×40 冷启动单一真实活跃的链路本地 IPv6 口替身，`--once` 错报 `If N/A`、`IPv6 N/A`；另有长副口地址被截断。 |
| AC-6 | 需人工 | 按要求保留；在单出口环境让独立参考与面板同一时间窗对照。 |
| AC-7 | 通过 | 真正的 CLI PTY 路径：无接口与全端点慢失败替身，`Public N/A`，时钟继续刷新、H/Q 可用，无 traceback。未改变真机网络。 |
| AC-8 | 通过 | 冻结逻辑时钟：首轮三个端点均失败、缓存为空；60 s 再重试；600 s 时恢复，累计第七次调用取得 `203.0.113.4`。这不覆盖 AC-15 的两拍恢复要求。 |
| AC-9 | 通过 | 真机 600.01 s 内打点 2 次，均为现有 `https://api.ipify.org`；第二次计入发起，不推断响应成功。 |
| AC-10 | 需人工 | 按要求保留；未执行任何额外下载。 |
| AC-11 | 需人工 | 按要求保留；未上传。 |
| AC-12 | 通过 | `0/512/2048/5×1024²/3×1024³` → `0 B/s`、`512 B/s`、`2.0 KB/s`、`5.0 MB/s`、`3.0 GB/s`；额外边界见下。 |
| AC-13 | 通过 | 真机两次独立 `--once` 都显示 `Sent 5.5 GB / Recv 4.1 GB`，与同机 `psutil.net_io_counters()` 格式化值一致。 |
| AC-14 | 通过 | 真机首拍 Up/Down 都 `N/A`；计数替身首拍→增长→回退→再增长：`(None,None)→(90,120)→(None,None)→(2,2)` B/s。 |
| AC-15 | 失败 | 空接口时两种模式均压住缓存和正速率；但已知 inactive 且保留 IPv4 的口仍会显示和报正速率，且断开重连保留成功 TTL 可令 Public 空白近 600 s。 |
| AC-16 | 通过 | 真机 90×24，24 行、最宽 90；四项核心行在，未见面板破损。 |
| AC-17 | 通过 | 真机 `--once --no-network` 无 Network；冻结时钟、同主题、长 GPU、两尺寸及有无 CPU、ANSI/纯文本共 8/8 个完整字节流等于 HEAD layout。 |
| AC-18 | 通过 | 真机默认四个尺寸的 `--once` 均含 Network、退出 0；子进程所有权另在 R2-6 判失败。 |
| AC-19 | 通过 | PTY 0.5 s/2 s 观测到正常刷新间隔，启动双采样与 H 键即时重绘不计入稳态；具体间隔见 §3。 |
| AC-20 | 通过 | 601 拍 p50/p95/max `4.474/6.400/8.726 ms`，0 拍 ≥10 ms；同时最多 4 个 Python 线程（含主线程），短附测系统 FD 与线程回到基线。 |
| AC-21 | 失败 | 普通黑名单情形已挡住，但离线 transport 证实显式 `:0` 有第二次 HTTPS 尝试。真实采样未抓包，不据此推断真实 0 端口连通或发生泄露。 |
| AC-22 | 通过 | `356 passed in 0.93s`、`All checks passed!`，两条命令均退出 0。 |
| AC-23 | 通过 | 既有套件全绿；GPU/CPU HEAD 字节对照通过；实机 flags、PTY 的 H/Q 与 HEAD 的终端恢复表现无新增回归。 |
| AC-24 | 通过 | `git diff HEAD -- pyproject.toml` 为空；必需依赖未新增。 |

速率额外输入 `1023/1024/1024²−1/1024²/2⁶³−1` → `1023 B/s`、`1.0 KB/s`、`1024.0 KB/s`、`1.0 MB/s`、`8589934592.0 GB/s`。`1024²−1` 的数字取整会进位，单位按原值仍为 KB/s，没有负数或异常。

### 3. R2-1～R2-6 专项与十分钟观测

**R2-1：隔离全局行为通过，严格白名单未通过。** 使用真实 `OpenerDirector` 和 HTTP/HTTPS 内存 handler 处理 302；`socket.connect`、`create_connection` 若触发即报错，完全离线。先装调用者 opener，普通同域 HTTPS 302 导入前后各有 `2` 次调用；全局对象身份不变。导入后恢复普通全局 opener，重放 HTTPS→HTTP、外部 HTTPS、同主机 `:8443`、未配置 path，均只见初始调用 `1` 次；旧绕过不成立。到配置内 `https://ifconfig.me/ip` 的正对照为 `2` 次。再测 `https://api.ipify.org:0/`，结果为 `2` 次；`?fixture=1` 也被转发，说明 URL 比较不含 query（如果限定为精确 URL，这也是缺口；单独不当作外传）。请求打点是 `GET`、body `None`、固定 UA 和目标 Host，未含内网标识。`net.py:97`、`:119`、`:758`。

**R2-2：空接口已修；普通切换首拍生效；恢复仍有反例。** 给缓存预填 `203.0.113.189`，CLI `--once` 输出 `If/IPv4/Public/Up/Down N/A`，退出 0；常驻 PTY 同样无预填值，出网替身 `0` 次。两口都 `isup=True`、快速路由序列 `en0,en7,None` 时，读取结果 `en0,en7,en0`：可判定第一次切换在下一拍（默认至多约 1 s，0.5 s 刷新至多约 0.5 s；未动真机路由），但当 UDP 只漏一拍、旧 authoritative 仍为 `en0`，会回摆。已有成功缓存时 `block→unblock` 清值不清 TTL：重连后两拍即使 IPv4／速率恢复，公网仍无请求/无值；会等至上次成功后的第 600 秒。

**R2-3：本机 en4/en5 的目标情形通过；一般载波与首拍未通过。** `/sbin/ifconfig en4` 和 `en5` 均报 `media: none`、`status: inactive`。以仅有 `fe80::` 的 en4/en5、管理 UP、预填公网、聚合计数递增为输入：即便首拍 carrier cache 为空，两口也不显示、`extra_interfaces=0`，公网及正速率均抑制。另给 4 个活跃真实类型口（含 `en7` 为 active IPv6-only）并两 inactive 口：`+1 more` 而非 `+3 more`；探测完成后只有 en7 时保留。**展示建议不变：按链路状态过滤，不按 en4/en5 名称。** 两个反例见缺陷表。注入 40 ms 慢命令，单拍 `2.324 ms`；记录 `route` 在 `nvclocktop-default-interface`、`ifconfig` 在 `nvclocktop-link-state`，没有在主采集线程执行；主线程仍有 UDP 路由选源的 `connect/getsockname/close`，源码没有发送数据报。

**R2-4：固定速率宽度通过；常规并排及地址触发稳定性未通过。** 固定 112×40，依次注入 `9.9/10.0 KB/s`、`999.0/1000.0 KB/s`、`9.9/10.0 MB/s`，6 个 Network 标题占位完全相同（整宽）。同一短地址 fixture 在 140×40 六组均三栏；真机短地址也是三栏。改地址为 39 字符 IPv6 即变整宽，换回短地址即回三栏；公网或主口地址变化仍可能造成整屏跳动。`layout.py:198`、`:303`。

**R2-5：核心和累计成对通过，有独立 Pub6 取舍。** 有效 IPv4、长主 IPv6 和 Pub6 都存在时：140×40 九项齐全；100×30 有 If/IPv4/IPv6/Public/Up/Down/Sent/Recv，省略独立 Pub6（完整全局地址仍在 IPv6 行）；100×28、90×24 保住 If/IPv4/Up/Down，可一起折叠 Sent/Recv；未见任何只留 Sent 或只留 Recv。短值在 100×28 可多显示 IPv6/Public。100×28 按当前定义仍是常规，只有四项是 FR-1 行预算未解决的边界；不拿它代替默认 ≥100×30 验收。另有副口值不计量导致截断，见缺陷表。

**R2-6：可终止普通慢 helper，但范围不安全。** 将 `route`、`ifconfig` 分别替换成测试自行启动的 `/bin/sleep 8`（刻意跨过正常超时），并在导入后、进入 CLI 前另启一个完全无关的 `sleep 8`。`--once` 0.450 s、`Q` 0.723 s，均退出 0，两个 helper PID 都消失，**无关进程也消失**。额外以 `--once --no-network --no-cpu` 隔离：无任何 Network helper，导入后启动的默认 SIGTERM 子进程仍被结束（0.384 s）；忽略 SIGTERM 的对照在 CLI 0.451 s 返回后仍活着，由测试核验后清理。未触及外部任务。PTY 中 termios 最终有一个标志位变化；HEAD 和当前的 before/after 完全同样（`lflag 1483→536872395`，控制字符相同），未发现本轮新增的 tty 行为差异。

**真机 CLI 与刷新打点。** `COLUMNS=140 LINES=40 .venv/bin/python -m gpu_clock --once`：24 行 / 最宽 140，CPU、Network、GPU 同行；120×40、100×40：各 38 行、Network 单列；90×24：24 行 / 最宽 90。六次真机调用（另含 `--no-network` 与 `--no-cpu --no-processes`）stderr 均空、退出均为 0。`H` 显示 `Show or hide this help screen`，`Q` 退出；慢端点每次模拟 0.58 s，三次均在公网 worker。PTY 0.5 s 后段采样间隔约 `0.521–0.625 s`，2 s 后段 `1.930/2.016 s`；显示渲染和按 H 触发的即时帧会影响短样本，不把它们当成刷新周期。

**长测（真实本机接口、真实公网 IP，非 PTY）：** 由 `.venv/bin/python -u` 循环调用 `collect_network_info()`，以 `monotonic()` 绝对时间 1 s 调度，用 `perf_counter()` 计单拍，包装 `_request_body()`（仅记录配置中 URL，不留 IP 原值）和 `Thread.start`（按完整线程名计数）。实测：

```text
request (0.01, 'https://api.ipify.org') valid_body True
FINAL 601 600.01 p50/p95/max ms 4.474 6.400 8.726 ge10 0 peak 4
starts: nvclocktop-default-interface=101, nvclocktop-link-state=101, nvclocktop-public-ip=2
requests: [(0.01, 'https://api.ipify.org'), (600.01, 'https://api.ipify.org')]
```

第 600 s 切点恰有刷新 worker，未等待第二次响应。有请求或 helper 重叠时 `/dev/fd` 观测值暂为 7～13；不是只按峰值判泄漏。补充 12 s 真路由、离线公网采样，在每拍后等 0.28 s 用 `os.fstat` 枚举实际 FD，12/12 次均归 `[0,1,2]`、线程归 `MainThread`。正常运行未见累积性泄漏，不抵扣退出钩子缺陷。

### 4. 仍存在的缺陷与代码审查

| ID | 严重程度 | 复现／根因 |
|---|---|---|
| R3-1 | 高 | **误杀无关子进程。** 导入 Network 后启动自己的无关 `sleep 8`，再运行 `--once --no-network` 或 PTY 后按 Q；无关 PID 提前结束。`net.py:668`–`:694` 以导入时快照做差而非基于实际创建记录，也只发 TERM、不 wait；无法保证不误杀、回收完成，另有 PID 快照到 terminate 的竞争窗口。 |
| R3-2 | 中 | **白名单漏拦非 443。** 内存 302 `Location: https://api.ipify.org:0/`，transport 调用数是 2 而非 1。`net.py:119` 的 `port or 443` 把显式零和缺省端口混同，且把非法端口解析错误也当成默认值。并非报告实际连到端口 0。 |
| R3-3 | 中 | **载波与可上网状态混用。** 仅给 `isup=True`、明确 carrier inactive、仍持有 IPv4 的 `en4`，预置公网缓存并增加计数；UI 仍有 en4、缓存 IP 与正速率。反向：只给 active 的 en7 和 `fe80::7`，用事件拦住首拍 carrier worker，`--once` 返回 `If N/A / IPv6 N/A`；放行探测后下一拍才见 en7。热缓存下，仅 active link-local 口且无路由也能把公网缓存和速率带回来。`net.py:422`、`:490`、`:549`。 |
| R3-4 | 中 | **恢复/竞态复现。** 先成功取公网，再一拍无接口，再在 2 s 内恢复：地址值清空，成功 TTL 不清，Public 可空近 600 s。另用事件阻住成功回包；先进入 `wait_for_public_ip()`，再 `block()`，最后放行回包：缓存和等待者都拿回旧代地址，新调用才会被挡。当前常驻不调用 wait，故不把这个并发等待替身描述成常驻必现。旧口还 UP 时，给快速路由 `en0→en7→None`、authoritative 残留 en0，也会回摆。`net.py:214`–`:367`、`:480`。 |
| R3-5 | 中 | **不满足常规三栏。** 120×40、100×40 真机短值已堆叠；140×40 交替短/长主 IPv6，三栏和整宽反复切换，六组速率变化本身已不再触发。`layout.py:198`、`:303`。 |
| R3-6 | 低 | **预留宽度漏算副地址与部分布局预算。** 140×40，主地址短、末尾添加一个 39 字符 IPv6-only 副口；仍三栏且 `en7` 值渲染成 `2001:4860:abcd:1234:5678:ab…`。`layout.py:210` 只量核心行。100×28 的长地址 fixture 也会省略 Public/IPv6，100×30 时有完整全局地址但无独立 Pub6。Sent/Recv 没有拆分。 |
| R3-7 | 低 | **解析异常与线程起不来时的恢复不足。** `ifconfig` 两行间插入非缩进 `notice: malformed` 会变成假接口并让 en7 为 False；Linux 替身 `<UP,LOWER_UP> ... state UNKNOWN` 被当 False，缺少 state 的坏行也被当 False。worker 失败保留任意旧 map／route、仍更新检查时间；模拟 `Thread.start()` 抛 `RuntimeError`，三种 worker 的 `_in_flight` 都永久留 True，公网路径还可能把异常透出。`net.py:243`、`:348`、`:394`、`:605`、`:637`。 |

锁审查：正常路径未见循环等待；锁不包住外部子进程、HTTPS I/O 或 `Event.wait()`。但缓存完成标记与 worker 代次未绑定：旧 worker 清 `_in_flight` 后、`Event.set()` 前如启动新 worker，新的等待可被旧事件提前释放（静态可达，未把它列作 CLI 必现）。探测仅把正确具名且明确状态的行作为权威，比“缺字段即 inactive”更稳健。应先修进程所有权、连接代次和 URL 默认端口判定，再处理布局产品口径。

### 5. 需人工项

1. **AC-6：**稳定单出口，紧邻面板采样对照 ipify，排除出口轮换；本轮不以真实 TTL 请求替代一致性验收。
2. **AC-10：**另行授权后，用受控下载观察随后 1–2 拍 `Down > 0`；本轮没有下载。
3. **AC-11：**另行授权后，仅向自有受控接收端持续传输并看 `Up > 0`；本轮没有上传。

补充验证建议（不改变上表结论）：隔离机做物理断链／双口切换和实际 Linux `ip -o link show`；若需真实线级隐私证据，另在获准的抓包或代理环境验证，不把本轮内存 302 替身当真实抓包。

## 第四轮复测

**日期：2026-11-27；平台：Apple Silicon / macOS；范围：v1.0。结论：不建议 Quick 验收通过。** 17 通过、4 失败、3 需人工。三栏布局和退出误杀的主要复现已修；提交树默认 CLI 在本机仍受已有 CPU 崩溃影响，冷启动性能、未知载波和多地址同屏还有反例。仅使用现有公网 IP 端点做真实查询；其他网络输入为离线替身。无额外下载、无上传、无修改系统网卡。最终只追加本报告。

### 1. Git 与测试原始输出

`git log --oneline -5`：

```text
b56753e docs: v1.0/v1.1 需求文档与 Network 测试报告
ec972d1 feat(network): 新增当前 IP 与流量面板(v1.0,含 D1-D7、R2、R3 修复)
bad703b Fix rainbow clock glyph colors
22f759c Merge remote-tracking branch 'origin/main'
9014990 Fix PyPI README image links
```

`git tag -l` 输出 `baseline-pre-network`、`v1.0.0`、`v1.0.1`、`v1.0.2`。`main`、`baseline-pre-network`、`ec972d1^` 同指 `bad703b008a7f04557604ddd2f41db7221c8a563`；`b56753e^` 为 `ec972d1`；当前分支 `feature/network-ip-traffic` 指 `b56753e`。复测未提交、切换当前分支、推送或还原。</n+
| 提交 | `git show --numstat`（新增／删除） |
|---|---|
| `ec972d1` | `src/gpu_clock/app.py` 22/1；`cli.py` 1/0；`layout.py` 424/12；`net.py` 1012/0；`tests/test_layout.py` 293/1；`tests/test_net.py` 1893/0。 |
| `b56753e` | `docs/REQUIREMENTS_ip_traffic.md` 355/0；`docs/REQUIREMENTS_v1.1_disk_log_io.md` 453/0；`docs/TEST_REPORT_network.md` 601/0。 |

验前 `git status --short --branch`：

```text
## feature/network-ip-traffic
 M docs/RELEASE_NOTES.md
 M scripts/render_readme_assets.py
 M src/gpu_clock/cpu.py
 M src/gpu_clock/theme.py
 M tests/test_cpu.py
 M tests/test_layout.py
 M tests/test_theme.py
?? tests/glyph_probe.py
```

`git diff baseline-pre-network ec972d1 --` 对上面除 `tests/test_layout.py` 的已列路径全部为空，`pyproject.toml` 也为空。`tests/test_layout.py` 对标签原有断言未删改；用户的逐字形配色用例只在工作区（见 §3）。因此在检查的范围内，提交没有混入列出的用户变化。文档提交包含需求和报告，复测没有改动需求。临时 detached worktree `/tmp/gpu-clock-r4.2qEnwu` 通过 `git worktree add --detach … ec972d1` 创建；用显式 `PYTHONPATH=<临时树>/src` 排除原目录 editable 安装串入。测后该树 `git status --short` 为空，`git worktree remove` 退出 0，列表恢复只有原工作区。

两棵树均使用项目 `.venv`，执行 `python -m pytest -p no:cacheprovider` 和 `ruff check --no-cache src tests`。原始结果：

```text
============================= test session starts ==============================
platform darwin -- Python 3.12.13, pytest-9.2.0, pluggy-1.7.0
rootdir: /private/tmp/gpu-clock-r4.2qEnwu
configfile: pyproject.toml
testpaths: tests
collected 187 items

tests/test_app.py ...                                                    [  1%]
tests/test_cli.py ..                                                     [  2%]
tests/test_cpu.py ..                                                     [  3%]
tests/test_figlet.py .                                                   [  4%]
tests/test_gpu.py ...                                                    [  5%]
tests/test_layout.py ..................................                  [ 24%]
tests/test_net.py ...................................................... [ 52%]
..................................................................       [ 88%]
tests/test_theme.py ......................                               [100%]

============================= 187 passed in 1.09s ==============================
clean_pytest_rc=0
All checks passed!
clean_ruff_rc=0
============================= test session starts ==============================
platform darwin -- Python 3.12.13, pytest-9.2.0, pluggy-1.7.0
rootdir: /Users/cong/Documents/AI_Project/gpu-clock
configfile: pyproject.toml
testpaths: tests
collected 388 items

tests/test_app.py ...                                                    [  0%]
tests/test_cli.py ..                                                     [  1%]
tests/test_cpu.py ...                                                    [  2%]
tests/test_figlet.py .                                                   [  2%]
tests/test_gpu.py ...                                                    [  3%]
tests/test_layout.py ................................................... [ 16%]
...........................................................              [ 31%]
tests/test_net.py ...................................................... [ 45%]
..................................................................       [ 62%]
tests/test_theme.py .................................................... [ 75%]
........................................................................ [ 94%]
......................                                                   [100%]

============================= 388 passed in 1.18s ==============================
worktree_pytest_rc=0
All checks passed!
worktree_ruff_rc=0
```

### 2. R3-1～R3-7 定向复测

| 旧缺陷 | 结论 | 独立证据 |
|---|---|---|
| R3-1 | 修复 | 每次先导入 Network、后启动无关 `/bin/sleep 7`。`--once --no-network --no-cpu` 与常驻（Network 打开）PTY 按 `Q` 均退出 0，无关子进程都存活；`H` 可用。测试随后仅清理自建子进程。受控慢自有 helper 仍可能短暂残留，见 R4-6。 |
| R3-2 | 修复 | 内存 HTTP/HTTPS handler 跟踪 transport：`:0`、`:65536`、`:abc`、`:8443` 各 **1 次**；HTTP、外部 HTTPS、非配置路径、非配置 query 同样 **1 次**。配置内 ifconfig.me 和明确 `:443` 的正对照各 **2 次**。Socket 真连接已封住，记录仅 GET、无 body、固定 UA 与目标 Host。 |
| R3-3 | 部分修复 | 明确 inactive＋保留 IPv4＋预填缓存＋增长计数 → 接口为空、Public/Up/Down 均 `None`、请求 0。只有 en7/`fe80::7` 且真实探测替身在 40 ms 后报告 active：冷 `--once` rc=0，显示 `If en7`、`IPv6 fe80::7`。未知/失败探测仍有反例，见 R4-3；等待时间见 R4-2。 |
| R3-4 | 部分修复 | 单调时钟 1000 s 成功后断开、1002 s 重连，调用次数 `1→2`；拦截旧回包，在断开/重连后放行，旧值未写回。两旧口 UP 时 `en0→en7→None→None` 输出 `en0→en7→en7→en7`。但短 uptime、旧请求在飞、以及权威路由长期不刷新仍有例外，见 R4-5。 |
| R3-5 | 指定三栏修复 | 短主地址／39 字符主 IPv6 在 100×40、120×40、140×40 均三栏，边框分别固定 `[0,29,30,57,58,99]`、`[0,34,35,67,68,119]`、`[0,39,40,77,78,139]`；3 个面板内均 0 个 `…`。主 IPv6 可由折行完整重组，固定窗口的长 GPU 名亦保留末尾 `Hardware Edition`。99×40/90×24 Network 整宽。多长地址同屏仍可静默丢行。 |
| R3-6 | 单副口修复，组合未修 | 短主地址＋一个 39 字符 IPv6-only 副口，100/120/140×40 都能按 Network 实际边框内的续行完整重组，无 `…`。同屏长主 IPv6＋相同 Pub6＋两个长副口时，则出现无省略号的值裁切和整行丢失，见 R4-4。 |
| R3-7 | 线程复位修复 | 对三个新实例分别注入 `Thread.start()` 的 `RuntimeError`，均不抛出到测试调用者、`_in_flight=False`。解析器对缺少状态、Linux `state UNKNOWN` 会忽略；但并未对所有坏行判不确定（R4-3）。 |

**短采样**：按 1 s 真机节奏 61 拍，p50/p95/max `5.987/8.017/9.930 ms`，0 拍 ≥10 ms；成功公网请求 1 次，峰值 3 线程，结束 `MainThread`。记录启动次数：link worker **61**、route **1**、public **1**；不是累计线程泄漏，但 link 每拍启动（忽略已有 TTL）。另用 601 个单调时钟刻度由 1000 s 跑到 1600 s，健康路径只发 2 次替身请求。未重跑 10 分钟真机网络；第 3 轮真实长测属于旧版本，本轮不冒充当前结果。冷启动用一条 40 ms 载波探测替身即复现采集 **50.247 ms**；其他慢探测条件可进入 0.3 s 等待路径。

### 3. 既有测试断言变更

**已核验完整性**：从现有工作区 `tests/test_layout.py` 内存剥离新末尾区块后，第三轮 6,777 字节 SHA-256 精确匹配 `93c682427b683edd61419bfbae85d2963c3941f74919885bc3ce111f31274234`。`tests/test_net.py` 去掉 R3 修复新增区块和 `os`、`signal`、`textwrap`，还原单列/三栏相关两处旧断言、去掉新 `_panel_text`、将标签 loader 恢复为 HEAD 时，第三轮 48,846 字节 SHA-256 精确匹配 `a6601ab9be4fc978e6b9d39ec3ff5d3455962ea6a04839854b46c818ae980e21`。因此不是凭新代码猜旧断言；未把这些重建文本写到仓库。

| 用例 | 改前 | 改后 | 判断 |
|---|---|---|---|
| `test_long_ipv6_is_rendered_completely` | `assert any(LONG_IPV6 in line for line in network_lines)`；另断言无 `…` | `joined = _panel_text(rendered, 'Network')`，`assert LONG_IPV6 in joined`；无 `…` 保留 | **成立**：允许同一 Network 面板内折行，但仍要求能重组全部地址；独立按边框测证实指定 fixture。原测试和新测试均未覆盖多长地址同屏。 |
| `test_cpu_and_gpu_panels_are_not_squeezed_by_the_network_panel` | 两面板 `_panel_content(with_network, title) == _panel_content(without_network, title)` | 关闭 Network 时无标题；启用时两面板非空且无 `…`；单独搜索 CPU 的 `12.3/24.0 GiB` 与 `42%`、GPU 的 `Apple M4 Pro` 与 `4096 / 12288 MiB` | 新布局不能沿用整行相等，理由成立；**替代断言有实测漏报**：`_panel_content` 返回整个横排，GPU 名断言可读到 CPU 名。仅把 GPU 的 `Apple M4 Pro` 改成 `BROKEN MODEL` 的内存负对照，在 100×40 和 140×40 仍通过。不能用它证明各自面板无字段损失。 |
| `test_no_network_gpu_panel_matches_the_head_baseline` | loader `git show HEAD:src/gpu_clock/layout.py`；渲染相等及长 GPU 无旧截断 | loader `git show baseline-pre-network:src/gpu_clock/layout.py`；两个既有断言完全不变 | **成立，不是自比。** 干净树中只在内存给当前 `_bottom_panels` 加 `QA INTENTIONAL GPU REGRESSION`，原用例在 90×24 报 `AssertionError: the GPU panel changed at 90x24`，`1 failed in 0.11s`，退出 1；不注入时随两棵树套件通过。若环境缺标签会 skip，本次两处均没有 skip。 |

**标签自身的 `tests/test_layout.py`**：两个 `_format_time` 用例的 3 个期望值 `07:20 AM`、`07:20:09 PM`、`19:20:09` 原样；`test_snapshot_passes_glyph_boundaries_to_clock_coloring` 的 `len(calls)==1` 和 `len(calls[0])==len('10:44:34 AM')` 在 `ec972d1` 原样。它在工作区才被用户的 `test_snapshot_clock_glyphs_keep_one_color_each` 替换，后者冻结日期、检查纯字形文本及每字形一个非空颜色。这个差异在上轮就存在，不是本轮提交删断言。相对第三轮 `tests/test_layout.py` 没有改删任何既有用例／断言。另一个测试盲区：`test_the_link_state_probe_does_not_block_the_collection` 的 autouse fixture 将 `_LINK_STATE_PROBE` 换为无等待 stub，测不到本轮新增的真实冷启动等待，虽绿不能替代独立计时。

### 4. AC-1～AC-24 回归

| AC | 结论 | 证据 |
|---|---|---|
| AC-1 | 通过 | 工作区真机 100/120/140×40 均 CPU/Network/GPU 同行；长短 IP 矩阵三栏稳定、各面板无 `…`。提交树默认 CPU 崩溃单列 AC-18。 |
| AC-2 | 通过 | 真机面板私网 IPv4 与 `ipconfig getifaddr` 一致。 |
| AC-3 | 通过 | 本机实际 `If` 与 `route -n get default` 一致；UDP 路径不可用的换路边界见 R4-5。 |
| AC-4 | 通过 | 真机帧及回环用例排除 `lo0`、`127.0.0.1`、`::1`。 |
| AC-5 | 失败 | 主长地址在指定窗口可完整折行；但真实活跃 IPv6-only 口遇到探测无结果时仍误报 `IPv6 N/A`，且多长地址组合会截断 Pub6。 |
| AC-6 | 需人工 | 稳定单出口下把面板与独立公网参考同窗对照。 |
| AC-7 | 通过 | PTY 三端点各延迟 0.58 s 后失败，均在公网 worker；`Public N/A`，仍刷新，无 traceback。载波冷启动耗时独立记入 AC-20。 |
| AC-8 | 通过 | 1000 s 全端点失败后空缓存（3 次）；1059 s 仍无新请求；1060 s 恢复后第 4 次取到有效 IPv4。 |
| AC-9 | 通过 | 当轮真机 61 拍 1 次，健康 TTL 的 601 拍离线时钟验证 2 次；当前未重做真机 10 分钟。 |
| AC-10 | 需人工 | 本轮无额外下载。 |
| AC-11 | 需人工 | 本轮无上传。 |
| AC-12 | 通过 | 两树单位换算、边界和缺失值用例通过。 |
| AC-13 | 通过 | 多次 `--once` 真机 `Sent 5.9 GB / Recv 4.4 GB`，与同机 `psutil` 格式化一致。 |
| AC-14 | 通过 | 真机首拍 Up/Down `N/A`；计数差分与回退单测通过。 |
| AC-15 | 失败 | 已知 inactive＋IPv4 不再被当作在线；但只有 active link-local 且无默认路由时仍可显示缓存公网/正速率，某些重连不能在两拍内恢复公网。 |
| AC-16 | 通过 | 真机 90×24 为 24 行、最宽 90，Network 整宽，核心项保留。 |
| AC-17 | 通过 | 工作区真机 `--no-network` 不渲染 Network；两树针对标签的 GPU 字节比较通过，内存负对照确会失败。 |
| AC-18 | 失败 | **交付提交树**默认 `--once` 在本机 `cpu_freq()` 抛 `SystemError`，不能完成渲染；加 `--no-cpu` 退出 0。工作区有未提交 CPU 兜底，默认退出 0。基线同样崩溃，非本轮 Network 引入。 |
| AC-19 | 通过 | PTY 0.5 s 稳态 `0.454–0.524 s`，2 s 稳态 `1.939/2.005 s`，排除启动双采样。 |
| AC-20 | 失败 | 真机短采样正常；但 40 ms 冷载波响应导致单拍实测 `50.247 ms`，不满足每拍 `<10 ms`；短采样还观察到每拍创建 link worker。 |
| AC-21 | 通过 | 所列离线恶意端口、HTTP、外域、路径和 query 不会发第二次请求。应用层仅 GET、无请求体、固定 UA 与目标 Host。未做线级抓包；补充 `userinfo` 仍被解析为同一白名单 hostname 并进入离线 transport，可加严格拒绝，但未见实际访问域外或发送本机标识。 |
| AC-22 | 通过 | 干净树 `187 passed`、工作区 `388 passed`；两处 Ruff 检查全绿，四个退出码均为 0。 |
| AC-23 | 通过 | 两树既有套件全绿，`--no-cpu`／`--no-processes` 与 `H`／`Q` 无新回归。CPU 是标签就有的已知缺陷，与 AC-18 的交付检查分开。 |
| AC-24 | 通过 | 标签、提交和工作区的 `pyproject.toml` 无 diff，未新增必需依赖。 |

### 5. 剩余缺陷与人工项

| ID | 严重程度 | 复现与影响 |
|---|---|---|
| R4-1 | 高（交付阻塞，非 Network 新回归） | 干净 `ec972d1` 默认 `.venv/bin/python -m gpu_clock --once` 抛 `SystemError: <built-in function cpu_freq> returned a result with an exception set`；用标签原 `app.py` 同样失败，工作区用户 `cpu.py` 兜底则成功。`--no-cpu` 可绕过。 |
| R4-2 | 中 | 新探测器冷启动并模拟 40 ms `ifconfig`，采集一拍 **50.247 ms**。`net.py:574` 等首次 probe；实机 61 拍启动 link worker 61 次，因为 `ensure_started()` 未看 TTL。不能以短采样无泄漏替代每拍上限。 |
| R4-3 | 中 | 活跃 en7 仅 `fe80::7`，探测成功时 `--once` 有值；探测返回 `None` 时完成事件仍被当作有效应答，回落地址推断后输出 `If N/A/IPv6 N/A`。输入 macOS `status: garbage` 被记 False；Linux `oops: en7: junk state UP` 被记 True；缺字段和合法 `UNKNOWN` 则没有条目。另给仅 active link-local 且无路由、预填缓存和增长计数，仍显示旧 Public 和约 100 B/s。 |
| R4-4 | 中 | 100×40，同一 39 字符全局 IPv6 同时填入主 IPv6 和 Pub6，另加两个长 IPv6-only 副口与 `extra_interfaces=2`。主 IPv6 可重组，但 Pub6 缺尾、无完整副口、无 `+2 more`，无 `…`。120/140×40 在同样输入下也有不完整／消失的副口。`layout.py:352` 先按逻辑条目计数，未按折行后的高度预留或准确汇总。 |
| R4-5 | 中 | 旧公网请求未完成时模拟断线再恢复，两拍内仍不能启动新请求；旧回包已被丢弃，结束后才可启动。另在 uptime 100 s 成功、102 s 重连，`_attempted_at=0` 被误当近 600 s 内已请求，`Public=None`。路由先给 `en7` 后持续 quick=None、旧口仍 UP，令权威查询可返回 en9；推进到 60 s 仍返回 en7，权威只在 t=0 调一次（`net.py:379` 早退）。 |
| R4-6 | 低 | 用 `/bin/sleep 0.7` 替代只由 CLI 启动的慢 `route` helper（保留真实 `subprocess.run` timeout）。`--once` 退出 0 时此 PID 依然在，0.8 s 后消失。删除误杀钩子是正确方向，但 R2-6 的短残留再次出现；未观察到长期残留。 |
| R4-7 | 低（测试门禁） | 只把 GPU 名从 `Apple M4 Pro` 改成 `BROKEN MODEL`，CPU 名不动，新的 squeeze 断言在 100×40 和 140×40 均通过，因为 `_panel_content()` 搜索跨栏。见 §3。 |

人工项仅 AC-6、AC-10、AC-11：分别做稳定出口对照、另获授权后的受控下载和向自有受控接收端的上行。本轮未真正切换物理网卡、未跑真机 Linux、未做抓包；这些不推翻已有反例，也不充当通过证据。

**保存验证基线**：追加前 74,492 字节 SHA-256 `9cc13ae2f331f5721b13ecb9ea6bc55cf709f35e0dd6dcfb02be681ed1ab38ea`，与 `HEAD` 中该报告相同；追加后须验证该前缀逐字节保留、其余 tracked diff 和未跟踪 glyph 文件不变。报告变为工作区 modified 是预期，未提交。

## 第五轮复测

**结论：不建议 Quick 验收通过。** 21 项可自动复核中，19 通过、2 失败（AC-3、AC-15）；AC-6/10/11 需人工。默认 `--once` 崩溃与 Network 栏断行已修复。以下结果针对 v1.0，按用户确认的在线资格判定，不含 v1.1 或物理出口切换。

### 1. Git、自动化与渲染

`git log --oneline -6`：

```text
a4e172b refactor(network): 简化链路判断,修复 R4-2~R4-5、R4-7(第五轮)
5936474 fix(cpu): cpu_freq 异常时降级为 N/A
b56753e docs: v1.0/v1.1 需求文档与 Network 测试报告
ec972d1 feat(network): 新增当前 IP 与流量面板(v1.0,含 D1-D7、R2、R3 修复)
bad703b Fix rainbow clock glyph colors
22f759c Merge remote-tracking branch 'origin/main'
```

| 提交 | `git show --numstat`（增加 / 删除） |
|---|---|
| `5936474` | `src/gpu_clock/cpu.py` 5/1；`tests/test_cpu.py` 13/1 |
| `a4e172b` | `src/gpu_clock/layout.py` 203/33；`src/gpu_clock/net.py` 56/233；`tests/test_net.py` 266/140 |

- `feature/network-ip-traffic` 指向 `a4e172b`；`main` 与 `baseline-pre-network` 均指向 `bad703b`。`cpu.py` 仅包装 `psutil.cpu_freq()`，捕获 `RuntimeError` / `SystemError` / `OSError` / `psutil.Error` 后置 `None`；没有更改其他 CPU 采集、渲染或 GPU 逻辑。`net.py` 净删 **177** 行；289 是增删总数。`test_cpu.py` 13/1，不是单纯 +13。
- 两提交未纳入 `theme.py`、`test_theme.py`、`glyph_probe.py`、`render_readme_assets.py`、`RELEASE_NOTES.md` 或 `test_layout.py` 字形部分。上述工作区文件保留原样，`tests/glyph_probe.py` 仍未跟踪。依赖无 diff。
- 从临时 detached worktree 及原工作区各运行原 `.venv` 的 `python -m pytest -p no:cacheprovider` 和 `ruff check --no-cache src tests`；显式指定各自 `PYTHONPATH=<tree>/src`，通过 `net.__file__` 核对导入。两个临时 worktree 均已删除，没有改原分支。

```text
[干净 a4e172b，darwin / Python 3.12.13 / pytest 9.2.0]
collected 193 items
============================= 193 passed in 1.07s ==============================
PYTEST_RC=0
All checks passed!
RUFF_RC=0
[当前工作区]
collected 393 items
============================= 393 passed in 1.17s ==============================
PYTEST_RC=0
All checks passed!
RUFF_RC=0
```

干净树四个默认 `--once`（不带 `--no-cpu`）均退出 0、stderr 0 字节，各 24 行。使用 `rich.cells.cell_len` 计算边框坐标（0 基，记录每个面板左右边框），不把空白分隔行当作面板行：

| 终端 | 每行面板总宽 | 边框列（顶框、正文含 Load、底框一致） |
|---|---:|---|
| 140×40 | 140 | 0/39、40/77、78/139 |
| 120×40 | 120 | 0/34、35/67、68/119 |
| 100×40 | 100 | 0/29、30/57、58/99 |
| 90×24 | 90 | 上排 0/29、30/89；Network 下排 0/89 |

**CPU `Load` 没有短行或边框错位。** 同一组实采 CPU/GPU 对象、同一 theme 和 140×40 下，载入 `baseline-pre-network` 的 `layout.py` 与当前无 Network 渲染比较：两者 CPU 边框均为 0/46、GPU 为 47/139，面板区逐字节一致（比较时排除时钟）。标签版没有 `--no-network` 参数，因此直接调用它原生的无 Network 渲染。当前 CLI `--once --no-network` 另实测退出 0。四张完整帧见本节附录。

### 2. 重点回归与独立反例

- **AC-5 / R4-3：** `en4/en5` 实机为 UP、`status: inactive`、仅 `fe80::/10`；各次帧不显示，也不贡献 `+N more`。注入单一 `isup=True, fe80::1` 得空接口，符合本轮用户批准的在线定义（不是说真实物理链路一定 inactive）。`isup=True, fd00::1` 的 IPv6-only 实体口保留；有 IPv4 的真机 en0 仍显示链路本地 IPv6。断开的 `isup=False` 口即使有 IPv4 也排除；缺状态、虚拟默认口例外见 R5-2。
- **AC-15 / R4-5 公网缓存：** 预填旧 IP 和增长计数，唯一 en0 显式 down 时主口、公网、上/下行均 `None`。用事件闸门让首个查询在 t=0 卡住，t=1 断开重连即启动新查询；先放行旧响应，缓存仍为 `None`、当前代际事件未触发；放行新响应后立即缓存 `203.0.113.2`。没有等待 TTL。未拨动真实网卡。
- **R4-5 路由：** `en0 → en7 → None` 不回摆；TTL 到期仍重新调用权威 worker。反例：当权威结果后来明确变成 en9，显示仍被旧 `_last_good=en7` 固定，见 R5-1。
- **R4-4 / R4-7：** 100/120/140×40 使用 39 字符主 IPv6、长 `Pub6` 与两个不同的长 IPv6-only 副口。主地址可从折行完整重组，无副口半截地址；若采集器预隐藏 0/2 个，面板分别准确给 `+2 more`/`+4 more`。`Sent/Recv` 成对保留；90×24 仅四个核心字段。空间不足时 `Pub6` 整行折叠，仅以独立 `…` 标识，和 FR-1.5 的文字冲突见 R5-3。独立把 GPU 名改成 `BROKEN MODEL` 后，100×30、100/120/140×40 的槽内断言均拒绝；不是横跨 CPU 栏误匹配。
- **AC-20 / 3 分钟：** 未改 app，直接测真机 `collect_network_info()`；绝对时钟 1 秒一拍，180.517 s / 181 拍。冷拍 **2.153 ms**、P50 **3.828 ms**、P95 **5.101 ms**、最高 **5.980 ms**，≥10 ms 为 **0**。应用对公网端点请求 1 次（ipify 成功）；线程首拍/峰值/结束稳定后 **3/3/1**，FD **8/13/7**；启动公网 worker 1 次、路由 worker 31 次，每个 `route -n get default` 都在 `nvclocktop-default-interface`；主线程 0 次子进程，不等于整个模块没有子进程。另注入 40 ms route：冷拍 **1.247 ms**，子进程替身只在路由线程。开发方 1.96 ms 不作为复现值。三分钟真实采样不是十分钟真机证明。
- **R4-6（已知限制，不单独阻挡验收）：** 替换为仅测试启动的 `/bin/sleep 0.7`，保留原 `subprocess.run` 0.2 s timeout，快速 `--once --no-cpu`（替换 GPU 初始化为 fixture）退出 0 时 helper PID 仍在、900 ms 后已消失。原速 GPU 再现中退出时 PID 已不在。独立测试套件验证无退出钩子、无关子进程存活。此为自有 route helper 的短时残留，不是恢复后台链路探测，也没证据显示长期泄漏或误杀。

### 3. 删除测试的审查

真正移除且没有必要保留原对象的六项：`test_the_link_state_probe_parses_the_macos_output`、`test_the_link_state_probe_parses_the_linux_output`、`test_a_pending_probe_does_not_read_as_no_interface`、`test_a_broken_ifconfig_line_does_not_hide_an_interface`、`test_an_unknown_linux_state_is_not_a_carrier`、`test_an_interface_without_a_status_is_unknown`。它们断言已删除的探测器、解析器或等待状态。另一个旧名字 `test_the_link_state_probe_does_not_block_the_collection` 改为 `test_the_collection_starts_no_helper_command`，新增冷拍计时，并保留慢 route 回归。三个 carrier/IPv4 行为测试改写为用户批准的可用地址 / `isup` 语义，不是等价改名，旧物理 carrier 对 IPv4 的强保证确实撤销。独立可用地址、离线缓存、速率、IPv6、路由、重定向和生命周期仍有测试；未找到与删除探测器无关的完整用例被移除。但默认虚拟口、缺状态、权威结果实际替换旧 quick 缓存尚无反例门禁。`BROKEN MODEL` 负对照有效。

### 4. AC-1～AC-24

| AC | 结论 | 证据 |
|---|---|---|
| AC-1 | 通过 | 干净树 100/120/140×40 及长 IPv6 fixture 均为 CPU/Network/GPU 同排方框。 |
| AC-2 | 通过 | 逐帧 `IPv4 192.168.31.51` 同 `ipconfig getifaddr en0`。 |
| AC-3 | 失败 | 真机 `route` 与帧均为 en0；离线边界权威切换至 en9 仍显示 en7（R5-1）。 |
| AC-4 | 通过 | 真机只显示 en0；`test_interfaces_skip_loopback_down_and_virtual_devices` 覆盖 `lo`/`lo0` 和回环数据。 |
| AC-5 | 通过 | 按确认的新在线定义，纯链路本地下无在线口，IPv6 降级；合格主口长 IPv6 完整折行，不截断。 |
| AC-6 | 需人工 | 本轮不做出口轮换/对照；人工协调切换出口后对照面板和 ipify，区分缓存期。 |
| AC-7 | 通过 | PTY 公网 worker 人为等待 5 s，期间以 0.5 s/2 s 持续刷帧，无 traceback，Q 退出 0。 |
| AC-8 | 通过 | `test_public_ip_returns_none_when_every_endpoint_fails`、fallback/cache 用例与独立重连代际探针；真实网络未故意中断。 |
| AC-9 | 通过 | 3 分钟真机 1 次；成功路径的伪时钟 t=0…600 一秒一拍只触发 2 次；不是 10 分钟真机抓包。 |
| AC-10 | 需人工 | 获单独授权后，从受控源下载，验 1–2 拍 `Down > 0` 和 `/s`。 |
| AC-11 | 需人工 | 获单独授权后向自有受控接收端传输，验 1–2 拍 `Up > 0`。 |
| AC-12 | 通过 | `test_format_rate_matches_acceptance_values` 与边界参数用例覆盖要求的单位。 |
| AC-13 | 通过 | 真机独立计数约 6,856,588,288 / 5,544,727,552 B；四次进程启动后的面板量级 6.4 / 5.2 GB，未清零。 |
| AC-14 | 通过 | 四次冷启动均 `N/A`；相邻拍差分、回退无负速率用例通过。 |
| AC-15 | 失败 | 显式 down 与代际恢复通过；缺 `stats` 或仅有虚拟默认口时仍显示旧公网和正速率，违反批准的新在线定义（R5-2）。 |
| AC-16 | 通过 | 90×24 帧 24 行，宽度 90，Network 下排保留 If/IPv4/Up/Down，无溢出。 |
| AC-17 | 通过 | 当前 `--once --no-network` 退出 0；冻结时钟长 GPU fixture 在 90/140 列与标签逐字节一致，140 列同 CPU/GPU 对象面板字节亦一致。 |
| AC-18 | 通过 | 干净树 4/4 默认 `--once` 退出 0：CPU/GPU/Network 齐，CPU 频率缺值 N/A。 |
| AC-19 | 通过 | PTY 稳态约 0.454–0.561 s / 1.980–2.029 s；排除 Live 首次额外采样和 H/Q 打断。计数由本地替身推进。 |
| AC-20 | 通过 | 181 个真机采集样本全部低于 10 ms；结束线程 1，FD 7；另有慢 helper 离线注入（无十分钟新增实测）。 |
| AC-21 | 通过 | 实际 TLS 前传输钩子看到 `HTTPSConnection api.ipify.org:443`、`GET / HTTP/1.1`、仅标准头和固定 UA，`body=None`；离线 allowlist/重定向/全局 opener 回归全过。没有对其他站点发请求。 |
| AC-22 | 通过 | 干净 193/193、工作区 393/393，ruff 两处均 0。 |
| AC-23 | 通过 | 七个既有测试文件均通过；PTY 用 `--no-cpu --no-processes`，H 显示独立 Help 及 `Show or hide this help screen.`，Q 退出 0；CPU 明确只有单独的频率异常兜底提交。 |
| AC-24 | 通过 | `git diff baseline-pre-network a4e172b -- pyproject.toml` 和工作树对该文件无差异。 |

### 5. 剩余缺陷

| ID | 严重程度 | 复现与影响 |
|---|---|---|
| R5-1 | 中 | 在 `_DefaultInterfaceResolver.name()` 令 quick 依次为 en0、en7、None，en7 保持 UP；在 ≥5 s 的刷新后让 `route` 返回 en9，后续 quick 仍 None。实得 `_name=en9`、`_last_good=en7`、`name()=en7`；权威结果没有替换旧 quick，面板可能长期报错主接口（AC-3）。 |
| R5-2 | 中 | 准备唯一带 IPv4 的 en0 但 `net_if_stats()` 缺该条目；另一个替身只提供 UP 带 IPv4 的默认 `utun8`。两次注入旧 `203.0.113.99` 和约一秒内 +200/+300 B；两次均被当在线并输出旧 IP 及约 200/300 B/s。`_collect_interfaces()` 放行缺状态并豁免默认虚拟口。与批准的 `isup && 非虚拟` 规则不符（AC-15）。 |
| R5-3 | 低 | 在 140×40 注入长主全局 IPv6、长公网 IPv6、两个长 IPv6-only 副口；主 IPv6 完整，`Pub6` 被整行省略、以独立 `…` 表示。R4-4 的「不截半、计数准」已过，但若照 FR-1.5 的「具备时展示」字面，常规宽屏仍丢公网 IPv6；不重复算作要求展示一串合法主 IPv6 的 AC-5 失败。 |

**本次改动仅本报告。** 追加前 92,131 字节的 SHA-256 为 `78a4f6b5fc5ef9910d41fab5304467410d54fa0f947d4dddd47058d114419cf8`；写入时立即校验此前缀不变。未修改源代码、测试或需求，未上传、下载测试文件、提交或推送。

### 附录：干净树默认渲染帧

命令模式：`COLUMNS=<宽> LINES=<高> PYTHONPATH=<clean>/src <原仓库>/.venv/bin/python -m gpu_clock --once`。保留所有行；去除行尾填充空格，公网 IPv4 以等宽示例地址脱敏，边框坐标来自未脱敏原始帧。

**140×40 — exit 0**

```text
                             ██╗      ██████╗     ██╗      ██╗        ███████╗  ██╗       █████╗    ███╗   ███╗
                            ███║     ██╔═████╗██╗███║     ███║     ██╗██╔════╝ ███║      ██╔══██╗   ████╗ ████║
                            ╚██║     ██║██╔██║╚═╝╚██║     ╚██║     ╚═╝███████╗ ╚██║      ███████║   ██╔████╔██║
                             ██║     ████╔╝██║██╗ ██║      ██║     ██╗╚════██║  ██║      ██╔══██║   ██║╚██╔╝██║
                             ██║     ╚██████╔╝╚═╝ ██║      ██║     ╚═╝███████║  ██║      ██║  ██║   ██║ ╚═╝ ██║
                             ╚═╝      ╚═════╝     ╚═╝      ╚═╝        ╚══════╝  ╚═╝      ╚═╝  ╚═╝   ╚═╝     ╚═╝

                                                         November 27, 2026 | Friday
                                                              Q Quit | H Help

┌──────────────── CPU ─────────────────┐┌───────────── Network ──────────────┐┌─────────────────────────── GPU ────────────────────────────┐
│ CPU    Apple M5 Pro                  ││ If     en0                         ││ Device    GPU 0  Apple M5 Pro                              │
│ Use                   22%            ││ IPv4   192.168.31.51               ││ Cores     20 GPU cores                                     │
│ RAM                   49.4/64.0 GiB  ││ IPv6   fe80::1c00:3dd6:7faa:4aef   ││ GPU                                 N/A                    │
│ Load   5.81 / 5.59 / 5.27            ││ Public 203.0.113.123               ││ Unified                             50578 / 65536 MiB      │
│ Freq   18 threads   N/A              ││ Up     N/A                         ││ Temp                                N/A                    │
│ Temp   N/A                           ││ Down   N/A                         ││ Power                               N/A                    │
│ Threads■ ■ ■ ■ ■ ■ ■ ■ ■ ■           ││ Sent   6.4 GB                      ││ Fan                                 N/A                    │
│        ■ ■ ■ ■ ■ ■ ■ ■               ││ Recv   5.2 GB                      ││ Metal     Metal                                            │
│                                      ││                                    ││                                                            │
│                                      ││                                    ││                                                            │
│                                      ││                                    ││                                                            │
│                                      ││                                    ││                                                            │
└──────────────────────────────────────┘└────────────────────────────────────┘└────────────────────────────────────────────────────────────┘
```

**120×40 — exit 0**

```text
                   ██╗      ██████╗     ██╗      ██╗        ███████╗ ██████╗    █████╗    ███╗   ███╗
                  ███║     ██╔═████╗██╗███║     ███║     ██╗██╔════╝ ╚════██╗  ██╔══██╗   ████╗ ████║
                  ╚██║     ██║██╔██║╚═╝╚██║     ╚██║     ╚═╝███████╗  █████╔╝  ███████║   ██╔████╔██║
                   ██║     ████╔╝██║██╗ ██║      ██║     ██╗╚════██║ ██╔═══╝   ██╔══██║   ██║╚██╔╝██║
                   ██║     ╚██████╔╝╚═╝ ██║      ██║     ╚═╝███████║ ███████╗  ██║  ██║   ██║ ╚═╝ ██║
                   ╚═╝      ╚═════╝     ╚═╝      ╚═╝        ╚══════╝ ╚══════╝  ╚═╝  ╚═╝   ╚═╝     ╚═╝

                                               November 27, 2026 | Friday
                                                    Q Quit | H Help

┌────────────── CPU ──────────────┐┌─────────── Network ───────────┐┌────────────────────── GPU ───────────────────────┐
│ CPU    Apple M5 Pro             ││ If     en0                    ││ Device    GPU 0  Apple M5 Pro                    │
│ Use              20%            ││ IPv4   192.168.31.51          ││ Cores     20 GPU cores                           │
│ RAM              49.5/64.0 GiB  ││ IPv6   fe80::1c00:3dd6:7faa:4 ││ GPU                           N/A                │
│ Load   5.81 / 5.59 / 5.27       ││        aef                    ││ Unified                       50678 / 65536 MiB  │
│ Freq   18 threads   N/A         ││ Public 203.0.113.123          ││ Temp                          N/A                │
│ Temp   N/A                      ││ Up     N/A                    ││ Power                         N/A                │
│ Threads■ ■ ■ ■ ■ ■ ■ ■ ■ ■      ││ Down   N/A                    ││ Fan                           N/A                │
│        ■ ■ ■ ■ ■ ■ ■ ■          ││ Sent   6.4 GB                 ││ Metal     Metal                                  │
│                                 ││ Recv   5.2 GB                 ││                                                  │
│                                 ││                               ││                                                  │
│                                 ││                               ││                                                  │
│                                 ││                               ││                                                  │
└─────────────────────────────────┘└───────────────────────────────┘└──────────────────────────────────────────────────┘
```

**100×40 — exit 0**

```text
         ██╗      ██████╗     ██╗      ██╗        ███████╗ ██████╗    █████╗    ███╗   ███╗
        ███║     ██╔═████╗██╗███║     ███║     ██╗██╔════╝ ╚════██╗  ██╔══██╗   ████╗ ████║
        ╚██║     ██║██╔██║╚═╝╚██║     ╚██║     ╚═╝███████╗  █████╔╝  ███████║   ██╔████╔██║
         ██║     ████╔╝██║██╗ ██║      ██║     ██╗╚════██║  ╚═══██╗  ██╔══██║   ██║╚██╔╝██║
         ██║     ╚██████╔╝╚═╝ ██║      ██║     ╚═╝███████║ ██████╔╝  ██║  ██║   ██║ ╚═╝ ██║
         ╚═╝      ╚═════╝     ╚═╝      ╚═╝        ╚══════╝ ╚═════╝   ╚═╝  ╚═╝   ╚═╝     ╚═╝

                                     November 27, 2026 | Friday
                                          Q Quit | H Help

┌─────────── CPU ────────────┐┌──────── Network ─────────┐┌───────────────── GPU ──────────────────┐
│ CPU    Apple M5 Pro        ││ If     en0               ││ Device    GPU 0  Apple M5 Pro          │
│ Use          20%           ││ IPv4   192.168.31.51     ││ Cores     20 GPU                       │
│ RAM          49.4/64.0 GiB ││ IPv6   fe80::1c00:3dd6:7 ││           cores                        │
│ Load   5.81 / 5.59 / 5.27  ││        faa:4aef          ││ GPU                 N/A                │
│ Freq   18 threads   N/A    ││ Public 203.0.113.123     ││ Unified             50540 / 65536 MiB  │
│ Temp   N/A                 ││ Up     N/A               ││ Temp                N/A                │
│ Threads■ ■ ■ ■ ■ ■ ■ ■ ■ ■ ││ Down   N/A               ││ Power               N/A                │
│        ■ ■ ■ ■ ■ ■ ■ ■     ││ Sent   6.4 GB            ││ Fan                 N/A                │
│                            ││ Recv   5.2 GB            ││ Metal     Metal                        │
│                            ││                          ││                                        │
│                            ││                          ││                                        │
│                            ││                          ││                                        │
└────────────────────────────┘└──────────────────────────┘└────────────────────────────────────────┘
```

**90×24 — exit 0**

```text
          _        ___       _       _          ____    _  _        _     __  __
         / |      / _ \   _ / |     / |      _ | ___|  | || |      / \   |  \/  |
         | |     | | | | (_)| |     | |     (_)|___ \  | || |_    / _ \  | |\/| |
         | |     | |_| |  _ | |     | |      _  ___) | |__   _|  / ___ \ | |  | |
         |_|      \___/  (_)|_|     |_|     (_)|____/     |_|   /_/   \_\|_|  |_|

                                November 27, 2026 | Friday
                                     Q Quit | H Help

┌─────────── CPU ────────────┐┌────────────────────────── GPU ───────────────────────────┐
│ CPU    Apple M5 Pro        ││ Device    GPU 0  Apple M5 Pro                            │
│ Use              21%       ││ Cores     20 GPU cores                                   │
│ RAM    49.3/64.0 GiB       ││ GPU                               N/A                    │
│ Load   5.8 5.6 5.3         ││ Unified                           49.3/64.0 GiB          │
│ Threads■ ■ ■ ■ ■ ■ ■ ■ ■ ■ ││ Metal     Metal                                          │
│        ■ ■ ■ ■ ■ ■ ■ ■     ││                                                          │
│                            ││                                                          │
└────────────────────────────┘└──────────────────────────────────────────────────────────┘
┌─────────────────────────────────────── Network ────────────────────────────────────────┐
│ If   en0                                                                               │
│ IPv4 192.168.31.51                                                                     │
│ Up   N/A                                                                               │
│ Down N/A                                                                               │
└────────────────────────────────────────────────────────────────────────────────────────┘
```
