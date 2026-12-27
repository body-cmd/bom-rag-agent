"""约束检查：对单个 BOM 行执行规则库里的 line 级规则，输出带规则编号与证据编号的 finding。

severity 取值：info（提示）/ warn（需关注）/ risk（风险）/ block（阻断可贴性）。
"""
import re

from .util import norm_model, norm_package, parse_quantity, ts_from_epoch, now_bj
from .verdict import FAIL, PASS, UNMEASURED, outcome as O

# BOM 备注里出现这些词，说明用户自己怀疑该件停产/不推荐新设计：本工具没有生命周期数据源，只能标记「未核实」。
EOL_RE = re.compile(r"停产|停止生产|不推荐新设计|\bEOL\b|\bNRND\b|end of life|obsolete", re.I)


def norm_library_label(text):
    """BOM 里用户声明的库类型 → base / expand / None（无法识别）。"""
    t = (text or "").strip().lower()
    if not t:
        return None
    if "base" in t or "basic" in t or "基础" in t:
        return "base"
    if "ext" in t or "expand" in t or "扩展" in t:
        return "expand"
    return None


def F(rule, severity, text, evidence=None):
    return {"rule": rule, "severity": severity, "text": text,
            "evidence": [e for e in (evidence or []) if e]}


VALUE_ATTRS = (("Resistance", "Ω"), ("Capacitance", "F"), ("Frequency", "Hz"))


def _value_attr_for(asm_attrs, unit):
    """BOM 里的「值」解析出某单位后，在实时属性中找对应属性名。"""
    for name, u in VALUE_ATTRS:
        if u == unit and name in asm_attrs:
            return name
    return None


def check_line(rules, line, asm, retail, snap_row, need_total, need_row, boards, rules_on=True):
    """返回 (verdict, findings, info)；info["outcomes"] 是带 rule_id 与三态的检查项列表。

    line: 解析后的 BOM 行；asm: live.assembly 结果；retail: live.retail 结果；
    snap_row: 快照行或 None；need_total: 该 C 码累计需求量（含板数）。
    rules_on=False 是 A/B 对照里的 A 组：只检查库存（STK-01/STK-03），不执行其余规则，也不写其余 finding 的裁决。
    """
    verdict, fs, outs = _check_line(rules, line, asm, retail, snap_row, need_total, need_row, boards, rules_on)
    return verdict, fs, {"outcomes": outs}


def _check_line(rules, line, asm, retail, snap_row, need_total, need_row, boards, rules_on):
    fs = []
    outs = []
    ev_asm = asm.get("evidence") if asm else None
    ev_ret = retail.get("evidence") if retail else None
    ev_snap = (snap_row or {}).get("evidence")

    # ---- 实时源是否可用 ----
    if not asm["ok"]:
        fs.append(F("STK-01", "risk",
                    "装配库存实时查询失败：%s。已降级，本行可贴性「未核实」。" % asm["error"], [ev_asm]))
        outs.append(O("STK-01", UNMEASURED, "装配库存接口失败或无记录（%s），库存无法判定" % asm["error"], evidence=[ev_asm]))
        if snap_row:
            fs.append(F("SNP-01", "info",
                        "仅有快照数据（库存 %s，抓取于 %s），不能作为可贴性依据。" %
                        (snap_row["stock"], ts_from_epoch(snap_row["fetched_at"]).strftime("%Y-%m-%d")),
                        [ev_snap]))
        _eol_note(line, outs, rules_on)
        return "未核实", fs, outs

    if not asm["found"]:
        fs.append(F("STK-03", "block", "装配库（3b）按 C 码 %s 查询没有返回该编码，判为未找到。" % asm["code"], [ev_asm]))
        outs.append(O("STK-03", FAIL, "装配库按 C 码 %s 查询未返回该编码" % asm["code"], evidence=[ev_asm]))
        fs.append(F("STK-04", "info",
                    "官方途径：预订购（到货后才可用于装配订单）、全球采购（官方写明周期 9-15 天）、寄售、新品申请；本工具只提示，不下单。",
                    []))
        _eol_note(line, outs, rules_on)
        return "未找到", fs, outs

    stock = asm["stock"]
    # ---- 基础/扩展 ----
    if asm["library_type"] == "base":
        fs.append(F("LIB-01", "info", "基础库，无上料费。", [ev_asm]))
    elif asm["library_type"] == "expand" and asm["preferred"]:
        fs.append(F("LIB-02", "info", "优选扩展库：官方说明经济型 PCBA 免上料费；按 FEE-01 默认不计入替代费。", [ev_asm]))
    elif asm["library_type"] == "expand":
        fs.append(F("LIB-01", "info", "扩展库（非优选）：计入替代费种类数（FEE-01）。", [ev_asm]))
    else:
        fs.append(F("LIB-01", "warn", "库类型字段异常：%r，未核实。" % asm["library_type"], [ev_asm]))
    if rules_on:
        declared = norm_library_label(line.get("library"))
        if asm["library_type"] not in ("base", "expand"):
            outs.append(O("LIB-01", UNMEASURED, "接口库类型字段异常：%r" % asm["library_type"], evidence=[ev_asm]))
        elif line.get("library") and declared is None:
            outs.append(O("LIB-01", UNMEASURED, "BOM 声明的库类型 %r 无法识别，未与接口比对" % line["library"],
                          gating=False, evidence=[ev_asm]))
        elif declared and declared != asm["library_type"]:
            fs.append(F("LIB-01", "warn", "BOM 声明库类型为 %r，接口返回 %r，不一致（计费与替代费会受影响）。" %
                        (line["library"], asm["library_type"]), [ev_asm]))
            outs.append(O("LIB-01", FAIL, "BOM 声明 %s，接口返回 %s" % (declared, asm["library_type"]), evidence=[ev_asm]))
        else:
            outs.append(O("LIB-01", PASS, "库类型 %s%s" % (asm["library_type"],
                                                        "（与 BOM 声明一致）" if declared else "（BOM 未声明）"),
                          evidence=[ev_asm]))

    # ---- 库存（只看装配库存）----
    verdict = "可贴"
    if stock == 0:
        verdict = "缺货"
        fs.append(F("STK-01", "block", "装配库存 0，需求 %d，缺货。" % need_total, [ev_asm]))
        outs.append(O("STK-01", FAIL, "装配库存 0，需求 %d" % need_total, evidence=[ev_asm]))
    elif stock < need_total:
        verdict = "库存不足"
        fs.append(F("STK-01", "block", "装配库存 %d 小于需求 %d（该 C 码累计），库存不足。" % (stock, need_total), [ev_asm]))
        outs.append(O("STK-01", FAIL, "装配库存 %d < 需求 %d" % (stock, need_total), evidence=[ev_asm]))
    else:
        outs.append(O("STK-01", PASS, "装配库存 %d ≥ 需求 %d" % (stock, need_total), evidence=[ev_asm]))
        factor = rules.params("STK-02").get("factor", 10)
        if stock < need_total * factor:
            fs.append(F("STK-02", "warn",
                        "装配库存 %d 虽够用，但不足需求 %d 的 %s 倍，余量偏低（项目经验阈值）。" %
                        (stock, need_total, factor), [ev_asm]))
            if rules_on:
                outs.append(O("STK-02", FAIL, "库存余量不足 %s 倍（经验阈值，咨询性）" % factor, gating=False, evidence=[ev_asm]))
        elif rules_on:
            outs.append(O("STK-02", PASS, "库存余量 ≥ %s 倍" % factor, gating=False, evidence=[ev_asm]))
    if verdict in ("缺货", "库存不足"):
        fs.append(F("STK-04", "info",
                    "官方途径：预订购（到货后才可用于装配订单）、全球采购（官方写明周期 9-15 天）、寄售；本工具只提示，不下单。", []))

    # ---- 两个库存池 ----
    if retail and retail["ok"] and retail["found"]:
        if retail["stock"] < need_total <= stock:
            fs.append(F("STK-05", "info",
                        "LCSC 零售库存 %d 小于需求 %d，但装配库存 %d 充足；两个池不同，可贴性以装配库存为准。" %
                        (retail["stock"], need_total, stock), [ev_ret, ev_asm]))
        elif stock < need_total <= retail["stock"]:
            fs.append(F("STK-05", "warn",
                        "LCSC 零售库存 %d 够用，但装配库存 %d 不足；零售库存不能用于 SMT 贴片。" %
                        (retail["stock"], stock), [ev_ret, ev_asm]))
    elif retail and not retail.get("skipped") and not retail["ok"]:
        fs.append(F("STK-05", "info", "LCSC 零售库存（3a）查询失败：%s；不影响可贴性判断。" % retail["error"], [ev_ret]))

    # ---- 封装 ----
    bf = norm_package(line["footprint"])
    lp = norm_package(asm["package"])
    if not bf:
        fs.append(F("PKG-01", "info", "BOM 未填封装，无法与库内封装 %s 比对。" % asm["package"], [ev_asm]))
        if rules_on:
            outs.append(O("PKG-01", UNMEASURED, "BOM 未填封装，无法比对库内封装 %s" % asm["package"], evidence=[ev_asm]))
    elif bf and lp and (bf in lp or lp in bf):
        if rules_on:
            outs.append(O("PKG-01", PASS, "BOM 封装 %r 与库内 %r 一致" % (line["footprint"], asm["package"]), evidence=[ev_asm]))
    else:
        fs.append(F("PKG-01", "warn",
                    "BOM 封装 %r 与库内封装 %r 不一致，需人工核对。" % (line["footprint"], asm["package"]), [ev_asm]))
        if rules_on:
            outs.append(O("PKG-01", FAIL, "BOM 封装 %r 与库内 %r 不一致" % (line["footprint"], asm["package"]), evidence=[ev_asm]))

    # ---- 型号/值 ----
    model = line["model"]
    if model:
        nm, na = norm_model(model), norm_model(asm["model"])
        matched = bool(nm and na and ((len(nm) >= 4 and nm in na) or (len(na) >= 4 and na in nm)))
        if matched:
            if rules_on:
                outs.append(O("MAT-01", PASS, "BOM 型号 %r 与库内型号一致" % model, evidence=[ev_asm]))
        else:
            q, q_unit = None, None
            for u in ("Ω", "F", "Hz"):
                q = parse_quantity(model.split("/")[0].strip(), u)
                if q and q[1] == u:
                    q_unit = u
                    break
                q = None
            attr = _value_attr_for(asm["attrs"], q_unit) if q else None
            if q and attr:
                unit = q_unit
                av = parse_quantity(asm["attrs"].get(attr), unit)
                if av and av[0] == q[0]:
                    if rules_on:
                        outs.append(O("MAT-01", PASS, "BOM 值 %r 与属性 %s 一致" % (model, attr), evidence=[ev_asm]))
                elif av:
                    fs.append(F("MAT-01", "warn",
                                "BOM 值 %r 与 C 码 %s 的属性 %s=%r 不一致，C 码可能填错。" %
                                (model, asm["code"], attr, asm["attrs"].get(attr)), [ev_asm]))
                    if rules_on:
                        outs.append(O("MAT-01", FAIL, "BOM 值 %r 与属性 %s=%r 不一致" % (model, attr, asm["attrs"].get(attr)),
                                      evidence=[ev_asm]))
                else:
                    fs.append(F("MAT-01", "info", "属性 %s 无法解析，值未核对。" % attr, [ev_asm]))
                    if rules_on:
                        outs.append(O("MAT-01", UNMEASURED, "属性 %s 无法解析，值未核对" % attr, gating=False, evidence=[ev_asm]))
            elif q:
                fs.append(F("MAT-01", "info",
                            "BOM 值 %r 无法与库内属性比对（该类目没有可比的值属性），未核对。" % model, [ev_asm]))
                if rules_on:
                    outs.append(O("MAT-01", UNMEASURED, "BOM 值 %r 无可比的库内属性，未核对" % model, gating=False, evidence=[ev_asm]))
            else:
                fs.append(F("MAT-01", "warn",
                            "BOM 型号 %r 与 C 码 %s 的库内型号 %r 不一致，需人工复核。" %
                            (model, asm["code"], asm["model"]), [ev_asm]))
                if rules_on:
                    outs.append(O("MAT-01", FAIL, "BOM 型号 %r 与库内型号 %r 不一致" % (model, asm["model"]), evidence=[ev_asm]))

    # ---- 封装类提示 ----
    pats = rules.params("PKG-03").get("patterns", [])
    if any(p in (asm["package"] or "").upper() for p in pats):
        fs.append(F("PKG-03", "info", "封装 %s 属于焊点不可见的无引脚类，官方要求 X-ray 检查（另收费，本工具不计价）。" %
                    asm["package"], [ev_asm]))
    if snap_row and snap_row.get("assembly_process") == "THT":
        fs.append(F("PKG-02", "warn",
                    "快照标注该件为插件（THT）：官方说明库中波峰焊类元件手工装配，另收人工费。该标志来自快照，未用实时接口核实。",
                    [ev_snap]))
        if rules_on:
            outs.append(O("PKG-02", FAIL, "快照标注为插件（THT），需手工装配（快照标志，未经实时核实）", gating=False, evidence=[ev_snap]))

    # ---- 快照一致性 ----
    if snap_row:
        max_days = rules.params("SNP-02").get("max_age_days", 30)
        age = (now_bj() - ts_from_epoch(snap_row["fetched_at"])).days
        if age > max_days:
            fs.append(F("SNP-02", "info",
                        "快照中该行抓取于 %s（距今 %d 天），其库存、价格仅作参考；本报告数值全部取自实时接口。" %
                        (ts_from_epoch(snap_row["fetched_at"]).strftime("%Y-%m-%d"), age), [ev_snap]))
        conf = []
        if snap_row["library_type"] != asm["library_type"]:
            conf.append("库类型 快照=%s 实时=%s" % (snap_row["library_type"], asm["library_type"]))
        if bool(snap_row["preferred"]) != bool(asm["preferred"]):
            conf.append("优选标记 快照=%s 实时=%s" % (snap_row["preferred"], asm["preferred"]))
        if norm_package(snap_row["package"]) != norm_package(asm["package"]):
            conf.append("封装 快照=%s 实时=%s" % (snap_row["package"], asm["package"]))
        if conf:
            fs.append(F("SNP-03", "warn", "快照与实时不一致（%s），以实时为准。" % "；".join(conf), [ev_snap, ev_asm]))
        if rules_on:
            outs.append(O("SNP-03", FAIL if conf else PASS, ("快照与实时不一致：" + "；".join(conf)) if conf else "快照与实时一致",
                          gating=False, evidence=[ev_snap, ev_asm]))
    _eol_note(line, outs, rules_on)
    return verdict, fs, outs


def _eol_note(line, outs, rules_on):
    """BOM 备注声称停产/不推荐新设计：没有生命周期数据源，只能记 LCY-01 未核实（门控），不由本工具下结论。"""
    if rules_on and line.get("note") and EOL_RE.search(line["note"]):
        outs.append(O("LCY-01", UNMEASURED, "BOM 备注 %r 声称停产/不推荐新设计；本工具没有生命周期数据源，无法核实" % line["note"]))
