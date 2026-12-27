"""select：按约束检索并给出候选（默认 3 个）的 Agent 循环。

循环：
  1 检索  快照按类目/封装/输出电压等预筛候选（只做检索，不信快照的库存价格）
  2 核实  按「基础库优先、快照库存降序」依次向 3b 实时核实（受预算限制）
  3 检查  用实时属性逐条检查硬约束（规则 LDO-01..04 / 参数比对），不通过的记录原因
  4 排序  RNK-01：基础库优先 → 优选扩展库 → 库存余量 → 替代费 → 单价 → 库存，每个因子附证据编号
  循环直到通过数 >= top_n 且已核实预算用完，或候选耗尽。
"""
from decimal import Decimal

from .alts import CAUTION
from .categories import SPECS, check_ldo, compare_alternative
from .pricing import pick_tier
from .util import fmt_ts, norm_model, norm_package, ts_from_epoch
from .verdict import FAIL, PASS, UNMEASURED, outcome as O, summarize

VERIFY_BUDGET = 8      # 先核实的候选数
HARD_CAP = 20          # 通过数不足时最多继续核实到的候选数


def fmt_si(value, unit):
    """Decimal 基本单位值 → 快照里的写法，如 10000,Ω → "10kΩ"，1e-7,F → "100nF"。"""
    v = Decimal(value)
    for scale, p in ((Decimal("1e9"), "G"), (Decimal("1e6"), "M"), (Decimal("1e3"), "k"), (Decimal(1), ""),
                     (Decimal("1e-3"), "m"), (Decimal("1e-6"), "u"), (Decimal("1e-9"), "n"),
                     (Decimal("1e-12"), "p")):
        if v >= scale:
            m = (v / scale).normalize()
            s = format(m, "f")
            return "%s%s%s" % (s, p, unit)
    return "%s%s" % (v, unit)


def _target_attrs(req):
    from .util import parse_quantity
    c = req["category"]
    if c == "resistor":
        q = parse_quantity(req["value"], "Ω")
        a = {"Resistance": fmt_si(q[0], "Ω") if q else req["value"]}
        if req["tolerance_max_pct"] is not None:
            a["Tolerance"] = "±%s%%" % req["tolerance_max_pct"]
        if req["power_min_w"] is not None:
            a["Power(Watts)"] = "%sW" % req["power_min_w"]
        return a
    if c == "mlcc":
        q = parse_quantity(req["value"], "F")
        a = {"Capacitance": fmt_si(q[0], "F") if q else req["value"]}
        if req["voltage_min"] is not None:
            a["Voltage Rating"] = "%sV" % req["voltage_min"]
        return a
    return {}


def _pkg_relation(want, got):
    w, g = norm_package(want), norm_package(got)
    if w == g:
        return "exact"
    if g.startswith(w + "-") or w.startswith(g + "-"):
        return "variant"
    return "other"


def run_select(ctx, req):
    tr = ctx.trace
    cat = req["category"]
    spec = SPECS[cat]
    started = fmt_ts()
    ev_req = tr.add_evidence("user_input", "用户需求 %s" % req["source"], started,
                             summary={"raw": req["raw"][:300]})
    qty = req["qty"] * 1
    factor = ctx.rules.params("STK-02").get("factor", 10)
    tr.event("plan", "agent.plan", {"category": cat, "package": req["package"], "qty": qty},
             {"steps": ["快照预筛候选", "按优先级向 3b 实时核实", "硬约束检查", "RNK-01 带引用排序"]}, [ev_req])

    sql_eq, target = {}, {}
    if cat == "ldo":
        sql_eq = {"Output Voltage": "%sV" % format(req["vout"].normalize(), "f"), "Output Type": "Fixed"}
    else:
        target = _target_attrs(req)
        sql_eq = {k: v for k, v in target.items() if k in spec["sql_eq"]}
    snap_rows = ctx.snap.search(spec["type_name"], package_prefix=req["package"], attr_eq=sql_eq,
                                min_stock=1, limit=600, tag="select") if ctx.snap else []
    tr.event("retrieve", "select.snapshot_candidates",
             {"type_name": spec["type_name"], "package_prefix": req["package"], "sql_eq": sql_eq},
             {"rows": len(snap_rows)}, [ctx.snap.last_evidence] if ctx.snap else [])

    # 候选：封装精确优先，其次变体；同型号去重
    seen, pool = set(), []
    for r in snap_rows:
        rel = _pkg_relation(req["package"], r["package"])
        if rel == "other":
            continue
        key = (norm_model(r["model"]), norm_package(r["package"]))
        if key in seen:
            continue
        seen.add(key)
        pool.append((rel, r))
    pool.sort(key=lambda x: (0 if x[1]["library_type"] == "base" else (1 if x[1]["preferred"] else 2),
                             0 if x[0] == "exact" else 1, -x[1]["stock"]))

    fee_cfg = ctx.rules.params("FEE-01")
    per_fee = Decimal(str(fee_cfg.get("per_extended", 20)))
    exempt_pref = fee_cfg.get("preferred_exempt", True)
    ldo_params = ctx.rules.params("LDO-04")

    passed, rejected, verified = [], [], 0
    i = 0
    while i < len(pool):
        if verified >= VERIFY_BUDGET and (len(passed) >= req["top_n"] or verified >= HARD_CAP):
            break
        rel, row = pool[i]
        i += 1
        code = row["code"]
        asm = ctx.live.assembly(code)
        verified += 1
        used_live = asm["ok"] and asm["found"]
        if not asm["ok"]:
            ctx.fail("3b", code, asm["error"])
        if asm["ok"] and not asm["found"]:
            rejected.append({"code": code, "reason": "3b 未找到该 C 码", "evidence": asm["evidence"]})
            continue
        attrs = asm["attrs"] if used_live and asm["attrs"] else row["attrs"]
        attr_src = "实时(3b)" if used_live and asm["attrs"] else "快照"
        attr_ev = asm["evidence"] if attr_src == "实时(3b)" else row["evidence"]
        if cat == "ldo":
            cons = check_ldo(req, attrs, ldo_params)
        else:
            _, rows = compare_alternative(cat, target, attrs)
            cons = []
            for rr in rows:
                if rr["original"] is None:
                    continue
                res = {"ok": "pass", "worse": "fail", "diff": "fail", "missing": "unverified"}[rr["result"]]
                cons.append({"rule": "ALT-01", "name": rr["param"], "required": rr["original"],
                             "actual": rr["candidate"], "result": res, "note": rr["note"]})
        for c in cons:
            c["source"] = attr_src
            c["evidence"] = attr_ev
        fails = [c for c in cons if c["result"] == "fail"]
        if fails:
            rejected.append({"code": code, "reason": "不满足硬约束：" + "；".join(
                "%s（需求 %s，实际 %s）" % (c["name"], c["required"], c["actual"]) for c in fails),
                "evidence": attr_ev})
            continue
        stock_state = "未核实"
        if used_live:
            if asm["stock"] < qty:
                rejected.append({"code": code, "reason": "装配库存 %d 小于需求 %d" % (asm["stock"], qty),
                                 "evidence": asm["evidence"]})
                continue
            stock_state = "充足" if asm["stock"] >= qty * factor else "够用但余量偏低"
        tp = pick_tier(asm["prices"], qty) if used_live else None
        lib = asm["library_type"] if used_live else row["library_type"]
        pref = asm["preferred"] if used_live else row["preferred"]
        fee = Decimal(0) if (lib == "base" or (pref and exempt_pref)) else per_fee
        unverified = [c for c in cons if c["result"] == "unverified"]
        passed.append({
            "code": code, "model": (asm["model"] if used_live else row["model"]),
            "brand": (asm["brand"] if used_live else row["brand"]),
            "package": (asm["package"] if used_live else row["package"]), "package_relation": rel,
            "library_type": lib, "preferred": pref,
            "stock": asm["stock"] if used_live else None, "stock_state": stock_state,
            "snapshot_stock": row["stock"],
            "unit_price": tp[2] if tp else None,
            "tier_range": ("%d-%s" % (tp[0], "∞" if tp[1] == -1 else tp[1])) if tp else None,
            "total_materials": (tp[2] * qty) if tp else None, "fee_cny": fee,
            "constraints": cons, "unverified_count": len(unverified),
            "live_verified": used_live, "query_time": asm["query_time"],
            "evidence": {"live": asm["evidence"], "snapshot": row["evidence"]},
            "lifecycle": "无来源，未核实", "caution": CAUTION,
        })
        tr.event("check", "select.candidate",
                 {"code": code}, {"passed": True, "stock_state": stock_state, "unverified": len(unverified)},
                 [asm["evidence"], row["evidence"]])

    def key(c):
        lib_rank = 0 if c["library_type"] == "base" else (1 if c["preferred"] else 2)
        margin_ok = 0 if c["stock_state"] == "充足" else 1
        price = c["unit_price"] if c["unit_price"] is not None else Decimal("1e9")
        return (lib_rank, 0 if c["package_relation"] == "exact" else 1,
                c["unverified_count"] > 0, margin_ok, c["fee_cny"], price, -(c["stock"] or 0))

    passed.sort(key=key)
    top = passed[:req["top_n"]]
    for n, c in enumerate(top, 1):
        c["rank"] = n
        c["rank_reasons"] = [
            {"factor": "库类型", "value": ("基础库" if c["library_type"] == "base" else
                                         ("优选扩展库" if c["preferred"] else "扩展库")),
             "rule": "RNK-01", "evidence": c["evidence"]["live"]},
            {"factor": "封装", "value": "与需求一致" if c["package_relation"] == "exact" else "写法为变体，需核对焊盘",
             "rule": "RNK-01", "evidence": c["evidence"]["live"]},
            {"factor": "装配库存", "value": (c["stock"] if c["stock"] is not None else "未核实"),
             "rule": "STK-02", "evidence": c["evidence"]["live"]},
            {"factor": "替代费(CNY)", "value": str(c["fee_cny"]), "rule": "FEE-01", "evidence": c["evidence"]["live"]},
            {"factor": "单价(推定USD)", "value": (str(c["unit_price"]) if c["unit_price"] is not None else "未核实"),
             "rule": "PRC-01", "evidence": c["evidence"]["live"]},
        ]
    tr.event("decide", "select.rank", {"qty": qty},
             {"verified": verified, "passed": len(passed), "top": [c["code"] for c in top],
              "rejected": len(rejected)},
             [e for c in top for e in (c["evidence"]["live"], c["evidence"]["snapshot"]) if e])
    res_ser = []
    for c in top:
        d = dict(c)
        for k in ("unit_price", "total_materials", "fee_cny"):
            if d.get(k) is not None:
                d[k] = str(d[k])
        res_ser.append(d)
    state_of = {"pass": PASS, "fail": FAIL, "unverified": UNMEASURED}
    outs = []
    for c in top:
        for k in c["constraints"]:
            outs.append(O(k["rule"], state_of[k["result"]], "%s：需求 %s，实际 %s（%s）" % (
                k["name"], k["required"], k["actual"], k["note"]), gating=(k["rule"] != "LDO-04"),    # LDO-04 是经验阈值提示，不计入退出码
                evidence=[k.get("evidence")], code=c["code"], rank=c["rank"]))
        if c["live_verified"]:
            outs.append(O("STK-01", PASS, "装配库存 %s ≥ 需求 %d" % (c["stock"], qty), evidence=[c["evidence"]["live"]],
                          code=c["code"], rank=c["rank"]))
        else:
            outs.append(O("STK-01", UNMEASURED, "没有实时装配库存，库存、价格、库类型都未核实", evidence=[c["evidence"]["live"]],
                          code=c["code"], rank=c["rank"]))
    outs.append(O("RNK-01", PASS if top else FAIL, ("给出 %d 个带引用排序的候选" % len(top)) if top else "没有任何候选通过全部硬约束与实时核实"))
    outs.append(O("LCY-01", UNMEASURED, "生命周期没有数据源（Nexar 未接入），永久未核实；不计入退出码", permanent=True))
    return {
        "outcomes": outs, "verdict": summarize(outs),
        "kind": "select", "started_at": started, "finished_at": fmt_ts(),
        "requirement": {k: (str(v) if isinstance(v, Decimal) else v) for k, v in req.items() if k != "raw"},
        "requirement_raw": req["raw"],
        "retrieval": {"snapshot_rows": len(snap_rows), "pool_after_dedupe": len(pool),
                      "live_verified": verified, "passed": len(passed), "rejected": len(rejected)},
        "candidates": res_ser, "rejected": rejected[:60],
        "shortfall": (None if len(top) >= req["top_n"] else
                      "只有 %d 个候选通过全部硬约束与实时核实（需要 %d 个），未放宽任何约束。" % (len(top), req["top_n"])),
    }
