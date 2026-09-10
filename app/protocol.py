# -*- coding: utf-8 -*-
"""
MCP (Model Context Protocol) JSON-RPC helpers and a minimal client
implemented from scratch so it runs on Python 3.8.

Only the pieces an inspector needs are implemented:
  initialize / notifications/initialized
  tools/list, tools/call
  resources/list, resources/read, resources/templates/list
  prompts/list, prompts/get
  ping

Supported transports:
  * stdio  - spawn a local server subprocess, newline-delimited JSON-RPC
  * streamable HTTP - POST JSON-RPC to an endpoint, responses via SSE (2025-06-18)
  * legacy HTTP+SSE - GET /sse to open a stream, POST to /messages for requests
"""
from __future__ import annotations

import json
import queue
import threading
import uuid
from typing import Any, Dict, List, Optional

PROTOCOL_VERSION = "2025-06-18"

#: capabilities the inspector understands when announced by a server
RELEVANT_CAPS = ("tools", "resources", "prompts", "logging")


class MCPError(Exception):
    """Raised when a remote MCP call returns a JSON-RPC error.

    ``status_code`` carries the HTTP status when the error came from an HTTP
    transport, so callers can branch on it (e.g. auto-fallback on 405/406).
    """

    def __init__(self, message, status_code=None):
        super(MCPError, self).__init__(message)
        self.status_code = status_code


class MCPNotConnected(Exception):
    """Raised when a call is attempted before the session is initialized."""


# ---------------------------------------------------------------------------
# JSON-RPC helpers
# ---------------------------------------------------------------------------

def make_request(method: str, params: Optional[Dict[str, Any]] = None,
                 request_id: Optional[int] = None) -> Dict[str, Any]:
    msg = {"jsonrpc": "2.0", "method": method, "id": request_id}
    if params:
        msg["params"] = params
    return msg


def make_notification(method: str,
                      params: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    msg = {"jsonrpc": "2.0", "method": method}
    if params:
        msg["params"] = params
    return msg


def http_error(status: int, method: str, url: str, resp) -> MCPError:
    """Build a concise MCPError from an HTTP failure, keeping the first text
    line of the server's error body for diagnostics."""
    snippet = ""
    try:
        for chunk in resp.text.splitlines():
            if chunk.strip():
                snippet = chunk.strip()
                break
    except Exception:
        pass
    message = "HTTP %s %s -> %s" % (status, method, url)
    if snippet:
        message += " (%s)" % snippet[:160]
    return MCPError(message, status_code=status)


_REFUSED_MARKERS = ("WinError 10061", "ConnectionRefused",
                    "connection refused", "actively refused")


def connection_hint(exc: Exception, url: Optional[str]) -> str:
    """Turn a low-level socket/httpx error into an actionable Chinese message."""
    raw = str(exc)
    shown_url = url or "(未配置)"
    if any(m in raw for m in _REFUSED_MARKERS):
        return (
            "连接被拒绝：目标地址/端口上没有服务在监听。请确认："
            "① 主机与端口正确（RAGFlow MCP 默认端口 9382）；"
            "② 对方 MCP server 已启用并启动（docker-compose 需 --enable-mcpserver）；"
            "③ 网络可达、防火墙放行。当前 URL：%s" % shown_url)
    if "ConnectTimeout" in raw or "timed out" in raw.lower():
        return "连接超时，请检查网络可达性与防火墙。URL：%s" % shown_url
    return "无法连接 %s：%s" % (shown_url, raw[:200])


def make_error(request_id: int, code: int, message: str) -> Dict[str, Any]:
    return {"jsonrpc": "2.0", "id": request_id,
            "error": {"code": code, "message": message}}


def is_response(msg: Dict[str, Any]) -> bool:
    return isinstance(msg, dict) and "id" in msg and ("result" in msg or "error" in msg)


# ---------------------------------------------------------------------------
# Transports
# ---------------------------------------------------------------------------

class Transport(object):
    """Interface a client uses to exchange JSON-RPC messages with a server."""

    transport_type = "base"
    #: subset of methods that arrive as *notifications* (no id) over HTTP transports
    NOTIFICATION_METHODS = {
        "notifications/initialized",
        "notifications/tools/list_changed",
        "notifications/resources/list_changed",
        "notifications/prompts/list_changed",
        "notifications/logging/message",
    }

    def connect(self) -> None:  # pragma: no cover - interface
        raise NotImplementedError

    def send_request(self, message: Dict[str, Any]) -> Dict[str, Any]:
        """Send a JSON-RPC request, block until the matching response arrives."""
        raise NotImplementedError

    def send_notification(self, message: Dict[str, Any]) -> None:
        """Fire-and-forget JSON-RPC notification."""
        raise NotImplementedError

    def close(self) -> None:
        raise NotImplementedError


class StdioTransport(Transport):
    """Spawn a server as a subprocess and speak newline-delimited JSON-RPC."""

    transport_type = "stdio"

    def __init__(self, command: List[str], cwd: Optional[str] = None,
                 env: Optional[Dict[str, str]] = None,
                 timeout: float = 120.0):
        self.command = command
        self.cwd = cwd
        self.env = env
        self.timeout = timeout
        self.proc = None
        self._reader = None
        self._pending: Dict[int, queue.Queue] = {}
        self._lock = threading.Lock()
        self._write_lock = threading.Lock()
        self._closed = False

    def connect(self) -> None:
        import subprocess
        import sys
        full_env = None
        if self.env:
            full_env = dict(os_environ())
            full_env.update(self.env)
        self.proc = subprocess.Popen(
            self.command,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            cwd=self.cwd,
            env=full_env,
            bufsize=1,
            universal_newlines=True,
            encoding="utf-8",
            errors="replace",
        )
        self._reader = threading.Thread(target=self._read_loop, daemon=True)
        self._reader.start()

    def _read_loop(self) -> None:
        assert self.proc is not None and self.proc.stdout is not None
        for raw in self.proc.stdout:
            if not raw.strip():
                continue
            try:
                msg = json.loads(raw)
            except ValueError:
                continue
            self._dispatch(msg)

    def _dispatch(self, msg: Dict[str, Any]) -> None:
        if is_response(msg):
            rid = msg.get("id")
            if isinstance(rid, int):
                with self._lock:
                    q = self._pending.pop(rid, None)
                if q is not None:
                    q.put(msg)
        # notifications from a stdio server are intentionally ignored here;
        # the UI polls capability/state instead.

    def send_request(self, message: Dict[str, Any]) -> Dict[str, Any]:
        if self.proc is None or self.proc.poll() is not None:
            raise MCPNotConnected("stdio server process is not running")
        request_id = message.get("id")
        q = queue.Queue()
        with self._lock:
            self._pending[request_id] = q
        try:
            assert self.proc.stdin is not None
            with self._write_lock:
                self.proc.stdin.write(json.dumps(message, ensure_ascii=False) + "\n")
                self.proc.stdin.flush()
        except (OSError, ValueError):
            with self._lock:
                self._pending.pop(request_id, None)
            raise MCPNotConnected("failed to write to stdio server")
        try:
            return q.get(timeout=self.timeout)
        except queue.Empty:
            with self._lock:
                self._pending.pop(request_id, None)
            raise MCPError("stdio 请求超时（超过 %s 秒），目标服务未响应" % self.timeout)

    def send_notification(self, message: Dict[str, Any]) -> None:
        if self.proc is None or self.proc.poll() is not None:
            raise MCPNotConnected("stdio server process is not running")
        try:
            assert self.proc.stdin is not None
            with self._write_lock:
                self.proc.stdin.write(json.dumps(message, ensure_ascii=False) + "\n")
                self.proc.stdin.flush()
        except (OSError, ValueError):
            raise MCPNotConnected("failed to write to stdio server")

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        if self.proc is not None:
            try:
                self.proc.stdin.close()
            except Exception:
                pass
            try:
                self.proc.wait(timeout=3)
            except Exception:
                self.proc.kill()
        self.proc = None
        for q in list(self._pending.values()):
            q.put(None)


class _SSEReader(object):
    """Small SSE parser for an httpx response iterator."""

    def __init__(self, iterable):
        self._iter = iterable
        self._event = ""
        self._data = []

    def __iter__(self):
        return self

    def __next__(self):  # pragma: no cover - thin wrapper
        try:
            raw = next(self._iter)
        except StopIteration:
            raise StopIteration
        if isinstance(raw, bytes):
            raw = raw.decode("utf-8", "replace")
        self._feed(raw)
        if self._data:
            event = self._event or "message"
            payload = "".join(self._data)
            self._event = ""
            self._data = []
            return event, payload
        return self.__next__()

    def _feed(self, text: str) -> None:
        for raw in text.splitlines():
            line = raw.strip()
            if not line:
                if self._data:
                    self._event = ""
                    self._data = []
                continue
            if line.startswith(":"):
                continue
            field, _, value = line.partition(":")
            value = value.lstrip()
            if field == "event":
                self._event = value
            elif field == "data":
                self._data.append(value)


class HttpTransport(Transport):
    """Streamable HTTP (2025-06-18) and legacy HTTP+SSE transports."""

    transport_type = "http"

    def __init__(self, url: str, mode: str = "streamable",
                 headers: Optional[Dict[str, str]] = None,
                 timeout: float = 120.0):
        #: URL to POST JSON-RPC messages to
        self.url = url
        self.mode = mode  # "streamable" | "sse"
        self.headers = dict(headers or {})
        self.timeout = timeout
        self.client = None
        self.session_id: Optional[str] = None
        self.message_endpoint: Optional[str] = None  # legacy /messages url
        self._readers: List[threading.Thread] = []
        self._pending: Dict[int, queue.Queue] = {}
        self._lock = threading.Lock()
        self._stream_lock = threading.Lock()
        self._stream_open = False
        self._stream_resp = None
        self._closed = False

    # -- connection lifecycle ------------------------------------------------

    def connect(self) -> None:
        import httpx
        self.client = httpx.Client(timeout=self.timeout)
        if self.mode == "sse":
            self._connect_legacy()
        else:
            self._connect_streamable()

    def fallback_to_legacy(self) -> None:
        """Switch this transport to the legacy HTTP+SSE mode and reset its
        session state, so connect() can be retried against the same base URL.
        Used when a streamable endpoint is unavailable (e.g. RAGFlow host mode,
        or a /sse URL that only answers GET)."""
        self._closed = False
        self.mode = "sse"
        self.session_id = None
        self.message_endpoint = None
        self._stream_open = False
        self._stream_resp = None
        self._pending = {}
        if self.client is not None:
            try:
                self.client.close()
            except Exception:
                pass
        self.client = None

    def _connect_legacy(self) -> None:
        """Open GET {url} (SSE stream); server tells us the message endpoint."""
        req = self.client.build_request("GET", self.url, headers=self.headers)
        resp = self.client.send(req, stream=True)
        if resp.status_code >= 400:
            resp.read()
            raise http_error(resp.status_code, "GET", self.url, resp)
        reader = _SSEReader(resp.iter_lines())
        # first event should be "endpoint" carrying the /messages URL
        try:
            event, payload = next(iter(reader))
        except StopIteration:
            resp.close()
            raise MCPError("SSE stream closed before sending an endpoint event")
        if event != "endpoint":
            resp.close()
            raise MCPError("expected 'endpoint' SSE event, got %r" % event)
        self.message_endpoint = payload
        # some servers require the session_id query param on the POST url
        reader_thread = threading.Thread(
            target=self._read_legacy_loop, args=(reader, resp), daemon=True)
        reader_thread.start()
        self._readers.append(reader_thread)

    def _read_legacy_loop(self, reader: _SSEReader, resp) -> None:
        try:
            for event, payload in reader:
                if event != "message":
                    continue
                try:
                    msg = json.loads(payload)
                except ValueError:
                    continue
                self._dispatch(msg)
        except Exception:
            pass
        finally:
            try:
                resp.close()
            except Exception:
                pass

    def _connect_streamable(self) -> None:
        # Unlike the legacy flow, do NOT open the GET stream at connect time:
        # strict servers create the session on the first POST (initialize) and
        # return the Mcp-Session-Id header. The GET stream is opened lazily in
        # _ensure_stream() once a session id is known.
        pass

    def _ensure_stream(self) -> None:
        """Best-effort: open the background GET SSE stream for the session so we
        can receive server notifications / async responses. Never fatal."""
        if self._closed or self._stream_open or not self.session_id:
            return
        with self._stream_lock:
            if self._stream_open or self._closed or not self.session_id:
                return
            headers = dict(self.headers)
            headers.setdefault("Accept", "application/json, text/event-stream")
            headers["Mcp-Session-Id"] = self.session_id
            try:
                resp = self.client.send(
                    self.client.build_request("GET", self.url, headers=headers),
                    stream=True)
            except Exception:
                return
            if resp.status_code >= 400:
                try:
                    resp.read()
                except Exception:
                    pass
                return
            self._stream_resp = resp
            reader = _SSEReader(resp.iter_lines())
            reader_thread = threading.Thread(
                target=self._read_streamable_loop, args=(reader, resp), daemon=True)
            reader_thread.start()
            self._readers.append(reader_thread)
            self._stream_open = True

    def _read_streamable_loop(self, reader: _SSEReader, resp) -> None:
        try:
            for event, payload in reader:
                if event != "message":
                    continue
                try:
                    msg = json.loads(payload)
                except ValueError:
                    continue
                self._dispatch(msg)
        except Exception:
            pass
        finally:
            try:
                resp.close()
            except Exception:
                pass
            self._stream_open = False

    # -- message dispatch ------------------------------------------------------

    def _dispatch(self, msg: Dict[str, Any]) -> None:
        if is_response(msg):
            rid = msg.get("id")
            if isinstance(rid, int):
                with self._lock:
                    q = self._pending.pop(rid, None)
                if q is not None:
                    q.put(msg)
        # notifications are fire-and-forget; UI polls capabilities/state

    # -- sending ----------------------------------------------------------------

    def _message_url(self) -> str:
        if self.mode != "sse" or not self.message_endpoint:
            return self.url
        ep = self.message_endpoint
        if ep.startswith("http://") or ep.startswith("https://"):
            return ep
        import urllib.parse
        parsed = urllib.parse.urlsplit(self.url)
        origin = "%s://%s" % (parsed.scheme, parsed.netloc)
        if ep.startswith("/"):
            return origin + ep
        base_path = parsed.path.rsplit("/", 1)[0]
        return origin + base_path + "/" + ep

    def send_request(self, message: Dict[str, Any]) -> Dict[str, Any]:
        if self.client is None:
            raise MCPNotConnected("HTTP transport is not connected")
        request_id = message.get("id")
        q = queue.Queue()
        with self._lock:
            self._pending[request_id] = q

        headers = dict(self.headers)
        if self.mode == "sse":
            headers.setdefault("Content-Type", "application/json")
            if self.session_id:
                headers["Mcp-Session-Id"] = self.session_id
            url = self._message_url()
        else:
            headers.setdefault("Content-Type", "application/json")
            headers.setdefault("Accept", "application/json, text/event-stream")
            if self.session_id:
                headers["Mcp-Session-Id"] = self.session_id
            url = self.url

        try:
            resp = self.client.post(url, json=message, headers=headers)
            # capture session id if the server hands one out
            sid = resp.headers.get("mcp-session-id")
            if sid and not self.session_id:
                self.session_id = sid
            ctype = resp.headers.get("content-type", "")
            if self.mode == "streamable" and resp.status_code >= 400:
                resp.read()
                raise http_error(resp.status_code, "POST", url, resp)
            if "text/event-stream" in ctype:
                # The response body may itself carry the matching result
                reader = _SSEReader(resp.iter_lines())
                for event, payload in reader:
                    if event != "message":
                        continue
                    try:
                        msg = json.loads(payload)
                    except ValueError:
                        continue
                    if is_response(msg) and msg.get("id") == request_id:
                        resp.close()
                        with self._lock:
                            self._pending.pop(request_id, None)
                        self._after_response()
                        return msg
                resp.close()
            else:
                resp.read()
                if ctype and "application/json" in ctype and resp.content:
                    body = resp.json()
                    if is_response(body) and body.get("id") == request_id:
                        with self._lock:
                            self._pending.pop(request_id, None)
                        self._after_response()
                        return body
        except MCPError:
            with self._lock:
                self._pending.pop(request_id, None)
            raise
        except Exception as exc:  # network errors
            with self._lock:
                self._pending.pop(request_id, None)
            raise MCPError(connection_hint(exc, url), status_code=0)

        # Fall back to waiting on the background SSE reader
        try:
            result = q.get(timeout=self.timeout)
        except queue.Empty:
            with self._lock:
                self._pending.pop(request_id, None)
            raise MCPError("timed out waiting for response to '%s'"
                           % message.get("method"))
        self._after_response()
        return result

    def _after_response(self) -> None:
        """Called when we have a session id; lazily open the GET stream."""
        try:
            self._ensure_stream()
        except Exception:
            pass

    def send_notification(self, message: Dict[str, Any]) -> None:
        if self.client is None:
            raise MCPNotConnected("HTTP transport is not connected")
        headers = dict(self.headers)
        headers.setdefault("Content-Type", "application/json")
        headers.setdefault("Accept", "application/json, text/event-stream")
        if self.session_id:
            headers["Mcp-Session-Id"] = self.session_id
        url = self._message_url()
        try:
            self.client.post(url, json=message, headers=headers)
        except Exception:
            pass  # notifications are fire-and-forget

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        for q in list(self._pending.values()):
            q.put(None)
        if self._stream_resp is not None:
            try:
                self._stream_resp.close()
            except Exception:
                pass
        if self.client is not None:
            try:
                self.client.close()
            except Exception:
                pass
        self.client = None


def os_environ() -> Dict[str, str]:
    import os
    return dict(os.environ)
