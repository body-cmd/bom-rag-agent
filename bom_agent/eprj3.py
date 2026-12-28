"""只读提取嘉立创专业版工程内的原理图 BOM。图元编号仅在当前文档内有效。"""
import hashlib
import json
import os
import re
from pathlib import Path

from .bomparse import BomError, _expand_designators, _invalid_row, _parse_row
from .trace import sha256_file

_FIELDS = ("designator", "model", "footprint", "ccode", "qty")
_HEADER = {key: i for i, key in enumerate(_FIELDS)}
_POWER = re.compile(r"(?:[ADP]?GND|VCC|VDD|VSS|VEE|NC|NO[_ -]?CONNECT|[+-]?\d+(?:\.\d+)?V\d*)", re.I)


def _files(root):
    def failed(err):
        raise BomError("无法遍历原理图目录：%s" % err)

    for folder, _, names in os.walk(root, onerror=failed):
        for name in names:
            p = Path(folder) / name
            if name.lower().endswith((".eprj3", ".esch2")) and p.is_file():
                yield p


def is_eprj3_input(path):
    p = Path(path)
    if p.is_dir():
        return next(_files(p), None) is not None
    return p.name.lower().endswith((".eprj3", ".esch2"))


def _discover(path):
    p = Path(path)
    if p.is_dir():
        files = sorted(_files(p))
        entries = [f for f in files if f.name.lower().endswith(".eprj3")]
    elif not p.is_file():
        raise BomError("工程路径不存在或无法读取：%s" % p)
    elif p.name.lower().endswith(".esch2"):
        return [p], []
    elif p.name.lower().endswith(".eprj3"):
        files = sorted(_files(p.parent))
        entries = [f for f in files if f.name.lower().endswith(".eprj3")]
    else:
        raise BomError("请指定工程目录、.eprj3 入口或 .esch2 图页")
    if len(entries) > 1:
        raise BomError("发现多个 .eprj3 工程入口（%s），请指定具体工程目录或单个 .esch2 文件" %
                       "、".join(e.name for e in entries))
    sheets = [f for f in files if f.name.lower().endswith(".esch2")]
    if not sheets:
        raise BomError("工程中未找到 .esch2 原理图：%s" % p)
    return sheets, entries


def discover_sch_files(path):
    """按路径稳定排序。入口只用于定位工程，不猜测入口文件的内容。"""
    return _discover(path)[0]


def _record(line):
    # 4.1 的记录是「外壳 JSON||载荷 JSON|」。先解外壳，避免误拆属性文本中的 ||。
    line = line.removesuffix("|")
    head, pos = json.JSONDecoder().raw_decode(line)
    rest = line[pos:].lstrip()
    if rest.startswith("||") and isinstance(head, dict):
        body = json.loads(rest[2:])
    elif rest:
        raise ValueError("图元后存在多余内容")
    elif isinstance(head, dict):
        body = head.get("data", head)
    elif isinstance(head, list) and head:
        # 兼容带对象载荷的数组及旧版文档头，不臆测旧版位置参数。
        if head[0] in ("DOCTYPE", "HEAD"):
            return head[0], None, {}
        if not isinstance(head[-1], dict):
            raise ValueError("无法识别图元数组")
        body = head[-1]
        head = {"type": head[0], "id": head[1] if len(head) > 2 else body.get("id")}
    else:
        raise ValueError("图元缺少外壳")
    if not head.get("type") or (body is not None and not isinstance(body, dict)):
        raise ValueError("图元类型或载荷无效")
    return str(head["type"]).upper(), head.get("id"), body


def _key(name):
    return "".join(str(name).casefold().split())


def _value(key, value):
    # DeviceName、FootprintName、SymbolName 是逐键序列化的 {uuid,name,source}。
    nested = key in ("devicename", "footprintname", "symbolname")
    if nested and isinstance(value, str) and value.strip().startswith(('{', '"')):
        value = json.loads(value)
    if isinstance(value, dict):
        value = value.get("name", "")
    return "" if value is None or value == "null" else str(value).strip()


def _attrs(body):
    data = body.get("attrs", {})
    if isinstance(data, str):
        data = json.loads(data)
    if not isinstance(data, dict):
        raise ValueError("元件 attrs 应为对象")
    return {key: _value(key, value) for k, value in data.items()
            if (key := _key(k)) not in ("devices", "symbols", "footprints")}


def _skip(a):
    if a.get("addintobom", "").lower() in ("false", "no", "0"):
        return "Add into BOM 已关闭"
    if a.get("dnp", "").lower() in ("true", "yes", "1"):
        return "DNP 标记为不装配"
    ref = a.get("designator", "").strip()
    if not ref:
        if any(_POWER.fullmatch(a.get(key, "")) for key in ("symbolname", "devicename", "name")):
            return "电源、地或 NC 符号"
        code = a.get("lcscpart") or a.get("lcscpart#") or a.get("supplierpart", "")
        if code:
            return "无位号图元（带料号 %s，请人工复核）" % code
        return "无位号图元"
    return None


def _invalid(no, raw, err):
    return _invalid_row(no, raw, "原理图记录解析失败：%s" % err, "BOM-01")


def _read_atoms(path, result):
    # 同一文件可以有多份 DOCHEAD。先收集图元，再关联可先于元件出现的属性。
    components, attributes, rows = {}, {}, []
    doc, active = 0, True
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for no, data in enumerate(stream, 1):
            digest.update(data)
            result["total_lines"] += 1
            raw = data.decode("utf-8-sig", "replace").rstrip("\r\n")
            if not raw.strip():
                continue
            try:
                kind, ident, body = _record(raw.strip())
                if kind in ("DOCHEAD", "DOCTYPE", "HEAD"):
                    doc += 1
                    active = body is not None and body.get("docType", "SCH_PAGE") in ("SCH", "SCH_PAGE")
                    continue
                if not active or kind not in ("COMPONENT", "ATTR"):
                    continue
                if ident is None and kind == "COMPONENT":
                    raise ValueError("元件缺少 id")
                key = (doc, str(ident) if ident is not None else no)
                if body is None:
                    target = components if kind == "COMPONENT" else attributes
                    target.pop(key, None)
                elif kind == "COMPONENT":
                    components[key] = (no, raw, _attrs(body), body.get("partId"))
                elif not body.get("key") or body.get("parentId") is None:
                    raise ValueError("属性缺少 key 或 parentId")
                else:
                    name = _key(body["key"])
                    attributes[key] = ((doc, str(body["parentId"])), name, _value(name, body.get("value")))
            except (ValueError, RecursionError) as err:
                rows.append(_invalid(no, raw, err))
    result["source_hashes"][str(path)] = digest.hexdigest()
    for parent, key, value in attributes.values():
        if parent in components:
            components[parent][2][key] = value
    return components.values(), rows


def _sheet(path, result):
    components, rows = _read_atoms(path, result)
    for no, raw, a, part in components:
        ref = a.get("designator", "")
        reason = _skip(a)
        if reason:
            result["skipped"].append({"source_file": str(path), "line_no": no,
                                      "designator": ref, "reason": reason})
            continue
        model = next((a[k] for k in ("manufacturerpart", "comment", "value", "devicename", "name", "symbolname")
                      if a.get(k)), "")
        footprint = a.get("footprintname") or a.get("footprint", "")
        code = a.get("lcscpart") or a.get("lcscpart#") or a.get("supplierpart", "")
        # 按位号拆行，跨页重复也只计一次。同一 C 码的需求量由审计层累计。
        notes = []
        for designator in _expand_designators(ref, notes) or [""]:
            cells = [designator, model, footprint, code, "1" if designator else ""]
            row = _parse_row(no, raw, cells, _HEADER, len(cells), {})
            row["notes"].extend(notes)
            row["part_id"] = part
            row["convert_to_pcb"] = a.get("converttopcb")
            rows.append(row)
    for row in sorted(rows, key=lambda r: r["line_no"]):
        row["source_file"] = str(path)
        source = "%s 第 %d 行" % (path, row["line_no"])
        if row.get("part_id") and row["part_id"] != "-1":
            source += "，部件 %s" % row["part_id"]
        for note in row["notes"]:
            note["text"] = "%s：%s" % (source, note["text"])
        row["notes"].append({"rule": "—", "field": "source", "text": source})
        yield row


def _merge(rows, seen, row):
    """同位号只计一次，允许部件缺少料号。冲突时保留无效行供复核。"""
    refs = row["designators"]
    if not refs:
        rows.append(row)
        return
    ref = refs[0]
    key = (str(Path(row["source_file"]).parent), ref)
    if key not in seen:
        seen[key] = row
        rows.append(row)
        return
    first = seen[key]
    if first["ccode"] and row["ccode"] and first["ccode"] != row["ccode"]:
        bad = _invalid(row["line_no"], row["raw"], "位号 %s 的 C 码冲突，请人工核对" % ref)
        bad["source_file"] = row["source_file"]
        bad["notes"] += row["notes"]
        rows.append(bad)
        return
    if not first["ccode"] and row["ccode"]:
        first["ccode"], first["ccode_raw"] = row["ccode"], row["ccode_raw"]
    for key in ("model", "footprint", "convert_to_pcb"):
        first[key] = first.get(key) or row.get(key)
    first["notes"] += row["notes"]
    first["notes"].append({"rule": "BOM-03", "field": "designator", "text": "位号 %s 的多个部件合并计为一件" % ref})
    if first["ccode"]:
        first.update(status="ok_cleaned", reason=None)
    elif first["model"]:
        first.update(status="no_ccode", reason="没有可用的 C 码")


def parse_eprj3(path):
    """返回与 parse_bom 相同的行契约，并固定本次实际读取的源文件摘要。"""
    sheets, entries = _discover(path)
    result = {"path": str(path), "source_kind": "eprj3", "source_files": list(map(str, sheets)),
              "entry_files": list(map(str, entries)), "source_hashes": {}, "encoding": "utf-8-sig",
              "header_map": {}, "header_line": None, "delimiter": None, "total_lines": 0,
              "rows": [], "skipped": []}
    seen = {}
    try:
        for entry in entries:
            result["source_hashes"][str(entry)] = sha256_file(entry)
        for sheet in sheets:
            for row in _sheet(sheet, result):
                _merge(result["rows"], seen, row)
    except OSError as err:
        raise BomError("读取工程失败：%s" % err) from err
    return result
