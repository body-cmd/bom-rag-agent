#!/usr/bin/env python3
"""独立实测工具。仅在临时副本上建立编辑器会话，不由 bom-agent 调用。"""
import argparse
import csv
import io
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
from contextlib import contextmanager
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from bom_agent.bomparse import BomError
from bom_agent.eprj3 import parse_eprj3
from bom_agent.lceda_cli import find_lceda_cli
from bom_agent.verdict import EXIT_CODE

_FIELDS = ("Designator", "Quantity", "Supplier Part", "Manufacturer Part", "Comment", "Footprint")


class Unmeasured(Exception):
    """可安全写入报告的错误，不带工程路径、原始行或 CLI 日志。"""


def normalize_footprint(text):
    return re.sub(r"^[RC](?=[0-9]{4}$)", "", text.strip())


def parse_official_csv(text):
    reader = csv.DictReader(io.StringIO(text.lstrip("\ufeff"), newline=""), delimiter="\t", strict=True)
    if not set(_FIELDS).issubset(reader.fieldnames or []):
        raise Unmeasured("官方 BOM 表头不完整")
    rows = []
    for row in reader:
        if None in row or None in row.values():
            raise Unmeasured("官方 BOM 列数不一致")
        rows.append({k: row[k].strip() for k in _FIELDS})
    return rows


def _refs(row):
    return tuple(sorted(ref.strip() for ref in row["Designator"].split(",") if ref.strip()))


def compare_boms(official_rows, parsed_res):
    """官方行可能合并多位号，数量按该组求和核对。重复位号不猜归属。"""
    official, parsed, conflicts = {}, {}, set()
    invalid = 0
    for row in parsed_res["rows"]:
        refs = row["designators"]
        if len(refs) != 1 or not refs[0]:
            invalid += 1
        elif refs[0] in parsed:
            conflicts.add(refs[0])
        else:
            parsed[refs[0]] = row
    for row in official_rows:
        refs = _refs(row)
        if not refs or not row["Quantity"].isdigit():
            raise Unmeasured("官方 BOM 位号或数量不可读")
        for ref in refs:
            if ref in official:
                conflicts.add(ref)
            official[ref] = row

    common = (official.keys() & parsed.keys()) - conflicts
    diff = {"missing_in_parser": sorted(official.keys() - parsed.keys()),
            "extra_in_parser": sorted(parsed.keys() - official.keys()),
            "conflicts": sorted(conflicts), "qty": [], "ccode": [], "model": []}
    for row in official_rows:
        refs = _refs(row)
        if common.issuperset(refs) and int(row["Quantity"]) != sum(parsed[r]["qty"] or 0 for r in refs):
            diff["qty"].append(list(refs))
    footprints = {"exact": 0, "normalized": 0, "different": 0}
    for ref in sorted(common):
        a, b = official[ref], parsed[ref]
        if a["Supplier Part"].upper() != (b["ccode"] or "").upper():
            diff["ccode"].append(ref)
        models = {a["Manufacturer Part"], a["Comment"]} - {""}
        if (b["model"] or "") not in (models or {""}):
            diff["model"].append(ref)
        left, right = a["Footprint"], b["footprint"] or ""
        if left == right:
            footprints["exact"] += 1
        elif normalize_footprint(left) == normalize_footprint(right):
            footprints["normalized"] += 1
        else:
            footprints["different"] += 1
    return {"state": "FAIL" if invalid or any(diff.values()) else "PASS",
            "official_groups": len(official_rows), "official_refs": len(official),
            "parsed_rows": len(parsed_res["rows"]), "invalid_rows": invalid,
            "compared_refs": len(common), "differences": diff, "footprints": footprints}


def _call(binary, timeout, *args):
    env = os.environ.copy()
    env.pop("ELECTRON_RUN_AS_NODE", None)
    proc = subprocess.Popen([binary, *args], env=env, start_new_session=True,
                            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    try:
        stdout, _ = proc.communicate(timeout=timeout)
    except BaseException as err:
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        proc.communicate()
        if isinstance(err, subprocess.TimeoutExpired):
            raise Unmeasured(f"{args[0]} 超时（{timeout} 秒）") from err
        raise
    try:
        reply = json.loads(stdout)
    except ValueError as err:
        raise Unmeasured(f"{args[0]} 未返回 JSON") from err
    if not isinstance(reply, dict):
        raise Unmeasured(f"{args[0]} 返回结构异常")
    if proc.returncode or reply.get("ok") is not True:
        code = (reply.get("error") or {}).get("code", proc.returncode)
        raise Unmeasured(f"{args[0]} 失败（{code}）")
    return reply["value"]


def _active(call):
    sessions = call("session", "list")
    if not isinstance(sessions, list):
        raise Unmeasured("无法确认已有会话")
    return [s for s in sessions if s.get("status") != "closed"]


@contextmanager
def _session(call, entry, args):
    # session list 本身可能启动桌面服务。已有进程时连探测都跳过，尤其不能全局 stop。
    if subprocess.run(["pgrep", "-x", "lceda-pro"], stdout=subprocess.DEVNULL).returncode != 1:
        raise Unmeasured("检测到已有 lceda-pro 进程或无法确认进程状态")
    if _active(call):
        raise Unmeasured("检测到已有会话，未打开工程")
    sid = None
    try:
        opened = call("open", "--path", str(entry), "--mode", args.mode,
                      "--headless" if args.headless else "--no-headless")
        sid = opened["sessionId"]
        if not sid:
            raise Unmeasured("未取得会话 ID")
        yield sid
    finally:
        # open 超时也可能已经建窗。只回收本次唯一临时路径对应的 CLI 会话。
        try:
            if not sid:
                sid = next((s["sessionId"] for s in _active(call)
                            if s.get("path") == str(entry) and s.get("origin") == "cli"), None)
            if sid:
                call("session", "close", "--session", str(sid), "--destroy")
        finally:
            if all(s.get("sessionId") == sid for s in _active(call)):
                call("stop")


# 4.1.140 刚 open 时可能暂时返回 undefined，等待工程树初始化。
_PAGES = """
for (let i = 0; i < 30; ++i) {
    const pages = await eda.dmt_Schematic.getAllSchematicPagesInfo();
    if (pages?.length) return pages.map(({uuid, parentSchematicUuid}) => ({uuid, parentSchematicUuid}));
    await new Promise(resolve => setTimeout(resolve, 500));
}
return [];
"""

# 不传 filterOptions。4.1.140 实测 Add into BOM / includeValue: 'yes'
# 反而只返回关闭 BOM 的 H1/H2/H3，默认参数才返回正常装配件。
_EXPORT = """
const editor = eda.dmt_EditorControl;
const tab = await editor.openDocument(__CLI__.args.uuid);
if (!tab) throw Error("openDocument");
try {
    await editor.activateDocument(tab);
    if (editor.waitForDocumentReady && !(await editor.waitForDocumentReady(tab, __CLI__.args.wait)))
        throw Error("waitForDocumentReady");
    await new Promise(resolve => setTimeout(resolve, 1000));
    const file = await eda.sch_ManufactureData.getBomFile('BOM', 'csv');
    return await file.text();
} finally {
    await editor.closeDocument(tab);
}
"""


def _export(invoke, progress):
    pages = invoke(_PAGES)
    if not pages:
        raise Unmeasured("getAllSchematicPagesInfo() 为空")
    if any(not p.get("uuid") or not p.get("parentSchematicUuid") for p in pages):
        raise Unmeasured("无法确认图页或所属原理图")
    progress["pages"] = len(pages)
    rows, seen = [], set()
    for i, page in enumerate(pages, 1):
        progress["stage"] = f"第 {i} 页 openDocument / getBomFile"
        batch = parse_official_csv(invoke(_EXPORT, uuid=page["uuid"]))
        progress["exported_pages"] += 1
        if not batch:
            progress["empty_pages"] += 1
        # 多页原理图可能每页均返回整张原理图的 BOM。仅折叠同一父图的完整重复导出，
        # 部分重叠或跨原理图的同名位号交给 compare_boms 报冲突。
        key = (page["parentSchematicUuid"], tuple(sorted(
            (_refs(r), *(r[k] for k in _FIELDS[1:])) for r in batch)))
        if key in seen:
            progress["repeated_exports"] += 1
        else:
            seen.add(key)
            rows.extend(batch)
    return rows


def measure(args, progress):
    binary = find_lceda_cli()
    if not binary:
        raise Unmeasured("未找到 lceda-pro，可用 LCEDA_PRO_BIN 指定")
    source = args.project.resolve(strict=True)
    root = source if source.is_dir() else source.parent
    entries = [p for p in root.iterdir() if p.is_file() and p.suffix.lower() == ".eprj3"]
    if len(entries) != 1 or source not in (root, entries[0]):
        raise Unmeasured("请指定唯一的 .eprj3 入口或其所在目录")
    tmp = Path(tempfile.mkdtemp(prefix="compare-bom-", dir="/tmp"))
    try:
        if root in tmp.parents:
            raise Unmeasured("工程目录不能包含临时工作目录")
        copy = shutil.copytree(root, tmp / "project") / entries[0].name
        parsed = parse_eprj3(copy)
        progress["source_files"] = len(parsed["source_files"])
        progress["stage"] = "会话检查 / open"

        def call(*cmd):
            return _call(binary, args.timeout, *cmd)

        with _session(call, copy, args) as sid:
            def invoke(code, **params):
                ms = args.timeout * 1000
                return call("invoke", "--session", str(sid), "--code", code, "--timeout", str(ms),
                            "--args", json.dumps(dict(params, wait=ms - 500)))

            progress["stage"] = "getAllSchematicPagesInfo"
            rows = _export(invoke, progress)
            progress["stage"] = "清理会话"
        progress["stage"] = "对照"
        return compare_boms(rows, parsed)
    finally:
        shutil.rmtree(tmp)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project", required=True, type=Path, help=".eprj3 入口或所在目录")
    parser.add_argument("--headless", action=argparse.BooleanOptionalAction, default=False,
                        help="默认 --no-headless，旧版 3.2.131 无头模式曾返回空页面树")
    parser.add_argument("--mode", default="half_offline", choices=["half_offline", "offline", "online"])
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--out", type=Path, help="另存脱敏 JSON 统计和差异位号")
    parser.add_argument("--timeout", type=int, default=60, help="每条 CLI 命令的超时秒数（默认 60）")
    args = parser.parse_args(argv)
    if not 1 <= args.timeout <= 86400:
        parser.error("--timeout 应在 1 至 86400 秒之间")
    progress = dict(stage="工程准备", exported_pages=0, empty_pages=0, repeated_exports=0)
    try:
        result = measure(args, progress)
        progress.pop("stage")
    except (Unmeasured, OSError, BomError, ValueError, KeyError, TypeError, csv.Error) as err:
        result = dict(state="UNMEASURED", error=str(err) if isinstance(err, Unmeasured) else type(err).__name__)
    result.update(progress)
    if args.out:
        try:
            source = args.project.resolve()
            root = source if source.is_dir() else source.parent
            if args.out.resolve().is_relative_to(root):
                result.update(state="UNMEASURED", error="请将 JSON 报告写到工程目录外")
            else:
                args.out.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        except OSError:
            result.update(state="UNMEASURED", error="无法写入 JSON 报告")
    if args.json:
        print(json.dumps(result, ensure_ascii=False))
    else:
        print(result["state"], "已导出 %s/%s 页" % (result["exported_pages"], result.get("pages", "?")))
        if "error" in result:
            print(result.get("stage", ""), result["error"])
        else:
            print("官方位号", result["official_refs"], "解析行", result["parsed_rows"], "无效行", result["invalid_rows"])
            print("差异", result["differences"], "封装", result["footprints"])
    return EXIT_CODE[result["state"]]


if __name__ == "__main__":
    sys.exit(main())
