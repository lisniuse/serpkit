# tests

两类测试，互不干扰：

## 1. CI-safe 单测（默认，全部 mock，无网络/无浏览器/无授权）

```bash
pip install -r requirements-dev.txt
pytest                      # 收集 tests/，自动排除 live 标记
```

| 文件 | 覆盖 |
|------|------|
| `test_cleaning.py` | 输出契约本体：属性剥离（仅留 `<a href>`）、style/script/meta 子树、注释、body-only、空白压缩、`_content_size` 阈值、`--md` 渲染与降级 |
| `test_engines.py` | 引擎配置不变量：只剩 名称+URL 模板、`{query}` 占位、别名共享、i18n 表合法、源码中禁止选择器复活（回归守卫） |
| `test_server.py` | 常驻服务：状态读写、参数匹配复用、headless/proxy 不匹配换代、死连接重生、spawn error 回退直启、锁竞争、`--__serve` 生命周期 |
| `test_browser.py` | 浏览器边界（fake Playwright）：create_context 双路径、license 拒绝 exit 1、远端浏览器绝不 close、/sorry/ 识别 exit 2、搜索/爬取/批量全流程与失败隔离、会话文件读写 |
| `test_cli.py` | CLI 表层（subprocess）：help、已删参数必须报错、无参/坏参退出码、batch 输入校验、--server status/stop |

## 2. Live 引擎可用性（真起 CloakBrowser 打真实引擎）

前置：`pip install cloakbrowser && cloakbrowser login`；国际引擎需要代理。

```bash
pytest tests/test_live_engines.py -m live -v
PROXY=http://127.0.0.1:7890 pytest tests/test_live_engines.py -m live -v   # 含国际引擎
LIVE_MIN_CONTENT=400 pytest tests/test_live_engines.py -m live             # 调判空阈值
```

- 20 个引擎逐个串行（免费授权 = 1 并发会话；也顺带验证了常驻 server 复用）；
- 判定标准与 CLI 退出码一致：可见文本 ≥ `LIVE_MIN_CONTENT`（默认 200）为可用；
- 遇 CAPTCHA（exit 2）标记 skip 而非 fail（属网络/风控问题，非代码问题）；
- 结果同时打印 content/links 数值，用于更新 README 的实测可用性矩阵。
