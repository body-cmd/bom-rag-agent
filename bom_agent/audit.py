"""audit：BOM 可贴性审计的 Agent 循环。

循环（每个唯一 C 码一轮）：
  检索  快照元数据 → 实时装配库存（3b）→ 实时零售库存（3a，仅参考）
  检查  规则库 line 级规则 → finding（带规则编号与证据编号）
  决策  缺货/库存不足/未找到 → 检索替代件（快照候选 → 实时核实 → 参数比对 → 带引用排序）
        可选：扩展库行 → 检索免替代费的候选
最后汇总：分档价格、小计、替代费、风险清单。每一步写入 trace.jsonl。
"""
import csv
import os
from decimal import Decimal

from . import lceda_cli
from .alts import find_alternatives
from .bomparse import parse_bom
from .cplcheck import check_cpl
from .cplparse import designators, parse_cpl
from .eprj3 import parse_eprj3
from .checks import check_line, F, EOL_RE
from .pricing import FEE_NOTE, compute_fee, pick_tier, subtotal, tier_text
from .trace import sha256_file
from .verdict import FAIL, PASS, UNMEASURED, outcome as O, line_state, summarize
from .util import fmt_ts, ts_from_epoch

LIFECYCLE = "无来源，未核实"


class Ctx:
    def __init__(self, rules, trace, live, snap, boards=1, no_alt=False, alt_extended=False,
                 fx=None, command=None, rules_on=True):
        self.rules, self.trace, self.live, self.snap = rules, trace, live, snap
        self.boards = boards
        self.no_alt = no_alt
        self.alt_extended = alt_extended
        self.fx = fx
        self.rules_on = rules_on     # False = A/B 对照的 A 组：只检查库存
        self.command = command or []
        self._degr = []
        self._fails = {"3b": [], "3a": []}

    def degrade(self, text):
        if text not in self._degr:
            self._degr.append(text)

    def fail(self, route, code, err):
        self._fails[route].append((code, err))

    @property
    def degradations(self):
        """降级记录：按路由合并同类失败，避免逐条刷屏。"""
        out = list(self._degr)
        names = {"3b": "路 3b 装配库存（jlcpcb.com）", "3a": "路 3a 零售库存（wmsc.lcsc.com）"}
        effect = {"3b": "这些料号的可贴性、库存、价格一律「未核实」，不用快照数值代替。",
                  "3a": "零售库存仅作参考，不影响可贴性判断。"}
        for r, lst in self._fails.items():
            if not lst:
                continue
            real = [(c, e) for c, e in lst if not str(e).startswith("熔断")]
            skipped = len(lst) - len(real)
            first = real[0][1] if real else lst[0][1]
            out.append("%s：%d 个料号查询失败（%s%s）；首个错误：%s。%s%s" % (
                names[r], len(lst), "、".join(c for c, _ in lst[:6]), "…" if len(lst) > 6 else "", first,
                ("其中 %d 个因熔断（连续失败 3 次后不再请求）被跳过。" % skipped) if skipped else "", effect[r]))
        return out


def _need(ctx, qty):
    return qty * ctx.boards


def _project_input(ctx, path, started, verify_cli):
    parsed = parse_eprj3(os.path.abspath(path))
    sources = {}
    for source, digest in parsed["source_hashes"].items():
        sources[source] = ctx.trace.add_evidence("eprj3_source", "工程源文件 %s" % source, started,
                                                 summary={"sha256": digest}, raw_file=source)
    checks = []
    if verify_cli:
        for sheet in parsed["source_files"]:
            check = lceda_cli.validate_format(sheet)
            checks.append(dict(check, source_file=sheet))
            ctx.trace.event("ingest", "lceda.format.validate", {"file": sheet}, check, [sources[sheet]])
            if check["state"] == UNMEASURED:
                ctx.degrade("原理图格式校验 UNMEASURED：%s" % check["detail"])

    bom = os.path.join(ctx.trace.out_dir, "extracted_bom.csv")
    with open(bom, "w", encoding="utf-8-sig", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(["Designator", "Comment", "Footprint", "LCSC Part #", "Quantity", "来源", "行号", "状态", "原因"])
        for r in parsed["rows"]:
            writer.writerow([",".join(r["designators"]), r["model"], r["footprint"], r["ccode"], r["qty"],
                             r["source_file"], r["line_no"], r["status"], r["reason"]])
    parsed["cli_checks"] = checks
    return parsed, sources, bom


def run_audit(ctx, bom_path, *, project=False, verify_cli=False, cpl_path=None):
    tr = ctx.trace
    started = fmt_ts()
    if project:
        parsed, sources, bom_path = _project_input(ctx, bom_path, started, verify_cli)
        evidence = list(sources.values())
    else:
        parsed = parse_bom(bom_path)
        ev_in = tr.add_evidence("user_input", "用户 BOM 文件 %s" % os.path.basename(bom_path), started,
                                summary={"sha256": sha256_file(bom_path), "encoding": parsed["encoding"]},
                                raw_file=os.path.abspath(bom_path))
        evidence = [ev_in]
    tr.event("plan", "agent.plan", {"bom": bom_path, "boards": ctx.boards},
             {"steps": ["解析清洗 BOM", "逐 C 码：检索(快照+3b+3a)", "约束检查(规则库)",
                        "缺货/库存不足 → 替代件检索与带引用排序", "汇总价格/替代费/风险"]}, evidence)
    rows = parsed["rows"]
    tr.event("ingest", "bom.parse", {"file": bom_path},
             {"rows": len(rows), "skipped": len(parsed["skipped"]),
              "invalid": sum(1 for r in rows if r["status"] == "invalid"),
              "header_map": parsed["header_map"]}, evidence)

    cpl_summary, cpl_checks = None, []
    if cpl_path is not None:
        cpl = parse_cpl(cpl_path)
        ev_cpl = tr.add_evidence("cpl_source", "贴片坐标文件 %s" % os.path.basename(cpl["path"]), started,
                                 summary={"sha256": cpl["sha256"], "encoding": cpl["encoding"]}, raw_file=cpl["path"])
        if ctx.rules_on:
            excluded = {d for s in parsed["skipped"] if s["reason"] == "Add into BOM 已关闭"
                        for d in designators(s["designator"])}
            cpl_summary, cpl_checks = check_cpl(rows, cpl, excluded, evidence + [ev_cpl])
            tr.event("check", "cpl.compare", {"file": cpl["path"]}, cpl_summary, evidence + [ev_cpl])
        else:
            ctx.degrade("--no-rules 对照模式已登记 CPL 文件，未执行位号核对。")

    # 累计需求量（同一 C 码）
    need_by_code = {}
    for r in rows:
        if r["ccode"] and r["qty"]:
            need_by_code[r["ccode"]] = need_by_code.get(r["ccode"], 0) + _need(ctx, r["qty"])

    # ---- 按唯一 C 码做检索 ----
    per_code = {}
    subset_missing = []
    for code in need_by_code:
        snap_row = ctx.snap.get(code) if ctx.snap else None
        if ctx.snap is not None and ctx.snap.is_subset and snap_row is None:
            subset_missing.append(code)
        asm = ctx.live.assembly(code)
        retail = ctx.live.retail(code) if (asm["ok"] or ctx.live.enable_live) else None
        per_code[code] = {"snap": snap_row, "asm": asm, "retail": retail}
        if not asm["ok"]:
            ctx.fail("3b", code, asm["error"])
        if retail and not retail["ok"] and not retail.get("skipped"):
            ctx.fail("3a", code, retail["error"])

    if subset_missing:
        ctx.degrade("精简快照子集没有包含这些料号：%s。它们的快照元数据（THT 标志、快照与实时的一致性比对）未核实；"
                    "价格和库存本来就取自实时记录，不受影响。" % "、".join(subset_missing))
    # ---- 逐行检查 ----
    lines, alt_done = [], {}
    for r in rows:
        rec = {"line_no": r["line_no"], "raw": r["raw"], "designators": r["designators"],
               "model": r["model"], "footprint": r["footprint"], "ccode": r["ccode"],
               "qty_per_board": r["qty"], "qty_total": (_need(ctx, r["qty"]) if r["qty"] else None),
               "clean_notes": r["notes"], "parse_status": r["status"], "lifecycle": LIFECYCLE,
               "verdict": None, "findings": [], "outcomes": [], "tri_state": None,
               "library_declared": r.get("library") or None, "note": r.get("note") or None,
               "library_type": None, "preferred": None,
               "asm": None, "retail": None, "unit_price": None, "tier_range": None,
               "subtotal": None, "alternatives": None, "suggestion": None, "counted": False}
        if project:
            rec["source_file"] = r["source_file"]
            rec["convert_to_pcb"] = r.get("convert_to_pcb")
            ev_in = sources[r["source_file"]]
        if r["status"] == "invalid":
            rec["verdict"] = "无法审计"
            rec["findings"].append(F("BOM-01", "risk", "该行无效：%s。已保留原始行，未参与计价。" % r["reason"], [ev_in]))
            if ctx.rules_on:
                rec["outcomes"].append(O("BOM-01", FAIL, "该行无效：%s" % r["reason"], evidence=[ev_in]))
            else:
                rec["outcomes"].append(O("STK-01", UNMEASURED, "该行无法解析，没有可查询库存的 C 码", evidence=[ev_in]))
            rec["tri_state"] = line_state(rec["outcomes"])
            lines.append(rec)
            tr.event("check", "audit.line", {"line": r["line_no"]}, {"verdict": rec["verdict"]}, [ev_in])
            continue
        if not r["ccode"]:
            rec["verdict"] = "无法审计"
            rec["findings"].append(F("BOM-05", "risk", "没有可用 C 码，未参与计价与库存判断。", [ev_in]))
            if ctx.rules_on:
                rec["outcomes"].append(O("BOM-05", UNMEASURED, "没有可用 C 码（%s），库存、价格、库类型都无法判定" %
                                         (r["reason"] or "C 码缺失或格式不合法"), evidence=[ev_in]))
                if r.get("note") and EOL_RE.search(r["note"]):
                    rec["outcomes"].append(O("LCY-01", UNMEASURED, "BOM 备注 %r 声称停产/不推荐新设计，无生命周期数据源" % r["note"]))
            else:
                rec["outcomes"].append(O("STK-01", UNMEASURED, "没有可用 C 码，库存无法查询", evidence=[ev_in]))
            if ctx.snap and r["model"]:
                hits = ctx.snap.find_by_model(r["model"], limit=5)
                if hits:
                    rec["suggestion"] = [{"code": h["code"], "model": h["model"], "brand": h["brand"],
                                          "package": h["package"], "library_type": h["library_type"],
                                          "evidence": h["evidence"]} for h in hits]
                    rec["findings"].append(F(
                        "BOM-05", "info",
                        "快照按型号 %r 精确命中 %d 个 C 码（%s），仅作线索，未自动采用，请人工确认品牌与封装。" %
                        (r["model"], len(hits), ", ".join(h["code"] for h in hits)),
                        [hits[0]["evidence"]]))
                else:
                    rec["findings"].append(F("BOM-05", "info", "快照中按型号 %r 精确匹配无结果。" % r["model"], []))
            rec["tri_state"] = line_state(rec["outcomes"])
            lines.append(rec)
            tr.event("check", "audit.line", {"line": r["line_no"]}, {"verdict": rec["verdict"]}, [ev_in])
            continue

        code = r["ccode"]
        info = per_code[code]
        need_total = need_by_code[code]
        verdict, fs, extra = check_line(ctx.rules, r, info["asm"], info["retail"], info["snap"],
                                        need_total, rec["qty_total"], ctx.boards, rules_on=ctx.rules_on)
        rec["outcomes"] = list(extra["outcomes"])
        if ctx.snap is not None and ctx.snap.is_subset and info["snap"] is None:
            fs.append(F("SNP-01", "info", "精简快照子集中没有该料号，快照元数据（THT 标志、与实时的一致性比对）未核实。", []))
        rec["verdict"], rec["findings"] = verdict, fs
        asm = info["asm"]
        rec["asm"] = {k: asm[k] for k in ("ok", "found", "error", "stock", "presale", "library_type",
                                            "preferred", "model", "brand", "package", "query_time",
                                            "evidence", "least_patch", "loss", "url", "replayed")}
        rec["asm"]["prices"] = [[s, e, str(p)] for s, e, p in asm["prices"]]
        rt = info["retail"]
        if rt:
            rec["retail"] = {k: rt[k] for k in ("ok", "found", "error", "stock", "query_time", "evidence",
                                                 "replayed", "datasheet")}
        if info["snap"]:
            s = info["snap"]
            rec["snapshot"] = {"code": s["code"], "fetched_at": fmt_ts(ts_from_epoch(s["fetched_at"])),
                               "library_type": s["library_type"], "stock": s["stock"], "price": s["price"],
                               "package": s["package"], "evidence": s["evidence"],
                               "note": "快照库存/价格仅供参考，不参与计价"}
        if asm["ok"] and asm["found"]:
            rec["library_type"], rec["preferred"] = asm["library_type"], asm["preferred"]
            tp = pick_tier(asm["prices"], need_total)
            if tp:
                rec["unit_price"] = tp[2]
                rec["tier_range"] = "%d-%s" % (tp[0], "∞" if tp[1] == -1 else tp[1])
                rec["subtotal"] = subtotal(rec["qty_total"], tp[2])
                rec["findings"].append(F(
                    "PRC-01", "info",
                    "价格档位按该 C 码累计需求 %d 取档 %s，单价 %s（USD，币种未获官方明文确认）。" %
                    (need_total, rec["tier_range"], tp[2]), [asm["evidence"]]))
                if ctx.rules_on:
                    rec["outcomes"].append(O("PRC-01", PASS, "价格档 %s 单价 %s（USD，币种未获官方明文确认）" % (rec["tier_range"], tp[2]),
                                             evidence=[asm["evidence"]]))
            else:
                rec["findings"].append(F("PRC-01", "warn", "接口没有返回价格档，价格未核实。", [asm["evidence"]]))
                if ctx.rules_on:
                    rec["outcomes"].append(O("PRC-01", UNMEASURED, "接口没有返回价格档（或需求量不在任何档内），价格无法判定",
                                             evidence=[asm["evidence"]]))
        rec["tri_state"] = line_state(rec["outcomes"])
        tr.event("check", "audit.line", {"line": r["line_no"], "code": code},
                 {"verdict": verdict, "findings": [f["rule"] for f in fs]},
                 [e for f in fs for e in f["evidence"]])

        # ---- 决策：替代件 ----
        want = None
        if not ctx.no_alt:
            if verdict in ("缺货", "库存不足", "未找到"):
                want = "shortage"
            elif (ctx.alt_extended and asm["ok"] and asm["found"] and asm["library_type"] == "expand"
                  and not asm["preferred"]):
                want = "fee"
        if want:
            key = (code, want)
            if key not in alt_done:
                alt_done[key] = find_alternatives(ctx, code, info["snap"], asm, need_total, want)
            rec["alternatives"] = alt_done[key]
        lines.append(rec)

    # ---- 汇总 ----
    fee_rule = ctx.rules.params("FEE-01")
    # 只有「可贴」的行计入合计与替代费；缺货/库存不足/未找到的行仍显示价格但不计入
    for l in lines:
        l["counted"] = (l["verdict"] == "可贴")
    fee_items = [{"ccode": l["ccode"], "library_type": l["library_type"], "preferred": l["preferred"]}
                 for l in lines if l["library_type"] and l["counted"]]
    fee = compute_fee(fee_items, fee_rule.get("per_extended", 20), fee_rule.get("preferred_exempt", True))
    fee["rule"] = "FEE-01"
    fee["note"] = FEE_NOTE
    materials = sum((l["subtotal"] for l in lines if l["subtotal"] is not None and l["counted"]), Decimal(0))
    priced = sum(1 for l in lines if l["subtotal"] is not None and l["counted"])
    risks = []
    for l in lines:
        for f in l["findings"]:
            if f["severity"] in ("risk", "block", "warn"):
                risks.append({"line_no": l["line_no"], "designators": l["designators"], "ccode": l["ccode"],
                              "verdict": l["verdict"], **f})
    sev_order = {"block": 0, "risk": 1, "warn": 2}
    risks.sort(key=lambda x: (sev_order.get(x["severity"], 9), x["line_no"]))
    all_outs = []
    for l in lines:
        for o in l["outcomes"]:
            all_outs.append(dict(o, line_no=l["line_no"], ccode=l["ccode"], designators=l["designators"]))
    if ctx.rules_on:
        all_outs.append(O("LCY-01", UNMEASURED, "生命周期（在产/停产）没有数据源（Nexar 未接入），整份 BOM 永久未核实；"
                          "不计入退出码，否则所有运行的退出码都会固定为 2", permanent=True, line_no=None, ccode=None, designators=[]))
    all_outs.extend(cpl_checks)
    result = {
        "kind": "audit", "started_at": started, "finished_at": fmt_ts(),
        "inputs": {"bom": os.path.abspath(bom_path), "sha256": sha256_file(bom_path), "boards": ctx.boards},
        "parse": {"encoding": parsed["encoding"], "delimiter": parsed["delimiter"],
                  "header_line": parsed["header_line"], "header_map": parsed["header_map"],
                  "data_rows": len(rows), "invalid_rows": sum(1 for r in rows if r["status"] == "invalid"),
                  "skipped": parsed["skipped"]},
        "lines": [_ser(l) for l in lines],
        "totals": {
            "materials_usd_presumed": str(materials), "priced_lines": priced, "total_lines": len(lines),
            "materials_note": "USD（3b 接口无币种字段，币种未获官方明文确认）；只计入「可贴」且有已核实价格的行；缺货/库存不足/未找到/无法审计的行不计入",
            "fee": fee,
            "fx_cny_per_usd_user_supplied": str(ctx.fx) if ctx.fx else None,
            "combined_cny_user_fx": (str((materials * ctx.fx + Decimal(fee["total_cny"])).quantize(Decimal("0.01")))
                                     if ctx.fx else None),
        },
        "risks": risks,
        "verdict_counts": _count([l["verdict"] for l in lines]),
        "outcomes": all_outs, "verdict": summarize(all_outs),
        "mode": {"rules_on": ctx.rules_on},
    }
    if cpl_path is not None:
        result["inputs"]["cpl"] = cpl["path"]
    if cpl_summary is not None:
        result["cpl"] = cpl_summary
    if project:
        result["inputs"].update(project=parsed["path"], source_kind=parsed["source_kind"],
                                source_files=parsed["source_files"], entry_files=parsed["entry_files"])
        result["parse"]["cli_checks"] = parsed["cli_checks"]
    tr.event("summarize", "audit.summary", {"lines": len(lines)},
             {"verdicts": result["verdict_counts"], "materials": str(materials),
              "fee_total_cny": fee["total_cny"], "risks": len(risks)}, [])
    return result


def _count(vs):
    out = {}
    for v in vs:
        out[v] = out.get(v, 0) + 1
    return out


def _ser(l):
    d = dict(l)
    for k in ("unit_price", "subtotal"):
        if d.get(k) is not None:
            d[k] = str(d[k])
    alt = d.get("alternatives")
    if alt:
        alt = dict(alt)
        cs = []
        for c in alt["candidates"]:
            c = dict(c)
            if c.get("unit_price") is not None:
                c["unit_price"] = str(c["unit_price"])
            cs.append(c)
        alt["candidates"] = cs
        d["alternatives"] = alt
    return d
