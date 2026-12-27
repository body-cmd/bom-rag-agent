"""自然语言需求 → 结构化约束：模型解析 + 原文落地校验 + 与规则（正则）抽取合并。

原则：
- 模型只是「建议」。每个模型给出的值都要在原文里找到依据（落地校验），找不到就丢弃并标注。
- 模型与规则抽取冲突时，以原文规则抽取为准并标注冲突。
- 模型只补规则抽取不到、但原文确实写了的字段。
- 模型不可用时降级为纯规则解析，并写明原因。
"""
import re
from decimal import Decimal

from .req import ReqError, _norm_pkg, chinese_qty, complete, extract_text
from .util import parse_quantity

SYSTEM = (
    "你是电子元器件选型需求的参数抽取器。只从用户原文抽取；原文没有明确写出的字段必须填 null，"
    "禁止猜测、禁止补默认值、禁止推荐料号。电压单位为伏(V)，电流统一换算成安培(A)（500mA 写 0.5）。"
    "只输出一个 JSON 对象，不要任何其他文字。")
SCHEMA = (
    '字段：{"category": "ldo"|"resistor"|"mlcc"|null, "vin_v": 数字|null, "vout_v": 数字|null, '
    '"iout_a": 数字|null, "package": 字符串|null, "library_preference": "base"|"any"|null, '
    '"qty": 整数|null, "value": 字符串|null（电阻如 "10kΩ"，电容如 "100nF"）, '
    '"tolerance_max_pct": 数字|null, "voltage_min_v": 数字|null, "power_min_w": 数字|null}。'
    "category 含义：ldo=线性稳压器/LDO，resistor=贴片电阻，mlcc=陶瓷电容。")

FIELDS = [  # (模型字段, 内部字段, 说明)
    ("category", "category", "类别"), ("vin_v", "vin", "输入电压 V"), ("vout_v", "vout", "输出电压 V"),
    ("iout_a", "iout_a", "输出电流 A"), ("package", "package", "封装"),
    ("library_preference", "library_preference", "库类型偏好"), ("qty", "qty", "需求量"),
    ("value", "value", "阻值/容值"), ("tolerance_max_pct", "tolerance_max_pct", "容差上限 %"),
    ("voltage_min_v", "voltage_min", "耐压下限 V"), ("power_min_w", "power_min_w", "功率下限 W"),
]
_NUM_RE = re.compile(r"\d+(?:\.\d+)?")


def _validate(data):
    if not isinstance(data, dict):
        return False, "返回的不是 JSON 对象"
    cat = data.get("category")
    if cat not in (None, "ldo", "resistor", "mlcc"):
        return False, "category 取值非法：%r" % (cat,)
    for k in ("vin_v", "vout_v", "iout_a", "tolerance_max_pct", "voltage_min_v", "power_min_w"):
        v = data.get(k)
        if v is not None and (isinstance(v, bool) or not isinstance(v, (int, float))):
            return False, "%s 必须是数字或 null：%r" % (k, v)
    q = data.get("qty")
    if q is not None and (isinstance(q, bool) or not isinstance(q, int)):
        return False, "qty 必须是整数或 null：%r" % (q,)
    return True, None


def _text_numbers(text):
    return {Decimal(x) for x in _NUM_RE.findall(text)}


def _grounded_number(v, text):
    """数值 v 是否能由原文里的某个数字乘 1 / 1000 / 0.001 得到（处理 mA↔A）。"""
    if v is None:
        return False
    d = Decimal(str(v))
    for n in _text_numbers(text):
        if d in (n, n / 1000, n * 1000):
            return True
    return False


def _grounded(field, v, text):
    if v is None:
        return False
    if field == "category":
        pats = {"ldo": r"LDO|线性|低压差|稳压|\d\s*V\s*(?:→|->|转|到|至|to)",
                "resistor": r"电阻|resistor|Ω|ohm|欧",
                "mlcc": r"电容|capacitor|MLCC|[pnuµ]F\b"}
        return bool(re.search(pats.get(v, "$^"), text, re.I))
    if field == "package":
        norm = lambda s: re.sub(r"[^0-9A-Z]", "", str(s).upper())
        return norm(v) in norm(text)
    if field == "library_preference":
        return v == "base" and bool(re.search(r"基础库|basic|base", text, re.I)) or v == "any"
    if field == "value":
        q = parse_quantity(str(v), "Ω") or parse_quantity(str(v), "F")
        if not q:
            return False
        mant = re.match(r"\d+(?:\.\d+)?", str(v).strip())
        return bool(mant) and Decimal(mant.group(0)) in _text_numbers(text)
    if field == "qty":
        d = Decimal(str(v))
        if d in _text_numbers(text):
            return True
        cq = chinese_qty(text)     # 「一颗」=1 这类中文数量词也是原文依据
        return cq is not None and Decimal(cq[0]) == d
    return _grounded_number(v, text)


def _same(a, b):
    if a is None or b is None:
        return a == b
    try:
        return Decimal(str(a)) == Decimal(str(b))
    except Exception:
        return str(a).upper() == str(b).upper()


def _norm_llm_value(field, v):
    if v is None:
        return None
    if field in ("vin", "vout", "iout_a", "tolerance_max_pct", "voltage_min", "power_min_w"):
        return Decimal(str(v))
    if field == "package":
        return _norm_pkg(str(v))
    if field == "qty":
        return int(v)
    if field == "library_preference":
        return "base" if v == "base" else None
    if field == "value":
        return str(v).replace(" ", "")
    return v


def parse_nl(text, llm, src="text"):
    """返回 (req, info)。info: {used_llm, status, rows[], call_ids, model, degrade_reason}。

    rows 每项：{field, label, llm, rules, adopted, basis}，用于打印供人工核对。
    """
    rx = extract_text(text)
    info = {"used_llm": False, "status": None, "rows": [], "call_ids": [], "model": None,
            "degrade_reason": None, "llm_raw": None}
    llm_vals = {}
    if llm is not None and llm.enabled():
        ok, why = llm.check_available()
        if not ok:
            info["degrade_reason"] = why
        else:
            res = llm.chat_json("nl_parse", SYSTEM, "用户需求原文：\n" + text + "\n\n" + SCHEMA, max_tokens=600,
                                validate=_validate)
            info["call_ids"] = res["call_ids"]
            info["model"] = res.get("model_returned") or llm.model
            if res["ok"]:
                info["used_llm"] = True
                info["llm_raw"] = res["data"]
                llm_vals = res["data"]
            else:
                info["degrade_reason"] = "模型调用失败：%s" % res["error"]
    elif llm is not None:
        info["degrade_reason"] = "已用 --llm off 关闭模型"
    final = {}
    for mf, f, label in FIELDS:
        rv = rx.get(f)
        raw_v = llm_vals.get(mf) if info["used_llm"] else None
        lv = _norm_llm_value(f, raw_v) if raw_v is not None else None
        grounded = _grounded(mf, raw_v, text) if raw_v is not None else False
        basis = ""
        if lv is not None and not grounded:
            basis = "模型值未在原文中找到依据，已丢弃"
            lv_used = None
        else:
            lv_used = lv
        if rv is not None and lv_used is not None:
            if _same(rv, lv_used):
                adopted, basis = rv, "模型与规则一致"
            else:
                adopted = rv
                basis = "冲突：以原文规则抽取为准"
                if f == "qty":
                    cq = chinese_qty(text)
                    if cq is not None and cq[0] == rv:
                        basis = "冲突：原文数量词「%s」即 %d，以原文为准（模型给出 %s）" % (cq[1], cq[0], lv_used)
        elif rv is not None:
            adopted = rv
            basis = basis or ("规则抽取（模型未给出）" if info["used_llm"] else "规则抽取（纯规则模式）")
        elif lv_used is not None:
            adopted, basis = lv_used, "仅模型解析，已通过原文落地校验"
        else:
            adopted = None
            basis = basis or ("原文未提及" if (rv is None and raw_v is None) else basis)
        final[f] = adopted
        if adopted is not None or lv is not None or rv is not None:
            info["rows"].append({"field": mf, "label": label,
                                 "llm": (str(raw_v) if raw_v is not None else None),
                                 "rules": (str(rv) if rv is not None else None),
                                 "adopted": (str(adopted) if adopted is not None else None), "basis": basis})
    info["status"] = "llm+rules" if info["used_llm"] else "rules_only"
    req = complete(final, src, text)
    return req, info


def render_table(info):
    """供终端和报告打印的解析核对表。"""
    from .cli_table import table
    rows = [[r["field"], r["llm"] or "—", r["rules"] or "—", r["adopted"] or "—", r["basis"]] for r in info["rows"]]
    return table(["字段", "模型解析", "规则抽取", "采用", "依据"], rows)
