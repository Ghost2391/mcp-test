# -*- coding: utf-8 -*-
"""Persistence of server connection configs to a JSON file.

Each configured "server" records the connection settings required to spawn or
connect to an MCP server. Configs survive restarts of the inspector.
"""
from __future__ import annotations

import json
import os
import threading
import uuid
from typing import Any, Dict, List, Optional


class ServerConfig(object):
    def __init__(self, data: Optional[Dict[str, Any]] = None):
        data = data or {}
        self.id = data.get("id", uuid.uuid4().hex)
        self.name = data.get("name", "unnamed")
        self.transport_type = data.get("transport_type", "stdio")  # stdio | http
        # stdio
        self.command: str = data.get("command", "")
        self.args: List[str] = data.get("args", [])
        self.cwd: Optional[str] = data.get("cwd")
        self.env: Dict[str, str] = data.get("env", {})
        # http
        self.http_url: str = data.get("http_url", "")
        self.http_mode: str = data.get("http_mode", "streamable")  # streamable | sse
        self.headers: Dict[str, str] = data.get("headers", {})
        self.auth_token: str = data.get("auth_token", "")

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id, "name": self.name,
            "transport_type": self.transport_type,
            "command": self.command, "args": self.args,
            "cwd": self.cwd, "env": self.env,
            "http_url": self.http_url, "http_mode": self.http_mode,
            "headers": self.headers, "auth_token": self.auth_token,
        }


class Storage(object):
    def __init__(self, path: str):
        self.path = path
        self._lock = threading.Lock()
        self._servers: List[Dict[str, Any]] = []
        self._load()

    def _load(self) -> None:
        if not os.path.exists(self.path):
            return
        try:
            with open(self.path, "r", encoding="utf-8") as fh:
                data = json.load(fh)
            self._servers = data.get("servers", [])
        except (ValueError, OSError):
            self._servers = []

    def _save(self) -> None:
        directory = os.path.dirname(self.path)
        if directory and not os.path.isdir(directory):
            os.makedirs(directory, exist_ok=True)
        tmp = self.path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump({"servers": self._servers}, fh, ensure_ascii=False, indent=2)
        os.replace(tmp, self.path)

    def list(self) -> List[ServerConfig]:
        with self._lock:
            return [ServerConfig(d) for d in self._servers]

    def get(self, server_id: str) -> Optional[ServerConfig]:
        with self._lock:
            for d in self._servers:
                if d["id"] == server_id:
                    return ServerConfig(d)
        return None

    def save(self, cfg: ServerConfig) -> ServerConfig:
        with self._lock:
            for i, d in enumerate(self._servers):
                if d["id"] == cfg.id:
                    self._servers[i] = cfg.to_dict()
                    self._save()
                    return cfg
            self._servers.append(cfg.to_dict())
            self._save()
            return cfg

    def delete(self, server_id: str) -> bool:
        with self._lock:
            before = len(self._servers)
            self._servers = [d for d in self._servers if d["id"] != server_id]
            changed = len(self._servers) != before
            if changed:
                self._save()
            return changed