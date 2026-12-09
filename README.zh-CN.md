# serpkit

[English](README.md) | **简体中文**

基于 [CloakBrowser](https://github.com/CloakHQ/cloakbrowser)（**C++ 源码层打补丁**的隐身 Chromium）的搜索 / 抓取 **CLI**。代码覆盖 20 个搜索引擎（2026-12-09 实测 18 个可用，见[实测可用性矩阵](#实测可用性矩阵重要)）；一次搜索就是打开引擎结果页，输出**清洗后的纯 HTML**。自 2026-12-09 改版起**不再有 JSON schema、引擎提取选择器和深度搜索**（见[输出契约](#输出契约)），任意 URL 还可直接抽取为 HTML 或 **Markdown**。CLI 文案双语（English / 简体中文），自动跟随系统语言，可用 `SERPKIT_LANG` 强制指定。**本仓库只做 CLI，不做任何平台（Claude Code skill / MCP / IDE）的集成**——集成方式由使用者自定。

---

## 目录

- [安装](#安装)
- [浏览器常驻](#浏览器常驻persistent-server)
- [快速开始](#快速开始)
- [命令行参数](#命令行参数)
- [输出契约](#输出契约)
- [Markdown 渲染](#markdown-渲染-md)
- [批量模式](#批量模式---batch-file)
- [支持的搜索引擎](#支持的搜索引擎)
- [网页爬取模式](#网页爬取模式)
- [会话管理](#会话管理)
- [反爬虫机制](#反爬虫机制)
- [验证码处理](#验证码处理)
- [退出码约定](#退出码约定)
- [环境变量](#环境变量)
- [项目结构](#项目结构)
- [注意事项](#注意事项)

---

## 安装

**要求：** Python 3.9+

```bash
git clone git@github.com:lisniuse/serpkit.git
cd serpkit
pip install -r requirements.txt      # cloakbrowser(含 playwright) bs4 lxml markdownify
cloakbrowser login                   # 邮箱领免费 key（1 个并发会话）
                                     # 或访问 https://cloakbrowser.dev/free ；CI/无终端环境
                                     # 设置 CLOAKBROWSER_LICENSE_KEY=cb_xxx
```

serpkit **首次运行**会自动下载 CloakBrowser 定制 Chromium 二进制（约 300MB）。若该下载在你的网络里很慢，先带代理预热一次：

```bash
HTTPS_PROXY=http://127.0.0.1:7890 cloakbrowser doctor
```

**无需** `playwright install`——CloakBrowser 自带浏览器本体，Playwright 只是底层驱动 API。CloakBrowser 未安装或授权失败时，serpkit 会打印分步安装教程并以 `1` 退出（**已不再有自带 Chromium 回退**）。

---

## 浏览器常驻（Persistent Server）

默认（`--server auto`）下 CloakBrowser 进程**比 CLI 活得久**：首次运行会派生一个
后台服务进程占住浏览器，把 CDP 端点发布在 `user_data/cloak_server.json`；后续运行
直接 `connect_over_cdp` 连上去，退出时只断开连接——不再重复启动、不再重复授权握手。

```bash
python search.py --server status   # 查看常驻浏览器的 pid / 存活时长 / 启动参数
python search.py --server stop     # 关掉它（headless/proxy 参数变化时也会自动换代）
python search.py --server off ...  # 绕过服务，回到每次自启自关
```

说明：

- 服务进程 15 分钟没有客户端来访会自毁（`SERPKIT_IDLE_TTL` 可改）。
- 免费授权 = 1 个并发会话：常驻服务还在跑时用 `--server off` 会再起一个浏览器，
  授权会拒绝第二个 → 先 `--server stop`。
- 常驻浏览器是**整机共享**的：Cookie 仍按会话文件走，但别指望两个并发进程在同一
  服务上互相隔离会话（各自设 `ASX_STATE_FILE`）。

## 快速开始

```bash
# 搜索（默认引擎 google）—— stdout 即清洗后的 SERP HTML
python search.py -q "Python asyncio 教程"

# 指定引擎
python search.py -q "Python 异步编程" -e baidu

# 输出 Markdown
python search.py -q "GTA6 移植进度" -e bing --md

# 爬取任意 URL —— HTML / 纯文本 / Markdown
python search.py -u https://example.com
python search.py -u https://some.site/article --md
```

---

## 命令行参数

| 参数 | 简写 | 默认值 | 说明 |
|------|------|--------|------|
| `--query` | `-q` | — | 搜索关键词 |
| `--engine` | `-e` | `google` | 搜索引擎名称（见下方列表） |
| `--url` | `-u` | — | 直接爬取指定 URL，返回纯净 HTML |
| `--wait-for` | — | — | 爬 URL 时等待指定 CSS 选择器出现再提取（仅 `-u`） |
| `--no-headless` | — | — | 以有头（可见窗口）模式运行浏览器 |
| `--proxy` | — | — | 代理 URL，直接传给 CloakBrowser 二进制，如 `http://127.0.0.1:7890` 或 `socks5://user:pass@host:port` |
| `--md` | — | — | 所有模式输出 **Markdown**（需 `pip install markdownify`） |
| `--as-text` | — | — | `-u` 爬取返回纯文本（与 `--md` 同时给出时 `--md` 优先） |
| `--no-auto-close` | — | — | 输出后保持浏览器打开，按 Enter 才关闭 |
| `--list-engines` | — | — | 列出引擎及 URL 模板后退出 |
| `--clear-session` | — | — | 删除已保存的浏览器会话/Cookie 并退出 |
| `--batch-file` | — | — | 批量模式，见下文 |
| `--server` | — | `auto` | 浏览器常驻：`auto` = 跨命令复用后台 CloakBrowser 服务进程 · `off` = 每次自启自关 · `stop` / `status` 管理服务（env `SERPKIT_SERVER`）|

2026-12-09 改版移除：`--json`、`--deep`、`--deep-html`、`--deep-workers`、`--workers`、`-n`、`--browser`（CloakBrowser 已是唯一后端）。

---

## 输出契约

**stdout 一律是纯 HTML，不再提供 JSON 导出。** 代码里的引擎配置只剩「名称 + 搜索 URL 模板」，全部提取选择器随 JSON schema 一起删除——清洗后的 SERP 本身就是结果。

**清洗规则**（SERP 与 `-u` 爬取完全一致）：

| 删除 | 保留 |
|------|------|
| `<style>`、`<link>`（样式表）、`<script>`、`<noscript>`、`<meta>`、`<template>`/`<slot>` 标签**及其整棵子树** | 其余所有标签与文字结构，原样保留 |
| **全部属性**：`class`、`id`、`style`（内联样式）、`data-*`、事件处理器、埋点属性 | **仅 `<a href>`**——链接存活，供引用溯源 |
| HTML 注释、整个 `<head>` | 只输出 `<body>` 内容；空白压缩 |

保证：

- stdout **只有**文档本身；`[INFO]/[WARN]/[CAPTCHA]` 全部走 stderr，`> file.html` 永远干净。
- 批量块分隔用 `<!-- -->` 注释，整个输出流仍是合法 HTML。
- 网站改版不再"弄坏解析器"——最坏也只是"HTML 难看点"，不存在随选择器腐烂的 schema。

---

## Markdown 渲染 (`--md`)

**所有模式**均可用，包括抽取**任意网页 URL**：

```bash
python search.py -u https://en.wikipedia.org/wiki/GTA_VI --md > gta6.md
python search.py -q "news" -e bing --md > serp.md
```

清洗后的 HTML 交给 [markdownify](https://pypi.org/project/markdownify/)：有结构的映射（`<h1-6>`→`#`、`<a href>`→`[文字](url)`、`<table>`→GFM、`<ul>/<ol>`→`-`/`1.`），没有 Markdown 对应物的（页面外壳、层层嵌套的 `<div>/<span>`、表单残骸）一律降级为纯文本——不设 schema、见招拆招。后置步骤清掉属性剥离留下的空图片/空链接壳；`markdownify` 未安装时 WARN 一次并降级为纯文本。

---

## 批量模式 (`--batch-file`)

逐条调用 CLI 每次都要付浏览器冷启动。批量模式只开**一个浏览器**，按引擎分组、组内顺序执行（CloakBrowser 免费授权 = 1 个并发会话；单条失败不影响整批）：

```bash
cat > queries.json <<'EOF'
[
  {"query": "泰国 橡胶 减产 2026", "engine": "baidu", "tag": "ru"},
  {"query": "opec supply cut", "engine": "google", "tag": "sc"}
]
EOF
python search.py --batch-file queries.json --proxy http://127.0.0.1:7890
```

输出为每个查询一个 HTML 块，按输入顺序：

```html
<!-- [1/2] engine=baidu query=泰国 橡胶 减产 2026 tag=ru -->
<body>…</body>

<!-- [2/2] engine=google query=opec supply cut tag=sc -->
<body>…</body>
```

失败项保留块头并内联 `<!-- ERROR: … -->`。

---

## 支持的搜索引擎

完整列表及 URL 模板见 `python search.py --list-engines`。

| 分组 | 引擎 |
|------|------|
| 全球 | `google`/`g` · `bing`/`b` · `duckduckgo`/`ddg` · `yahoo` · `yandex` · `ecosia` · `startpage` · `brave` · `ask` · `dogpile` · `searx` |
| 中国 | `baidu` · `sogou` · `360` · `shenma` |
| 东亚 | `naver` · `yahoo_jp` |
| 隐私向 | `metager` · `swisscows` |
| 俄罗斯 | `mail` |

### 实测可用性矩阵（重要）

代码"支持"≠当前网络环境下"能返回结果"。最新批量实测：**2026-12-09，CloakBrowser 后端，中国大陆 + 本地 7890 代理，`pytest -m live`**（可见文本 ≥ 200 字符 = 可用），**20 个引擎中 18 个通过**——多个曾被判"死亡"的引擎已复活，因为整页输出不再依赖提取选择器。反爬策略会漂移，重大选型前请重跑 live 套件：

| 引擎 | 结果 | 备注 |
|------|:---:|------|
| `baidu` `sogou` `360` `shenma` | ✅ | 中文引擎直连；短时间连打会触发限流（近空页 exit 3），需轮换 |
| `google` `bing` `brave` `yahoo` `yandex` `mail` `naver` `yahoo_jp` | ✅ | 走代理 |
| `duckduckgo` `startpage` `swisscows` `metager` `searx` `dogpile` | ✅ | 已复活：旧结论的失败源于选择器腐烂，并非封锁 |
| `ask` | ⚠️ | SERP 近乎空页（149 字符），处于软失败边缘 |
| `ecosia` | ❌ | 0 字符，当前网络被完全拦截 |

---

## 网页爬取模式

`-u` / `--url` 爬取任意网页，返回清洗 HTML（`--md` 转 Markdown，`--as-text` 转纯文本），清洗规则见[输出契约](#输出契约)；SPA 页面配合 `--wait-for`：

```bash
python search.py -u https://news-site.com/article/123 --wait-for ".article-body" --md
```

---

## 会话管理

浏览器会话数据（Cookie、LocalStorage、SessionStorage）自动保存在 `user_data/storage_state.json`，下次运行自动加载，模拟持续使用同一浏览器，降低被判定为机器人的概率。

- `user_data/` 已被 gitignore，不会提交
- 行为异常时可 `--clear-session` 重新开始
- CloakBrowser 自身的指纹种子存于其 profile/缓存——删 serpkit 会话并不会轮换指纹

---

## 反爬虫机制

指纹层面全部交给 **CloakBrowser 的源码级补丁**（UA、client hints、canvas/WebGL、插件、硬件信息、GPU 值……打在 Chromium 本体里）。serpkit 层保留：

| 措施 | 说明 |
|------|------|
| 地区 i18n | 按引擎地区把 `locale`/时区传给二进制（`--lang`、fingerprint timezone） |
| 会话持久化 | 像长期使用的浏览器一样复用 Cookie/Storage |
| 拟人延迟 | 加载后随机 0.3~2.6s 停顿，爬取时滚动到底收敛 |
| 代理直通 | HTTP/SOCKS5 直接交给二进制（含带认证的 SOCKS5） |
| 无头一致性 | 补丁二进制自报协调的 headless 尺寸 |

原先的运行时 JS 隐身注入（init script、伪造头、随机 UA）已**删除**——在源码级补丁浏览器上，它们反而与二进制自身指纹矛盾，本身就是检测特征。

---

## 验证码处理

Google 的 `/sorry/` 在页面加载后通过最终 URL 与页面标题识别（无需 DOM 规则）→ stderr 提示 + exit `2`。应对：

1. 换网络路径或 IP（VPN 节点切换、手机热点）
2. `--no-headless --no-auto-close` 打开可见窗口手动过验证
3. 换引擎 / 降低调用频率

---

## 退出码约定

| 码 | 含义 |
|----|------|
| `0` | 成功，页面有内容 |
| `1` | 参数/配置错误，或 CloakBrowser 未安装/授权失败（会打印安装教程） |
| `2` | Google 验证码（`/sorry/`）——换引擎或 `--no-headless` 手动过验证 |
| `3` | 页面**几乎无可见内容**（< 40 字符启发式）——限流软失败或确实为空；多引擎调度方可据此换引擎 |

---

## 环境变量

| 变量 | 作用 |
|------|------|
| `ASX_STATE_FILE` | 覆盖会话状态文件路径。**并发/多进程调用方必须为每个进程指定独立路径**，否则会共享同一 `storage_state.json` 互相串写 Cookie |
| `CLOAKBROWSER_LICENSE_KEY` | CloakBrowser 授权 key（代替 `cloakbrowser login`） |
| `SERPKIT_LANG` | 强制 CLI 文案语言：`zh` / 其余值→英文。未设置则跟随系统 locale（`LC_ALL`/`LC_MESSAGES`/`LANG`，再看系统区域设置）。机器可读面（批量块头、退出码）与语言无关 |
| `SERPKIT_SERVER` | `--server` 的环境变量默认值（`auto`/`off`） |
| `SERPKIT_IDLE_TTL` | 常驻服务空闲自退秒数（默认 900） |

---

## 项目结构

```
serpkit/
├── search.py           # 整个 CLI，单文件
├── requirements.txt    # Python 依赖
├── .gitignore
├── README.md           # English
├── README.zh-CN.md     # 简体中文
└── user_data/          # 浏览器会话数据（自动创建，gitignored）
    └── storage_state.json
```

---

## 注意事项

1. **网络环境**：国内 Google/Bing/Brave 需代理；Baidu/Sogou/360 在海外可能被限。
2. **授权**：CloakBrowser 免费 key 仅 **1 个并发会话**——批量模式因此串行；要多路并行需 CloakBrowser Pro。
3. **限流**：集中打一个引擎会触发限流或验证码；工具已内置拟人间隔，但仍建议自行节制。
4. **合规**：遵守各引擎服务条款，仅用于合法的个人学习与研究。
5. **首次运行**：较慢（下载 CloakBrowser 二进制 + Playwright 初始化），之后复用二进制与会话。
