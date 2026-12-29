"""价格分档、小计与替代费计算。全部用 Decimal；替代费可由报告 JSON 独立重算。"""
from decimal import Decimal


FEE_NOTE = ("嘉立创国内经济型换料费（FEE-01）：非优选扩展库 20 元/种，基础库与 SMT 优选合作器件"
            "（优选扩展库）免收。国内标准型 8 元/种、海外经济型 3.07 美元/种仅供对照。")


def pick_tier(prices, qty):
    """prices: [(start, end, Decimal)]，end=-1 表示无上限。返回 (start, end, price) 或 None。"""
    for start, end, price in sorted(prices):
        if qty >= start and (end == -1 or qty <= end):
            return (start, end, price)
    return None


def tier_text(prices):
    parts = []
    for start, end, price in sorted(prices):
        rng = "%d+" % start if end == -1 else "%d-%d" % (start, end)
        parts.append("%s:%s" % (rng, format(price.normalize(), "f")))
    return "; ".join(parts)


def subtotal(qty, unit_price):
    return (Decimal(qty) * unit_price) if unit_price is not None else None


def compute_fee(items, per_extended, preferred_exempt):
    """items: [{ccode, library_type, preferred}]（每个 C 码一项或多项，函数内去重）。

    计费种类 = 去重后 library_type == 'expand' 的 C 码；preferred_exempt=True 时再排除优选扩展库。
    返回含完整计算依据的字典（可独立重算）。
    """
    seen = {}
    for it in items:
        if it.get("library_type") == "expand" and it.get("ccode"):
            seen[it["ccode"]] = bool(it.get("preferred"))
    extended = sorted(seen)
    exempt = sorted(c for c in extended if seen[c]) if preferred_exempt else []
    charged = [c for c in extended if c not in exempt]
    per = Decimal(str(per_extended))
    return {
        "formula": "替代费 = 计费扩展库料号种类数 × 单价",
        "unit_cny": str(per), "preferred_exempt": bool(preferred_exempt),
        "extended_codes": extended, "exempt_preferred_codes": exempt,
        "charged_codes": charged, "charged_count": len(charged),
        "total_cny": str(per * len(charged)),
        "if_preferred_charged_total_cny": str(per * len(extended)),
    }
