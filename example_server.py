# -*- coding: utf-8 -*-
"""可在 stdio 或 streamable HTTP 下运行的极简 MCP 服务器，用于测试 inspector。

命令行用法:
    python example_server.py            # stdio 模式
    python example_server.py --http PORT # streamable HTTP 模式
"""
from __future__ import annotations

import json
import sys
import threading
import uuid
from typing import Any, Dict, List

TOOLS = [
    {
        "name": "echo",
        "description": "把输入原样返回。",
        "inputSchema": {
            "type": "object",
            "properties": {"text": {"type": "string", "description": "要回显的内容"}},
            "required": ["text"],
        },
    },
    {
        "name": "add",
        "description": "两个数字相加。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "a": {"type": "number"},
                "b": {"type": "number"},
            },
            "required": ["a", "b"],
        },
    },
    {
        "name": "random",
        "description": "返回一个 0-100 的随机整数。",
        "inputSchema": {"type": "object", "properties": {}},
    },
]

RESOURCES = [
    {"uri": "demo://README", "name": "Readme", "description": "示例说明文本"},
    {"uri": "demo://date", "name": "当前日期", "description": "今天的日期"},
]

PROMPTS = [
    {"name": "greet", "description": "生成一句问候语。",
     "arguments": [
         {"name": "name", "description": "对方名字", "required": True},
     ]},
]

SERVER_CAPABILITIES = {"tools": {}, "resources": {}, "prompts": {}}


def read_resource(uri: str) -> List[Dict[str, Any]]:
    import datetime
    if uri == "demo://README":
        text = "这是一个用于 inspector-py 演示的 MCP 服务器。\n支持工具、资源和提示词。"
    elif uri == "demo://date":
        text = datetime.datetime.now().isoformat()
    else:
        # 模板：demo://file/<name>
        name = uri.rsplit("/", 1)[-1]
        text = "文件内容模拟: %s" % name
    return [{"uri": uri, "mimeType": "text/plain", "text": text}]


# ---------------------------------------------------------------------------
# JSON-RPC 分发
# ---------------------------------------------------------------------------

def handle(message: Dict[str, Any], db: Dict[str, Any]) -> Dict[str, Any]:
    jrpc = message.get("jsonrpc")
    if jrpc != "2.0":
        return {"jsonrpc": "2.0", "id": message.get("id"),
                "error": {"code": -32600, "message": "Invalid Request"}}

    if "id" not in message:  # notification
        return None

    rid = message.get("id")
    method = message.get("method", "")
    params = message.get("params") or {}

    def result(payload):
        return {"jsonrpc": "2.0", "id": rid, "result": payload}

    def error(code, text):
        return {"jsonrpc": "2.0", "id": rid, "error": {"code": code, "message": text}}

    if method == "initialize":
        return result({
            "protocolVersion": params.get("protocolVersion", "2025-06-18"),
            "capabilities": SERVER_CAPABILITIES,
            "serverInfo": {"name": "demo-server", "version": "0.1.0"},
        })
    if method == "ping":
        return result({})
    if method == "tools/list":
        return result({"tools": TOOLS})
    if method == "tools/call":
        name = params.get("name")
        args = params.get("arguments") or {}
        if name == "echo":
            return result({"content": [{"type": "text", "text": args.get("text", "")}]})
        if name == "add":
            total = args.get("a", 0) + args.get("b", 0)
            return result({"content": [{"type": "text", "text": str(total)}]})
        if name == "random":
            import random
            return result({"content": [{"type": "text", "text": str(random.randint(0, 100))}]})
        return error(-32602, "未知工具: %s" % name)
    if method == "resources/list":
        return result({"resources": RESOURCES})
    if method == "resources/templates/list":
        return result({"resourceTemplates": [
            {"uriTemplate": "demo://{name}", "name": "任意键"}]})
    if method == "resources/read":
        try:
            return result({"contents": read_resource(params.get("uri") or "")})
        except Exception as exc:
            return error(-32602, str(exc))
    if method == "prompts/list":
        return result({"prompts": PROMPTS})
    if method == "prompts/get":
        name = params.get("name")
        args = params.get("arguments") or {}
        if name == "greet":
            who = args.get("name", "世界")
            return result({"description": "问候",
                          "messages": [{"role": "assistant",
                                       "content": {"type": "text", "text": "你好，%s！" % who}}]})
        return error(-32602, "未知提示词: %s" % name)
    return error(-32601, "Method not found: %s" % method)


# ---------------------------------------------------------------------------
# stdio 传输
# ---------------------------------------------------------------------------

def run_stdio() -> None:
    db = {}
    for raw in sys.stdin:
        if not raw.strip():
            continue
        try:
            msg = json.loads(raw)
        except ValueError:
            continue
        resp = handle(msg, db)
        if resp is not None:
            sys.stdout.write(json.dumps(resp, ensure_ascii=False) + "\n")
            sys.stdout.flush()


# ---------------------------------------------------------------------------
# streamable HTTP 传输 (极简实现)
# ---------------------------------------------------------------------------

class _HttpServer(object):
    """极简 streamable HTTP MCP 服务器。

    实现尽可能简单的行为：每次 POST 都以独立的响应返回，不维护服务器端会话。
    这是合法的 —— 若响应不需分块，可在 POST 响应的 body 中直接返回 JSON。
    这里用 text/event-stream 返回，贴近真实服务器，也便于测试客户端 SSE 解析。
    """

    def __init__(self, host: str, port: int):
        from http.server import BaseHTTPRequestHandler, HTTPServer
        self.port = port
        self.host = host
        self.db: Dict[str, Any] = {}
        self.lock = threading.Lock()
        self._srv: List[Any] = []

        class Handler(BaseHTTPRequestHandler):
            owner = self

            def log_message(self, *a):
                pass

            def _send_plain(self, code, body, ctype="application/json"):
                payload = body.encode("utf-8") if isinstance(body, str) else body
                self.send_response(code)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(len(payload)))
                self.send_header("MCP-Protocol-Version", "2025-06-18")
                self.end_headers()
                self.wfile.write(payload)

            def do_GET(self):
                # streamable HTTP 也接受 GET 打开服务器推送流。
                # 演示服务器不做推送，直接返回一个空 SSE 流（发 keep-alive 注释）。
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream")
                self.send_header("Cache-Control", "no-cache")
                self.end_headers()
                try:
                    self.wfile.write(b": keep-alive\n\n")
                    self.wfile.flush()
                    # 保持连接一小段时间
                    threading.Event().wait(0.1)
                except Exception:
                    pass

            def do_POST(self):
                length = int(self.headers.get("Content-Length", 0))
                raw = self.rfile.read(length)
                length = 0
                try:
                    msg = json.loads(raw.decode("utf-8"))
                except Exception:
                    self._send_plain(400, json.dumps({
                        "jsonrpc": "2.0", "id": None,
                        "error": {"code": -32700, "message": "Parse error"}}))
                    return
                with self.owner.lock:
                    resp = handle(msg, self.owner.db)
                if resp is None:
                    self._send_plain(202, "")
                    return
                # 用 SSE 帧返回响应
                body = "event: message\ndata: %s\n\n" % json.dumps(resp, ensure_ascii=False)
                self._send_plain(200, body, ctype="text/event-stream")

        self._handler = Handler
        self._httpd = HTTPServer((host, port), Handler)

    def serve_forever(self) -> None:
        self._httpd.serve_forever()


def main() -> None:
    if "--http" in sys.argv:
        try:
            port = int(sys.argv[sys.argv.index("--http") + 1])
        except (ValueError, IndexError):
            port = 8080
        server = _HttpServer("0.0.0.0", port)
        print("streamable HTTP MCP 服务器运行在 http://localhost:%d/mcp" % port)
        server.serve_forever()
    else:
        run_stdio()


if __name__ == "__main__":
    main()