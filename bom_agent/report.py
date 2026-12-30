"""report：由 run.json 生成 Markdown、JSON 和离线 HTML 报告；verify：独立重算价格、小计、替代费。"""
import json
import os
from decimal import Decimal

from .cplcheck import cpl_summary
from .html_report import render_html
from .pricing import FEE_NOTE, compute_fee, pick_tier, tier_text
from .util import fmt_ts, VERSION

POOL_NOTE = ("`wmsc.lcsc.com`（3a）返回 **LCSC 零售库存**；`jlcpcb.com` SMT 接口（3b）返回 **JLCPCB 装配库存**。"
             "SMT 可贴性只用装配库存，两个库存池不混用；零售库存仅作参考。")
LIMITS = [
    "生命周期（在产/停产）：无来源，未核实。Nexar 未接入，不由模型推断。",
    "海外站 jlcpcb.com 路 3b 的 JSON 无币种字段，物料价按 USD 列示，币种未获官方明文确认；替代费为人民币；两者不换算（除非用户用 --fx 提供汇率）。",
    "路 3 的两个接口都是非官方、无文档的公开接口，可能随时变更或加风控；失败时已降级并在报告中写明。",
    "快照只用于检索，库存与价格不取自快照；快照逐条记录的抓取时间不同，见各行说明。",
    "替代件只分「建议验证 / 需人工复核」两档，不是可直接替换的结论：属性表不含引脚排列、热设计、外围要求、认证。",
    "官方 Open API 未接入（无凭证；MVP 不构造签名请求）。",
    FEE_NOTE,
    "本工具只读：不登录、不下单、不访问购物车和账号接口。",
    "大模型只做两件事：把自然语言需求解析成约束（要通过原文落地校验，冲突时以从原文按规则抽取的值为准并标注冲突），"
    "以及写解读段（逐句核对：料号和数字必须出现在证据里，否则丢弃）。模型不可用时降级为纯规则模式，报告会写明。",
]


def _esc(s):
    return str(s).replace("|", "\\|").replace("\n", " ")


def _lib_label(l):
    if not l.get("library_type"):
        return "—"
    if l["library_type"] == "base":
        return "基础库"
    return "扩展库(优选)" if l.get("preferred") else "扩展库"


def build_report(run, evidence, ruleset, llm=None, manifest_dir=None, guard=True):
    """run: audit/select 结果 + meta；返回 report 字典（写入 report.json）。llm: LlmClient 或 None。"""
    limits = list(LIMITS)
    if run["meta"].get("snapshot_is_subset"):
        limits.append("本次运行使用精简快照子集（离线/回放模式）：候选检索只在子集内进行，子集外的料号按「未核实」处理，"
                      "没有回落到全量快照；子集的数据来源、抽取规则和规模见 fixtures/README.md。")
    rep = {"report_version": VERSION, "generated_at": fmt_ts(), "meta": run["meta"],
           "data_sources": run["data_sources"], "degradations": run["degradations"],
           "limits": limits, "result": run["result"], "evidence": evidence}
    rep["fee_params"] = ruleset.params("FEE-01")
    r = run["result"]
    cited = set()
    if r["kind"] == "audit":
        rows = []
        for l in r["lines"]:
            a = l.get("asm") or {}
            rt = l.get("retail") or {}
            src = []
            if a.get("evidence"):
                src.append("3b %s @ %s%s" % (a["evidence"], a.get("query_time"), "（回放）" if a.get("replayed") else ""))
            if rt.get("evidence"):
                src.append("3a %s @ %s" % (rt["evidence"], rt.get("query_time")))
            rows.append({
                "line_no": l["line_no"], "designator": ",".join(l["designators"]), "model": l["model"],
                "ccode": l["ccode"], "library": _lib_label(l),
                "assembly_stock": a.get("stock") if a.get("ok") and a.get("found") else None,
                "retail_stock": rt.get("stock") if rt.get("ok") and rt.get("found") else None,
                "tiers": tier_text([(s, e, Decimal(p)) for s, e, p in a.get("prices", [])]) if a.get("prices") else None,
                "tier_used": l.get("tier_range"), "qty_total": l["qty_total"], "unit_price": l["unit_price"],
                "subtotal": l["subtotal"], "counted": l.get("counted"), "price_unit": "USD（币种未获官方明文确认）",
                "source": "；".join(src) if src else "无（实时源不可用或无 C 码）",
                "verdict": l["verdict"], "tri_state": l.get("tri_state"),
                "rule_states": sorted({"%s:%s" % (o["rule_id"], o["state"]) for o in l.get("outcomes", []) if o["gating"]}),
                "lifecycle": l["lifecycle"],
            })
            for f in l["findings"]:
                cited.add(f["rule"])
        cited.update(o["rule_id"] for o in r.get("outcomes", []) if o["rule_id"].startswith("CPL-"))
        rep["rows"] = rows
        rep["verification"] = verify(rep)
    else:
        for c in r["candidates"]:
            for k in c["constraints"]:
                cited.add(k["rule"])
        cited.update(["RNK-01", "FEE-01", "PRC-01", "PRC-02", "STK-02", "LCY-01", "SNP-01"])
        rep["verification"] = verify_select(rep)
    # 证据链校验（manifest）：哈希 + 数值两步；没有清单则 UNMEASURED
    from .manifest import verify_run
    mv = verify_run(manifest_dir, rep) if manifest_dir else {"state": "UNMEASURED", "reason": "未提供运行目录，无法定位 manifest.json",
                                                              "step1": None, "step2": None}
    rep["manifest_verify"] = _compact_mv(mv)
    rep["verdict"] = r.get("verdict")
    cited.update(["LCY-01", "SNP-01", "STK-05", "PRC-02", "FEE-01"])
    rep["rules_cited"] = [ruleset.cite(x) for x in sorted(cited) if x in ruleset.by_id]
    # ---- 大模型解读（只引用证据；失败则降级）----
    from .commentary import make_commentary
    from .llm import load_calls
    rep["commentary"] = make_commentary(rep, llm, guard=guard)
    rep["llm_calls"] = load_calls(llm.run_dir) if llm is not None else []
    rep["requirement_parse"] = run["result"].get("requirement_parse")
    return rep


def _compact_mv(mv):
    """报告里只保留汇总与未通过项，完整逐项结果由 `bom-agent verify` 现算。"""
    out = {"state": mv["state"], "reason": mv.get("reason")}
    for k in ("step1", "step2"):
        st = mv.get(k)
        out[k] = None if st is None else {"total": st["total"], "failed": st["failed"],
                                          "failures": [c for c in st["checks"] if not c["pass"]][:20]}
    return out


# ---------------------------------------------------------------- verify
def _load_raw_item(ev):
    p = ev.get("raw_file")
    if not p or not os.path.exists(p):
        return None, "raw 文件不存在: %s" % p
    with open(p, encoding="utf-8") as f:
        rec = json.load(f)
    body = rec.get("body") or {}
    code = ev.get("code")
    lst = (((body.get("data") or {}).get("componentPageInfo") or {}).get("list")) or []
    item = next((x for x in lst if x.get("componentCode") == code), None)
    return item, None


def verify(rep):
    """独立重算：从 raw 响应重新取库类型/价格档，重算小计、合计、替代费，与报告逐项比对。"""
    res = rep["result"]
    ev = rep["evidence"]
    checks = []

    def add(name, ok, detail=""):
        checks.append({"name": name, "pass": bool(ok), "detail": detail})

    need = {}
    for l in res["lines"]:
        if l["ccode"] and l["qty_total"]:
            need[l["ccode"]] = need.get(l["ccode"], 0) + l["qty_total"]
    total = Decimal(0)
    fee_items = []
    for l in res["lines"]:
        if not l["ccode"] or not (l.get("asm") or {}).get("ok") or not l["asm"].get("found"):
            continue
        e = ev.get(l["asm"]["evidence"])
        item, err = _load_raw_item(e) if e else (None, "证据缺失")
        add("L%s 证据与 raw 可读" % l["line_no"], item is not None, err or "")
        if item is None:
            continue
        prices = [(int(p["startNumber"]), int(p["endNumber"]), Decimal(str(p["productPrice"])))
                  for p in item.get("componentPrices") or []]
        tp = pick_tier(prices, need[l["ccode"]])
        want_unit = tp[2] if tp else None
        got_unit = Decimal(l["unit_price"]) if l.get("unit_price") is not None else None
        add("L%s 单价取档" % l["line_no"], want_unit == got_unit, "重算 %s，报告 %s" % (want_unit, got_unit))
        want_sub = Decimal(l["qty_total"]) * want_unit if want_unit is not None else None
        got_sub = Decimal(l["subtotal"]) if l.get("subtotal") is not None else None
        add("L%s 小计 = 数量 × 单价" % l["line_no"], want_sub == got_sub, "重算 %s，报告 %s" % (want_sub, got_sub))
        if l["verdict"] == "可贴":
            if got_sub is not None:
                total += got_sub
            fee_items.append({"ccode": l["ccode"], "library_type": item.get("componentLibraryType"),
                              "preferred": bool(item.get("preferredComponentFlag"))})
    add("物料合计 = 「可贴」行小计之和", total == Decimal(res["totals"]["materials_usd_presumed"]),
        "重算 %s，报告 %s" % (total, res["totals"]["materials_usd_presumed"]))
    f = res["totals"]["fee"]
    re_fee = compute_fee(fee_items, f["unit_cny"], f["preferred_exempt"])
    add("替代费：计费料号清单一致", re_fee["charged_codes"] == f["charged_codes"],
        "重算 %s，报告 %s" % (re_fee["charged_codes"], f["charged_codes"]))
    add("替代费：总额 = 种类数 × 单价", Decimal(re_fee["total_cny"]) == Decimal(f["total_cny"]),
        "重算 %s×%s=%s，报告 %s" % (re_fee["charged_count"], f["unit_cny"], re_fee["total_cny"], f["total_cny"]))
    for l in res["lines"]:
        a = l.get("asm") or {}
        if a.get("ok") and a.get("found"):
            ok = bool(a.get("evidence") and a.get("query_time") and ev.get(a["evidence"], {}).get("source"))
            add("L%s 数据带 source+查询时间" % l["line_no"], ok, "")
    lc = all(l["lifecycle"] == "无来源，未核实" for l in res["lines"])
    add("生命周期一律为「无来源，未核实」", lc, "")
    return {"checks": checks, "passed": sum(1 for c in checks if c["pass"]),
            "failed": sum(1 for c in checks if not c["pass"]), "total": len(checks),
            "fee_recompute": {"reported": f["total_cny"], "recomputed": re_fee["total_cny"],
                              "match": re_fee["total_cny"] == f["total_cny"]}}


def verify_select(rep):
    """独立重算 select 候选：从 raw 取库类型/优选/价格档，重算替代费与物料小计。"""
    res, ev = rep["result"], rep["evidence"]
    qty = res["requirement"]["qty"]
    fee_cfg = None
    checks = []

    def add(name, ok, detail=""):
        checks.append({"name": name, "pass": bool(ok), "detail": detail})

    from decimal import Decimal as D
    import re as _re
    fee_cfg = rep.get("fee_params") or {"per_extended": 20, "preferred_exempt": True}
    want_fees = []
    skipped = []
    for c in res["candidates"]:
        if not c.get("live_verified"):
            skipped.append(c["code"])
            continue
        e = ev.get(c["evidence"]["live"])
        item, err = _load_raw_item(e) if e else (None, "证据缺失")
        add("%s 证据与 raw 可读" % c["code"], item is not None, err or "")
        if item is None:
            continue
        lib, pref = item.get("componentLibraryType"), bool(item.get("preferredComponentFlag"))
        want_fee = D(0) if (lib == "base" or (pref and fee_cfg["preferred_exempt"])) else D(str(fee_cfg["per_extended"]))
        want_fees.append(str(want_fee))
        add("%s 替代费重算" % c["code"], want_fee == D(c["fee_cny"]), "重算 %s，报告 %s" % (want_fee, c["fee_cny"]))
        prices = [(int(p["startNumber"]), int(p["endNumber"]), D(str(p["productPrice"])))
                  for p in item.get("componentPrices") or []]
        tp = pick_tier(prices, int(qty))
        want_total = tp[2] * int(qty) if tp else None
        got_total = D(c["total_materials"]) if c.get("total_materials") is not None else None
        add("%s 物料小计重算" % c["code"], want_total == got_total, "重算 %s，报告 %s" % (want_total, got_total))
        add("%s 库存证据一致" % c["code"], int(item.get("stockCount") or 0) == c["stock"],
            "raw %s，报告 %s" % (item.get("stockCount"), c["stock"]))
    fee_checks = [x for x in checks if "替代费" in x["name"]]
    return {"checks": checks, "passed": sum(1 for x in checks if x["pass"]), "skipped_not_live": skipped,
            "failed": sum(1 for x in checks if not x["pass"]), "total": len(checks),
            "fee_recompute": {"reported": ",".join(c["fee_cny"] for c in res["candidates"] if c.get("live_verified")),
                              "recomputed": ",".join(want_fees),
                              "match": all(x["pass"] for x in fee_checks)}}


# ---------------------------------------------------------------- markdown
def render_md(rep):
    r = rep["result"]
    out = []
    w = out.append
    meta = rep["meta"]
    w("# BOM 选型 RAG Agent 报告（%s）" % ("可贴性审计" if r["kind"] == "audit" else "器件选型"))
    w("")
    w("#嘉立创EDA AI生态热身赛")
    w("")
    w("- 生成时间：%s" % rep["generated_at"])
    w("- 命令：`%s`" % meta["command"])
    w("- 工具版本：%s；运行目录：`%s`" % (VERSION, meta["run_dir"]))
    w("- 追溯：`trace.jsonl`（每一步检索/检查/决策）、`raw/`（实时接口原始响应，已清除带签名链接）")
    w("")
    w("## 1. 数据源状态")
    w("")
    w("| 数据源 | 状态 | 说明 |")
    w("|---|---|---|")
    for k, v in rep["data_sources"].items():
        w("| %s | %s | %s |" % (_esc(v["label"]), _esc(v["status"]), _esc(v["detail"])))
    w("")
    w("> " + POOL_NOTE)
    w("")
    if rep["degradations"]:
        w("**降级记录：**")
        w("")
        for d in rep["degradations"]:
            w("- " + _esc(d))
        w("")
    else:
        w("本次运行没有发生降级。")
        w("")
    _md_verdict(rep, out)
    if r["kind"] == "audit":
        _md_audit(rep, out)
    else:
        _md_select(rep, out)
    _md_llm(rep, out)
    w("## 附：引用的规则")
    w("")
    w("| 规则 | 标题 | 来源类型 | 来源 | 官方原文摘录（逐字，与 rules/excerpts 对账） |")
    w("|---|---|---|---|---|")
    for c in rep["rules_cited"]:
        w("| %s | %s | %s | %s | %s |" % (c["rule"], _esc(c["title"]), c["source_kind"],
                                          _esc("%s（%s）" % (c["source_title"], c["source_url"])),
                                          _esc(c.get("citation") or "—")))
    w("")
    w("## 附：已知限制与未核实项")
    w("")
    for x in rep["limits"]:
        w("- " + x)
    w("")
    w("## 附：证据索引（节选，完整见 report.json 的 evidence 字段）")
    w("")
    w("| 编号 | 类型 | 来源 | 查询时间 | 成功 |")
    w("|---|---|---|---|---|")
    shown = [e for e in rep["evidence"].values()
             if e["kind"] in ("live_assembly", "live_retail", "user_input", "eprj3_source", "cpl_source")]
    for e in shown[:80]:
        w("| %s | %s | %s | %s | %s |" % (e["id"], e["kind"], _esc(e["source"]), e["query_time"],
                                           "是" if e["ok"] else "否"))
    if len(shown) > 80:
        w("| … | | 另有 %d 条见 JSON | | |" % (len(shown) - 80))
    w("")
    return "\n".join(out)


def _md_verdict(rep, out):
    """三态裁决：每个检查项都有 rule_id 与 PASS/FAIL/UNMEASURED；退出码与总裁决绑定。"""
    w = out.append
    v = rep.get("verdict")
    if not v:
        return
    r = rep["result"]
    w("## 三态裁决（rule_id + PASS / FAIL / UNMEASURED）")
    w("")
    w("- **总裁决：%s（退出码 %d）**。规则：%s" % (v["state"], v["exit_code"], v["gating_rule"]))
    cg = v["counts_gating"]
    ca = v["counts_all"]
    w("- 门控项：PASS %d，FAIL %d，UNMEASURED %d；全部检查项（含非门控与永久未核实）：PASS %d，FAIL %d，UNMEASURED %d。" % (
        cg["PASS"], cg["FAIL"], cg["UNMEASURED"], ca["PASS"], ca["FAIL"], ca["UNMEASURED"]))
    mv = rep.get("manifest_verify")
    if mv:
        w("- 证据链校验（manifest 两步）：**%s**%s" % (mv["state"], "；" + mv["reason"] if mv.get("reason") else
                                                    "；哈希 %d 项未通过 %d，数值 %d 项未通过 %d" % (
                                                        mv["step1"]["total"], mv["step1"]["failed"],
                                                        mv["step2"]["total"] if mv.get("step2") else 0,
                                                        mv["step2"]["failed"] if mv.get("step2") else 0)))
    w("")
    w("| rule_id | PASS | FAIL | UNMEASURED |")
    w("|---|---|---|---|")
    for rid, c in v["by_rule"].items():
        w("| %s | %d | %d | %d |" % (rid, c["PASS"], c["FAIL"], c["UNMEASURED"]))
    w("")
    bad = [o for o in r.get("outcomes", []) if o["state"] != "PASS"]
    if bad:
        w("非 PASS 的检查项：")
        w("")
        w("| 位置 | rule_id | 状态 | 门控 | 说明 |")
        w("|---|---|---|---|---|")
        for o in bad:
            where = ("行 %s" % o["line_no"]) if o.get("line_no") else (o.get("code") or "整份")
            w("| %s | %s | **%s** | %s | %s |" % (where, o["rule_id"], o["state"],
                                              "永久未核实，不计退出码" if o["permanent"] else ("是" if o["gating"] else "否（咨询）"),
                                              _esc(o["text"])))
        w("")


def _md_llm(rep, out):
    w = out.append
    c = rep["commentary"]
    n = 7 if rep["result"]["kind"] == "audit" else 4
    w("## %d. 解读（大模型，仅引用证据）" % n)
    w("")
    if c["status"] in ("ok", "partial"):
        w("由 %s 生成；模型：%s；调用记录 %s。每段列出引用的事实编号和证据编号。" % (
            c["provider"], c["model"], "、".join(c["call_ids"])))
        w("程序已逐句核对：所有料号和数字都出现在事实清单（来自上方证据）里；含生命周期断言、「可直接替换」类断言、"
          "或与证据判定冲突的段落已丢弃。")
        w("")
        for p in c["paragraphs"]:
            w("**%s**" % _esc(p["title"] or "解读"))
            w("")
            w(p["text"])
            w("")
            w("（引用事实 %s；证据 %s）" % ("、".join(p["facts"]), "、".join(p["evidence"]) or "—"))
            w("")
        if c["dropped"]:
            w("已丢弃 %d 段（与证据冲突或含证据中不存在的内容）：" % len(c["dropped"]))
            for d in c["dropped"]:
                w("- 「%s」：%s" % (d["title"] or d["text_head"], d["reason"]))
            w("")
    elif c["status"] == "off":
        w("未启用模型解读（%s）。本报告的数字与结论全部来自规则与实时证据。" % c["reason"])
    else:
        w("**降级为纯规则报告：** %s。本报告的数字与结论全部来自规则与实时证据，没有模型解读段。" % (c["reason"] or "模型不可用"))
        if c["dropped"]:
            for d in c["dropped"]:
                w("- 已丢弃「%s」：%s" % (d["title"] or d["text_head"], d["reason"]))
        w("")
    calls = rep.get("llm_calls") or []
    if calls:
        w("### 大模型调用记录")
        w("")
        w("| 编号 | 用途 | 时间 | 厂商 / 通道 | 请求模型 → 返回模型 | 状态 | token | 输入摘要 | 输出摘要 |")
        w("|---|---|---|---|---|---|---|---|---|")
        for k in calls:
            w("| %s | %s | %s | %s | %s → %s | %s%s | %s | %s | %s |" % (
                k["call_id"], k["purpose"], k["time"], _esc(k["provider"]), k["model_requested"],
                k["model_returned"] or "—", k["status"], "（回放）" if k["replayed"] else "",
                k["tokens"]["total"] if k["tokens"]["total"] is not None else "—",
                _esc("%s…（%d 字，sha256 %s）" % (k["input_summary"]["user_head"][:60], k["input_summary"]["user_chars"],
                                                 k["input_summary"]["sha256"])),
                _esc(k["output_summary"][:80] + ("；错误：" + k["error"][:60] if k.get("error") else ""))))
        w("")
        w("完整请求/响应保存在运行目录的 `llm/`，调用摘要在 `llm_calls.jsonl`。")
        w("")


def _md_audit(rep, out):
    w = out.append
    r = rep["result"]
    p = r["parse"]
    w("## 2. 输入与清洗")
    w("")
    w("- BOM：`%s`（SHA256 %s…），板数 %d" % (r["inputs"]["bom"], r["inputs"]["sha256"][:16], r["inputs"]["boards"]))
    if "project" in r["inputs"]:
        w("- 工程 `%s`，原理图文件 %d 个，数据行 %d，无效行 %d，跳过图元 %d" % (
            r["inputs"]["project"], len(r["inputs"]["source_files"]), p["data_rows"], p["invalid_rows"], len(p["skipped"])))
        for c in p["cli_checks"]:
            w("- 可选格式校验（不参与裁决）%s，`%s`，%s" % (c["state"], c["source_file"], _esc(c["detail"])))
    else:
        w("- 编码 %s，分隔符 %r，表头行 %s，数据行 %d，无效行 %d，跳过空行 %d" % (
            p["encoding"], p["delimiter"], p["header_line"], p["data_rows"], p["invalid_rows"], len(p["skipped"])))
    w("")
    notes = [(l["line_no"], n) for l in r["lines"] for n in l["clean_notes"]]
    for s in p["skipped"]:
        prefix = "%s %s " % (s["source_file"], s["designator"]) if "source_file" in s else ""
        notes.append((s["line_no"], {"rule": "—", "text": prefix + s["reason"]}))
    if notes:
        w("| 原始行号 | 规则 | 清洗/解析说明 |")
        w("|---|---|---|")
        for ln, n in sorted(notes, key=lambda x: x[0]):
            w("| %s | %s | %s |" % (ln, n["rule"], _esc(n["text"])))
        w("")
    if r.get("cpl"):
        w("### BOM 与 CPL 位号核对")
        w("")
        for text in cpl_summary(r["cpl"]):
            w("- " + _esc(text))
        w("")
    w("## 3. 逐行审计")
    w("")
    w("| 行号 | designator | model | C-code | 基础/扩展 | 库存 | 分档价格（USD*，数量:单价） | 小计 | source + 查询时间 | 可贴性 | 三态 |")
    w("|---|---|---|---|---|---|---|---|---|---|---|")
    for row in rep["rows"]:
        if row["assembly_stock"] is not None:
            stock = "装配 %s" % format(row["assembly_stock"], ",")
            if row["retail_stock"] is not None:
                stock += "；零售 %s（参考）" % format(row["retail_stock"], ",")
        else:
            stock = "未核实"
        sub = "—"
        if row["subtotal"] is not None:
            sub = "%d × %s = %s%s" % (row["qty_total"], row["unit_price"], row["subtotal"],
                                      "" if row["counted"] else "（不可贴，未计入合计）")
        tiers = "—"
        if row["tiers"]:
            tiers = "%s（采用 %s）" % (row["tiers"], row["tier_used"])
        w("| %s | %s | %s | %s | %s | %s | %s | %s | %s | **%s** | %s |" % (
            row["line_no"], _esc(row["designator"] or "—"), _esc(row["model"] or "—"),
            row["ccode"] or "—", row["library"], _esc(stock), _esc(tiers), _esc(sub),
            _esc(row["source"]), row["verdict"], row.get("tri_state") or "—"))
    w("")
    w("*：3b 接口价格无币种字段，物料价按 USD 列示，币种未获官方明文确认。生命周期列：无来源，未核实（所有行）。")
    w("")
    t = r["totals"]
    f = t["fee"]
    w("## 4. 合计")
    w("")
    w("- **物料合计**：%s（USD，币种未获官方明文确认；只计入「可贴」且有已核实价格的 %d / %d 行）" % (t["materials_usd_presumed"], t["priced_lines"], t["total_lines"]))
    w("- **替代费**：%s 元 = %d 种计费扩展库料号 × %s 元（%s）" % (
        f["total_cny"], f["charged_count"], f["unit_cny"], "、".join(f["charged_codes"]) or "无"))
    if f["exempt_preferred_codes"]:
        w("  - 优选扩展库（官方 FAQ：经济型 PCBA 免上料费，按 LIB-02 排除）：%s；若也计费则为 %s 元" % (
            "、".join(f["exempt_preferred_codes"]), f["if_preferred_charged_total_cny"]))
    w("  - " + f["note"])
    if t["fx_cny_per_usd_user_supplied"]:
        w("- **折合人民币（用户提供汇率 %s CNY/USD）**：%s 元" % (t["fx_cny_per_usd_user_supplied"], t["combined_cny_user_fx"]))
    else:
        w("- 物料（USD*）与替代费（CNY）币种不同，未折算；需要折算请用 `--fx` 提供汇率。")
    w("- 可贴性统计：%s" % "，".join("%s %d" % (k, v) for k, v in r["verdict_counts"].items()))
    w("")
    w("### 风险清单")
    w("")
    if r["risks"]:
        w("| 严重度 | 行号 | 位号 | C-code | 规则 | 说明 | 证据 |")
        w("|---|---|---|---|---|---|---|")
        for x in r["risks"]:
            w("| %s | %s | %s | %s | %s | %s | %s |" % (
                x["severity"], x["line_no"], _esc(",".join(x["designators"]) or "—"), x["ccode"] or "—",
                x["rule"], _esc(x["text"]), ",".join(x["evidence"]) or "—"))
    else:
        w("无。")
    w("")
    w("## 5. 替代件")
    w("")
    any_alt = False
    for l in r["lines"]:
        alt = l.get("alternatives")
        if not alt:
            continue
        any_alt = True
        purpose = "原件缺货/库存不足/未找到" if alt["purpose"] == "shortage" else "原件为需计费扩展库，查找免替代费候选"
        w("### 行 %s（%s，%s）" % (l["line_no"], l["ccode"], purpose))
        w("")
        w("检索：快照候选 → 实时核实 %d 个 → 通过 %d 个。" % (alt["tried"], alt["accepted"]))
        w("")
        if alt["candidates"]:
            w("| 排名 | 档位 | C-code | 型号 | 品牌 | 封装 | 库 | 装配库存 | 单价(USD*) | source + 查询时间 |")
            w("|---|---|---|---|---|---|---|---|---|---|")
            for c in alt["candidates"]:
                w("| %d | **%s** | %s | %s | %s | %s | %s | %s | %s | 3b %s @ %s |" % (
                    c["rank"], c["tier"], c["code"], _esc(c["model"]), _esc(c["brand"]), _esc(c["package"]),
                    "基础库" if c["library_type"] == "base" else ("扩展库(优选)" if c["preferred"] else "扩展库"),
                    format(c["stock"], ","), c["unit_price"] or "未核实", c["evidence"]["live"], c["query_time"]))
            w("")
            for c in alt["candidates"]:
                w("- **%s %s**：" % (c["code"], c["tier"]) + "；".join(
                    "%s %s→%s（%s）" % (x["param"], x["original"] or "缺失", x["candidate"] or "缺失", x["note"]) for x in c["compare"]) + ("（该类目没有登记关键参数，只做了保守的逐项相同比对）" if alt["category"] is None else "") if c["compare"]
                  else "- **%s %s**：没有可比对的参数。" % (c["code"], c["tier"]))
            w("")
            w("> 注意：" + alt["candidates"][0]["caution"])
        else:
            w(alt["note"] or "无候选。")
        w("")
    if not any_alt:
        w("本次没有触发替代件检索（没有缺货/库存不足/未找到的行%s）。" % ("；--no-alt 已禁用" if rep["meta"].get("no_alt") else ""))
        w("")
    v = rep["verification"]
    w("## 6. 独立重算校验")
    w("")
    w("从 raw 响应重新取库类型与价格档，重算单价、小计、合计与替代费：通过 %d / %d 项。" % (v["passed"], v["total"]))
    w("替代费：报告 %s 元，重算 %s 元，%s。" % (v["fee_recompute"]["reported"], v["fee_recompute"]["recomputed"],
                                           "一致" if v["fee_recompute"]["match"] else "**不一致**"))
    bad = [c for c in v["checks"] if not c["pass"]]
    for c in bad:
        w("- 未通过：%s（%s）" % (c["name"], c["detail"]))
    w("")


def _md_select(rep, out):
    w = out.append
    r = rep["result"]
    req = r["requirement"]
    w("## 2. 需求")
    w("")
    w("- 原文：`%s`" % _esc(r["requirement_raw"].strip()[:200]))
    w("- 解析：" + "；".join("%s=%s" % (k, v) for k, v in req.items()
                            if v not in (None, "", "None") and k not in ("source",)))
    rp = rep.get("requirement_parse")
    if rp:
        w("- 解析方式：%s%s" % ("大模型 + 规则抽取合并" if rp["status"] == "llm+rules" else "纯规则抽取",
                              "（降级原因：%s）" % rp["degrade_reason"] if rp.get("degrade_reason") else ""))
        w("")
        w("| 字段 | 模型解析 | 规则抽取 | 采用 | 依据 |")
        w("|---|---|---|---|---|")
        for x in rp["rows"]:
            w("| %s | %s | %s | %s | %s |" % (x["field"], x["llm"] or "—", x["rules"] or "—", x["adopted"] or "—", _esc(x["basis"])))
        w("")
    rt = r["retrieval"]
    w("- 检索过程：快照预筛 %d 行 → 去重后 %d → 实时核实 %d 个 → 通过硬约束 %d 个，淘汰 %d 个" % (
        rt["snapshot_rows"], rt["pool_after_dedupe"], rt["live_verified"], rt["passed"], rt["rejected"]))
    w("")
    w("## 3. 候选（带引用排序，RNK-01）")
    w("")
    w("| 排名 | C-code | 型号 | 品牌 | 封装 | 基础/扩展 | 装配库存 | 单价档位(USD*) | 物料小计 | 替代费(CNY) | 生命周期 | source + 查询时间 |")
    w("|---|---|---|---|---|---|---|---|---|---|---|---|")
    for c in r["candidates"]:
        lib = "基础库" if c["library_type"] == "base" else ("扩展库(优选)" if c["preferred"] else "扩展库")
        stock = format(c["stock"], ",") if c["stock"] is not None else "未核实（快照 %s，不可信）" % c["snapshot_stock"]
        w("| %d | %s | %s | %s | %s | %s | %s（%s） | %s @ %s | %s | %s | %s | 3b %s @ %s；快照 %s |" % (
            c["rank"], c["code"], _esc(c["model"]), _esc(c["brand"]), _esc(c["package"]), lib, stock,
            c["stock_state"], c["unit_price"] or "未核实", c["tier_range"] or "—",
            c["total_materials"] or "未核实",
            ("%s" % c["fee_cny"]) if c["live_verified"] else "%s（按快照库类型，未核实）" % c["fee_cny"],
            c["lifecycle"], c["evidence"]["live"],
            c["query_time"], c["evidence"]["snapshot"] + "（快照日期 %s，仅检索）" % (
                rep["evidence"].get(c["evidence"]["snapshot"], {}).get("snapshot_date") or "未知")))
    w("")
    w("*：物料价按 USD 列示（币种未获官方明文确认）；替代费为 CNY（FEE-01：非优选扩展库 × %s 元，经济型口径）；两者不换算。" % rep["fee_params"]["per_extended"])
    w("")
    if r["shortfall"]:
        w("**注意：** " + r["shortfall"])
        w("")
    for c in r["candidates"]:
        w("### 候选 %d：%s %s（%s）" % (c["rank"], c["code"], _esc(c["model"]), _esc(c["brand"])))
        w("")
        w("封装 %s（%s）。属性来源与证据见下表。" % (c["package"], "与需求一致" if c["package_relation"] == "exact" else "写法为变体，需核对焊盘"))
        w("")
        w("| 约束 | 规则 | 需求 | 实际 | 结果 | 说明 | 来源/证据 |")
        w("|---|---|---|---|---|---|---|")
        for k in c["constraints"]:
            w("| %s | %s | %s | %s | %s | %s | %s %s |" % (
                _esc(k["name"]), k["rule"], _esc(k["required"]), _esc(k["actual"]),
                {"pass": "通过", "fail": "不通过", "unverified": "未核实"}[k["result"]],
                _esc(k["note"]), k["source"], k["evidence"] or ""))
        w("")
        w("排序依据：" + "；".join("%s=%s（%s，%s）" % (x["factor"], x["value"], x["rule"], x.get("evidence") or "—")
                                 for x in c["rank_reasons"]))
        w("")
        w("> " + c["caution"])
        w("")
    v = rep["verification"]
    w("### 独立重算校验")
    w("")
    w("从 raw 响应重新取库类型、优选标记与价格档，重算替代费、物料小计、库存：通过 %d / %d 项。" % (v["passed"], v["total"]))
    if v.get("skipped_not_live"):
        w("以下候选没有实时数据，无法重算，已跳过：%s。" % "、".join(v["skipped_not_live"]))
    for c in v["checks"]:
        if not c["pass"]:
            w("- 未通过：%s（%s）" % (c["name"], c["detail"]))
    w("")
    if r["rejected"]:
        w("### 被淘汰的候选（节选）")
        w("")
        w("| C-code | 原因 | 证据 |")
        w("|---|---|---|")
        for x in r["rejected"][:15]:
            w("| %s | %s | %s |" % (x["code"], _esc(x["reason"]), x.get("evidence") or "—"))
        w("")


def write_report(run_dir, run, evidence, ruleset, llm=None, manifest_dir=None, guard=True):
    rep = build_report(run, evidence, ruleset, llm, manifest_dir=manifest_dir, guard=guard)
    jp = os.path.join(run_dir, "report.json")
    mp = os.path.join(run_dir, "report.md")
    with open(jp, "w", encoding="utf-8") as f:
        json.dump(rep, f, ensure_ascii=False, indent=1, default=str)
    with open(mp, "w", encoding="utf-8") as f:
        f.write(render_md(rep))
    with open(os.path.join(run_dir, "report.html"), "w", encoding="utf-8", newline="\n") as f:
        f.write(render_html(rep))
    return mp, jp, rep
