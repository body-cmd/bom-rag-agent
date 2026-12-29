"""通用工具：北京时间、单位解析、型号规范化。仅用标准库。"""
import datetime
import re
from decimal import Decimal, InvalidOperation

BJ = datetime.timezone(datetime.timedelta(hours=8))
VERSION = "0.2.3"
TOOL_UA = "bom-agent/0.1 (read-only; no login; contest-mvp)"

C_CODE_RE = re.compile(r"^C\d{2,10}$")
C_CODE_NUM_RE = re.compile(r"^\d{2,10}$")
C_CODE_TOKEN_RE = re.compile(r"\bC\d{2,10}\b")


def now_bj():
    return datetime.datetime.now(BJ)


def fmt_ts(dt=None):
    dt = dt or now_bj()
    return dt.strftime("%Y-%m-%d %H:%M:%S UTC+8")


def ts_from_epoch(epoch):
    return datetime.datetime.fromtimestamp(int(epoch), BJ)


_SI = {
    "p": Decimal("1e-12"), "n": Decimal("1e-9"), "u": Decimal("1e-6"),
    "µ": Decimal("1e-6"), "μ": Decimal("1e-6"), "m": Decimal("1e-3"),
    "": Decimal(1), "k": Decimal("1e3"), "K": Decimal("1e3"),
    "M": Decimal("1e6"), "G": Decimal("1e9"),
}
_Q_RE = re.compile(
    r"\s*[±+\-]?\s*(\d+(?:\.\d+)?)\s*([pnuµμmkKMG]?)\s*(Ω|ohm|Ohm|F|V|A|W|Hz|%|℃)?")


def parse_quantity(text, unit=None):
    """解析 "3.3V" "500mA" "10kΩ" "1.1V@(800mA)" 中开头的第一个量。

    返回 (Decimal 基本单位值, 单位) 或 None。unit 给定时，写了单位但与 unit 不一致则返回 None；
    没写单位的纯数字（可带 SI 前缀，如 "10k"）按 unit 处理。区间 "1.2V~37V" 只取下限，调用方用 is_range 判断。
    """
    if text is None:
        return None
    m = _Q_RE.match(str(text))
    if not m:
        return None
    num, prefix, u = m.group(1), m.group(2), m.group(3)
    if u in ("ohm", "Ohm"):
        u = "Ω"
    if unit:
        want = "Ω" if unit in ("ohm", "Ohm") else unit
        if u is not None and u != want:
            return None
    try:
        value = Decimal(num) * _SI.get(prefix, Decimal(1))
    except InvalidOperation:
        return None
    return value, (u or unit)


def is_range(text):
    return text is not None and "~" in str(text)


def norm_model(text):
    """型号规范化：大写，去掉非字母数字字符。用于型号比对（不是语义等价判断）。"""
    return re.sub(r"[^0-9A-Z\u4e00-\u9fff]", "", str(text or "").upper())


def norm_package(text):
    """封装规范化：大写，去空白与括号内尺寸。"LQFP-48(7x7)" -> "LQFP-48"。"""
    s = str(text or "").upper().strip()
    s = s.replace("插件", "PLUGIN")  # 快照用中文「插件」，实时接口用 Plugin
    s = re.sub(r"\(.*?\)", "", s)
    s = re.sub(r"[\s_]", "", s)
    return s


def fmt_decimal(d, places=6):
    if d is None:
        return ""
    q = Decimal(1).scaleb(-places)
    s = format(d.quantize(q), "f")
    if "." in s:
        s = s.rstrip("0").rstrip(".")
    return s or "0"
