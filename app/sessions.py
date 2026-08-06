# -*- coding: utf-8 -*-
"""Session manager: builds a transport/client from a ServerConfig and keeps
live sessions (only one live session per server id at a time)."""
from __future__ import annotations

import threading
from typing import Dict, Optional

from . import protocol
from .mcp_client import MCPClient
from .storage import ServerConfig


def build_transport(cfg: ServerConfig) -> protocol.Transport:
    if cfg.transport_type == "http":
        headers = dict(cfg.headers or {})
        if cfg.auth_token:
            if "Authorization" not in headers:
                headers["Authorization"] = "Bearer %s" % cfg.auth_token
        return protocol.HttpTransport(cfg.http_url, mode=cfg.http_mode, headers=headers)
    command = [cfg.command] + list(cfg.args)
    return protocol.StdioTransport(command, cwd=cfg.cwd or None, env=cfg.env or None)


class SessionManager:
    def __init__(self):
        self._clients: Dict[str, MCPClient] = {}
        self._lock = threading.Lock()

    def connect(self, cfg: ServerConfig) -> MCPClient:
        with self._lock:
            existing = self._clients.get(cfg.id)
            if existing is not None:
                try:
                    existing.close()
                except Exception:
                    pass
            client = MCPClient(build_transport(cfg))
            client.connect()
            self._clients[cfg.id] = client
            return client

    def get(self, server_id: str) -> Optional[MCPClient]:
        with self._lock:
            return self._clients.get(server_id)

    def disconnect(self, server_id: str) -> bool:
        with self._lock:
            client = self._clients.pop(server_id, None)
        if client is not None:
            try:
                client.close()
            except Exception:
                pass
            return True
        return False

    def disconnect_all(self) -> None:
        with self._lock:
            clients = list(self._clients.values())
            self._clients.clear()
        for c in clients:
            try:
                c.close()
            except Exception:
                pass