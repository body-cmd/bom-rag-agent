"""bom-agent 命令行：doctor / audit / select / report / verify / mcp。仅用标准库。"""
import argparse
import json
import os
import sys
from decimal import Decimal

from . import lceda_cli, official
from .audit import Ctx, run_audit
from .bomparse import BomError
from .cplcheck import cpl_summary
from .eprj3 import is_eprj3_input
from .cli_table import table, wlen
from . import readonly
from .live import LiveClient, MIN_INTERVAL, ReadOnlyViolation
from .manifest import build_manifest, load_manifest, verify_run
from .verdict import (EXIT_ENV, EXIT_INPUT, EXIT_INTERNAL, EXIT_USAGE, FAIL, PASS, UNMEASURED, combine, exit_code,
                      outcome as O, aggregate)
from .llm import LlmClient as _Llm, DEFAULT_MODEL
from .nlparse import parse_nl, render_table
from .report import write_report, verify
from .req import ReqError, parse_requirement
from .rules import ROOT, load_rules
from .select import run_select
from .snapshot import Snapshot, find_snapshot, find_subset
from .trace import Trace
from .util import VERSION, fmt_ts, now_bj

RUNS = os.path.join(ROOT, "runs")


def _run_dir(kind, out):
    if out:
        return os.path.abspath(out)
    return os.path.join(RUNS, "%s-%s" % (now_bj().strftime("%Y%m%d-%H%M%S"), kind))


def _open_snapshot(path, trace, replay=None):
    """快照选择：显式 --snapshot > 回放/离线模式的精简子集 > 全量快照。

    回放（--replay）时只要找到子集就只读子集，子集里没有的料号按「未核实」处理，绝不回落到全量快照。
    """
    if path:
        p = find_snapshot(path)
    elif replay and find_subset(replay):
        p = find_subset(replay)
    else:
        p = find_snapshot(None)
    if not p:
        hint = ("；回放模式需要本地生成的精简子集 fixtures/snapshot-subset-*.sqlite3：先运行 scripts/fetch_snapshot.sh，"
                "再运行 scripts/build_snapshot_subset.py（见 docs/reproduce.md）" if replay else "")
        return None, "未找到快照 cache.sqlite3（可用 --snapshot 或环境变量 BOM_AGENT_SNAPSHOT 指定）" + hint
    try:
        s = Snapshot(p, trace)
        s.info()
        return s, None
    except Exception as e:
        return None, "快照无法打开：%s" % e


def _snap_detail(snap):
    i = snap.info()
    if i.get("is_subset"):
        return ("快照日期 %s（来自全量快照 cache.sqlite3，库内最大 fetched_at %s）；精简子集 %s 行 / %s 字节（全量 %s 行）；"
                "只含本项目测试用例用到的料号与候选池，子集外的料号按「未核实」处理，不回落到全量快照；%s" % (
                    i["snapshot_date"], i["max_fetched_at"], format(i["rows"], ","), format(i["size_bytes"], ","),
                    format(i["full_rows"], ","), snap.path))
    return "快照日期 %s（库内最大 fetched_at %s）；%s 行，有货 %s；%s" % (
        i["snapshot_date"], i["max_fetched_at"], format(i["rows"], ","), format(i["in_stock_rows"], ","), snap.path)


def _data_sources(trace, live, snap, snap_err, replay):
    ev = trace.evidence.values()
    a_ok = sum(1 for e in ev if e["kind"] == "live_assembly" and e["ok"])
    a_n = sum(1 for e in ev if e["kind"] == "live_assembly")
    r_ok = sum(1 for e in ev if e["kind"] == "live_retail" and e["ok"])
    r_n = sum(1 for e in ev if e["kind"] == "live_retail")
    st = live.status()
    mode = "回放（来自 %s，非本次实时请求）" % replay if replay else "实时"
    out = {
        "route3b": {"label": "路 3b jlcpcb.com selectSmtComponentList/v2（装配库存）",
                    "status": ("可用" if a_n and a_ok == a_n else ("部分失败" if a_ok else ("无请求" if not a_n else "不可用"))),
                    "detail": "%s；成功 %d / 查询 %d；熔断=%s" % (mode, a_ok, a_n, st["circuit_open"]["assembly"])},
        "route3a": {"label": "路 3a wmsc.lcsc.com 商品详情（零售库存，仅参考）",
                    "status": ("可用" if r_n and r_ok == r_n else ("部分失败" if r_ok else ("无请求/已跳过" if not r_n else "不可用"))),
                    "detail": "%s；成功 %d / 查询 %d；熔断=%s" % (mode, r_ok, r_n, st["circuit_open"]["retail"])},
        "snapshot": {"label": "快照 jlcparts（只做检索）",
                     "status": ("可用（精简子集）" if (snap and snap.is_subset) else ("可用" if snap else "不可用")),
                     "detail": (_snap_detail(snap) if snap else snap_err)},
        "official": {"label": "官方 Open API（备用）",
                     "status": official.status()["label"],
                     "detail": "凭证变量缺失：%s；申请入口 %s；MVP 不发起签名请求" % (
                         ",".join(official.status()["missing"]) or "无", official.APPLY_URL)},
    }
    out["_requests"] = st
    return out


def _finish(run_dir, trace, result, ctx, live, snap, snap_err, replay, argv):
    ds = _data_sources(trace, live, snap, snap_err, replay)
    ds_req = ds.pop("_requests")
    run = {"meta": {"command": "bom-agent " + " ".join(argv), "run_dir": run_dir, "tool_version": VERSION,
                    "snapshot_path": snap.path if snap else None, "snapshot_is_subset": bool(snap and snap.is_subset),
                    "no_alt": ctx.no_alt, "boards": ctx.boards, "live_status": ds_req},
           "data_sources": ds, "degradations": ctx.degradations, "result": result}
    with open(os.path.join(run_dir, "run.json"), "w", encoding="utf-8") as f:
        json.dump(run, f, ensure_ascii=False, indent=1, default=str)
    with open(os.path.join(run_dir, "evidence.json"), "w", encoding="utf-8") as f:
        json.dump(trace.evidence, f, ensure_ascii=False, indent=1, default=str)
    build_manifest(run_dir, trace.evidence)    # 原始响应的 SHA256 + 字段路径索引；供 bom-agent verify 校验
    return run


# ------------------------------------------------------------------ doctor
def doctor_result(a):
    """每个检查项都带 rule_id 与三态。接口失败 = UNMEASURED（不是 FAIL）；required 项决定退出码。"""
    run_dir = _run_dir("doctor", a.out)
    trace = Trace(run_dir)
    live = LiveClient(trace, os.path.join(run_dir, "raw"), min_interval=a.interval, enable_live=not a.no_network)
    items = []   # (rule_id, 名称, 状态, required, 详情)
    probe = "C25804"

    def add(rid, name, state, required, detail):
        items.append({"rule_id": rid, "name": name, "state": state, "required": required, "detail": detail})

    asm = live.assembly(probe)
    if asm["ok"] and asm["found"]:
        add("DOC-3B", "路 3b 装配库存 jlcpcb.com", PASS, True, "查 %s：装配库存 %s，%s，%s，%s" % (
            probe, format(asm["stock"], ","), asm["library_type"], asm["query_time"], asm["evidence"]))
    else:
        add("DOC-3B", "路 3b 装配库存 jlcpcb.com", UNMEASURED, True, "查 %s 未得到结果：%s（接口失败记为 UNMEASURED，不是 FAIL）" % (
            probe, asm["error"] or "未找到"))
    ret = live.retail(probe)
    if ret["ok"] and ret["found"]:
        add("DOC-3A", "路 3a 零售库存 wmsc.lcsc.com", PASS, False, "查 %s：零售库存 %s（仅参考），%s，%s" % (
            probe, format(ret["stock"], ","), ret["query_time"], ret["evidence"]))
    else:
        add("DOC-3A", "路 3a 零售库存 wmsc.lcsc.com", UNMEASURED, False, "查 %s 未得到结果：%s" % (probe, ret["error"] or "未找到"))
    snap, err = (None, "已禁用快照") if a.no_snapshot else _open_snapshot(a.snapshot, trace)
    if snap:
        i = snap.info()
        row = snap.get(probe)
        add("DOC-SNAP", "快照 jlcparts（检索）", PASS, True, "日期 %s；%s 行，有货 %s；按 C 码查 %s %s；%s" % (
            i["snapshot_date"], format(i["rows"], ","), format(i["in_stock_rows"], ","), probe,
            "命中" if row else "未命中", i["path"]))
    else:
        add("DOC-SNAP", "快照 jlcparts（检索）", UNMEASURED, True, "快照不可用：%s" % err)
    o = official.status()
    add("DOC-OFFICIAL", "官方 Open API（备用）", UNMEASURED, False, "%s；缺少变量：%s；申请入口 %s；MVP 不构造签名请求" % (
        o["label"], ",".join(o["missing"]) or "无", o["apply_url"]))
    rules = load_rules()
    errs = rules.validate()
    add("DOC-RULES", "规则库 rules/*.md", PASS if not errs else FAIL, True, "%d 条规则；%s" % (
        len(rules.rules), "校验通过（含出处引文与摘录文件比对）" if not errs else "; ".join(errs[:3])))
    ro = readonly.doctor_outcome()
    add("DOC-READONLY", "只读契约自检", ro["state"], True, ro["text"])
    probe_cli = lceda_cli.probe_version()
    add("DOC-LCEDA", "嘉立创专业版命令行", probe_cli["state"], False, probe_cli["detail"])
    req_out = [O(x["rule_id"], x["state"], x["detail"], gating=x["required"]) for x in items]
    state = aggregate(req_out)
    verdict = {PASS: "数据层就绪：必需项全部通过（实时装配库存、快照、规则库、只读自检）",
               FAIL: "必需项有失败：" + "、".join(x["rule_id"] for x in items if x["required"] and x["state"] == FAIL),
               UNMEASURED: "数据层降级（未测，不是失败）：" + "、".join(
                   x["rule_id"] for x in items if x["required"] and x["state"] == UNMEASURED)}[state]
    out = {"time": fmt_ts(), "probe_code": probe, "checks": items, "state": state, "exit_code": exit_code(state),
           "verdict": verdict, "read_only": ro["report"], "requests_made": live.requests_made, "run_dir": run_dir}
    trace.close()
    return out


def cmd_doctor(a):
    out = doctor_result(a)
    if a.json:
        print(json.dumps(out, ensure_ascii=False, indent=1, default=str))
    else:
        print("bom-agent doctor  %s" % out["time"])
        print(table(["rule_id", "检查项", "状态", "必需", "详情"],
                    [[x["rule_id"], x["name"], x["state"], "是" if x["required"] else "否", x["detail"]] for x in out["checks"]]))
        print("\n只读声明：%s" % next(x["detail"] for x in out["checks"] if x["rule_id"] == "DOC-READONLY"))
        print("结论：%s | 裁决 %s（退出码 %d；0=PASS 1=FAIL 2=UNMEASURED，>=64 为工具错误）| 实时请求 %d 次，间隔 ≥ %.1fs，运行记录 %s" % (
            out["verdict"], out["state"], out["exit_code"], out["requests_made"], max(0.5, a.interval), out["run_dir"]))
    return out["exit_code"]


# ------------------------------------------------------------------ audit
def _mk_ctx(a, trace, kind):
    run_dir = trace.out_dir
    live = LiveClient(trace, os.path.join(run_dir, "raw"), replay_dir=a.replay, min_interval=a.interval,
                      enable_retail=not getattr(a, "no_retail", False), enable_live=not a.no_live)
    if getattr(a, "no_snapshot", False):
        snap, snap_err = None, "已用 --no-snapshot 禁用快照"
    else:
        snap, snap_err = _open_snapshot(a.snapshot, trace, a.replay)
    rules = load_rules()
    errs = rules.validate()
    if errs:
        raise SystemExit("规则库校验失败：" + "; ".join(errs))
    fx = Decimal(str(a.fx)) if getattr(a, "fx", None) else None
    ctx = Ctx(rules, trace, live, snap, boards=getattr(a, "boards", 1), no_alt=getattr(a, "no_alt", False),
              alt_extended=getattr(a, "alt_extended", False), fx=fx, rules_on=not getattr(a, "no_rules", False))
    if snap is None:
        ctx.degrade("快照不可用：%s。无法按型号补全 C 码、无法检索替代件。" % snap_err)
    elif snap.is_subset:
        ctx.degrade("离线/回放模式：快照使用精简子集（%s 行，全量 %s 行）。候选检索只在子集内进行，子集外的料号一律「未核实」，没有回落到全量快照。" % (
            format(snap.info()["rows"], ","), format(snap.info()["full_rows"], ",")))
    if a.no_live:
        ctx.degrade("已用 --no-live 禁用实时请求，所有库存/价格均为「未核实」。")
    if not ctx.rules_on:
        ctx.degrade("已用 --no-rules：只执行库存检查（STK-01/STK-03），其余规则不执行（A/B 对照的 A 组，不是正常运行模式）。")
    return ctx, live, snap, snap_err


class CommandError(Exception):
    """命令未能产生裁决，供命令行与 MCP 共用。"""

    def __init__(self, code, message):
        super().__init__(message)
        self.code = code


def audit_result(a):
    if a.verify_cli and a.project is None:
        raise CommandError(EXIT_USAGE, "--verify-cli 需要同时指定 --project")
    run_dir = _run_dir("audit", a.out)
    trace = Trace(run_dir)
    try:
        ctx, live, snap, snap_err = _mk_ctx(a, trace, "audit")
        if a.bom is not None and (os.path.isdir(a.bom) or is_eprj3_input(a.bom)):
            raise BomError("工程目录、.eprj3 或 .esch2 文件请使用 --project")
        result = run_audit(ctx, a.project if a.project is not None else a.bom,
                           project=a.project is not None, verify_cli=a.verify_cli, cpl_path=a.cpl)
    except BomError as e:
        label = "BOM/CPL" if a.cpl is not None else "BOM"
        raise CommandError(EXIT_INPUT, "%s 解析失败：%s" % (label, e)) from e
    except FileNotFoundError as e:
        raise CommandError(EXIT_ENV, "找不到输入文件：%s" % e) from e
    finally:
        trace.close()
    return _finish(run_dir, trace, result, ctx, live, snap, snap_err, a.replay, a.argv)


def cmd_audit(a):
    run = audit_result(a)
    result = run["result"]
    _print_audit(result, run, run["meta"]["run_dir"])
    return result["verdict"]["exit_code"]


def _print_audit(r, run, run_dir):
    if "project" in r["inputs"]:
        print("工程提取清单：%s，跳过 %d 个图元" % (r["inputs"]["bom"], len(r["parse"]["skipped"])))
        for c in r["parse"]["cli_checks"]:
            print("可选格式校验 %s  %s：%s" % (c["state"], c["source_file"], c["detail"]))
    rows = []
    for l in r["lines"]:
        asm = l.get("asm") or {}
        lib = {"base": "基础", "expand": "扩展"}.get(l.get("library_type"), "—")
        if l.get("library_type") == "expand" and l.get("preferred"):
            lib = "扩展(优选)"
        stock = format(asm["stock"], ",") if asm.get("ok") and asm.get("found") else ("未核实" if l["ccode"] else "—")
        bad = sorted({"%s:%s" % (o["rule_id"], o["state"]) for o in l.get("outcomes", [])
                      if o["gating"] and o["state"] != PASS})
        rows.append([l["line_no"], ",".join(l["designators"])[:14] or "—", (l["model"] or "—")[:18],
                     l["ccode"] or "—", lib, stock, l["verdict"], l.get("tri_state") or "—", " ".join(bad) or "—"])
    print(table(["行号", "位号", "型号", "C码", "库", "装配库存", "可贴性", "三态", "非 PASS 的 rule_id"], rows))
    if r.get("cpl"):
        print("\n".join(cpl_summary(r["cpl"])))
    t = r["totals"]
    f = t["fee"]
    names = {"route3b": "路3b装配库存", "route3a": "路3a零售库存", "snapshot": "快照", "official": "官方API"}
    print("\n数据源：" + "；".join("%s=%s" % (names[k], v["status"]) for k, v in run["data_sources"].items()))
    print("物料合计 %s（USD，币种未获官方明文确认，%d/%d 行有价）| 替代费 %s 元 = %d 种 × %s（%s）| 风险 %d 条 | 可贴性 %s" % (
        t["materials_usd_presumed"], t["priced_lines"], t["total_lines"], f["total_cny"], f["charged_count"],
        f["unit_cny"], "、".join(f["charged_codes"]) or "无", len(r["risks"]),
        ", ".join("%s:%d" % kv for kv in r["verdict_counts"].items())))
    v = r["verdict"]
    cg = v["counts_gating"]
    print("三态裁决：%s（退出码 %d）| 门控项 PASS %d / FAIL %d / UNMEASURED %d | 永久未核实 LCY-01 不计入退出码" % (
        v["state"], v["exit_code"], cg["PASS"], cg["FAIL"], cg["UNMEASURED"]))
    if run["degradations"]:
        print("降级：")
        for d in run["degradations"][:10]:
            print("  - " + d)
    print("运行记录：%s\n生成报告：bom-agent report --run %s" % (run_dir, run_dir))


# ------------------------------------------------------------------ select
def _is_structured_file(arg):
    return os.path.isfile(arg) and arg.lower().endswith((".yaml", ".yml"))


def select_result(a, *, show_parse=False):
    run_dir = _run_dir("select", a.out)
    os.makedirs(run_dir, exist_ok=True)
    llm = _Llm(run_dir, mode=a.llm, base_url=a.llm_base_url, model=a.llm_model, replay_dir=a.replay)
    parse_info = None
    try:
        if _is_structured_file(a.req):
            req = parse_requirement(a.req)
        elif os.path.isfile(a.req):
            with open(a.req, encoding="utf-8") as f:
                text = f.read().strip()
            req, parse_info = parse_nl(text, llm if llm.enabled() else None, src="file:" + os.path.abspath(a.req))
        else:
            req, parse_info = parse_nl(a.req, llm if llm.enabled() else None)
    except ReqError as e:
        raise CommandError(EXIT_INPUT, "需求解析失败：%s" % e) from e
    if show_parse:
        _print_parse(parse_info, a.parse_only, run_dir)
    if a.parse_only:
        return {"requirement": req, "requirement_parse": parse_info}
    if a.qty:
        req["qty"] = a.qty
    if a.top:
        req["top_n"] = a.top
    trace = Trace(run_dir)
    a.boards = 1
    try:
        ctx, live, snap, snap_err = _mk_ctx(a, trace, "select")
        if snap is None:
            raise CommandError(EXIT_ENV, "select 需要快照做候选检索：%s" % snap_err)
        result = run_select(ctx, req)
    finally:
        trace.close()
    result["requirement_parse"] = parse_info
    return _finish(run_dir, trace, result, ctx, live, snap, snap_err, a.replay, a.argv)


def _print_parse(parse_info, parse_only, run_dir):
    if parse_info is not None:
        if parse_info["used_llm"]:
            print("自然语言解析（模型 %s，调用 %s；请核对）：" % (parse_info["model"], ",".join(parse_info["call_ids"])))
        else:
            print("自然语言解析：降级为纯规则抽取（%s）" % (parse_info["degrade_reason"] or "未启用模型"))
        print(render_table(parse_info))
        print()
    if parse_only:
        print("--parse-only：只解析需求，不检索。调用记录：%s" % os.path.join(run_dir, "llm_calls.jsonl"))


def cmd_select(a):
    run = select_result(a, show_parse=True)
    if a.parse_only:
        return 0
    result = run["result"]
    run_dir = run["meta"]["run_dir"]
    rows = []
    for c in result["candidates"]:
        lib = "基础" if c["library_type"] == "base" else ("扩展(优选)" if c["preferred"] else "扩展")
        rows.append([c["rank"], c["code"], c["model"][:20], c["package"], lib,
                     format(c["stock"], ",") if c["stock"] is not None else "未核实",
                     "%s %s" % (c["unit_price"] or "未核实", c["tier_range"] or ""),
                     c["fee_cny"], c["unverified_count"]])
    r = result["retrieval"]
    print("需求：%s" % result["requirement_raw"].strip()[:100])
    print("检索：快照预筛 %d → 去重 %d → 实时核实 %d → 通过 %d / 淘汰 %d\n" % (
        r["snapshot_rows"], r["pool_after_dedupe"], r["live_verified"], r["passed"], r["rejected"]))
    print(table(["排名", "C码", "型号", "封装", "库", "装配库存", "单价档(USD*)", "替代费CNY", "未核实约束"], rows))
    if result["shortfall"]:
        print("\n注意：" + result["shortfall"])
    for d in run["degradations"][:10]:
        print("降级：" + d)
    v = result["verdict"]
    cg = v["counts_gating"]
    print("三态裁决：%s（退出码 %d）| 门控项 PASS %d / FAIL %d / UNMEASURED %d | 永久未核实 LCY-01 不计入退出码" % (
        v["state"], v["exit_code"], cg["PASS"], cg["FAIL"], cg["UNMEASURED"]))
    print("\n运行记录：%s\n生成报告：bom-agent report --run %s" % (run_dir, run_dir))
    return v["exit_code"]


# ------------------------------------------------------------------ report
def _latest_run():
    if not os.path.isdir(RUNS):
        return None
    c = [os.path.join(RUNS, d) for d in sorted(os.listdir(RUNS))
         if os.path.exists(os.path.join(RUNS, d, "run.json"))]
    return c[-1] if c else None


def cmd_report(a):
    run_dir = os.path.abspath(a.run) if a.run else _latest_run()
    if not run_dir or not os.path.exists(os.path.join(run_dir, "run.json")):
        print("没有找到运行记录（run.json）。先运行 audit 或 select，或用 --run 指定目录。", file=sys.stderr)
        return EXIT_ENV
    with open(os.path.join(run_dir, "run.json"), encoding="utf-8") as f:
        run = json.load(f)
    with open(os.path.join(run_dir, "evidence.json"), encoding="utf-8") as f:
        evidence = json.load(f)
    rules = load_rules()
    out_dir = os.path.abspath(a.out) if a.out else run_dir
    os.makedirs(out_dir, exist_ok=True)
    llm = _Llm(out_dir, mode=a.llm, base_url=a.llm_base_url, model=a.llm_model, replay_dir=a.replay)
    if a.llm == "on":
        ok, why = llm.check_available()
        if not ok:
            print("--llm on 要求模型可用，但：%s" % why, file=sys.stderr)
            return EXIT_ENV
    mp, jp, rep = write_report(out_dir, run, evidence, rules, llm, manifest_dir=run_dir, guard=not a.no_guard)
    print("Markdown 报告：%s\nJSON 报告：%s" % (mp, jp))
    print("HTML 报告：%s" % os.path.join(out_dir, "report.html"))
    c = rep["commentary"]
    print("模型解读：%s%s" % ({"ok": "已生成（全部通过证据校验）", "partial": "已生成（部分段落被丢弃）", "degraded": "降级为纯规则报告",
                            "off": "已关闭"}[c["status"]],
                           "（%s；%d 段，丢弃 %d 段）" % (c["model"], len(c["paragraphs"]), len(c["dropped"]))
                           if c["status"] in ("ok", "partial") else "：%s" % c["reason"]))
    if a.no_guard:
        print("警告：--no-guard 已关闭解读的证据校验（仅用于 A/B 对照实验，输出不得作为正式报告）")
    v = rep["verdict"]
    print("三态裁决：%s（退出码 %d）；rule_id 明细见报告「三态裁决」一节" % (v["state"], v["exit_code"]))
    state = v["state"]
    if "verification" in rep:
        vv = rep["verification"]
        print("独立重算校验：通过 %d / %d；替代费 报告 %s 元 / 重算 %s 元 → %s" % (
            vv["passed"], vv["total"], vv["fee_recompute"]["reported"], vv["fee_recompute"]["recomputed"],
            "一致" if vv["fee_recompute"]["match"] else "不一致"))
        mv = rep["manifest_verify"]
        if mv["step1"] is not None:
            print("证据链校验（manifest）：%s；第 1 步哈希 %d 项未通过 %d；第 2 步数值 %d 项未通过 %d" % (
                mv["state"], mv["step1"]["total"], mv["step1"]["failed"],
                mv["step2"]["total"] if mv["step2"] else 0, mv["step2"]["failed"] if mv["step2"] else 0))
        else:
            print("证据链校验（manifest）：%s（%s）" % (mv["state"], mv["reason"]))
        if a.verify:
            vs = FAIL if vv["failed"] else PASS
            for x in vv["checks"]:
                if not x["pass"]:
                    print("  未通过：%s（%s）" % (x["name"], x["detail"]))
            for k in ("step1", "step2"):
                for x in ((mv.get(k) or {}).get("failures") or []):
                    print("  未通过：%s（%s）" % (x["name"], x["detail"]))
            state = combine(state, vs, mv["state"])
    return exit_code(state)


def verify_result(a):
    """证据链两步校验：1) 重算原始响应哈希；2) 核对库存与价格档，重算审计小计和换料费。"""
    run_dir = os.path.abspath(a.run) if a.run else _latest_run()
    if not run_dir or not os.path.isdir(run_dir):
        raise CommandError(EXIT_ENV, "没有找到运行目录。用 --run 指定。")
    rp = os.path.abspath(a.report) if a.report else os.path.join(run_dir, "report.json")
    rep = None
    if os.path.exists(rp):
        try:
            with open(rp, encoding="utf-8") as f:
                rep = json.load(f)
        except ValueError as e:
            raise CommandError(EXIT_INPUT, "报告 JSON 解析失败：%s" % e) from e
    return verify_run(run_dir, rep), rp if rep is not None else None


def cmd_verify(a):
    res, rp = verify_result(a)
    run_dir = res["run_dir"]
    state = res["state"]
    print("bom-agent verify  运行目录 %s" % run_dir)
    print("报告：%s" % (rp or "未找到（只做第 1 步）"))
    for k, label in (("step1", "第 1 步 哈希（重算清单文件 SHA256）"), ("step2", "第 2 步 数值（库存、取档与计价重算）")):
        st = res.get(k)
        if st is None:
            print("%s：未执行" % label)
            continue
        print("%s：%d 项，通过 %d，未通过 %d" % (label, st["total"], st["total"] - st["failed"], st["failed"]))
        for c in st["checks"]:
            if not c["pass"]:
                print("  FAIL  %s — %s" % (c["name"], c["detail"]))
    if res.get("reason"):
        print("说明：%s" % res["reason"])
    print("裁决：%s（退出码 %d）" % (state, exit_code(state)))
    return exit_code(state)


def cmd_mcp(a):
    from .mcp import serve
    return serve()


class _Parser(argparse.ArgumentParser):
    """用法错误退出码 64：argparse 默认的 2 与三态里的 UNMEASURED 冲突。"""

    def error(self, message):
        self.print_usage(sys.stderr)
        sys.stderr.write("%s: 用法错误: %s\n" % (self.prog, message))
        raise SystemExit(EXIT_USAGE)


def build_parser():
    p = _Parser(prog="bom-agent", description="BOM 选型 RAG Agent（只读；不登录、不下单）。\n"
                "退出码：0=PASS 1=FAIL 2=UNMEASURED；64 用法错误，65 输入数据错误，66 环境缺失，70 内部错误。",
                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--version", action="version", version="bom-agent " + VERSION)
    sub = p.add_subparsers(dest="cmd", required=True)

    def llm_flags(sp):
        sp.add_argument("--llm", choices=["auto", "on", "off"], default="auto",
                        help="大模型：auto=可用就用，不可用降级；on=必须可用；off=纯规则")
        sp.add_argument("--llm-model", help="模型名（默认 %s，或环境变量 BOM_AGENT_LLM_MODEL）" % DEFAULT_MODEL)
        sp.add_argument("--llm-base-url", help="OpenAI 兼容接口地址（默认本机 Magpie 网关，或环境变量 BOM_AGENT_LLM_BASE_URL）")

    def common(sp, replay=True):
        sp.add_argument("--snapshot", help="jlcparts cache.sqlite3 路径（默认 data/jlcparts-20261222/）")
        sp.add_argument("--out", help="运行记录目录（默认 runs/<时间>-<类型>）")
        sp.add_argument("--interval", type=float, default=MIN_INTERVAL, help="实时请求最小间隔秒，最低 0.5")
        sp.add_argument("--replay", help="回放某次运行目录里的 raw/ 记录，不发实时请求")
        sp.add_argument("--no-live", action="store_true", help="禁用实时请求（所有库存价格为未核实）")

    d = sub.add_parser("doctor", help="检查数据层三路可用性")
    snapshots = d.add_mutually_exclusive_group()
    snapshots.add_argument("--snapshot")
    snapshots.add_argument("--no-snapshot", action="store_true", help="跳过本地快照探测")
    d.add_argument("--out")
    d.add_argument("--interval", type=float, default=MIN_INTERVAL)
    d.add_argument("--no-network", action="store_true")
    d.add_argument("--json", action="store_true")
    d.set_defaults(fn=cmd_doctor)

    au = sub.add_parser("audit", help="BOM 可贴性审计")
    source = au.add_mutually_exclusive_group(required=True)
    source.add_argument("--bom", help="BOM CSV 路径")
    source.add_argument("--project", help="工程目录、.eprj3 入口或单个 .esch2 原理图")
    au.add_argument("--cpl", help="贴片坐标文件（CPL / PnP），与 BOM 双向核对位号并检查重复")
    au.add_argument("--verify-cli", action="store_true", help="用本机 lceda-pro 只读校验每张原理图（可选，不参与裁决）")
    au.add_argument("--boards", type=int, default=1, help="板数（需求量 = 每板数量 × 板数）")
    au.add_argument("--no-retail", action="store_true", help="不查 3a 零售库存")
    au.add_argument("--no-alt", action="store_true", help="不检索替代件")
    au.add_argument("--no-rules", action="store_true", help="A/B 对照的 A 组：只检查库存（STK-01/STK-03），不执行其余规则")
    au.add_argument("--no-snapshot", action="store_true", help="不使用快照（结果只取决于实时/回放记录；用于确定性测试）")
    au.add_argument("--alt-extended", action="store_true", help="为扩展库（需计费）行检索免替代费的候选")
    au.add_argument("--fx", type=float, help="用户提供的 CNY/USD 汇率（可选，仅用于折合展示）")
    common(au)
    au.set_defaults(fn=cmd_audit)

    se = sub.add_parser("select", help="按约束检索并给出候选")
    se.add_argument("--req", required=True, help="需求描述文本，或 .yaml/.txt 文件路径")
    se.add_argument("--qty", type=int, help="需求数量（覆盖需求中的数量）")
    se.add_argument("--top", type=int, help="候选个数（默认 3）")
    se.add_argument("--no-retail", action="store_true", default=True)
    se.add_argument("--parse-only", action="store_true", help="只解析需求并打印，不检索（用于核对模型解析）")
    llm_flags(se)
    common(se)
    se.set_defaults(fn=cmd_select)

    rp = sub.add_parser("report", help="由运行记录生成 Markdown、JSON 和离线 HTML 报告")
    rp.add_argument("--run", help="运行目录（默认最近一次）")
    rp.add_argument("--out", help="报告输出目录（默认写入运行目录）")
    rp.add_argument("--verify", action="store_true", help="独立重算 + manifest 两步校验；不通过时退出码 1，无法校验时 2")
    rp.add_argument("--no-guard", action="store_true", help="A/B 对照的 A 组：关闭解读的证据校验（不得用于正式报告）")
    rp.add_argument("--replay", help="回放该目录 llm/ 里记录的模型调用（不访问模型）")
    llm_flags(rp)
    rp.set_defaults(fn=cmd_report)

    vf = sub.add_parser("verify", help="证据链两步校验：原始文件哈希 + 库存、取档与审计计价重算")
    vf.add_argument("--run", help="运行目录（默认最近一次）")
    vf.add_argument("--report", help="要校验的报告 JSON（默认运行目录里的 report.json）")
    vf.set_defaults(fn=cmd_verify)

    sub.add_parser("mcp", help="通过标准输入输出提供只读 MCP 工具").set_defaults(fn=cmd_mcp)
    return p


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    args = build_parser().parse_args(argv)
    args.argv = argv
    try:
        return args.fn(args)
    except CommandError as e:
        print(e, file=sys.stderr)
        return e.code
    except ReadOnlyViolation as e:
        print("只读契约拦截：%s" % e, file=sys.stderr)
        return EXIT_INTERNAL
    except KeyboardInterrupt:
        return 130
    except Exception:   # 未预期的异常：Python 默认退出码 1 会和 FAIL 混淆，统一成 70
        import traceback
        traceback.print_exc()
        print("工具内部错误（退出码 70，不是裁决）", file=sys.stderr)
        return EXIT_INTERNAL


if __name__ == "__main__":
    sys.exit(main())
