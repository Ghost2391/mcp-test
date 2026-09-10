#!/usr/bin/env python3
"""
MCP Server (stdio protocol) for 数据字典 - 数据项查询
无第三方依赖，纯 Python 标准库实现 JSON-RPC 2.0 + MCP stdio 协议。

部署方式:
  # Claude Code 的 mcp_server.config.json:
  {
    "mcpServers": {
      "data-dictionary": {
        "command": "python3",
        "args": ["/path/to/data_item_mcp_server.py"]
      }
    }
  }

提供的 Tool:
  query_data_item - 查询数据项，支持按数据字典编号/中文名/英文简称搜索
"""

import json
import sys
import urllib.request
import urllib.error

BASE_URL = "http://agile.dev.jh/api/prodServiceDesign/prod"
LIST_API = BASE_URL + "/api/v1/tDictItem/findDictItemInfo"
TRANSFORMAT_API = BASE_URL + "/api/v1/TDictItemDesign/utils/transFormat"

# 列表页展示的字段（去掉：信息大类、信息小类、注册方、英文名称、审核状态、变更类型）
DISPLAY_FIELDS = [
    "itemNo",
    "nameCn",
    "nameS",
    "itemKind",
    "domainNameCn",
    "doStatus",
    "bizDefine",
    "bizTarget",
    "techType",
    "techFormat",
]

# 落地数据格式字段
FORMAT_FIELDS = [
    ("techXmlFormat", "techXmlLength", "报文数据长度(XML)"),
    ("techGaussDbFormat", None, "GaussDB数据格式"),
    ("techCicsFormat", "techCicsLength", "报文数据类型(CICS)"),
]

FIELD_LABELS = {
    "itemNo": "数据项编号",
    "nameCn": "中文名称",
    "nameS": "英文简称",
    "itemKind": "数据项分类",
    "domainNameCn": "域名称",
    "doStatus": "数据状态",
    "bizDefine": "业务定义",
    "bizTarget": "业务用途",
    "techType": "技术类型",
    "techFormat": "技术格式",
}

# 缓存 transFormat 结果，避免重复请求
_transformat_cache = {}


def _post_api(url, body):
    """POST 请求，返回解析后的 JSON"""
    data = json.dumps(body).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=data,
        headers={"Content-Type": "application/json;charset=UTF-8"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=30) as resp:
        return json.loads(resp.read().decode("utf-8"))


def call_list_api(item_no="", name_cn="", name_en="", page=1, page_size=10):
    """调用数据项列表查询 API"""
    body = {
        "txnCommCom": {"tRecInPage": page_size, "tPageJump": page},
        "txnBodyCom": {},
    }
    if item_no:
        body["txnBodyCom"]["itemNoQ"] = item_no
    if name_cn:
        # API 支持 SQL 风格的 % 通配符，自动添加以实现模糊搜索
        if not name_cn.startswith("%"):
            name_cn = "%" + name_cn
        if not name_cn.endswith("%"):
            name_cn = name_cn + "%"
        body["txnBodyCom"]["nameCnQ"] = name_cn
    if name_en:
        body["txnBodyCom"]["nameSUpp"] = name_en
    return _post_api(LIST_API, body)


def call_transformat_api(tech_format, d_group):
    """
    调用 transFormat API，根据 techFormat + dGroup 返回各种落地格式。
    带缓存，相同 (format, dGroup) 不重复请求。
    """
    cache_key = (tech_format, d_group)
    if cache_key in _transformat_cache:
        return _transformat_cache[cache_key]

    body = {
        "txnCommCom": {"tRecInPage": 0, "tPageJump": 0},
        "txnBodyCom": {"format": tech_format, "dGroup": d_group},
    }
    result = _post_api(TRANSFORMAT_API, body)
    data = result.get("C-Response-Body", {}).get("txnBodyCom", {})
    _transformat_cache[cache_key] = data
    return data


def fill_format_fields(record):
    """
    如果记录中的落地格式字段为空，调用 transFormat API 补充。
    需要的字段: techXmlFormat, techXmlLength, techGaussDbFormat,
                techCicsFormat, techCicsLength
    """
    need_xml = not record.get("techXmlFormat") or not record.get("techXmlLength")
    need_gauss = not record.get("techGaussDbFormat")
    need_cics = not record.get("techCicsFormat") or not record.get("techCicsLength")

    if not (need_xml or need_gauss or need_cics):
        return

    tech_format = record.get("techFormat", "")
    d_group = record.get("dGroup", "")
    if not tech_format:
        return

    format_data = call_transformat_api(tech_format, d_group)
    if not format_data:
        return

    if need_xml:
        if not record.get("techXmlFormat"):
            record["techXmlFormat"] = format_data.get("techXmlFormat") or format_data.get("TECH_TYPE_XML")
        if not record.get("techXmlLength"):
            record["techXmlLength"] = format_data.get("techXmlLength") or format_data.get("TECH_LENGTH_XML")

    if need_gauss:
        if not record.get("techGaussDbFormat"):
            record["techGaussDbFormat"] = format_data.get("techGaussDbFormat") or format_data.get("TECH_FORMAT_GAUSSDB") or format_data.get("TECH_GREEN_PLUM")

    if need_cics:
        if not record.get("techCicsFormat"):
            record["techCicsFormat"] = format_data.get("techCicsFormat") or format_data.get("TECH_TYPE_CICS")
        if not record.get("techCicsLength"):
            record["techCicsLength"] = format_data.get("techCicsLength") or format_data.get("TECH_LENGTH_CICS")


def format_record(record):
    """格式化单条记录为文本"""
    lines = []

    for field in DISPLAY_FIELDS:
        value = record.get(field)
        if value is not None and value != "":
            lines.append(f"  {FIELD_LABELS.get(field, field)}: {value}")

    # 落地数据格式
    lines.append("  -- 落地数据格式 --")
    for fmt_key, len_key, label in FORMAT_FIELDS:
        fmt_val = record.get(fmt_key)
        len_val = record.get(len_key) if len_key else None
        if fmt_val is not None and fmt_val != "":
            if len_val is not None and len_val != "":
                lines.append(f"  {label}: {fmt_val} (长度 {len_val})")
            else:
                lines.append(f"  {label}: {fmt_val}")

    return "\n".join(lines)


def handle_query_data_item(args):
    """
    查询数据项

    参数:
      item_no:   数据项编号（精确查询）
      name_cn:   数据项中文名（模糊搜索）
      name_en:   数据项英文简称（模糊搜索）
      page:      页码，默认 1
      page_size: 每页条数，默认 10
    """
    item_no = args.get("item_no", "")
    name_cn = args.get("name_cn", "")
    name_en = args.get("name_en", "")
    page = args.get("page", 1)
    page_size = min(args.get("page_size", 10), 100)

    if not item_no and not name_cn and not name_en:
        return [{"type": "text", "text": "错误: 请至少提供一个查询条件 (item_no / name_cn / name_en)"}]

    try:
        result = call_list_api(
            item_no=str(item_no),
            name_cn=str(name_cn),
            name_en=str(name_en),
            page=page,
            page_size=page_size,
        )
    except urllib.error.HTTPError as e:
        return [{"type": "text", "text": f"API 请求失败 (HTTP {e.code}): {e.read().decode('utf-8', errors='replace')[:500]}"}]
    except urllib.error.URLError as e:
        return [{"type": "text", "text": f"网络错误: {e.reason}"}]
    except Exception as e:
        return [{"type": "text", "text": f"查询失败: {str(e)}"}]

    api_status = result.get("C-API-Status", "")
    if api_status != "00":
        return [{"type": "text", "text": f"API 错误: {result.get('C-Response-Desc', '未知')} ({api_status})"}]

    txn = result.get("C-Response-Body", {}).get("txnBodyCom", {})
    if txn.get("code", 0) != 0:
        return [{"type": "text", "text": f"业务错误: {txn.get('msg', '未知')}"}]

    data = txn.get("data", {})
    total = data.get("total", 0)
    records = data.get("records", [])
    pages = data.get("pages", 0)
    current = data.get("current", 1)

    # 补充落地格式字段
    for record in records:
        fill_format_fields(record)

    parts = [f"共 {total} 条记录，第 {current}/{pages} 页，每页 {page_size} 条\n"]

    if not records:
        parts.append("未找到匹配的数据项。")
    else:
        for i, record in enumerate(records, 1):
            parts.append(f"[{i}]")
            parts.append(format_record(record))
            parts.append("")

    return [{"type": "text", "text": "\n".join(parts)}]


TOOLS = [
    {
        "name": "query_data_item",
        "description": "查询数据字典中的数据项。必须提供至少一个搜索条件：item_no（精确匹配编号）、name_cn（按中文名模糊搜索，自动加通配符）、name_en（按英文简称模糊搜索）。不能不带搜索条件调用。返回数据项基本信息及落地数据格式（XML报文、GaussDB、CICS）。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "item_no": {
                    "type": "string",
                    "description": "数据项编号，精确查询。例如 '608412'。必须提供 item_no、name_cn、name_en 中的至少一个。",
                },
                "name_cn": {
                    "type": "string",
                    "description": "数据项中文名，模糊搜索（自动添加 % 通配符）。例如 '奖励金' 匹配 '获得奖励金额'。必须提供 item_no、name_cn、name_en 中的至少一个。",
                },
                "name_en": {
                    "type": "string",
                    "description": "数据项英文简称，模糊搜索。例如 'Acc' 匹配包含 Acc 的简称。必须提供 item_no、name_cn、name_en 中的至少一个。",
                },
                "page": {
                    "type": "integer",
                    "description": "页码，默认 1",
                    "default": 1,
                },
                "page_size": {
                    "type": "integer",
                    "description": "每页条数，默认 10，最大 100",
                    "default": 10,
                },
            },
            "minProperties": 1,
        },
    }
]


def handle_request(msg):
    """处理 JSON-RPC 2.0 请求"""
    method = msg.get("method", "")
    params = msg.get("params", {})
    req_id = msg.get("id")

    if method == "initialize":
        return {
            "jsonrpc": "2.0",
            "id": req_id,
            "result": {
                "protocolVersion": "2024-11-05",
                "capabilities": {
                    "tools": {},
                },
                "serverInfo": {
                    "name": "data-dictionary-mcp",
                    "version": "1.0.0",
                },
            },
        }

    if method == "notifications/initialized":
        return None

    if method == "tools/list":
        return {
            "jsonrpc": "2.0",
            "id": req_id,
            "result": {"tools": TOOLS},
        }

    if method == "tools/call":
        tool_name = params.get("name", "")
        tool_args = params.get("arguments", {})

        if tool_name == "query_data_item":
            content = handle_query_data_item(tool_args)
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {"content": content, "isError": False},
            }

        return {
            "jsonrpc": "2.0",
            "id": req_id,
            "error": {
                "code": -32601,
                "message": f"Unknown tool: {tool_name}",
            },
        }

    return {
        "jsonrpc": "2.0",
        "id": req_id,
        "error": {
            "code": -32601,
            "message": f"Unknown method: {method}",
        },
    }


def main():
    """MCP stdio 主循环：stdin 读取 JSON-RPC 请求，stdout 返回响应"""
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except json.JSONDecodeError:
            continue

        response = handle_request(msg)
        if response is not None:
            sys.stdout.write(json.dumps(response, ensure_ascii=False) + "\n")
            sys.stdout.flush()


if __name__ == "__main__":
    main()
