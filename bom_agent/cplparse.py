"""只读解析 CPL / Pick and Place 表。坐标和旋转字段保留为文本。"""
import csv
import io
import os
import re

from .bomparse import BomError, _clean_text, _decode, _expand_designators
from .trace import sha256_bytes

ALIASES = {
    "designator": ("designator", "refdes", "ref", "reference", "位号"),
    "layer": ("layer", "side", "面", "层"),
    "mid_x": ("mid x", "pos x", "posx", "center-x", "x"),
    "mid_y": ("mid y", "pos y", "posy", "center-y", "y"),
    "rotation": ("rotation", "rot", "angle", "角度"),
    "comment": ("val", "comment", "value", "型号"),
    "footprint": ("package", "footprint", "封装"),
    "dnp": ("dnp", "populate", "do not populate", "no fit", "贴装", "装配"),
    "note": ("note", "notes", "remark", "remarks", "备注"),
}
_FIELDS = {name: field for field, names in ALIASES.items() for name in names}
_DNP = re.compile(r"\b(?:DNP|do\s+not\s+populate)\b", re.I)


def designators(text):
    notes = []
    return _expand_designators(_clean_text(text, notes, "designator"), notes)


def _is_dnp(name, value):
    if _FIELDS[name] in ("note", "comment"):
        return bool(_DNP.search(value))
    if name in ("populate", "贴装", "装配"):
        return value.lower() in ("no", "false", "0")
    return value.lower() in ("dnp", "yes", "true", "1")


def _header(text):
    # 仅根据表头选择分隔符，避免坐标小数逗号、引号内位号列表干扰。
    for delimiter in (",", "\t", ";"):
        reader = csv.reader(io.StringIO(text, newline=""), delimiter=delimiter)
        header = next((row for row in reader if any(c.strip() for c in row)), [])
        names = [_clean_text(c, [], "header").lower() for c in header]
        mapping = {}
        flags = []
        for idx, name in enumerate(names):
            field = _FIELDS.get(name)
            if field:
                mapping.setdefault(field, idx)
            if field in ("dnp", "note", "comment"):
                flags.append((idx, name))
        if "designator" in mapping:
            return reader, delimiter, mapping, flags
    raise BomError("CPL 表头缺少位号列（Designator / RefDes / Ref / Reference / 位号）")


def parse_cpl(path):
    try:
        with open(path, "rb") as f:
            raw = f.read()
        if raw.startswith((b"\xff\xfe", b"\xfe\xff")):
            text, encoding = raw.decode("utf-16"), "utf-16"
        else:
            text, encoding = _decode(raw)
        reader, delimiter, mapping, flags = _header(text)
        result = {"path": os.path.abspath(path), "sha256": sha256_bytes(raw), "encoding": encoding,
                  "delimiter": delimiter, "header_line": reader.line_num, "header_map": mapping, "rows": []}
        start = reader.line_num + 1
        for cells in reader:
            if any(c.strip() for c in cells):
                row = {key: cells[i].strip() if i < len(cells) else "" for key, i in mapping.items()}
                row["line_no"] = start
                row["designators"] = designators(row.pop("designator"))
                row["dnp"] = any(i < len(cells) and _is_dnp(name, cells[i].strip()) for i, name in flags)
                result["rows"].append(row)
            start = reader.line_num + 1
        return result
    except (OSError, UnicodeDecodeError, csv.Error) as exc:
        raise BomError("无法读取 CPL 文件 %s：%s" % (path, exc)) from exc
