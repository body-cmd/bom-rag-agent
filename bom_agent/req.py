"""需求解析：自由文本或 YAML → 结构化约束。解析不出的字段不猜测，直接报告。"""
import os
import re
from decimal import Decimal

from . import miniyaml
from .util import parse_quantity

PKG_RE = re.compile(
    r"(SOT-?\d+(?:-\d+)?|SOIC-?\d+|SOP-?\d+|TSSOP-?\d+|SSOP-?\d+|TO-?\d+(?:-\d+)?|DFN-?\d+|QFN-?\d+|"
    r"LQFP-?\d+|0201|0402|0603|0805|1206|1210|2512)", re.I)
VV_RE = re.compile(r"(\d+(?:\.\d+)?)\s*V\s*(?:→|->|-->|到|转|至|to)\s*(\d+(?:\.\d+)?)\s*V", re.I)
I_RE = re.compile(r"(\d+(?:\.\d+)?)\s*(mA|A)\b", re.I)
QTY_RE = re.compile(r"(?:数量|qty|x|×)\s*[:=]?\s*(\d+)", re.I)


class ReqError(Exception):
    pass


def _norm_pkg(p):
    p = p.upper()
    return re.sub(r"^(SOT|SOIC|SOP|TSSOP|SSOP|TO|DFN|QFN|LQFP)-?(\d)", r"\1-\2", p)


def parse_requirement(arg):
    """arg: 文件路径（.yaml/.yml/.txt）或需求描述字符串。"""
    src = "text"
    text = arg
    data = {}
    if os.path.isfile(arg):
        src = "file:" + os.path.abspath(arg)
        with open(arg, encoding="utf-8") as f:
            text = f.read()
        if arg.lower().endswith((".yaml", ".yml")):
            data = miniyaml.loads(text) or {}
            if not isinstance(data, dict):
                raise ReqError("YAML 需求文件顶层必须是映射")
            return _from_yaml(data, src, text)
    return _from_text(text, src)


def _dec(x):
    return None if x is None else Decimal(str(x))


def _from_yaml(d, src, raw):
    req = {"source": src, "raw": raw, "category": d.get("category"),
           "vin": _dec(d.get("vin")), "vout": _dec(d.get("vout")),
           "package": d.get("package"), "library_preference": d.get("library_preference", "base"),
           "qty": int(d.get("qty", 100)), "top_n": int(d.get("top_n", 3)),
           "value": d.get("value"), "tolerance_max_pct": _dec(d.get("tolerance_max_pct")),
           "voltage_min": _dec(d.get("voltage_min")), "power_min_w": _dec(d.get("power_min_w"))}
    if d.get("iout_a") is not None:
        req["iout_a"] = _dec(d["iout_a"])
    elif d.get("iout_ma") is not None:
        req["iout_a"] = _dec(d["iout_ma"]) / Decimal(1000)
    else:
        req["iout_a"] = None
    _finish(req)
    return req


def extract_text(text):
    """规则（正则）抽取：原文没写的字段为 None，不填默认值。"""
    req = {"category": None, "vin": None, "vout": None, "iout_a": None, "package": None,
           "library_preference": "base" if re.search(r"基础库|basic|base", text, re.I) else None,
           "qty": None, "value": None, "tolerance_max_pct": None, "voltage_min": None, "power_min_w": None}
    m = VV_RE.search(text)
    if m:
        req["vin"], req["vout"] = Decimal(m.group(1)), Decimal(m.group(2))
    m = I_RE.search(text)
    if m:
        v = Decimal(m.group(1))
        req["iout_a"] = v / Decimal(1000) if m.group(2).lower() == "ma" else v
    m = PKG_RE.search(text)
    if m:
        req["package"] = _norm_pkg(m.group(1))
    m = QTY_RE.search(text)
    if m:
        req["qty"] = int(m.group(1))
    if re.search(r"LDO|线性稳压|低压差", text, re.I) or (req["vin"] and req["vout"]):
        req["category"] = "ldo"
    elif re.search(r"电阻|resistor", text, re.I):
        req["category"] = "resistor"
        q = re.search(r"(\d+(?:\.\d+)?\s*[pnuµmkKM]?\s*(?:Ω|ohm|欧)?)", text)
        if q:
            req["value"] = q.group(1).replace("欧", "Ω").replace(" ", "")
        t = re.search(r"[±]?\s*(\d+(?:\.\d+)?)\s*%", text)
        if t:
            req["tolerance_max_pct"] = Decimal(t.group(1))
    elif re.search(r"电容|capacitor|MLCC", text, re.I):
        req["category"] = "mlcc"
        q = re.search(r"(\d+(?:\.\d+)?\s*[pnuµ]F)", text, re.I)
        if q:
            req["value"] = q.group(1).replace(" ", "")
        vv = re.search(r"(\d+(?:\.\d+)?)\s*V\b", text)
        if vv:
            req["voltage_min"] = Decimal(vv.group(1))
    return req


def complete(fields, src, raw):
    """补默认值（需求量 100、候选数 3）并校验必要信息。fields 来自 extract_text 或模型解析合并结果。"""
    req = {"source": src, "raw": raw, "top_n": 3}
    req.update(fields)
    req["qty"] = req.get("qty") or 100
    _finish(req)
    return req


def _from_text(text, src):
    return complete(extract_text(text), src, text)


def _finish(req):
    if req["package"]:
        req["package"] = _norm_pkg(str(req["package"]))
    missing = []
    c = req["category"]
    if c is None:
        raise ReqError("无法确定器件类别。目前支持：ldo（需 Vin→Vout 和电流）、resistor、mlcc。需求原文：%r" % req["raw"][:120])
    if c == "ldo":
        for k, name in (("vin", "输入电压"), ("vout", "输出电压"), ("iout_a", "输出电流"), ("package", "封装")):
            if req[k] is None:
                missing.append(name)
    elif c == "resistor":
        for k, name in (("value", "阻值"), ("package", "封装")):
            if not req[k]:
                missing.append(name)
    elif c == "mlcc":
        for k, name in (("value", "容值"), ("package", "封装")):
            if not req[k]:
                missing.append(name)
    else:
        raise ReqError("不支持的类别 %r（支持 ldo / resistor / mlcc）" % c)
    if missing:
        raise ReqError("需求中缺少必要信息：%s。未猜测默认值，请补全。需求原文：%r" % ("、".join(missing), req["raw"][:120]))
    return req
