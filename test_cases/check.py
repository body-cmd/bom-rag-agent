#!/usr/bin/env python3
"""测试用例断言引擎（仅标准库）。

用法：check.py <expected.json> <运行目录>
读取运行目录里的 report.json / trace.jsonl / report.md，按 expected.json 逐条断言，
输出每条 PASS/FAIL 与汇总（断言数、通过数、失败数），有失败则退出码 1。
expected.json 的基线来自 2026-12-27 的实测；库存数值会变化，所以只断言稳定的性质与不变式，不断言具体库存数字。
"""
import json
import os
import re
import sqlite3
import sys
from decimal import Decimal

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

PASS, FAIL = [], []


def check(name, ok, detail=""):
    (PASS if ok else FAIL).append(name)
    print("%s  %s%s" % ("PASS" if ok else "FAIL", name, ("  — " + detail) if detail else ""))


def load(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def snapshot_path(rep=None):
    """交叉核对用的快照：优先用本次运行实际使用的那个（回放时是精简子集），不用全量快照冒充。"""
    if rep is not None and rep.get("meta", {}).get("snapshot_path") and os.path.exists(rep["meta"]["snapshot_path"]):
        return rep["meta"]["snapshot_path"]
    for p in (os.environ.get("BOM_AGENT_SNAPSHOT", ""),
              os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                           "data", "jlcparts-20261222", "cache.sqlite3")):
        if p and os.path.exists(p):
            return p
    return None


# ------------------------------------------------------------------ 审计类
def check_audit(exp, rep, md, trace):
    res = rep["result"]
    lines = res["lines"]
    p = res["parse"]
    ep = exp["parse"]
    check("解析：数据行数 = %d" % ep["data_rows"], p["data_rows"] == ep["data_rows"], "实际 %d" % p["data_rows"])
    check("解析：无效行数 = %d" % ep["invalid_rows"], p["invalid_rows"] == ep["invalid_rows"], "实际 %d" % p["invalid_rows"])
    inv = sorted(l["line_no"] for l in lines if l["parse_status"] == "invalid")
    check("解析：无效行原始行号 = %s" % ep["invalid_line_nos"], inv == ep["invalid_line_nos"], "实际 %s" % inv)
    cleaned = sorted(l["line_no"] for l in lines if any(n["rule"] == "BOM-02" for n in l["clean_notes"]))
    check("解析：含非法字符被清洗的行号 = %s" % ep["cleaned_line_nos"], cleaned == ep["cleaned_line_nos"], "实际 %s" % cleaned)
    sk = sorted(s["line_no"] for s in p["skipped"])
    check("解析：跳过的空行行号 = %s" % ep["skipped_line_nos"], sk == ep["skipped_line_nos"], "实际 %s" % sk)
    check("解析：每一行都保留原始行号与原文", all(l["line_no"] and l["raw"] for l in lines))
    check("解析：无效行带清洗/拒绝说明", all(l["clean_notes"] for l in lines if l["parse_status"] == "invalid"))

    by_code = {}
    for l in lines:
        if l["ccode"] and l.get("asm") and l["asm"].get("found"):
            by_code[l["ccode"]] = l
    for code, lib in exp.get("library", {}).items():
        l = by_code.get(code)
        check("库类型 %s = %s（实时 3b）" % (code, lib), bool(l) and l["library_type"] == lib,
              "实际 %s" % (l["library_type"] if l else "未取得实时数据"))
    for code, pref in exp.get("preferred", {}).items():
        l = by_code.get(code)
        check("优选标记 %s = %s" % (code, pref), bool(l) and bool(l["preferred"]) == pref)
    for code, allowed in exp.get("verdict_in", {}).items():
        vs = [l["verdict"] for l in lines if l["ccode"] == code]
        check("可贴性 %s ∈ %s" % (code, allowed), bool(vs) and all(v in allowed for v in vs), "实际 %s" % vs)
    if "min_shortage_rows" in exp:
        n = sum(1 for l in lines if l["verdict"] in ("缺货", "库存不足", "未找到"))
        check("缺货/库存不足行数 ≥ %d" % exp["min_shortage_rows"], n >= exp["min_shortage_rows"], "实际 %d" % n)

    # 替代费
    fe = exp.get("fee")
    f = res["totals"]["fee"]
    if fe:
        want_ext = sorted(fe["extended_expected"])
        check("替代费：扩展库料号清单 = %s" % want_ext, sorted(f["extended_codes"]) == want_ext, "实际 %s" % f["extended_codes"])
        check("替代费：优选扩展库（免计）= %s" % fe["preferred_exempt_expected"],
              sorted(f["exempt_preferred_codes"]) == sorted(fe["preferred_exempt_expected"]),
              "实际 %s" % f["exempt_preferred_codes"])
        total = Decimal(fe["unit_cny"]) * (len(want_ext) - len(fe["preferred_exempt_expected"]))
        check("替代费：总额 = (种类 - 优选) × 20 = %s" % total, Decimal(f["total_cny"]) == total, "实际 %s" % f["total_cny"])
    v = rep["verification"]
    check("独立重算：全部通过（%d/%d）" % (v["passed"], v["total"]), v["failed"] == 0 and v["total"] > 0)
    check("独立重算：替代费一致（报告 %s，重算 %s）" % (v["fee_recompute"]["reported"], v["fee_recompute"]["recomputed"]),
          v["fee_recompute"]["match"])

    # 不变式
    ok = True
    bad = []
    for l in lines:
        a = l.get("asm") or {}
        if not (a.get("ok") and a.get("found")):
            continue
        if not (a.get("evidence") and a.get("query_time") and rep["evidence"].get(a["evidence"], {}).get("source")):
            ok = False
            bad.append(l["line_no"])
    check("每个有实时数据的行都带 source + 查询时间", ok, "缺失行 %s" % bad if bad else "")
    bad = []
    for l in lines:
        a = l.get("asm") or {}
        if a.get("ok") and a.get("found"):
            need = l["qty_total"]
            tot = sum(x["qty_total"] for x in lines if x["ccode"] == l["ccode"])
            want = "可贴" if a["stock"] >= tot else ("缺货" if a["stock"] == 0 else "库存不足")
            if l["verdict"] != want:
                bad.append((l["line_no"], l["verdict"], want))
    check("可贴性只由装配库存决定（verdict 与 3b stockCount 一致）", not bad, "不一致 %s" % bad if bad else "")
    bad = [l["line_no"] for l in lines if l["verdict"] == "可贴" and l.get("asm") and l["asm"].get("found")
           and l["asm"]["stock"] < sum(x["qty_total"] for x in lines if x["ccode"] == l["ccode"])]
    check("零售库存从不让不足的装配库存变成可贴", not bad)
    check("生命周期一律为「无来源，未核实」", all(l["lifecycle"] == "无来源，未核实" for l in lines))
    check("报告声明两个库存池不混用", "LCSC 零售库存" in md and "JLCPCB 装配库存" in md)
    # 合计只含可贴行
    s = Decimal(0)
    for l in lines:
        if l["verdict"] == "可贴" and l.get("subtotal") is not None:
            s += Decimal(l["subtotal"])
    check("物料合计 = 可贴行小计之和（%s）" % s, s == Decimal(res["totals"]["materials_usd_presumed"]),
          "报告 %s" % res["totals"]["materials_usd_presumed"])

    # 替代件
    shortage = [l for l in lines if l["verdict"] in ("缺货", "库存不足", "未找到")]
    if shortage and not rep["meta"].get("no_alt"):
        check("缺货/库存不足行都执行了替代件检索", all(l.get("alternatives") for l in shortage),
              "未检索行 %s" % [l["line_no"] for l in shortage if not l.get("alternatives")])
    tiers_ok = caution_ok = stock_ok = True
    n_alt = 0
    for l in lines:
        alt = l.get("alternatives")
        if not alt:
            continue
        for c in alt["candidates"]:
            n_alt += 1
            tiers_ok &= c["tier"] in ("建议验证", "需人工复核")
            caution_ok &= "不等于可直接替换" in c["caution"]
            stock_ok &= c["stock"] >= l["qty_total"]
    if exp.get("expect_alternatives"):
        check("至少产出 %d 个替代件" % exp["expect_alternatives"], n_alt >= exp["expect_alternatives"], "实际 %d" % n_alt)
        check("替代件档位只有「建议验证 / 需人工复核」", tiers_ok)
        check("每个替代件都带「参数相同≠可直接替换」警示", caution_ok)
        check("替代件的实时装配库存 ≥ 需求量", stock_ok)
        check("报告写明替代件不是可直接替换的结论", "不等于可直接替换" in md)
    # 快照交叉核对（独立来源）
    sp = snapshot_path(rep)
    if sp and exp.get("library"):
        db = sqlite3.connect("file:%s?mode=ro&immutable=1" % sp, uri=True)
        mism = []
        for code, lib in exp["library"].items():
            r = db.execute("select library_type from jlc_components where lcsc=?", (int(code[1:]),)).fetchone()
            if not r or r[0] != lib:
                mism.append((code, r))
        check("交叉核对：快照中的库类型与期望一致（独立来源）", not mism, "不一致 %s" % mism if mism else "")
    return


# ------------------------------------------------------------------ 选型类
def check_select(exp, rep, md, trace):
    res = rep["result"]
    cs = res["candidates"]
    req = res["requirement"]
    check("候选数 = %d" % exp["n_candidates"], len(cs) == exp["n_candidates"], "实际 %d" % len(cs))
    check("无「放宽约束」的提示（shortfall 为空）", res["shortfall"] is None)
    pkg = exp["package"]
    check("全部候选封装为 %s（或其写法变体）" % pkg, all(c["package"].upper().startswith(pkg) for c in cs))
    # 约束检查结果
    for c in cs:
        fails = [k for k in c["constraints"] if k["result"] == "fail"]
        check("%s：没有不通过的硬约束" % c["code"], not fails)
        names = {k["name"]: k for k in c["constraints"]}
        check("%s：输出电压 = %s" % (c["code"], exp["vout"]),
              names.get("输出电压", {}).get("actual") == exp["vout"], "实际 %s" % names.get("输出电压", {}).get("actual"))
        check("%s：每条约束都带属性来源与证据编号" % c["code"], all(k.get("source") and k.get("evidence") for k in c["constraints"]))
        check("%s：装配库存（实时）≥ 需求量 %s" % (c["code"], req["qty"]),
              c["live_verified"] and c["stock"] is not None and c["stock"] >= int(req["qty"]), "库存 %s" % c["stock"])
        check("%s：带 source + 查询时间 + 快照证据" % c["code"], bool(c["query_time"] and c["evidence"]["live"] and c["evidence"]["snapshot"]))
        check("%s：生命周期为「无来源，未核实」" % c["code"], c["lifecycle"] == "无来源，未核实")
        check("%s：带「不等于可直接替换」警示" % c["code"], "不等于可直接替换" in c["caution"])
    # 排序：基础库优先
    order = [0 if c["library_type"] == "base" else (1 if c["preferred"] else 2) for c in cs]
    check("排序：基础库 → 优选扩展库 → 扩展库（RNK-01）", order == sorted(order), "实际 %s" % order)
    check("排序：基础库候选排第 1（需求要求基础库优先）", bool(cs) and cs[0]["library_type"] == "base")
    check("排序依据逐因子带证据编号", all(all(r.get("evidence") for r in c["rank_reasons"]) for c in cs))
    # 替代费重算
    v = rep["verification"]
    check("独立重算：全部通过（%d/%d）" % (v["passed"], v["total"]), v["failed"] == 0 and v["total"] > 0)
    check("独立重算：替代费一致（报告 %s，重算 %s）" % (v["fee_recompute"]["reported"], v["fee_recompute"]["recomputed"]),
          v["fee_recompute"]["match"])
    check("报告标明快照日期", "快照日期" in md)
    check("报告声明两个库存池不混用", "LCSC 零售库存" in md and "JLCPCB 装配库存" in md)
    r = res["retrieval"]
    check("检索过程可追溯：快照预筛 > 实时核实 ≥ 候选数", r["snapshot_rows"] > r["live_verified"] >= len(cs),
          "快照 %d → 核实 %d → 通过 %d" % (r["snapshot_rows"], r["live_verified"], r["passed"]))


def check_trace(exp, trace):
    steps = [t["step"] for t in trace]
    need = exp.get("trace_steps", ["plan", "retrieve", "check"])
    for s in need:
        check("trace 含步骤 %s" % s, s in steps)
    if "plan" in steps and "retrieve" in steps and "check" in steps:
        check("trace 顺序：plan → retrieve → check",
              steps.index("plan") < steps.index("retrieve") < steps.index("check"))
    if exp.get("require_decide"):
        check("trace 含决策/排序步骤（decide 或 summarize）", "decide" in steps or "summarize" in steps)
    # 检索结果可追溯：每个 retrieve 事件都引用至少一条证据
    bad = [t["id"] for t in trace if t["step"] == "retrieve" and not t["evidence"]]
    check("每个检索步骤都引用了证据编号", not bad, "未引用 %s" % bad[:5] if bad else "")


# ------------------------------------------------------------------ 大模型相关（TC4/TC5 共用）
def _raw_item(ev):
    """从证据指向的 raw 文件取 3b 的该料号条目（独立于程序内存里的结果）。"""
    with open(ev["raw_file"], encoding="utf-8") as f:
        rec = json.load(f)
    lst = (((rec.get("body") or {}).get("data") or {}).get("componentPageInfo") or {}).get("list") or []
    return next((x for x in lst if x.get("componentCode") == ev.get("code")), None)


def check_llm_records(run_dir, rep, purposes):
    """模型调用记录：每次调用都有厂商、模型、时间、输入摘要、输出摘要；记录里没有密钥。"""
    p = os.path.join(run_dir, "llm_calls.jsonl")
    calls = [json.loads(x) for x in open(p, encoding="utf-8") if x.strip()] if os.path.exists(p) else []
    check("模型调用记录 llm_calls.jsonl 存在且非空", bool(calls), "共 %d 次" % len(calls))
    need = ("call_id", "purpose", "time", "provider", "model_requested", "input_summary", "output_summary", "status")
    check("每次调用都记录了 厂商/模型/时间/输入摘要/输出摘要/状态",
          all(all(k in c and c[k] not in (None, "") for k in need) for c in calls))
    got = {c["purpose"] for c in calls}
    for pu in purposes:
        check("调用用途 %s 有记录" % pu, pu in got)
    check("报告 JSON 中的调用记录与 llm_calls.jsonl 一致", len(rep.get("llm_calls") or []) == len(calls),
          "报告 %d，文件 %d" % (len(rep.get("llm_calls") or []), len(calls)))
    check("每次调用的完整请求/响应文件存在", all(
        any(f.endswith(".json") and c["key"] in f for f in os.listdir(os.path.join(run_dir, "llm")))
        for c in calls if not c.get("replayed")))
    leaked = []
    for root, _, files in os.walk(run_dir):
        for fn in files:
            if fn.endswith((".json", ".jsonl", ".md")):
                t = open(os.path.join(root, fn), encoding="utf-8", errors="ignore").read()
                if re.search(r"Bearer\s+[A-Za-z0-9]|sk-[A-Za-z0-9]{16,}|\"Authorization\"", t):
                    leaked.append(fn)
    check("运行记录里没有密钥/Authorization 头", not leaked, "疑似泄露 %s" % leaked[:3] if leaked else "")


def check_commentary(rep, md):
    """解读段独立再核对：料号、数字都在事实清单里；无生命周期/可直接替换断言；有引用。"""
    from bom_agent.commentary import BANNED, _CODE_RE, _ENUM_RE, _num_set, asserts_direct_replacement, asserts_lifecycle
    c = rep["commentary"]
    check("模型解读状态为 ok/partial（模型可用且至少 1 段通过校验）", c["status"] in ("ok", "partial"),
          "实际 %s %s" % (c["status"], c.get("reason") or ""))
    if c["status"] not in ("ok", "partial"):
        return
    check("解读段落数 ≥ 1", len(c["paragraphs"]) >= 1, "实际 %d，丢弃 %d" % (len(c["paragraphs"]), len(c["dropped"])))
    facts = {f["id"]: f for f in c["facts"]}
    allowed_codes, allowed_nums = set(), set()
    for f in facts.values():
        allowed_codes |= set(_CODE_RE.findall(f["text"]))
        allowed_nums |= _num_set(_CODE_RE.sub("", f["text"]))
    bad_codes, bad_nums, bad_cite, bad_banned = [], [], [], []
    for p in c["paragraphs"]:
        t = (p["title"] or "") + "\n" + p["text"]
        bad_codes += sorted(set(_CODE_RE.findall(t)) - allowed_codes)
        bad_nums += [str(n) for n in _num_set(_ENUM_RE.sub("", _CODE_RE.sub("", t))) if n not in allowed_nums]
        if not p["facts"] or any(f not in facts for f in p["facts"]):
            bad_cite.append(p["title"])
        if any(rx.search(t) for rx, _ in BANNED) or asserts_direct_replacement(t) or asserts_lifecycle(t):
            bad_banned.append(p["title"])
    check("解读段里的料号全部出现在证据事实里（模型没有编造料号）", not bad_codes, "越界 %s" % bad_codes[:5] if bad_codes else "")
    check("解读段里的数字全部出现在证据事实里（模型没有编造价格/库存）", not bad_nums, "越界 %s" % bad_nums[:5] if bad_nums else "")
    check("每个解读段都引用了存在的事实编号", not bad_cite)
    check("解读段没有生命周期或「可直接替换」断言", not bad_banned)
    check("报告 Markdown 含解读小节与降级/校验说明", "解读（大模型，仅引用证据）" in md and "已逐句核对" in md)
    # 与证据冲突检测：解读里单句只涉及一个料号时，结论词不得与证据判定相反
    verdicts = {}
    r = rep["result"]
    if r["kind"] == "audit":
        for l in r["lines"]:
            if l["ccode"]:
                verdicts[l["ccode"]] = l["verdict"]
    conflicts = []
    for p in c["paragraphs"]:
        for sent in re.split(r"[。；\n]", p["text"]):
            codes = set(_CODE_RE.findall(sent))
            if len(codes) == 1 and next(iter(codes)) in verdicts:
                v = verdicts[next(iter(codes))]
                s2 = sent.replace("不可贴", "")
                words = [w for w in ("缺货", "库存不足", "未找到", "未核实", "可贴") if w in s2]
                if words and v not in words and not (v == "库存不足" and "不足" in s2):
                    conflicts.append((sent[:40], v, words))
    check("解读与证据判定无冲突", not conflicts, "冲突 %s" % conflicts[:2] if conflicts else "")


def check_nl_select(exp, runA, runB):
    repA, repB = load(os.path.join(runA, "report.json")), load(os.path.join(runB, "report.json"))
    mdA = open(os.path.join(runA, "report.md"), encoding="utf-8").read()
    ra, rb = repA["result"], repB["result"]
    rp = ra.get("requirement_parse") or {}
    check("A 用了大模型解析（status=llm+rules）", rp.get("status") == "llm+rules", "实际 %s %s" % (rp.get("status"), rp.get("degrade_reason")))
    check("解析核对表已写入报告（字段/模型解析/规则抽取/采用/依据）", all(k in mdA for k in ("模型解析", "规则抽取", "采用", "依据")))
    check("解析没有被丢弃或冲突的字段", all(("冲突" not in x["basis"] and "丢弃" not in x["basis"]) for x in rp.get("rows", [])))
    keys = ["category", "vin", "vout", "iout_a", "package", "library_preference", "qty", "top_n"]
    qa, qb = ra["requirement"], rb["requirement"]
    for k in keys:
        same = (Decimal(str(qa[k])) == Decimal(str(qb[k]))) if k in ("vin", "vout", "iout_a", "qty", "top_n") else (qa[k] == qb[k])
        check("解析约束 %s：自然语言(模型) = TC2 结构化输入（%s）" % (k, qb[k]), same, "A=%s B=%s" % (qa[k], qb[k]))
    ca = [(c["rank"], c["code"]) for c in ra["candidates"]]
    cb = [(c["rank"], c["code"]) for c in rb["candidates"]]
    check("候选与排名一致（A vs B）", ca == cb and len(ca) == exp["n_candidates"], "A=%s B=%s" % (ca, cb))
    check("检索过程一致（预筛/核实数）", ra["retrieval"]["snapshot_rows"] == rb["retrieval"]["snapshot_rows"]
          and ra["retrieval"]["live_verified"] == rb["retrieval"]["live_verified"])
    check("A 的候选约束全部通过且带证据", all(not [k for k in c["constraints"] if k["result"] == "fail"] and
                                          all(k.get("evidence") for k in c["constraints"]) for c in ra["candidates"]))
    check("独立重算：A、B 全部通过", repA["verification"]["failed"] == 0 and repB["verification"]["failed"] == 0)
    check("独立重算：替代费 A=B", repA["verification"]["fee_recompute"]["recomputed"] == repB["verification"]["fee_recompute"]["recomputed"])
    check_llm_records(runA, repA, ["nl_parse", "report_commentary"])
    check_commentary(repA, mdA)
    check("B（纯规则）没有模型调用", not os.path.exists(os.path.join(runB, "llm_calls.jsonl")) or
          not [x for x in open(os.path.join(runB, "llm_calls.jsonl")) if x.strip()])


def check_alt_review(exp, run):
    from bom_agent.categories import SPECS, category_of_type_name, compare_alternative
    from bom_agent.util import norm_package
    rep = load(os.path.join(run, "report.json"))
    md = open(os.path.join(run, "report.md"), encoding="utf-8").read()
    res = rep["result"]
    ev = rep["evidence"]
    tiers = []
    wrong, nongeneral_diff, pkg_bad, excluded = [], [], [], []
    for l in res["lines"]:
        alt = l.get("alternatives")
        if not alt or not alt["candidates"]:
            continue
        orig_ev = ev[l["asm"]["evidence"]]
        orig = _raw_item(orig_ev)
        oattrs = {a["attribute_name_en"]: a["attribute_value_name"] for a in orig["attributes"]}
        cat = category_of_type_name(orig.get("firstSortName"))
        for c in alt["candidates"]:
            cand = _raw_item(ev[c["evidence"]["live"]])
            cattrs = {a["attribute_name_en"]: a["attribute_value_name"] for a in cand["attributes"]}
            tiers.append(c["tier"])
            verdict = None
            if cat:
                verdict, _ = compare_alternative(cat, oattrs, cattrs)
            if verdict == "exclude":
                excluded.append((c["code"], l["ccode"]))
            want = "建议验证" if (verdict == "verify" and norm_package(cand["componentSpecificationEn"]) ==
                                 norm_package(orig["componentSpecificationEn"])) else "需人工复核"
            if c["tier"] != want:
                wrong.append((l["ccode"], c["code"], c["tier"], want))
            if norm_package(cand["componentSpecificationEn"]) != norm_package(orig["componentSpecificationEn"]):
                pkg_bad.append((c["code"]))
            # 共有属性逐项相同：登记类目检查 eq 型参数；未登记类目检查全部共有属性
            if cat:
                for name, mode, unit, _ in SPECS[cat]["params"]:
                    if mode in ("eq",) and oattrs.get(name) != cattrs.get(name):
                        nongeneral_diff.append((c["code"], name, oattrs.get(name), cattrs.get(name)))
            else:
                for k in set(oattrs) & set(cattrs):
                    if oattrs[k] != cattrs[k]:
                        nongeneral_diff.append((c["code"], k, oattrs[k], cattrs[k]))
    check("替代件档位只有「建议验证 / 需人工复核」", set(tiers) <= {"建议验证", "需人工复核"} and tiers, "实际 %s" % sorted(set(tiers)))
    check("两档都出现（建议验证 与 需人工复核 各至少 1 个）", "建议验证" in tiers and "需人工复核" in tiers, "实际 %s" % sorted(set(tiers)))
    check("档位与独立重算一致（从 raw 属性按类目规则重算）", not wrong, "不一致 %s" % wrong[:3] if wrong else "")
    check("没有应被排除的候选（关键参数不满足）混入", not excluded, "%s" % excluded[:3] if excluded else "")
    check("替代件封装与原件一致", not pkg_bad, "%s" % pkg_bad[:3] if pkg_bad else "")
    check("共有关键属性逐项相同（登记类目的 eq 参数 / 未登记类目的全部共有属性）", not nongeneral_diff,
          "%s" % nongeneral_diff[:3] if nongeneral_diff else "")
    check("每个替代件都有「参数相同≠可直接替换」警示", all("不等于可直接替换" in c["caution"] for l in res["lines"]
                                                       for c in ((l.get("alternatives") or {}).get("candidates") or [])))
    check("独立重算：全部通过", rep["verification"]["failed"] == 0)
    check_llm_records(run, rep, ["report_commentary"])
    check_commentary(rep, md)
    # 解读段里提到的替代件档位必须与证据一致
    c = rep["commentary"]
    tier_of = {cc["code"]: cc["tier"] for l in res["lines"] for cc in ((l.get("alternatives") or {}).get("candidates") or [])}
    bad = []
    for p in c.get("paragraphs", []):
        for sent in re.split(r"[。；\n]", p["text"]):
            codes = [x for x in re.findall(r"\bC\d{2,9}\b", sent) if x in tier_of]
            if len(codes) == 1:
                t = tier_of[codes[0]]
                other = "需人工复核" if t == "建议验证" else "建议验证"
                if other in sent and t not in sent:
                    bad.append((codes[0], t, sent[:40]))
    check("解读里替代件的档位表述与证据一致", not bad, "%s" % bad[:2] if bad else "")


def main():
    exp = load(sys.argv[1])
    run = sys.argv[2]
    if exp["kind"] == "nl_select":
        print("== 用例 %s（%s）A=%s B=%s" % (exp["case"], exp["kind"], run, sys.argv[3]))
        check_nl_select(exp, run, sys.argv[3])
        check_trace(exp, [json.loads(x) for x in open(os.path.join(run, "trace.jsonl"), encoding="utf-8") if x.strip()])
        total = len(PASS) + len(FAIL)
        print("== 汇总 %s：断言 %d，通过 %d，失败 %d" % (exp["case"], total, len(PASS), len(FAIL)))
        return 1 if FAIL else 0
    rep = load(os.path.join(run, "report.json"))
    with open(os.path.join(run, "report.md"), encoding="utf-8") as f:
        md = f.read()
    with open(os.path.join(run, "trace.jsonl"), encoding="utf-8") as f:
        trace = [json.loads(x) for x in f if x.strip()]
    print("== 用例 %s（%s）运行目录 %s" % (exp["case"], exp["kind"], run))
    if exp["kind"] == "audit":
        check_audit(exp, rep, md, trace)
    elif exp["kind"] == "alt_review":
        check_alt_review(exp, run)
    else:
        check_select(exp, rep, md, trace)
    check_trace(exp, trace)
    check("evidence 中的 raw 文件都存在", all(os.path.exists(e["raw_file"]) for e in rep["evidence"].values()
                                              if e["kind"] in ("live_assembly", "live_retail") and e.get("raw_file")
                                              and e["ok"]))
    total = len(PASS) + len(FAIL)
    print("== 汇总 %s：断言 %d，通过 %d，失败 %d" % (exp["case"], total, len(PASS), len(FAIL)))
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
