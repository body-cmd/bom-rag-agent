"""BOM CSV 解析与清洗：容错 malformed 行；每行保留原始行号与清洗说明。

约定：行号 = 原始文件中该记录的起始行号（从 1 开始，含表头行）。
不猜测：字段数超出表头（常见于位号列表没加引号）的行直接判为无效，不自动合并。
"""
import csv
import io
import re
import unicodedata

from .util import C_CODE_NUM_RE, C_CODE_RE

CTRL_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
ZW_RE = re.compile(r"[\u200b-\u200f\u2060\ufeff]")
RANGE_RE = re.compile(r"^([A-Za-z]+)(\d+)\s*[-~]\s*([A-Za-z]*)(\d+)$")

ALIASES = {
    "designator": ["designator", "designators", "位号", "reference", "references", "ref",
                   "refdes", "ref des", "reference designator"],
    "model": ["comment", "comments", "model", "型号", "value", "值", "part", "mpn", "规格",
              "name", "名称", "part number", "manufacturer part number", "description"],
    "footprint": ["footprint", "封装", "package", "pattern", "封装形式"],
    "ccode": ["lcsc part #", "lcsc part", "lcsc", "lcsc part number", "c code", "ccode", "c码",
              "c编码", "立创编号", "商城编号", "立创商城编号", "jlcpcb part #", "jlcpcb part",
              "supplier part", "supplier part number", "供应商编号", "供应商料号"],
    "qty": ["quantity", "qty", "数量", "count", "用量"],
    # 可选列：用户声明的库类型（用于与接口比对）、备注（用于识别「疑似停产」声明）
    "library": ["library", "library type", "lib type", "库类型", "基础/扩展", "基础扩展"],
    "note": ["note", "notes", "备注", "remark", "remarks"],
}


class BomError(Exception):
    pass


def _clean_text(s, notes, field):
    orig = s
    removed = sorted({"U+%04X" % ord(ch) for ch in CTRL_RE.findall(s)} |
                     {"U+%04X" % ord(ch) for ch in ZW_RE.findall(s)})
    s = CTRL_RE.sub("", s)
    s = ZW_RE.sub("", s)
    if "\xa0" in s:
        s = s.replace("\xa0", " ")
        removed.append("U+00A0→空格")
    s = re.sub(r"[ \t]+", " ", s).strip()
    if removed:
        notes.append({"rule": "BOM-02", "field": field,
                      "text": "已移除非法字符 %s（原值 %r）" % (",".join(removed), orig)})
    return s


def _decode(raw):
    for enc in ("utf-8-sig", "gb18030"):
        try:
            return raw.decode(enc), enc
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", "replace"), "utf-8(replace)"


def _map_header(row):
    mapping = {}
    for idx, cell in enumerate(row):
        key = re.sub(r"\s+", " ", CTRL_RE.sub("", ZW_RE.sub("", cell))).strip().lower()
        for field, names in ALIASES.items():
            if key in names and field not in mapping:
                mapping[field] = idx
                break
    return mapping


def _expand_designators(text, notes):
    out = []
    for part in re.split(r"[,;，；\s]+", text.strip()):
        if not part:
            continue
        m = RANGE_RE.match(part)
        if m and (not m.group(3) or m.group(3).upper() == m.group(1).upper()):
            a, b = int(m.group(2)), int(m.group(4))
            if a <= b and b - a < 500:
                out.extend("%s%d" % (m.group(1), n) for n in range(a, b + 1))
                notes.append({"rule": "BOM-03", "field": "designator",
                              "text": "位号范围 %s 已展开为 %d 个位号" % (part, b - a + 1)})
                continue
        out.append(part)
    up = [d.upper() for d in out]
    if up != out:
        notes.append({"rule": "BOM-03", "field": "designator", "text": "位号已转为大写"})
    return up


def parse_bom(path, delimiter=None):
    with open(path, "rb") as f:
        raw = f.read()
    text, enc = _decode(raw)
    lines = re.split(r"\r\n|\n|\r", text)  # 与 csv 模块的行计数一致（不按 \x0b/\x1c 等拆行）
    result = {"path": path, "encoding": enc, "header_map": {}, "header_line": None,
              "rows": [], "skipped": [], "delimiter": None, "total_lines": len(lines)}
    sample = "\n".join(lines[:5])
    if delimiter is None:
        counts = {d: sample.count(d) for d in [",", "\t", ";"]}
        delimiter = max(counts, key=counts.get) if max(counts.values()) else ","
    result["delimiter"] = delimiter
    reader = csv.reader(io.StringIO(text, newline=""), delimiter=delimiter)
    prev_line = 0
    header = None
    ncols = 0
    all_designators = {}
    while True:
        try:
            row = next(reader)
        except StopIteration:
            break
        except csv.Error as e:
            start = prev_line + 1
            prev_line = reader.line_num
            result["rows"].append(_invalid_row(start, "\n".join(lines[start - 1:prev_line]),
                                               "CSV 解析错误：%s" % e, "BOM-01"))
            continue
        start = prev_line + 1
        end = reader.line_num
        prev_line = end
        rawtext = "\n".join(lines[start - 1:end])
        if not row or all(not c.strip() for c in row):
            result["skipped"].append({"line_no": start, "reason": "空行，已跳过"})
            continue
        if header is None:
            header = _map_header(row)
            if "designator" not in header and "ccode" not in header:
                raise BomError("第 %d 行：无法识别表头。需要至少包含位号（Designator）或 C 码（LCSC Part #）列；"
                               "实际表头：%r" % (start, row))
            result["header_map"] = header
            result["header_line"] = start
            ncols = len(row)
            continue
        result["rows"].append(_parse_row(start, rawtext, row, header, ncols, all_designators))
    if header is None:
        raise BomError("文件中没有找到表头行")
    return result


def _invalid_row(line_no, rawtext, reason, rule):
    return {"line_no": line_no, "raw": rawtext, "designators": [], "model": "", "footprint": "",
            "ccode": None, "ccode_raw": "", "qty": None, "library": "", "note": "", "status": "invalid",
            "notes": [{"rule": rule, "field": "row", "text": reason}], "reason": reason}


def _cell(row, header, field, notes):
    idx = header.get(field)
    if idx is None:
        return None
    if idx >= len(row):
        notes.append({"rule": "BOM-01", "field": field, "text": "该行缺少字段「%s」（字段数不足）" % field})
        return ""
    return _clean_text(row[idx], notes, field)


def _parse_row(line_no, rawtext, row, header, ncols, all_designators):
    notes = []
    if len(row) > ncols:
        reason = ("字段数 %d 多于表头 %d，疑似位号或型号中的逗号未加引号；未猜测合并，该行已拒绝" %
                  (len(row), ncols))
        return _invalid_row(line_no, rawtext, reason, "BOM-01")
    desig_text = _cell(row, header, "designator", notes) or ""
    model = _cell(row, header, "model", notes) or ""
    footprint = _cell(row, header, "footprint", notes) or ""
    cc_raw = _cell(row, header, "ccode", notes) or ""
    qty_raw = _cell(row, header, "qty", notes) or ""
    library = _cell(row, header, "library", notes) or ""
    note = _cell(row, header, "note", notes) or ""
    if len(row) < ncols:
        notes.append({"rule": "BOM-01", "field": "row",
                      "text": "字段数 %d 少于表头 %d，缺少的字段按空处理" % (len(row), ncols)})
    designators = _expand_designators(desig_text, notes) if desig_text else []

    # C 码
    ccode = None
    if cc_raw:
        cc = unicodedata.normalize("NFKC", cc_raw).strip().upper().replace(" ", "")
        if cc != cc_raw.upper():
            notes.append({"rule": "BOM-05", "field": "ccode", "text": "C 码已规范化：%r → %r" % (cc_raw, cc)})
        if C_CODE_RE.match(cc):
            ccode = cc
        elif C_CODE_NUM_RE.fullmatch(cc):
            ccode = "C" + cc
            notes.append({"rule": "BOM-05", "field": "ccode",
                          "text": "C 码缺少前缀 C，已补全为 %s（按 LCSC 编码习惯，请人工确认）" % ccode})
        else:
            notes.append({"rule": "BOM-05", "field": "ccode",
                          "text": "C 码格式不合法：%r（应为 C 加 2-10 位数字），已忽略" % cc_raw})
    elif "ccode" in header:
        notes.append({"rule": "BOM-05", "field": "ccode", "text": "C 码为空"})

    # 数量
    qty = None
    if qty_raw:
        q = qty_raw.replace(",", "")
        try:
            f = float(q)
            if f > 0 and f == int(f):
                qty = int(f)
                if q != str(qty):
                    notes.append({"rule": "BOM-04", "field": "qty", "text": "数量 %r 已规范为整数 %d" % (qty_raw, qty)})
            else:
                notes.append({"rule": "BOM-04", "field": "qty", "text": "数量 %r 不是正整数，已忽略" % qty_raw})
        except ValueError:
            notes.append({"rule": "BOM-04", "field": "qty", "text": "数量 %r 无法解析为数字，已忽略" % qty_raw})
    if qty is None and designators:
        qty = len(designators)
        notes.append({"rule": "BOM-04", "field": "qty", "text": "数量缺失或无效，按位号个数推断为 %d（请人工确认）" % qty})
    elif qty is not None and designators and qty != len(designators):
        notes.append({"rule": "BOM-04", "field": "qty",
                      "text": "数量 %d 与位号个数 %d 不一致，按数量列计算" % (qty, len(designators))})

    # 重复位号
    for d in designators:
        if d in all_designators:
            notes.append({"rule": "BOM-03", "field": "designator",
                          "text": "位号 %s 与第 %d 行重复" % (d, all_designators[d])})
        else:
            all_designators[d] = line_no

    status = "ok"
    reason = None
    if not ccode and not model:
        status, reason = "invalid", "既没有可用的 C 码，也没有型号/值，无法审计"
    elif qty is None:
        status, reason = "invalid", "数量无法确定（无有效数量列也没有位号），无法计价"
    elif not ccode:
        status = "no_ccode"
        reason = "没有可用的 C 码"
    if status == "ok" and any(n["rule"] in ("BOM-02", "BOM-03", "BOM-04", "BOM-05", "BOM-01") for n in notes):
        status = "ok_cleaned"
    return {"line_no": line_no, "raw": rawtext, "designators": designators, "model": model,
            "footprint": footprint, "ccode": ccode, "ccode_raw": cc_raw, "qty": qty,
            "library": library, "note": note,
            "status": status, "notes": notes, "reason": reason}
