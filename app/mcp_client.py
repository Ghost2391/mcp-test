# -*- coding: utf-8 -*-
"""High-level MCP client built on the transports in :mod:`app.protocol`."""
from __future__ import annotations

import time
import uuid
from typing import Any, Dict, List, Optional

from . import protocol


class MCPClient(object):
    def __init__(self, transport: protocol.Transport):
        self.transport = transport
        self.id = str(uuid.uuid4())[:8]
        self._next_id = 0
        self.server_info: Dict[str, Any] = {}
        self.capabilities: Dict[str, Any] = {}
        self.connected = False
        self.transaction_log: List[Dict[str, Any]] = []

    # -- lifecycle -----------------------------------------------------------

    def _next_request_id(self) -> int:
        self._next_id += 1
        return self._next_id

    def _request(self, method: str,
                 params: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        request_id = self._next_request_id()
        message = protocol.make_request(method, params, request_id)
        entry = {
            "t": time.time(), "id": request_id, "direction": "send",
            "method": method, "kind": "request", "message": message,
        }
        self.transport_log(entry)
        response = self.transport.send_request(message)
        self.transport_log({
            "t": time.time(), "id": request_id, "direction": "recv",
            "method": method, "kind": "response", "message": response,
        })
        if "error" in response:
            err = response["error"]
            if isinstance(err, dict):
                code = err.get("code", 0)
                text = err.get("message") or str(err)
            else:
                code = 0
                text = str(err)
            raise protocol.MCPError("%s (%s): %s" % (method, code, text))
        return response.get("result", {})

    def transport_log(self, entry: Dict[str, Any]) -> None:
        self.transaction_log.append(entry)
        if len(self.transaction_log) > 500:
            del self.transaction_log[: len(self.transaction_log) - 500]

    # -- session lifecycle ---------------------------------------------------

    def connect(self) -> Dict[str, Any]:
        try:
            self.transport.connect()
        except Exception as exc:
            try:
                self.transport.close()
            except Exception:
                pass
            if isinstance(exc, (protocol.MCPError, protocol.MCPNotConnected)):
                raise
            url = getattr(self.transport, "url", None)
            raise protocol.MCPError(protocol.connection_hint(exc, url))
        try:
            result = self._request(
                "initialize",
                {"protocolVersion": protocol.PROTOCOL_VERSION,
                 "capabilities": {},
                 "clientInfo": {"name": "inspector-py",
                                "version": "0.1.0"}})
        except (protocol.MCPError, protocol.MCPNotConnected) as exc:
            # Streamable endpoint unavailable (e.g. RAGFlow host mode, or the
            # URL only serves legacy SSE): retry as legacy HTTP+SSE once.
            if isinstance(self.transport, protocol.HttpTransport) and \
                    self.transport.mode == "streamable" and \
                    getattr(exc, "status_code", None) in (404, 405, 406):
                try:
                    self.transport.close()
                except Exception:
                    pass
                self.transport.fallback_to_legacy()
                self.transport.connect()
                result = self._request(
                    "initialize",
                    {"protocolVersion": protocol.PROTOCOL_VERSION,
                     "capabilities": {},
                     "clientInfo": {"name": "inspector-py",
                                    "version": "0.1.0"}})
            else:
                self.transport.close()
                raise
        self.server_info = result.get("serverInfo", {})
        self.capabilities = result.get("capabilities", {})
        self.connected = True
        try:
            self.transport.send_notification(
                protocol.make_notification("notifications/initialized"))
        except Exception:
            pass
        return result

    def close(self) -> None:
        try:
            self.transport.close()
        finally:
            self.connected = False

    def available(self) -> Dict[str, bool]:
        caps = self.capabilities
        return {
            "tools": "tools" in caps and caps.get("tools") is not None,
            "resources": "resources" in caps and caps.get("resources") is not None,
            "prompts": "prompts" in caps and caps.get("prompts") is not None,
            "logging": "logging" in caps and caps.get("logging") is not None,
        }

    # -- tools ------------------------------------------------------------------

    def list_tools(self) -> List[Dict[str, Any]]:
        result = self._request("tools/list")
        return result.get("tools", [])

    def call_tool(self, name: str, arguments: Optional[Dict[str, Any]],
                  _meta: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        params: Dict[str, Any] = {"name": name}
        if arguments is not None:
            params["arguments"] = arguments
        if _meta:
            params["_meta"] = _meta
        return self._request("tools/call", params)

    # -- resources ---------------------------------------------------------------

    def list_resources(self) -> List[Dict[str, Any]]:
        result = self._request("resources/list")
        return result.get("resources", [])

    def list_resource_templates(self) -> List[Dict[str, Any]]:
        result = self._request("resources/templates/list")
        return result.get("resourceTemplates", [])

    def read_resource(self, uri: str) -> Dict[str, Any]:
        result = self._request("resources/read", {"uri": uri})
        return result.get("contents", [])

    # -- prompts -------------------------------------------------------------------

    def list_prompts(self) -> List[Dict[str, Any]]:
        result = self._request("prompts/list")
        return result.get("prompts", [])

    def get_prompt(self, name: str,
                   arguments: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        params: Dict[str, Any] = {"name": name}
        if arguments:
            params["arguments"] = arguments
        return self._request("prompts/get", params)

    # -- misc ------------------------------------------------------------------------

    def ping(self) -> None:
        self._request("ping")