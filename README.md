# inspector-py

一个用 **Python 3.8** 从零实现的、类似官方 **MCP Inspector** 的 **Model Context Protocol (MCP) 测试服务**，带浅色调 Web 页面。它可以连接任意 MCP 服务器并交互式地测试其工具 / 资源 / 提示词。

## 特性

- **连接任意 MCP 服务器**，支持三种传输：
  - `stdio` —— 以子进程方式启动本地服务器，使用换行分隔的 JSON-RPC。
  - `streamable HTTP`（协议版本 `2025-06-18`）—— POST JSON-RPC，SSE 接收响应。
  - `legacy HTTP+SSE` —— `GET /sse` 打开流，`POST /messages` 发送请求。
- **Web 界面**：查看服务端信息、能力开关、工具 / 资源 / 提示词列表，调用工具、读取资源、获取提示词，并展示完整的 JSON-RPC 请求/响应日志。
- **配置持久化**：服务器连接配置保存到 `data/servers.json`，重启后保留。
- **自带示例服务器**：`example_server.py` 同时支持 stdio 与 streamable HTTP，方便即时测试。

## 安装（Python 3.8）

```bash
python -m venv .venv
.venv/Scripts/activate          # Windows
pip install -r requirements.txt
```

> 依赖版本已锁定为仍支持 Python 3.8 的版本。用更高版本 Python 运行也基本兼容。

## 运行

```bash
python run.py
```

打开浏览器访问 <http://127.0.0.1:8181>。

### 准备一个被测的 MCP 服务器

方式一：内置示例服务器（stdio）

```bash
python example_server.py
```

方式二：内置示例服务器（streamable HTTP，端口 8080）

```bash
python example_server.py --http 8080
```

### 在页面里连接

1. 首页“新建服务器连接”。
2. **stdio**：传输选 `stdio`，命令填 `python`，启动命令即可，比如命令 `python`、参数 `example_server.py`。
3. **HTTP**：传输出选 `HTTP/SSE`，URL 填 `http://127.0.0.1:8080/mcp`（streamable）。自带的示例服务器直接返回 SSE 帧。
4. 打开该服务器页面 → 点击“连接”→ “刷新”，即可看到工具 / 资源 / 提示词并执行调用。

### 连接 RAGFlow 的 MCP 服务

RAGFlow 的 MCP 服务器默认监听 `9382`，默认同时启用两种传输，均已实测可用：

- **legacy SSE（推荐，默认启用）**：URL 填 `http://<host>:9382/sse`，模式选 **legacy HTTP+SSE**。
- **streamable HTTP**：URL 填 `http://<host>:9382/mcp`，模式选 **streamable HTTP**。

鉴权分两种模式：
- **self-host（默认）**：服务器不校验请求头，可留空。
- **host**：每个请求必须带 `api_key`（或 OAuth 风格 `Authorization` 头）。在“额外请求头”里填即可，例如 `{"api_key":"ragflow-xxxxxxxx"}`。

示例（host 模式连接 RAGFlow）：

```
传输类型: HTTP/SSE
URL:       http://127.0.0.1:9382/sse
模式:      legacy HTTP+SSE
额外请求头: {"api_key":"ragflow-xxxxxxxx"}
```

> 已针对 RAGFlow 做了两层兼容：
> 1. **legacy SSE 握手**：`GET /sse` → 返回 `event: endpoint` 携带 `/messages/?session_id=...`（相对路径会自动解析为完整 URL）→ 向该地址 POST，服务器经 SSE 流回推响应。
> 2. **自动回退**：若 `streamable` 模式下初始化握手遇 **404/405/406**（典型原因：URL 指向 `/sse`，或 RAGFlow 以 host 模式运行导致 `/mcp` 被禁用），会自动切换为 legacy SSE 重新连接。

## 项目结构

```
inspector-py/
├── run.py              # 启动入口
├── example_server.py   # 演示用 MCP 服务器（stdio / streamable HTTP）
├── requirements.txt
├── data/servers.json   # 后端生成的配置持久化文件
└── app/
    ├── main.py         # FastAPI 应用：Web 页面与 JSON API
    ├── protocol.py     # JSON-RPC 助手 + MCP 传输实现（stdio / HTTP）
    ├── mcp_client.py   # 高层 MCP 客户端封装
    ├── sessions.py     # 会话管理器（每服务器仅一个活跃连接）
    ├── storage.py      # 服务器配置持久化
    ├── templates/      # Jinja2 页面（index.html / server.html）
    └── static/         # 浅色样式与前端逻辑（style.css / *.js）
```

## 说明与限制

- 面向**测试/调试**用途，请求为同步、顺序执行；响应在 30 秒内超时。
- 客户端侧对服务器**服务端推送的通知**（如 `tools/list_changed`）做忽略处理，界面通过“刷新”拉取最新状态。
- 未实现较新的 `resources/subscribe`、进度通知等高级能力，已足够覆盖多数服务器的工具/资源/提示词调试场景。