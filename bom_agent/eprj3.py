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
_POWER = re.compile(r"(?:(?:Ground-)?[ADP]?GND|(?:Power-)?(?:VCC|VDD|VSS|VEE|[+-]?\d+(?:\.\d+)?V\d*)"
                    r"|NC|NO[_ -]?CONNECT)", re.I)
_UUID = re.compile(r"[0-9a-fA-F]{32}")
_TEMPLATE = re.compile(r"=\{([^{}]+)\}")
_CODES = ("lcscpart", "lcscpart#", "supplierpart")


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
    head, pos = json.JSONDecoder().raw_decode(line)
    rest = line[pos:].lstrip()
    if rest.startswith("||") and isinstance(head, dict):
        # 删除记录的载荷可能为空（行尾 ||| 或文件末尾 ||），也可能显式为 null。
        payload = rest[2:].removesuffix("|").strip()
        body = json.loads(payload) if payload else None
    elif rest not in ("", "|"):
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


def _attrs(data):
    if isinstance(data, str):
        data = json.loads(data)
    if not isinstance(data, dict):
        raise ValueError("元件 attrs 应为对象")
    attrs = {}
    for k, value in data.items():
        key = _key(k)
        if key in ("devices", "symbols", "footprints"):
            continue
        # 有些实例只在逐键序列化的名称对象中保留了库引用。
        if key in ("devicename", "footprintname", "symbolname"):
            if isinstance(value, str) and value.strip().startswith(('{', '"')):
                value = json.loads(value)
            if isinstance(value, dict) and value.get("uuid"):
                attrs[key + "uuid"] = str(value["uuid"])
        if isinstance(value, dict):
            value = value.get("name")
        value = "" if value is None else str(value).strip()
        if value and value != "null":
            attrs[key] = value
    return attrs


def _resolve(attrs, value):
    # 只解整字段引用，不执行表达式。循环、缺失或嵌套过深时让调用者回退。
    for _ in range(8):
        if "={" not in value:
            return value
        match = _TEMPLATE.fullmatch(value)
        if not match:
            return ""
        value = attrs.get(_key(match[1]), "")
    return ""


def _component_attrs(instance, local, project, notes):
    def lookup(kind, attrs):
        key = kind.lower()
        uid = attrs.get(key) or attrs.get(key + "nameuuid")
        ref = (kind, uid)
        if ref in local:
            return local[ref]
        definition = project.get(ref, ("", {}))
        if definition is None:
            notes.append({"rule": "—", "field": "source",
                          "text": "%s 的 UUID %s 存在跨页定义冲突，本页无定义，未猜测取值，请人工复核" % (kind, uid)})
            return "", {}
        return definition

    title, defaults = lookup("DEVICE", instance)
    attrs = defaults | instance
    # 库中的 R?、U? 是位号前缀，不能给无位号图元生成虚假位号。
    attrs["designator"] = instance.get("designator", "")
    attrs["devicetitle"] = title
    attrs.setdefault("symbolname", lookup("SYMBOL", attrs)[0])
    attrs = {k: _resolve(attrs, v) for k, v in attrs.items()}
    attrs["footprinttitle"] = _resolve(attrs, lookup("FOOTPRINT", attrs)[0])
    # 实例和库可能使用不同的料号字段，实例显式指定的料号优先。
    attrs["ccode"] = next((attrs[k] for source in (instance, defaults) for k in _CODES
                           if k in source and attrs[k]), "")
    return attrs


def _first_text(attrs, *keys):
    return next((v for k in keys if (v := attrs.get(k)) and not _UUID.fullmatch(v)), "")


def _skip(a):
    if a.get("addintobom", "").lower() in ("false", "no", "0"):
        return "Add into BOM 已关闭"
    if a.get("dnp", "").lower() in ("true", "yes", "1"):
        return "DNP 标记为不装配"
    ref = a.get("designator", "").strip()
    if not ref:
        if any(_POWER.fullmatch(a.get(key, "")) for key in ("symbolname", "devicename", "devicetitle", "name")):
            return "电源、地或 NC 符号"
        code = a["ccode"]
        if code:
            return "无位号图元（带料号 %s，请人工复核）" % code
        return "无位号图元"
    return None


def _invalid(no, raw, err):
    return _invalid_row(no, raw, "原理图记录解析失败：%s" % err, "BOM-01")


def _read_atoms(path, result):
    # 同一文件可以有多份 DOCHEAD。先收集图元，再关联可先于元件出现的属性。
    components, attributes, rows = {}, {}, []
    doc, doc_type, uid = 0, "SCH_PAGE", None
    local = {}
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
                    doc_type = body.get("docType", "SCH_PAGE") if body is not None else None
                    uid = str((body or {}).get("uuid") or "")
                    continue
                if kind == "META" and uid and doc_type in ("DEVICE", "FOOTPRINT", "SYMBOL"):
                    if body is None:
                        local.pop((doc_type, uid), None)
                    else:
                        defaults = _attrs(body.get("attributes", {})) if doc_type == "DEVICE" else {}
                        local[doc_type, uid] = (str(body.get("title") or "").strip(), defaults)
                    continue
                if doc_type not in ("SCH", "SCH_PAGE") or kind not in ("COMPONENT", "ATTR"):
                    continue
                if ident is None and kind == "COMPONENT":
                    raise ValueError("元件缺少 id")
                key = (doc, str(ident) if ident is not None else no)
                if body is None:
                    target = components if kind == "COMPONENT" else attributes
                    target.pop(key, None)
                elif kind == "COMPONENT":
                    components[key] = (no, raw, _attrs(body.get("attrs", {})), body.get("partId"))
                elif not body.get("key") or body.get("parentId") is None:
                    raise ValueError("属性缺少 key 或 parentId")
                else:
                    values = _attrs({str(body["key"]): body.get("value")})
                    attributes[key] = ((doc, str(body["parentId"])), values)
            except (ValueError, RecursionError) as err:
                rows.append(_invalid(no, raw, err))
    result["source_hashes"][str(path)] = digest.hexdigest()
    for parent, values in attributes.values():
        if parent in components:
            components[parent][2].update(values)
    return components.values(), rows, local


def _sheet(path, result, atoms, project):
    components, rows, local = atoms
    for no, raw, instance, part in components:
        notes = []
        a = _component_attrs(instance, local, project, notes)
        ref = a.get("designator", "")
        reason = _skip(a)
        if reason:
            result["skipped"].append({"source_file": str(path), "line_no": no,
                                      "designator": ref, "reason": reason})
            continue
        model = _first_text(a, "manufacturerpart", "comment", "value", "devicename", "name",
                            "devicetitle", "symbolname")
        footprint = _first_text(a, "supplierfootprint", "footprintname", "package", "footprinttitle", "footprint")
        # 按位号拆行，跨页重复也只计一次。同一 C 码的需求量由审计层累计。
        for designator in _expand_designators(ref, notes) or [""]:
            cells = [designator, model, footprint, a["ccode"], "1" if designator else ""]
            row = _parse_row(no, raw, cells, _HEADER, len(cells), {})
            row["notes"].extend(note.copy() for note in notes)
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
        # 每页只读取并计算摘要一次。先建全工程索引，允许引用后续页的定义。
        pages, project = {}, {}
        for sheet in sheets:
            atoms = pages[sheet] = _read_atoms(sheet, result)
            for key, definition in atoms[2].items():
                # 同一引用在不同页内容不一致时，只信本页，不按文件顺序猜测。
                if project.setdefault(key, definition) != definition:
                    project[key] = None
        for sheet, atoms in pages.items():
            for row in _sheet(sheet, result, atoms, project):
                _merge(result["rows"], seen, row)
    except OSError as err:
        raise BomError("读取工程失败：%s" % err) from err
    return result
