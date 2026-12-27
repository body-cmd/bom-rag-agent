"""类目登记：每个类目的关键参数及比对方式，用于替代件检索和选型约束检查。

只登记了三类：贴片电阻、MLCC、LDO。其他类目没有登记关键参数，替代件一律归为「需人工复核」。
参数名取自 JLCPCB 属性原文（3b 接口 attributes 与快照 attributes 命名一致）。
"""
from decimal import Decimal

from .util import is_range, parse_quantity

# 参数规格: (属性名, 模式, 单位, 不满足时的处理)
#  模式 eq: 数值相等；ge: 候选 >= 原件；le: 候选 <= 原件；str: 字符串相等
#  处理 exclude: 直接排除候选；review: 候选保留，归「需人工复核」
SPECS = {
    "resistor": {
        "label": "贴片电阻",
        "type_name": "Chip Resistor - Surface Mount",
        "params": [("Resistance", "eq", "Ω", "exclude"),
                   ("Tolerance", "le", "%", "review"),
                   ("Power(Watts)", "ge", "W", "review")],
        "sql_eq": ["Resistance"],
    },
    "mlcc": {
        "label": "MLCC 贴片电容",
        "type_name": "Multilayer Ceramic Capacitors MLCC - SMD/SMT",
        "params": [("Capacitance", "eq", "F", "exclude"),
                   ("Voltage Rating", "ge", "V", "exclude"),
                   ("Temperature Coefficient", "str", None, "review"),
                   ("Tolerance", "le", "%", "review")],
        "sql_eq": ["Capacitance"],
    },
    "ldo": {
        "label": "LDO 线性稳压器",
        "type_name": "Voltage Regulators - Linear, Low Drop Out (LDO) Regulators",
        "params": [("Output Type", "str", None, "exclude"),
                   ("Output Voltage", "str", None, "exclude"),
                   ("Output Current", "ge", "A", "exclude"),
                   ("Voltage - Supply", "ge", "V", "review"),
                   ("Voltage Dropout", "le", "V", "review")],
        "sql_eq": ["Output Voltage", "Output Type"],
    },
}


def category_of_type_name(type_name):
    for key, spec in SPECS.items():
        if spec["type_name"] == type_name:
            return key
    return None


def _cmp(mode, unit, a, b):
    """a = 原件值文本，b = 候选值文本。返回 ('ok'|'worse'|'diff'|'missing', 说明)。"""
    if a in (None, "") or b in (None, ""):
        return "missing", "属性缺失（原件=%r，候选=%r）" % (a, b)
    if mode == "str":
        return ("ok", "相同") if str(a).strip() == str(b).strip() else ("diff", "不同：%s → %s" % (a, b))
    qa, qb = parse_quantity(a, unit), parse_quantity(b, unit)
    if qa is None or qb is None or is_range(a) or is_range(b):
        return "missing", "无法解析为数值（原件=%r，候选=%r）" % (a, b)
    va, vb = qa[0], qb[0]
    if mode == "eq":
        return ("ok", "相等") if va == vb else ("diff", "数值不同：%s → %s" % (a, b))
    if mode == "ge":
        return ("ok", "候选 %s ≥ 原件 %s" % (b, a)) if vb >= va else ("worse", "候选 %s < 原件 %s" % (b, a))
    if mode == "le":
        return ("ok", "候选 %s ≤ 原件 %s" % (b, a)) if vb <= va else ("worse", "候选 %s > 原件 %s" % (b, a))
    return "missing", "未知比对模式"


def compare_alternative(cat_key, orig_attrs, cand_attrs):
    """返回 (verdict, rows)。verdict: 'exclude' | 'review' | 'verify'。

    rows: 逐参数比对记录 [{param, original, candidate, result, note}]。
    verify（建议验证）= 全部登记参数核对一致或更优。review = 有参数缺失、或字符串型参数不同。
    """
    spec = SPECS[cat_key]
    rows, verdict = [], "verify"
    for name, mode, unit, on_bad in spec["params"]:
        a, b = orig_attrs.get(name), cand_attrs.get(name)
        res, note = _cmp(mode, unit, a, b)
        rows.append({"param": name, "original": a, "candidate": b, "result": res, "note": note})
        if res == "ok":
            continue
        if res == "missing":
            if verdict == "verify":
                verdict = "review"
        elif on_bad == "exclude":
            return "exclude", rows
        elif verdict == "verify":
            verdict = "review"
    return verdict, rows


# ---------- 选型需求约束（LDO 等） ----------
def check_ldo(req, attrs, rules_params):
    """按 LDO-01..04 检查候选。req: {vin, vout, iout_a}（Decimal 或 None）。

    返回 constraint 记录列表 [{rule, name, required, actual, result: pass|fail|unverified, note}]。
    """
    out = []
    vin, vout, iout = req.get("vin"), req.get("vout"), req.get("iout_a")

    # 输出电压 / 类型
    ov = attrs.get("Output Voltage")
    ot = attrs.get("Output Type")
    q = parse_quantity(ov, "V") if ov and not is_range(ov) else None
    if vout is not None:
        if ot and ot != "Fixed":
            out.append({"rule": "LDO-01", "name": "输出类型", "required": "Fixed（MVP 只支持固定输出）",
                        "actual": ot, "result": "fail", "note": "非固定输出，MVP 不处理可调型"})
        elif q is None:
            out.append({"rule": "LDO-01", "name": "输出电压", "required": "%sV" % vout,
                        "actual": ov, "result": "unverified", "note": "输出电压属性缺失或无法解析"})
        else:
            ok = q[0] == vout
            out.append({"rule": "LDO-01", "name": "输出电压", "required": "%sV" % vout, "actual": ov,
                        "result": "pass" if ok else "fail", "note": "属性值与需求%s" % ("一致" if ok else "不一致")})

    # 压差
    dv = attrs.get("Voltage Dropout")
    qd = parse_quantity(dv, "V") if dv else None
    if vin is not None and vout is not None:
        if qd is None:
            out.append({"rule": "LDO-01", "name": "压差余量", "required": "Vin-Vout=%sV ≥ 压差" % (vin - vout),
                        "actual": dv, "result": "unverified", "note": "压差属性缺失或无法解析"})
        else:
            at = None
            if dv and "@" in dv:
                at = parse_quantity(dv.split("@", 1)[1].strip("()"), "A")
            head = vin - vout
            if at is not None and iout is not None and at[0] < iout:
                out.append({"rule": "LDO-01", "name": "压差余量", "required": "Vin-Vout=%sV ≥ 压差" % head,
                            "actual": dv, "result": "unverified",
                            "note": "压差是在 %sA 下给出，低于需求电流 %sA，不能据此判定" % (at[0], iout)})
            else:
                ok = head >= qd[0]
                out.append({"rule": "LDO-01", "name": "压差余量", "required": "Vin-Vout=%sV ≥ 压差" % head,
                            "actual": dv, "result": "pass" if ok else "fail",
                            "note": "余量 %sV" % (head - qd[0])})

    # 输入电压上限
    vs = attrs.get("Voltage - Supply")
    qv = parse_quantity(vs, "V") if vs else None
    if vin is not None:
        if qv is None:
            out.append({"rule": "LDO-02", "name": "输入电压上限", "required": "≥ %sV" % vin,
                        "actual": vs, "result": "unverified", "note": "属性缺失或无法解析"})
        else:
            ok = qv[0] >= vin
            out.append({"rule": "LDO-02", "name": "输入电压上限", "required": "≥ %sV" % vin, "actual": vs,
                        "result": "pass" if ok else "fail", "note": "按字段名「Voltage - Supply」解读，含义未核实"})

    # 输出电流
    oc = attrs.get("Output Current")
    qc = parse_quantity(oc, "A") if oc else None
    if iout is not None:
        if qc is None:
            out.append({"rule": "LDO-03", "name": "输出电流", "required": "≥ %sA" % iout,
                        "actual": oc, "result": "unverified", "note": "属性缺失或无法解析"})
        else:
            ok = qc[0] >= iout
            out.append({"rule": "LDO-03", "name": "输出电流", "required": "≥ %sA" % iout, "actual": oc,
                        "result": "pass" if ok else "fail", "note": "额定值，不含热降额"})

    # 耗散功率（提示，不淘汰）
    if None not in (vin, vout, iout):
        p = (vin - vout) * iout
        warn = Decimal(str(rules_params.get("warn_watts", 0.5)))
        out.append({"rule": "LDO-04", "name": "耗散功率", "required": "P=(Vin-Vout)×Iout ≤ %sW 为宜" % warn,
                    "actual": "%s W" % p.quantize(Decimal("0.001")),
                    "result": "pass" if p <= warn else "unverified",
                    "note": ("低于项目阈值" if p <= warn else "超过项目阈值，需人工热设计复核（封装热阻未核实）")})
    return out


def compare_generic(orig_attrs, cand_attrs, min_common=3):
    """未登记类目的保守比对：两边都有的属性必须逐项完全相同，且至少有 min_common 项可比；否则排除。

    原件有而候选缺的属性记为「属性缺失」。结论永远是 review（需人工复核），不会给出「建议验证」。
    """
    rows = []
    common = [k for k in orig_attrs if k in cand_attrs]
    if len(common) < min_common:
        return "exclude", [{"param": "（可比属性不足）", "original": str(len(common)), "candidate": "—",
                            "result": "diff", "note": "两边共有的属性只有 %d 项，少于 %d，无法判断，已排除" % (len(common), min_common)}]
    for k in common:
        same = str(orig_attrs[k]).strip() == str(cand_attrs[k]).strip()
        rows.append({"param": k, "original": orig_attrs[k], "candidate": cand_attrs[k],
                     "result": "ok" if same else "diff", "note": "相同" if same else "不同"})
        if not same:
            return "exclude", rows
    for k in orig_attrs:
        if k not in cand_attrs:
            rows.append({"param": k, "original": orig_attrs[k], "candidate": None, "result": "missing",
                         "note": "候选缺少该属性"})
    return "review", rows
