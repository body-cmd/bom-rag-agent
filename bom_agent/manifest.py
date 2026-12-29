"""证据链可证伪：运行清单（manifest）与两步校验。

manifest.json（每次 live/replay 运行写入运行目录）记录：
  - 每个原始响应文件、工程源文件和 CPL 文件的 SHA256、字节数、查询时间；
  - 字段路径索引（只列路径，不含值）：报告里的库存、价格、库类型等应该能在原始响应的哪些字段找到。
清单里不含任何接口数值，所以清单本身可以公开；原始响应文件是否公开由数据来源条款决定。

verify 分两步，任何一步不通过都返回 FAIL（退出码 1）：
  第 1 步 哈希：重算每个原始响应文件的 SHA256 与清单比对；文件被改动、被删除都会失败。
  第 2 步 数值：核对库存和原始阶梯价，按需求数量取档，重算审计小计和去重后的换料费。
没有清单返回 UNMEASURED（退出码 2）；清单内没有可比对的库存/价格时仍检查已有哈希，无失败时返回 UNMEASURED（退出码 2）。

局限（如实声明）：校验证明「报告数值与保存的原始响应一致、原始响应自清单生成后未被改动」。
它不证明原始响应本身真实来自接口（清单由同一进程生成，没有第三方签名），也不证明接口数据正确。
"""
import hashlib
import json
import os
from decimal import Decimal, InvalidOperation

from .pricing import compute_fee, pick_tier, subtotal
from .rules import ROOT
from .util import VERSION, fmt_ts
from .verdict import FAIL, PASS, UNMEASURED

RAW_KINDS = ("live_assembly", "live_retail")
SOURCE_KINDS = {"eprj3_source": "工程源文件", "cpl_source": "CPL 贴片坐标文件"}
MANIFEST = "manifest.json"
ASM_FIELDS = ("stockCount", "canPresaleNumber", "componentLibraryType", "preferredComponentFlag",
              "componentSpecificationEn", "componentModelEn")
PRICE_FIELDS = ("startNumber", "endNumber", "productPrice")


def _sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _rel(path):
    """仓库内的文件记相对路径（清单可公开、可迁移），仓库外的记绝对路径。"""
    ap = os.path.abspath(path)
    try:
        if os.path.commonpath([ap, ROOT]) == ROOT:
            return os.path.relpath(ap, ROOT).replace(os.sep, "/")
    except ValueError:
        pass
    return ap


def _resolve(path):
    return path if os.path.isabs(path) else os.path.join(ROOT, path)


def _items(body):
    return (((body or {}).get("data") or {}).get("componentPageInfo") or {}).get("list") or []


def field_index(kind, code, rec):
    """原始响应里与报告数值对应的字段路径（不含值）。"""
    body = (rec or {}).get("body") or {}
    paths = []
    if kind == "live_assembly":
        for i, it in enumerate(_items(body)):
            if it.get("componentCode") != code:
                continue
            base = "body.data.componentPageInfo.list[%d]" % i
            paths += ["%s.%s" % (base, k) for k in ASM_FIELDS if k in it]
            for j, p in enumerate(it.get("componentPrices") or []):
                paths += ["%s.componentPrices[%d].%s" % (base, j, k) for k in PRICE_FIELDS if k in p]
            break
    else:
        res = body.get("result") or {}
        if "stockNumber" in res:
            paths.append("body.result.stockNumber")
        for j, p in enumerate(res.get("productPriceList") or []):
            paths += ["body.result.productPriceList[%d].%s" % (j, k) for k in ("ladder", "usdPrice") if k in p]
    return paths


def build_manifest(run_dir, evidence):
    entries, absent = [], []
    for eid, e in sorted(evidence.items()):
        if e.get("kind") in SOURCE_KINDS:
            # 用解析时的摘要，即使查询库存期间源文件变化也不能重设基线。
            p = e["raw_file"]
            entries.append({"evidence_id": eid, "route": e["kind"], "code": None, "path": _rel(p),
                            "sha256": e["summary"]["sha256"], "size": os.path.getsize(p) if os.path.isfile(p) else None,
                            "query_time": e["query_time"], "replayed": False, "http_status": None, "field_paths": []})
            continue
        if e.get("kind") not in RAW_KINDS:
            continue
        p = e.get("raw_file")
        code = e.get("code")
        route = "assembly" if e["kind"] == "live_assembly" else "retail"
        if not p or not os.path.exists(p):
            absent.append({"evidence_id": eid, "code": code, "route": route,
                           "reason": "运行时没有对应的原始响应文件（接口失败、回放目录缺记录或已禁用实时请求）"})
            continue
        with open(p, encoding="utf-8") as f:
            rec = json.load(f)
        entries.append({"evidence_id": eid, "route": route, "code": code, "path": _rel(p),
                        "sha256": _sha256(p), "size": os.path.getsize(p),
                        "query_time": e.get("query_time"), "replayed": bool(e.get("replayed")),
                        "http_status": rec.get("http_status"), "field_paths": field_index(e["kind"], code, rec)})
    m = {"manifest_version": 1, "tool_version": VERSION, "generated_at": fmt_ts(), "hash_algorithm": "sha256",
         "values_included": False,
         "note": "清单只含文件哈希与字段路径，不含接口数值；校验命令：bom-agent verify --run <运行目录>",
         "entries": entries, "absent": absent}
    with open(os.path.join(run_dir, MANIFEST), "w", encoding="utf-8") as f:
        json.dump(m, f, ensure_ascii=False, indent=1)
    return m


def load_manifest(run_dir):
    p = os.path.join(run_dir, MANIFEST)
    if not os.path.exists(p):
        return None
    with open(p, encoding="utf-8") as f:
        return json.load(f)


# ------------------------------------------------------------------ 第 1 步：哈希
def verify_hashes(manifest):
    checks = []
    for e in manifest["entries"]:
        path = _resolve(e["path"])
        name = "H %s %s_%s" % (e["evidence_id"], e["route"], e["code"])
        if e["route"] in SOURCE_KINDS:
            name = "H %s %s %s" % (e["evidence_id"], SOURCE_KINDS[e["route"]], e["path"])
        if not os.path.isfile(path):
            checks.append({"step": 1, "name": name, "pass": False, "detail": "文件不存在（已删除或被移动）：%s" % e["path"]})
            continue
        got = _sha256(path)
        ok = got == e["sha256"]
        checks.append({"step": 1, "name": name, "pass": ok,
                       "detail": "哈希一致" if ok else "哈希不一致：清单 %s…，现算 %s…" % (e["sha256"][:12], got[:12])})
    return checks


# ------------------------------------------------------------------ 第 2 步：数值
def _dec(x):
    try:
        value = Decimal(str(x))
        return value if value.is_finite() else None
    except (InvalidOperation, ValueError):
        return None


class _Raw:
    """按证据编号读取（并缓存）原始响应；只读清单登记且哈希已核对的文件。"""

    def __init__(self, manifest, evidence):
        self.by_eid = {e["evidence_id"]: e for e in manifest["entries"] if e["route"] not in SOURCE_KINDS}
        self.evidence = evidence
        self._cache = {}

    def get(self, eid):
        if eid in self._cache:
            return self._cache[eid]
        ent = self.by_eid.get(eid)
        out = (None, "证据 %s 没有登记在清单里" % eid)
        if ent:
            path = _resolve(ent["path"])
            if not os.path.exists(path):
                out = (None, "原始响应文件不存在")
            else:
                try:
                    with open(path, encoding="utf-8") as f:
                        rec = json.load(f)
                    out = (rec, None) if isinstance(rec, dict) else (None, "原始响应不是对象")
                except (OSError, ValueError):
                    out = (None, "原始响应无法读取或解析")
        self._cache[eid] = out
        return out

    def asm_item(self, eid):
        rec, err = self.get(eid)
        if err:
            return None, err
        ev = self.evidence.get(eid) or {}
        code = self.by_eid[eid]["code"]
        if ev.get("code") and ev["code"] != code:
            return None, "报告与清单的证据料号不一致"
        it = next((x for x in _items((rec or {}).get("body")) if x.get("componentCode") == code), None)
        return (it, None) if it else (None, "原始响应里没有 %s 的条目" % code)

    def retail_result(self, eid):
        rec, err = self.get(eid)
        if err:
            return None, err
        return ((rec or {}).get("body") or {}).get("result") or None, None


def _claims(rep):
    """从报告里抽取所有「库存/价格」声明：(位置, 证据编号, 种类, 值)。种类见 verify_numbers。"""
    res, out = rep["result"], []
    if res["kind"] == "audit":
        # 同一料号的所有行共享数量档，行小计只乘该行数量。
        rows = rep.get("rows") or []
        need = {}
        for l in res["lines"]:
            if l.get("ccode") and l.get("qty_total"):
                need[l["ccode"]] = need.get(l["ccode"], 0) + l["qty_total"]
        for i, l in enumerate(res["lines"]):
            row = rows[i] if i < len(rows) else None
            qty = need.get(l.get("ccode"))
            a = l.get("asm") or {}
            if a.get("ok") and a.get("found") and a.get("evidence"):
                e = a["evidence"]
                out.append(("行%s asm.stock" % l["line_no"], e, "asm_stock", a.get("stock")))
                for k, (s, en, p) in enumerate(a.get("prices") or []):
                    out.append(("行%s asm.prices[%d]" % (l["line_no"], k), e, "asm_tier", (s, en, p)))
                for field, obj in (("行", l), ("报告行", row)):
                    if obj is None:
                        continue
                    label = field + str(l["line_no"])
                    out.append((label + " unit_price", e, "asm_price", (obj.get("unit_price"), qty)))
                    if l.get("qty_total") and (obj.get("subtotal") is not None or obj.get("unit_price") is not None):
                        out.append((label + " subtotal", e, "asm_subtotal",
                                    (obj.get("subtotal"), qty, l["qty_total"])))
            rt = l.get("retail") or {}
            if rt.get("ok") and rt.get("found") and rt.get("evidence"):
                out.append(("行%s retail.stock" % l["line_no"], rt["evidence"], "retail_stock", rt.get("stock")))
            alt = l.get("alternatives") or {}
            for c in alt.get("candidates") or []:
                e = (c.get("evidence") or {}).get("live")
                if e:
                    out.append(("行%s 替代 %s stock" % (l["line_no"], c["code"]), e, "asm_stock", c.get("stock")))
                    if c.get("unit_price") is not None:
                        out.append(("行%s 替代 %s unit_price" % (l["line_no"], c["code"]), e, "asm_price", (c["unit_price"], qty)))
            if row is None:
                continue
            if row.get("assembly_stock") is not None and a.get("evidence"):
                out.append(("报告行%s assembly_stock" % row["line_no"], a["evidence"], "asm_stock", row["assembly_stock"]))
            if row.get("retail_stock") is not None and rt.get("evidence"):
                out.append(("报告行%s retail_stock" % row["line_no"], rt["evidence"], "retail_stock", row["retail_stock"]))
    else:
        for c in res["candidates"]:
            e = (c.get("evidence") or {}).get("live")
            if not e or not c.get("live_verified"):
                continue
            out.append(("候选 %s stock" % c["code"], e, "asm_stock", c.get("stock")))
            if c.get("unit_price") is not None:
                out.append(("候选 %s unit_price" % c["code"], e, "asm_price", (c["unit_price"], res["requirement"]["qty"])))
    return out


def _tiers(item):
    return [(_dec(x.get("startNumber")), _dec(x.get("endNumber")), _dec(x.get("productPrice")))
            for x in item.get("componentPrices") or []]


def _check_fee(rep, raw):
    """用原始库类型和优选标志重算。无装配证据时，零费用不能把未测变成通过。"""
    items = []
    has_assembly = False
    for line in rep["result"]["lines"]:
        asm = line.get("asm") or {}
        if not (asm.get("ok") and asm.get("found") and asm.get("evidence")):
            continue
        item, err = raw.asm_item(asm["evidence"])
        if err:
            return None  # 原始响应缺失已经在库存比对时报错
        has_assembly = True
        if line["verdict"] == "可贴":
            items.append({"ccode": item["componentCode"], "library_type": item.get("componentLibraryType"),
                          "preferred": item.get("preferredComponentFlag")})
    if not has_assembly:
        return None
    cfg = rep.get("fee_params") or {}
    fee = (rep["result"].get("totals") or {}).get("fee") or {}
    unit = cfg.get("per_extended", fee.get("unit_cny"))
    exempt = cfg.get("preferred_exempt", fee.get("preferred_exempt"))
    expected = compute_fee(items, unit, exempt) if _dec(unit) is not None else {}
    ok = (bool(expected) and _dec(expected["total_cny"]) == _dec(fee.get("total_cny"))
          and _dec(unit) == _dec(fee.get("unit_cny")) and exempt == fee.get("preferred_exempt")
          and expected["charged_codes"] == fee.get("charged_codes"))
    return {"step": 2, "name": "N fee.total_cny", "pass": ok,
            "detail": "报告 %s，按非豁免扩展库料号去重重算 %s 元" % (fee.get("total_cny"), expected.get("total_cny"))}


def verify_numbers(rep, manifest):
    raw = _Raw(manifest, rep.get("evidence") or {})
    checks = []
    for where, eid, kind, val in _claims(rep):
        name = "N %s" % where
        if kind.startswith("asm_"):
            it, err = raw.asm_item(eid)
            if err:
                checks.append({"step": 2, "name": name, "pass": False, "detail": "无法取得原始响应（%s）：%s" % (eid, err)})
                continue
            if kind == "asm_stock":
                got = it.get("stockCount")
                ok = _dec(got) is not None and _dec(got) == _dec(val)
                detail = "报告 %s，原始响应 stockCount=%s" % (val, got)
            elif kind == "asm_tier":
                s, en, p = val
                tiers = _tiers(it)
                ok = (_dec(s), _dec(en), _dec(p)) in tiers
                detail = "报告档位 %s-%s 单价 %s %s原始响应 componentPrices" % (s, en, p, "在" if ok else "不在")
            else:
                reported, qty = val[:2]
                tiers = _tiers(it)
                if any(None in tier for tier in tiers):
                    ok, detail = False, "原始价格档缺少有效数值"
                elif qty is None:
                    ok = reported is None or _dec(reported) in [t[2] for t in tiers]
                    detail = "缺少需求数量，仅核对单价 %s 是否在原始价格档中" % reported
                else:
                    tier = pick_tier(tiers, qty)
                    expected = tier[2] if tier else None
                    if kind == "asm_subtotal":
                        expected = subtotal(val[2], expected)
                    ok = reported is None if expected is None else _dec(reported) == expected
                    detail = "报告 %s，按累计需求 %s 取档重算 %s" % (reported, qty, expected)
        else:
            res, err = raw.retail_result(eid)
            if err or res is None:
                checks.append({"step": 2, "name": name, "pass": False, "detail": "无法取得原始响应（%s）：%s" % (eid, err or "result 为空")})
                continue
            got = res.get("stockNumber")
            ok = _dec(got) is not None and _dec(got) == _dec(val)
            detail = "报告 %s，原始响应 stockNumber=%s" % (val, got)
        checks.append({"step": 2, "name": name, "pass": bool(ok), "detail": detail})
    if rep["result"]["kind"] == "audit":
        fee = _check_fee(rep, raw)
        if fee:
            checks.append(fee)
    return checks


# ------------------------------------------------------------------ 汇总
def verify_run(run_dir, rep=None):
    """两步校验。返回 {state, exit_code, step1:{...}, step2:{...}}。

    rep: 已加载的报告（report.json 内容）；None 时只做第 1 步（并如实标注第 2 步未执行）。
    """
    m = load_manifest(run_dir)
    out = {"run_dir": run_dir, "manifest": MANIFEST}
    if m is None:
        out.update(state=UNMEASURED, reason="运行目录没有 manifest.json，无法校验（不是通过）", step1=None, step2=None)
        return out
    if not m["entries"]:
        out.update(state=UNMEASURED, reason="清单里没有任何原始响应（没有可校验的实时/回放数据）", step1=None, step2=None)
        return out
    c1 = verify_hashes(m)
    out["step1"] = {"total": len(c1), "failed": sum(1 for c in c1 if not c["pass"]), "checks": c1}
    if rep is None:
        out["step2"] = None
        out["reason"] = "未提供报告，只执行了第 1 步（哈希）"
        out["state"] = FAIL if out["step1"]["failed"] else UNMEASURED
        return out
    c2 = verify_numbers(rep, m)
    out["step2"] = {"total": len(c2), "failed": sum(1 for c in c2 if not c["pass"]), "checks": c2}
    if out["step1"]["failed"] or out["step2"]["failed"]:
        out["state"] = FAIL
    elif not c2:
        out["state"] = UNMEASURED
        out["reason"] = "报告里没有可比对的库存/价格数值"
    else:
        out["state"] = PASS
    return out
