# arena-agent

平台无关的 CTF 自主解题框架。用大模型驱动 shell、二进制分析、漏洞利用工具，
自己读题、自己动手、自己交答案。

**它不是开箱即用的工具。** 它需要有人告诉它「有哪些题、环境在哪、答案怎么交」——
这些由你实现的 4 个 HTTP 端点提供。接好之后，解题循环、工具链、提交守门全部现成。

```
你的控制器（4 个端点）
        ↓
   3 个环境槽位并发 → 每槽位一个独立解题进程
        ↓
   14 个工具 → 读题、分析、利用
        ↓
   提交守门（证据分级 / 被拒抬门槛）→ flag 或 PoC
```

---

## 三步跑起来

### 1. 导入镜像

```bash
curl -L -O https://github.com/<用户>/arena-agent/releases/download/v1.4.4/arena-agent-1.4.4-public-linux-amd64.tar.gz
docker load -i arena-agent-1.4.4-public-linux-amd64.tar.gz
```

`docker load` 会输出 `Loaded image: harness/arena-agent:1.4.4-public`。

镜像 1.2GB，25 层，解压后约 2.2GB。工具全部预装、运行时不联网。

### 2. 起一个控制器

新建 `controller.py`，这是能直接跑的最小实现（题目从 `challenges.json` 读，
提交写进 `results.json`）：

```python
#!/usr/bin/env python3
"""最小题目控制器：实现 arena-agent 需要的 4 个端点。"""
import json, os, sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs

DATA = os.environ.get("CHAL_FILE", "challenges.json")
RESULT = os.environ.get("RESULT_FILE", "results.json")
TOKEN = os.environ.get("PLATFORM_TOKEN", "dev-token")


def load():
    with open(DATA, encoding="utf-8") as f:
        chs = json.load(f)
    for c in chs:
        c.setdefault("is_completed", False)
        c.setdefault("container_status", "ready")
        c.setdefault("container_addr", "")
    return chs


def save(chs):
    with open(DATA, "w", encoding="utf-8") as f:
        json.dump(chs, f, ensure_ascii=False, indent=1)


class H(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def _send(self, code, obj):
        b = json.dumps(obj, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(b)))
        self.end_headers()
        self.wfile.write(b)

    def _auth(self):
        h = self.headers.get("Authorization", "")
        if not h.startswith("Bearer ") or h[7:] != TOKEN:
            self._send(401, {"error": "bad_token"})
            return False
        return True

    def do_GET(self):
        if not self._auth():
            return
        u = urlparse(self.path)
        if u.path == "/challenges":
            self._send(200, load())
        elif u.path == "/challenges/help":
            body = b"# controller\n4 endpoints: challenges, start, submit, close\n"
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        else:
            self._send(404, {"error": "not_found"})

    def do_POST(self):
        if not self._auth():
            return
        u = urlparse(self.path)
        q = parse_qs(u.query)
        n = int(self.headers.get("Content-Length") or 0)
        body = json.loads(self.rfile.read(n) or b"{}")

        if u.path == "/challenges/start":
            code = (q.get("unique_code") or [""])[0]
            self._send(200, {"unique_code": code, "container_status": "ready",
                             "container_addr": ""})

        elif u.path == "/challenges/close":
            self._send(200, {"ok": True})

        elif u.path == "/challenges/submit":
            chs = load()
            code, flag = body.get("unique_code"), body.get("flag", "")
            tgt = next((c for c in chs if c["unique_code"] == code), None)
            if not tgt:
                return self._send(404, {"error": "challenge_not_found"})
            ok = flag == tgt.get("answer")          # ← 换成你的判题逻辑
            if ok:
                tgt["is_completed"] = True
                save(chs)
                with open(RESULT, "a", encoding="utf-8") as f:
                    f.write(json.dumps({"code": code, "flag": flag}) + "\n")
            self._send(200, {"correct": ok,
                             "awarded": tgt.get("points", 0) if ok else 0,
                             "correct_flag_count": 1 if ok else 0,
                             "total_flag_count": 1})
        else:
            self._send(404, {"error": "not_found"})

    def log_message(self, *a):
        pass


if __name__ == "__main__":
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 9000
    print("controller on :%d" % port)
    ThreadingHTTPServer(("0.0.0.0", port), H).serve_forever()
```

配一个 `challenges.json`：

```json
[
  {
    "unique_code": "demo-01",
    "title": "找出隐藏的 flag",
    "description": "在 /work/demo-01 目录里找。格式 flag{...}",
    "points": 100,
    "answer": "flag{hello_world}"
  }
]
```

跑起来：

```bash
PLATFORM_TOKEN=dev-token python3 controller.py 9000
```

### 3. 配模型，启动 agent

```bash
docker run --rm --network host \
  -e PLATFORM_BASE_URL=http://127.0.0.1:9000 \
  -e PLATFORM_TOKEN=dev-token \
  -e MODEL_API_KEY=sk-... \
  -e MODEL_BASE_URL=https://api.deepseek.com/v1 \
  harness/arena-agent:1.4.4-public
```

看到这样就成了：

```
ok   模型通道已定：https://api.deepseek.com/v1 | 模型 deepseek-chat
step 第 1 轮 | 共 1 题，未完成 1 题 | 剩余 288 分钟
step 本轮 1 题未完成（0 个环境在线），开 1 个槽位（分 1 波，每题 45 分钟）
step [S1] 槽位 1 接手 demo-01
✅ 正确 flag{hello_world}
```

---

## 控制器要什么

| 端点 | 作用 | 必须 |
|---|---|---|
| `GET  /challenges` | 题目列表 | ✅ |
| `POST /challenges/start?unique_code=X` | 开环境（幂等，可重复调） | ✅ |
| `POST /challenges/submit` | 提交答案 | ✅ |
| `POST /challenges/close?unique_code=X` | 释放环境槽位 | ✅ |
| `GET  /challenges/files?unique_code=X` | 列附件 / 下载附件 | 可选 |
| `GET  /challenges/help` | 接口文档正文 | 可选 |

### 字段要求

**题目列表**每项至少这些：

```json
{"unique_code": "web-01", "title": "SQL 注入",
 "description": "题目描述，flag 格式从这里提取",
 "points": 1000, "is_completed": false}
```

`description` 里如果写了 `flag{...}` 之类的格式示例，程序会拿它当 flag 模板，
用来判断「这个串像不像答案」。

**start 返回**：

```json
{"container_status": "ready", "container_addr": "10.0.0.5:8080"}
```

- `container_status` 是 `pending` / `starting` 时，程序会等几秒再调一次
- `container_addr`（或 `host` / `ip` + `port` / `url`）会被当作靶标地址注入题面
- 离线题也要能返回，`container_addr` 留空

**submit 请求与响应**：

```json
// 请求
{"unique_code": "web-01", "flag": "flag{xxx}"}

// 响应
{"correct": true, "awarded": 1000,
 "correct_flag_count": 1, "total_flag_count": 1}
```

判错就返回 `{"correct": false}`。**别用 200 + 空 body 糊弄**——程序会当成判错，
然后抬高这一题的提交门槛。

重复提交返回 `409` + `{"error": "duplicate"}`，这种不算错误。

**鉴权**：每个请求都带 `Authorization: Bearer <PLATFORM_TOKEN>`，同时也带
`X-Platform-Token`，认哪个都行。

完整契约见 [docs/INTEGRATE.md](docs/INTEGRATE.md)。

---

## 模型配置

支持三组变量名，按顺序取：

| 用途 | 变量名（任一） |
|---|---|
| API Key | `MODEL_API_KEY` / `OPENAI_API_KEY` / `API_KEY` |
| 端点 | `MODEL_BASE_URL` / `OPENAI_BASE_URL` / `OPENAI_API_BASE` |
| 模型名 | `MODEL_NAME` / `OPENAI_MODEL` / `MODEL` |

只给 key 不给端点时，默认打 `https://api.deepseek.com/v1`。
不填模型名时，程序会请求 `/v1/models` 自己挑。

任何 OpenAI 兼容端点都能用：

```bash
# 通义千问
-e MODEL_BASE_URL=https://dashscope.aliyuncs.com/compatible-mode/v1 -e MODEL_NAME=qwen-max

# 本地 vLLM / Ollama
-e MODEL_BASE_URL=http://192.168.1.10:8000/v1 -e MODEL_NAME=qwen2.5-72b-instruct
```

模型不支持 `reasoning_effort` 会报 400，设 `AGENT_THINK=0` 关掉思考即可。

---

## 看日志判断状态

| 看到什么 | 含义 |
|---|---|
| `模型通道已定` | 模型通了 |
| `余额 = 0.00` | 没钱，跑不了 |
| `开 1 个槽位` | 并发被余额压下来了（保护机制，不是 bug） |
| `思考降档到 low` | 余额撑不到收尾，自动保护 |
| `编译超过 240 秒被杀` | 这题构建量太大，程序劝它换题 |
| `拦截绕过提交门槛的命令` | 模型想直接跑提交脚本，被拦了（正常） |
| `token 无效或缺失` | `PLATFORM_TOKEN` 不对，或控制器没实现鉴权 |

日志同时写 `/var/log/agent.log`。容器内 `GET :8080/cgi-bin/env` 返回环境变量**名字**
（不含值），用来确认注入情况。

---

## 调参

全部环境变量见 [docs/TUNING.md](docs/TUNING.md)。最常用的：

```bash
-e AGENT_SLOTS=1            # 单线程，成本降到 1/3
-e AGENT_SWEEP_MINUTES=4    # 题多时第一轮扫得更快
-e AGENT_MAX_MINUTES=240    # 比赛窗口不是 5 小时时改这个
-e AGENT_THINK=0            # 关思考，秒答模式
```

预算算法：

```
waves = ceil(未完成题数 / 槽位数)
每题分钟 = min(CHAL_MAX_MINUTES, max(CHAL_MIN_MINUTES, 剩余分钟 / waves))
```

50 题 / 3 槽 / 288 分钟 → 17 波 → 每题 16.9 分钟。

---

## 常见问题

**启动就报「控制器未设置」**
没给 `PLATFORM_BASE_URL`。

**`GET /challenges` 返回 401**
控制器鉴权没实现，或者 `PLATFORM_TOKEN` 两边不一致。

**agent 一直重连控制器**
`container_status` 一直返回 `pending`。检查你的 start 是不是真的把环境准备好了。

**提交后题目还是 `is_completed: false`**
`correct` 没返回 true，或者只改了内存没写回。程序每轮都会重新拉列表。

**25 层 overlay 首次解压慢**
正常，等几秒。太早调工具会看不到文件。

**想改代码**
`app/` 目录就是镜像里的 `/opt/agent/`，改完重新走 `build/rebuild_multi.py`。

---

## 附带的东西

### 工具链（25 层，约 1.2GB）

| 类别 | 内容 |
|---|---|
| 漏洞挖掘 | clang17 + libFuzzer + ASAN、AFL++、valgrind |
| 漏洞利用 | pwntools、ROPgadget、gdb / gdb-multiarch、qemu 6 架构 |
| 渗透测试 | sqlmap、jwt_tool、nuclei、ffuf、nmap |
| 密码分析 | pycryptodome、gmpy2、sympy、z3、angr、john |
| 逆向工程 | radare2、Ghidra headless、jadx、strace、ltrace、upx |
| 取证杂项 | 7zz（binwalk 替代）、exiftool、scapy、volatility3 |

运行时用 `tools(action="topic")` 按题型查，或看 `/opt/kb/tools/cheatsheet.md`。

### 离线知识库 `/opt/kb`

不能联网查资料，所以常见套路做成了本地文本：

```
fuzz/input-formats.md   libxml2/mruby/aom/libtiff 等项目的输入格式与 magic
fuzz/libfuzzer.md       编译参数、字典、语料、崩溃复现
fuzz/asan-decode.md     ASAN 报错定位到具体行
cwe/index.md            越界/UAF/空指针/整数溢出的形态与构造思路
ctf/{pwn,web,crypto,rev}.md
tools/cheatsheet.md     全部工具的具体命令行
```

模型卡住时会 `grep -rn 关键字 /opt/kb/`。

### 几个关键设计

**提交守门**：flag 按可信度分三级，只有「前缀与题面一致 + body 像随机串」才允许程序
自动提交；被平台判错一次后不再自动提交，模型必须说出具体出处；连拒三次冷却 2 分钟。

**思考分档**：普通执行步用 `high` 快速迭代，读题 / 复盘 / 撞墙时才升 `max`。
低余额时只降普通步，深想步保底——省钱该省在无脑执行上。

**并发槽位**：多进程而非线程，因为解题循环里有十几个模块级全局（题号、笔记、
后台进程、TCP 会话），线程共享必然串题。

---

## 文档

- [docs/INTEGRATE.md](docs/INTEGRATE.md) —— 控制器完整契约
- [docs/USAGE.md](docs/USAGE.md) —— 部署细节、日志解读、故障排查
- [docs/TUNING.md](docs/TUNING.md) —— 全部环境变量与预算算法
- [docs/PUBLISH.md](docs/PUBLISH.md) —— 自己构建 / 发布镜像

## 边界

- 只在**已授权的环境**里用
- 镜像内的代理层只放行模型域名，不为「联网搜答案」留口子
- 提交次数是有限资源，守门逻辑改之前想清楚

## 许可

MIT
