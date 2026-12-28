"""可选的嘉立创专业版只读探测与文件校验，不建立编辑器会话。"""
import json
import os
import re
import shutil
import signal
import subprocess
from pathlib import Path

from .verdict import FAIL, PASS, UNMEASURED

_BUNDLED = Path(__file__).resolve().parents[1] / "tools/lceda-pro-linux/extracted/lceda-pro/lceda-pro"


def find_lceda_cli():
    for candidate in (os.getenv("LCEDA_PRO_BIN"), shutil.which("lceda-pro"), _BUNDLED):
        if candidate and os.path.isfile(candidate) and os.access(candidate, os.X_OK):
            return os.path.abspath(candidate)
    return None


def _run(path=None):
    binary = find_lceda_cli()
    result = {"available": bool(binary), "ok": False, "state": UNMEASURED, "returncode": None}
    if not binary:
        return dict(result, detail="未找到可执行的 lceda-pro，可用 LCEDA_PRO_BIN 指定"), ""
    env = os.environ.copy()
    env.pop("ELECTRON_RUN_AS_NODE", None)
    try:
        args = [binary, "--help"] if path is None else [binary, "format", "validate", os.path.abspath(path)]
        proc = subprocess.Popen(args, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                encoding="utf-8", errors="replace", start_new_session=True)
        try:
            stdout, stderr = proc.communicate(timeout=15)
        except subprocess.TimeoutExpired:
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except OSError:
                proc.kill()
            proc.communicate()
            raise
    except (OSError, TypeError, ValueError, subprocess.TimeoutExpired) as err:
        return dict(result, detail="lceda-pro 执行失败或超时：%s" % err), ""
    result["returncode"] = proc.returncode
    if proc.returncode:
        detail = (stderr or stdout or "").strip()[:300]
        return dict(result, detail="lceda-pro 退出码 %d：%s" % (proc.returncode, detail)), ""
    return result, stdout


def probe_version():
    result, text = _run()
    first = text.partition("\n")[0]
    match = re.search(r"\b\d+\.\d+\.\d+(?:\.[\w-]+)?", first)
    if match:
        result.update(ok=True, state=PASS, version=match.group(), detail=first.strip())
    else:
        result.setdefault("detail", "无法从 lceda-pro 帮助首行识别版本")
    return result


def validate_format(path):
    result, text = _run(path)
    # 4.1.140 即使校验发现错误也退出 0，外层 ok 仅表示命令执行成功。
    try:
        response = json.loads(text)
        value = response["value"]
        summary = value["summary"]
        if response["ok"] is not True or not isinstance(value["ok"], bool):
            raise ValueError
        detail = "错误 %d，警告 %d" % (summary["error"], summary["warning"])
        errors = [p for p in value["problems"] if p["severity"] == "error"]
        if errors:
            p = errors[0]
            detail += "；首个错误在第 %s 行（%s）：%s" % (p.get("fileLine", "?"), p.get("code"), p.get("message"))
        ok = value["ok"] and not summary["error"] and not errors
        result.update(ok=ok, state=PASS if ok else FAIL, summary=summary, errors=errors, detail=detail)
    except (KeyError, TypeError, ValueError, OverflowError, RecursionError):
        result.setdefault("detail", "无法识别 lceda-pro 的格式校验结果")
    return result
