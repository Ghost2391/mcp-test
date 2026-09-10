# -*- coding: utf-8 -*-
"""FastAPI application exposing the inspector web UI and JSON APIs."""
from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any, Dict, List, Optional

from fastapi import FastAPI, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from starlette.concurrency import run_in_threadpool

from .protocol import MCPError, MCPNotConnected
from .sessions import SessionManager
from .storage import ServerConfig, Storage

BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = Path(os.environ.get("INSPECTOR_DATA_DIR", str(BASE_DIR.parent / "data")))
CONFIG_PATH = DATA_DIR / "servers.json"

app = FastAPI(title="inspector-py")
app.mount("/static", StaticFiles(directory=str(BASE_DIR / "static")), name="static")
templates = Jinja2Templates(directory=str(BASE_DIR / "templates"))


def render(template: str, request: Request, context: Dict[str, Any]):
    """Render a template robustly across starlette versions: the newer
    signature is (request, name, context); the older is (name, context)."""
    if _new_signature():
        return templates.TemplateResponse(request, template, context)
    return templates.TemplateResponse(template, {"request": request, **context})


def _new_signature() -> bool:
    import inspect as _inspect
    try:
        sig = _inspect.signature(templates.TemplateResponse)
        return "request" in sig.parameters
    except (TypeError, ValueError):
        return False

storage = Storage(str(CONFIG_PATH))
sessions = SessionManager()


@app.on_event("shutdown")
def _shutdown() -> None:
    sessions.disconnect_all()


# ---------------------------------------------------------------------------
# Web pages
# ---------------------------------------------------------------------------

@app.get("/", response_class=HTMLResponse)
def index(request: Request):
    servers = storage.list()
    return render("index.html", request, {"servers": servers})


@app.get("/servers/{server_id}", response_class=HTMLResponse)
def server_page(request: Request, server_id: str):
    cfg = storage.get(server_id)
    if cfg is None:
        raise HTTPException(status_code=404, detail="server not found")
    return render("server.html", request, {"cfg": cfg})


@app.get("/servers/{server_id}/edit", response_class=HTMLResponse)
def server_edit_page(request: Request, server_id: str):
    cfg = storage.get(server_id)
    if cfg is None:
        raise HTTPException(status_code=404, detail="server not found")
    headers_json = json.dumps(cfg.headers or {}, ensure_ascii=False,
                              indent=2) if cfg.headers else ""
    return render("edit.html", request, {"cfg": cfg, "headers_json": headers_json})


@app.get("/servers/{server_id}/data", response_class=JSONResponse)
def server_data(request: Request, server_id: str):
    cfg = storage.get(server_id)
    if cfg is None:
        raise HTTPException(status_code=404, detail="server not found")
    client = sessions.get(server_id)
    payload: Dict[str, Any] = {
        "connected": client is not None,
        "serverInfo": client.server_info if client else {},
        "capabilities": client.capabilities if client else {},
        "tools": [], "resources": [], "resourceTemplates": [],
        "prompts": [], "log": [],
    }
    if client is not None:
        force_refresh = request.query_params.get("refresh") in ("1", "true")
        _hydrate(client, payload, force_refresh=force_refresh)
    return JSONResponse(payload)


def _hydrate(client, payload: Dict[str, Any], force_refresh: bool = False) -> None:
    avail = client.available()
    if avail["tools"]:
        try:
            payload["tools"] = client.list_tools(force_refresh=force_refresh)
        except (MCPError, MCPNotConnected) as exc:
            payload["tools"] = []
            payload["toolsError"] = str(exc)
    if avail["prompts"]:
        try:
            payload["prompts"] = client.list_prompts(force_refresh=force_refresh)
        except (MCPError, MCPNotConnected) as exc:
            payload["prompts"] = []
            payload["promptsError"] = str(exc)
    if avail["resources"]:
        try:
            payload["resources"] = client.list_resources(force_refresh=force_refresh)
            payload["resourceTemplates"] = client.list_resource_templates(force_refresh=force_refresh)
        except (MCPError, MCPNotConnected) as exc:
            payload["resources"] = []
            payload["resourceTemplates"] = []
            payload["resourcesError"] = str(exc)
    payload["log"] = list(client.transaction_log)


# ---------------------------------------------------------------------------
# JSON APIs
# ---------------------------------------------------------------------------

@app.post("/api/servers")
async def create_server(
    name: str = Form(...),
    transport_type: str = Form("stdio"),
    command: str = Form(""),
    arg_str: str = Form(""),
    cwd: str = Form(""),
    http_url: str = Form(""),
    http_mode: str = Form("streamable"),
    auth_token: str = Form(""),
    headers_str: str = Form(""),
):
    cfg = _form_to_config(name, transport_type, command, arg_str, cwd,
                          http_url, http_mode, auth_token, headers_str)
    storage.save(cfg)
    return RedirectResponse(url="/servers/%s" % cfg.id, status_code=303)


@app.post("/api/servers/{server_id}/update")
async def update_server(
    server_id: str,
    name: str = Form(...),
    transport_type: str = Form("stdio"),
    command: str = Form(""),
    arg_str: str = Form(""),
    cwd: str = Form(""),
    http_url: str = Form(""),
    http_mode: str = Form("streamable"),
    auth_token: str = Form(""),
    headers_str: str = Form(""),
):
    existing = storage.get(server_id)
    if existing is None:
        raise HTTPException(status_code=404, detail="server not found")
    cfg = _form_to_config(name, transport_type, command, arg_str, cwd,
                          http_url, http_mode, auth_token, headers_str,
                          server_id=existing.id)
    storage.save(cfg)
    return RedirectResponse(url="/servers/%s" % cfg.id, status_code=303)


def _form_to_config(name, transport_type, command, arg_str, cwd, http_url,
                    http_mode, auth_token, headers_str, server_id=None) -> ServerConfig:
    env_config = {}
    if transport_type == "stdio" and not command.strip():
        raise HTTPException(status_code=400, detail="command is required for stdio")
    custom_headers = _parse_headers(headers_str)
    if auth_token:
        custom_headers.setdefault("Authorization", "Bearer %s" % auth_token)
    data = {
        "name": name, "transport_type": transport_type,
        "command": command,
        "args": _split_args(arg_str),
        "cwd": cwd or None, "env": env_config,
        "http_url": http_url, "http_mode": http_mode,
        "headers": custom_headers, "auth_token": auth_token,
    }
    if server_id:
        data["id"] = server_id
    return ServerConfig(data)


def _parse_headers(headers_str: str) -> Dict[str, str]:
    """Parse a JSON object string into a headers dict. Invalid JSON -> HTTP 400."""
    text = (headers_str or "").strip()
    if not text:
        return {}
    try:
        parsed = json.loads(text)
    except ValueError as exc:
        raise HTTPException(status_code=400,
                            detail="headers 必须是合法 JSON 对象: %s" % exc)
    if not isinstance(parsed, dict):
        raise HTTPException(status_code=400,
                            detail="headers 必须是 JSON 对象（如 {\"X-Api-Key\":\"abc\"}）")
    return {str(k): str(v) for k, v in parsed.items()}


def _split_args(arg_str: str) -> List[str]:
    import os
    import shlex
    if not arg_str.strip():
        return []
    try:
        # 在 Windows (nt) 下必须使用 posix=False，否则反斜杠路径（如 C:\path\file）会被当成转义符吞掉
        return shlex.split(arg_str, posix=(os.name != "nt"))
    except ValueError:
        return arg_str.split()


@app.post("/api/servers/{server_id}/connect")
async def connect(server_id: str):
    cfg = storage.get(server_id)
    if cfg is None:
        raise HTTPException(status_code=404, detail="server not found")
    try:
        await run_in_threadpool(sessions.connect, cfg)
    except (MCPError, MCPNotConnected) as exc:
        raise HTTPException(status_code=502, detail=str(exc))
    return JSONResponse({"ok": True})


@app.post("/api/servers/{server_id}/disconnect")
async def disconnect(server_id: str):
    await run_in_threadpool(sessions.disconnect, server_id)
    return JSONResponse({"ok": True})


@app.post("/api/servers/{server_id}/tools/call")
async def call_tool(request: Request, server_id: str):
    client = _require_client(server_id)
    body = await request.json()
    name = body.get("name")
    args = body.get("arguments")
    if not name:
        raise HTTPException(status_code=400, detail="tool name is required")
    try:
        result = await run_in_threadpool(client.call_tool, name, args)
    except MCPError as exc:
        return JSONResponse({"error": str(exc)}, status_code=200)
    return JSONResponse({"result": result})


@app.get("/api/servers/{server_id}/resources/read")
async def read_resource(server_id: str, uri: str):
    client = _require_client(server_id)
    try:
        contents = await run_in_threadpool(client.read_resource, uri)
    except MCPError as exc:
        return JSONResponse({"error": str(exc)}, status_code=200)
    return JSONResponse({"contents": contents})


@app.post("/api/servers/{server_id}/prompts/get")
async def get_prompt(request: Request, server_id: str):
    client = _require_client(server_id)
    body = await request.json()
    name = body.get("name")
    args = body.get("arguments")
    if not name:
        raise HTTPException(status_code=400, detail="prompt name is required")
    try:
        result = await run_in_threadpool(client.get_prompt, name, args)
    except MCPError as exc:
        return JSONResponse({"error": str(exc)}, status_code=200)
    return JSONResponse({"result": result})


@app.delete("/api/servers/{server_id}")
async def delete_server(server_id: str):
    await run_in_threadpool(sessions.disconnect, server_id)
    storage.delete(server_id)
    return JSONResponse({"ok": True})


def _require_client(server_id: str):
    client = sessions.get(server_id)
    if client is None:
        raise HTTPException(status_code=409, detail="not connected")
    return client