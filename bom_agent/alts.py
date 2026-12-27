"""替代件检索：快照检索候选 → 实时（3b）核实库存与属性 → 参数比对 → 带引用排序。

替代件只分两档：
  建议验证：同类目、同封装，登记的关键参数全部核对为一致或更优。
  需人工复核：有关键参数缺失、字符串型参数不同、类目没有登记关键参数，或封装写法不同。
两档都不是「可直接替换」的结论：属性表不包含引脚排列、热设计、外围元件要求、认证等。
"""
from decimal import Decimal

from .categories import SPECS, category_of_type_name, compare_alternative, compare_generic
from .pricing import pick_tier
from .util import norm_model, norm_package

TIER_VERIFY = "建议验证"
TIER_REVIEW = "需人工复核"
CAUTION = ("参数相同或更优不等于可直接替换：引脚排列、焊盘/封装细节、温度特性、外围元件要求、"
           "品牌与认证均未被属性表覆盖，必须对照数据手册复核。")


def _rank_key(c, need, factor):
    lib = c["library_type"]
    fee_free = (lib == "base") or c["preferred"]
    margin_ok = c["stock"] >= need * factor
    price = c["unit_price"] if c["unit_price"] is not None else Decimal("1e9")
    return (0 if c["tier"] == TIER_VERIFY else 1,       # 替代件先按档位
            0 if lib == "base" else (1 if c["preferred"] else 2),
            0 if margin_ok else 1,
            0 if fee_free else 1,
            price, -c["stock"])


def find_alternatives(ctx, code, orig_snap, orig_asm, need, purpose, top_n=3):
    """purpose: 'shortage'（原件缺货/库存不足/未找到）或 'fee'（原件为需计费的扩展库，找免替代费的候选）。

    返回 {orig, category, tried, accepted, rejected, candidates[], note}。
    """
    tr = ctx.trace
    type_name = (orig_asm or {}).get("type_name") if (orig_asm or {}).get("found") else None
    package = (orig_asm or {}).get("package") if (orig_asm or {}).get("found") else None
    attrs = (orig_asm or {}).get("attrs") if (orig_asm or {}).get("found") else None
    if orig_snap:
        type_name = type_name or orig_snap["type_name"]
        package = package or orig_snap["package"]
        attrs = attrs or orig_snap["attrs"]
    res = {"orig": code, "purpose": purpose, "category": None, "tried": 0, "accepted": 0,
           "rejected": [], "candidates": [], "note": None}
    if not ctx.snap:
        res["note"] = "没有可用的快照，无法检索替代件。"
        return res
    if not type_name or not package:
        res["note"] = "原件的类目/封装未知（实时与快照都没有该料），无法检索替代件。"
        return res
    cat = category_of_type_name(type_name)
    res["category"] = cat
    sql_eq = {}
    if cat:
        sql_eq = {k: attrs[k] for k in SPECS[cat]["sql_eq"] if attrs and attrs.get(k)}
    cands = ctx.snap.search(type_name, package=package, attr_eq=sql_eq,
                            min_stock=max(1, need), limit=400, tag="alts")
    tr.event("retrieve", "alts.snapshot_candidates",
             {"orig": code, "type_name": type_name, "package": package, "sql_eq": sql_eq, "need": need},
             {"rows": len(cands), "category_registered": bool(cat)}, [ctx.snap.last_evidence])
    seen_models, pool = set(), []
    for c in cands:
        if c["code"] == code:
            continue
        nm = norm_model(c["model"])
        if nm in seen_models:
            continue
        if purpose == "fee" and not (c["library_type"] == "base" or c["preferred"]):
            continue
        if cat:
            verdict, _ = compare_alternative(cat, attrs, c["attrs"])
        else:
            verdict, _ = compare_generic(attrs or {}, c["attrs"])
        if verdict == "exclude":
            res["rejected"].append({"code": c["code"], "reason": "快照属性比对不满足（%s）" %
                                    ("关键参数" if cat else "未登记类目：共有属性必须逐项相同")})
            continue
        seen_models.add(nm)
        pool.append(c)
    budget = ctx.rules.params("ALT-01").get("max_live_verify", 6)
    factor = ctx.rules.params("STK-02").get("factor", 10)
    accepted = []
    ctx.snap.note("alts_verified", {"orig": code}, [c["code"] for c in pool[:budget]], "alts")   # 仅用于抽取子集
    for c in pool[:budget]:
        res["tried"] += 1
        a = ctx.live.assembly(c["code"])
        if not a["ok"]:
            ctx.fail("3b", c["code"], a["error"])
        if not a["ok"] or not a["found"]:
            res["rejected"].append({"code": c["code"], "reason": "实时核实失败：%s" % (a["error"] or "未找到"),
                                    "evidence": a["evidence"]})
            continue
        if a["stock"] < need:
            res["rejected"].append({"code": c["code"], "reason": "装配库存 %d 小于需求 %d" % (a["stock"], need),
                                    "evidence": a["evidence"]})
            continue
        if purpose == "fee" and not (a["library_type"] == "base" or a["preferred"]):
            res["rejected"].append({"code": c["code"], "reason": "实时库类型为 %s，需计费" % a["library_type"],
                                    "evidence": a["evidence"]})
            continue
        rows, tier = [], TIER_REVIEW
        cattrs = a["attrs"] or c["attrs"]
        if cat:
            verdict, rows = compare_alternative(cat, attrs, cattrs)
        else:
            verdict, rows = compare_generic(attrs or {}, cattrs)
        if verdict == "exclude":
            res["rejected"].append({"code": c["code"], "reason": "实时属性不满足关键参数" if cat else
                                    "实时属性不满足（未登记类目：共有属性必须逐项相同）",
                                    "evidence": a["evidence"]})
            continue
        if cat:
            tier = TIER_VERIFY if verdict == "verify" else TIER_REVIEW
        if norm_package(a["package"]) != norm_package(package):
            tier = TIER_REVIEW
        tp = pick_tier(a["prices"], need)
        accepted.append({
            "code": c["code"], "model": a["model"], "brand": a["brand"], "package": a["package"],
            "library_type": a["library_type"], "preferred": a["preferred"], "stock": a["stock"],
            "unit_price": tp[2] if tp else None, "tier_range": ("%d-%s" % (tp[0], "∞" if tp[1] == -1 else tp[1])) if tp else None,
            "tier": tier, "compare": rows, "caution": CAUTION,
            "evidence": {"live": a["evidence"], "snapshot": c.get("evidence")},
            "query_time": a["query_time"],
        })
    accepted.sort(key=lambda x: _rank_key(x, need, factor))
    res["accepted"] = len(accepted)
    res["candidates"] = accepted[:top_n]
    for i, cnd in enumerate(res["candidates"], 1):
        cnd["rank"] = i
        cnd["rank_reasons"] = [
            {"factor": "档位", "value": cnd["tier"], "rule": "ALT-01"},
            {"factor": "库类型", "value": ("基础库" if cnd["library_type"] == "base" else
                                         ("优选扩展库" if cnd["preferred"] else "扩展库")), "rule": "RNK-01",
             "evidence": cnd["evidence"]["live"]},
            {"factor": "装配库存", "value": cnd["stock"], "rule": "STK-02", "evidence": cnd["evidence"]["live"]},
            {"factor": "单价(推定USD)", "value": (str(cnd["unit_price"]) if cnd["unit_price"] is not None else "未核实"),
             "rule": "PRC-01", "evidence": cnd["evidence"]["live"]},
        ]
    tr.event("decide", "alts.rank",
             {"orig": code, "purpose": purpose},
             {"tried": res["tried"], "accepted": res["accepted"],
              "top": [c["code"] for c in res["candidates"]]},
             [e for c in res["candidates"] for e in (c["evidence"]["live"], c["evidence"]["snapshot"]) if e])
    if not res["candidates"]:
        res["note"] = ("快照预筛后没有「库存 ≥ 需求量 %d、类目/封装一致、关键参数满足」的候选，未检索到替代件。" % need
                       if not pool else "没有通过实时核实的替代件（已核实 %d 个候选）。" % res["tried"])
    return res
