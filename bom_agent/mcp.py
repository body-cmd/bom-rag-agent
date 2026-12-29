"""逐行读写 UTF-8 JSON-RPC 的只读 MCP 服务。"""
import contextlib
import json
import math
import os
import sys
import uuid

from . import cli
from .report import _compact_mv
from .util import VERSION
from .verdict import EXIT_INTERNAL, EXIT_USAGE, exit_code

_DEFAULT_VERSION = "2024-11-05"
_STRING = {"type": "string", "minLength": 1}
_BOOL = {"type": "boolean"}
_COUNT = {"type": "integer", "minimum": 1}
_COMMON = {"no_live": _BOOL, "replay": _STRING, "snapshot": _STRING, "out": _STRING}
_AUDIT = {**_COMMON, "boards": _COUNT, "no_snapshot": _BOOL, "no_retail": _BOOL,
          "no_alt": _BOOL, "alt_extended": _BOOL, "cpl": _STRING}


def _tool(name, description, properties, *required):
    return {"name": name, "description": description,
            "inputSchema": {"type": "object", "properties": properties,
                            "required": list(required), "additionalProperties": False}}


_TOOLS = {t["name"]: t for t in (
    _tool("doctor", "检查数据源、规则库和只读契约。no_network 可禁用联网探测，no_snapshot 可跳过快照，interval 为请求间隔秒数。",
          {"snapshot": _STRING, "no_snapshot": _BOOL, "no_network": _BOOL, "interval": {"type": "number", "minimum": 0}}),
    _tool("audit_bom", "只读审计 BOM CSV 的装配库存、价格、替代费与风险。boards 指定板数，replay 使用本地回放。",
          {"bom_path": _STRING, **_AUDIT}, "bom_path"),
    _tool("audit_project", "从工程目录、.eprj3 或 .esch2 提取 BOM 并审计。verify_cli 可选只读格式校验。",
          {"project_path": _STRING, "verify_cli": _BOOL, **_AUDIT}, "project_path"),
    _tool("select_part", "按自然语言或需求文件检索候选。parse_only 仅解析，离线请设 llm 为 off 并禁用实时查询或回放。",
          {"req": _STRING, "qty": _COUNT, "top": _COUNT, "parse_only": _BOOL,
           "llm": {"type": "string", "enum": ["auto", "on", "off"]}, **_COMMON}, "req"),
    _tool("verify_run", "校验运行目录的原始文件哈希与报告数值。缺少报告时只执行第一步。",
          {"run_dir": _STRING, "report_path": _STRING}, "run_dir"),
)}


def _validate(name, args):
    if not isinstance(name, str) or name not in _TOOLS:
        raise cli.CommandError(EXIT_USAGE, "未知工具")
    schema = _TOOLS[name]["inputSchema"]
    if not isinstance(args, dict):
        raise cli.CommandError(EXIT_USAGE, "arguments 必须是对象")
    for key in schema["required"]:
        if key not in args:
            raise cli.CommandError(EXIT_USAGE, "缺少必填参数 " + key)
    for key, value in args.items():
        spec = schema["properties"].get(key)
        if not spec:
            raise cli.CommandError(EXIT_USAGE, "未知参数 " + key)
        kind = spec["type"]
        if kind == "boolean":
            valid = type(value) is bool
        elif kind == "string":
            valid = isinstance(value, str) and value.strip() and "\x00" not in value
        elif kind == "integer":
            valid = type(value) is int and value >= spec["minimum"]
        else:
            valid = type(value) in (float, int) and math.isfinite(value) and value >= spec["minimum"]
        if not valid or ("enum" in spec and value not in spec["enum"]):
            raise cli.CommandError(EXIT_USAGE, "参数值无效 " + key)


def _execute(name, args):
    _validate(name, args)
    # 复用命令行默认值。键已按工具白名单校验，值与选项绑定，避免路径被解析为开关。
    command = name.split("_")[0]
    aliases = {"bom_path": "bom", "project_path": "project", "run_dir": "run", "report_path": "report"}
    argv = [command]
    for key, value in args.items():
        flag = "--" + aliases.get(key, key).replace("_", "-")
        if value is not False:
            argv.append(flag if value is True else "%s=%s" % (flag, value))
    a = cli.build_parser().parse_args(argv)
    a.argv = argv
    if command != "verify" and not a.out:
        a.out = cli._run_dir(command, None) + "-" + uuid.uuid4().hex[:12]
    if command == "doctor":
        result = cli.doctor_result(a)
        return result["state"], result["exit_code"], result["run_dir"], result
    if command == "verify":
        result, path = cli.verify_result(a)
        return result["state"], exit_code(result["state"]), result["run_dir"], dict(_compact_mv(result), report_path=path)
    run = cli.audit_result(a) if command == "audit" else cli.select_result(a)
    if command == "select" and a.parse_only:
        return "PARSED", 0, os.path.abspath(a.out), run
    result = run["result"]
    verdict = result["verdict"]
    summary = {"counts_gating": verdict["counts_gating"], "degradations": run["degradations"]}
    if command == "audit":
        summary.update(totals=result["totals"], verdict_counts=result["verdict_counts"],
                       risks=result["risks"], inputs=result["inputs"], cli_checks=result["parse"].get("cli_checks", []))
        if result.get("cpl"):
            summary["cpl"] = result["cpl"]
    else:
        summary.update(retrieval=result["retrieval"], candidates=result["candidates"], shortfall=result["shortfall"])
    return verdict["state"], verdict["exit_code"], run["meta"]["run_dir"], summary


def call_tool(name, arguments):
    try:
        with contextlib.redirect_stdout(sys.stderr):
            state, code, directory, summary = _execute(name, arguments)
    except cli.CommandError as exc:
        state, code, directory, summary = "ERROR", exc.code, None, str(exc)
    except (Exception, SystemExit) as exc:
        print("工具执行失败：%s" % exc, file=sys.stderr)
        state, code, directory, summary = "ERROR", EXIT_INTERNAL, None, "工具执行失败，详情见标准错误输出"
    payload = {"state": state, "exit_code": code, "run_dir": directory, "summary": summary}
    return {"content": [{"type": "text", "text": json.dumps(payload, ensure_ascii=False, default=str)}],
            "isError": code >= EXIT_USAGE}


def _error(ident, code, message):
    return {"jsonrpc": "2.0", "id": ident, "error": {"code": code, "message": message}}


def dispatch(request):
    if not isinstance(request, dict) or request.get("jsonrpc") != "2.0" or not isinstance(request.get("method"), str):
        return _error(None, -32600, "无效请求")
    method = request["method"]
    if "id" not in request:
        return None
    ident = request["id"]
    if type(ident) not in (int, str, type(None)):
        return _error(None, -32600, "无效请求编号")
    params = request.get("params", {})
    if not isinstance(params, dict):
        return _error(ident, -32602, "params 必须是对象")
    if method == "initialize":
        version = params.get("protocolVersion", _DEFAULT_VERSION)
        if not isinstance(version, str) or not version:
            return _error(ident, -32602, "协议版本必须是非空字符串")
        result = {"protocolVersion": version, "capabilities": {"tools": {}},
                  "serverInfo": {"name": "bom-agent", "version": VERSION}}
    elif method == "ping":
        result = {}
    elif method == "tools/list":
        result = {"tools": list(_TOOLS.values())}
    elif method == "tools/call":
        result = call_tool(params.get("name"), params.get("arguments", {}))
    else:
        return _error(ident, -32601, "未知方法")
    return {"jsonrpc": "2.0", "id": ident, "result": result}


def _reject_constant(value):
    raise ValueError("非法 JSON 数值 " + value)


def serve():
    source = getattr(sys.stdin, "buffer", sys.stdin)
    target = getattr(sys.stdout, "buffer", None)
    for line in source:
        try:
            if isinstance(line, bytes):
                line = line.decode("utf-8")
            if not line.strip():
                continue
            request = json.loads(line, parse_constant=_reject_constant)
        except (ValueError, RecursionError):
            response = _error(None, -32700, "JSON 解析失败")
        else:
            response = dispatch(request)
        if response is not None:
            data = json.dumps(response, ensure_ascii=False) + "\n"
            if target is None:
                print(data, end="", flush=True)
            else:
                target.write(data.encode("utf-8", errors="backslashreplace"))
                target.flush()
    return 0
