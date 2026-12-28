"""证据链可证伪：运行清单（manifest）与两步校验。

manifest.json（每次 live/replay 运行写入运行目录）记录：
  - 每个原始响应文件和工程源文件的 SHA256、字节数、查询时间；
  - 字段路径索引（只列路径，不含值）：报告里的库存、价格、库类型等应该能在原始响应的哪些字段找到。
清单里不含任何接口数值，所以清单本身可以公开；原始响应文件是否公开由数据来源条款决定。

verify 分两步，任何一步不通过都返回 FAIL（退出码 1）：
  第 1 步 哈希：重算每个原始响应文件的 SHA256 与清单比对；文件被改动、被删除都会失败。
  第 2 步 数值：报告里每个库存、价格、单价数值，都必须能在对应证据的原始响应字段里找到（逐项比对，数值相等）。
没有清单返回 UNMEASURED（退出码 2）；清单内没有可比对的库存/价格时仍检查已有哈希，无失败时返回 UNMEASURED（退出码 2）。

局限（如实声明）：校验证明「报告数值与保存的原始响应一致、原始响应自清单生成后未被改动」。
它不证明原始响应本身真实来自接口（清单由同一进程生成，没有第三方签名），也不证明接口数据正确。
"""
import hashlib
import json
import os
from decimal import Decimal, InvalidOperation

from .rules import ROOT
from .util import VERSION, fmt_ts
from .verdict import FAIL, PASS, UNMEASURED

RAW_KINDS = ("live_assembly", "live_retail")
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
        if e.get("kind") == "eprj3_source":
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
        if e["route"] == "eprj3_source":
            name = "H %s 工程源文件 %s" % (e["evidence_id"], e["path"])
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
        return Decimal(str(x))
    except (InvalidOperation, ValueError):
        return None


class _Raw:
    """按证据编号读取（并缓存）原始响应；只读清单登记且哈希已核对的文件。"""

    def __init__(self, manifest, evidence):
        self.by_eid = {e["evidence_id"]: e for e in manifest["entries"] if e["route"] != "eprj3_source"}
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
                with open(path, encoding="utf-8") as f:
                    rec = json.load(f)
                out = (rec, None)
        self._cache[eid] = out
        return out

    def asm_item(self, eid):
        rec, err = self.get(eid)
        if err:
            return None, err
        ev = self.evidence.get(eid) or {}
        code = ev.get("code") or self.by_eid[eid]["code"]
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
        for i, l in enumerate(res["lines"]):
            a = l.get("asm") or {}
            if a.get("ok") and a.get("found") and a.get("evidence"):
                e = a["evidence"]
                out.append(("行%s asm.stock" % l["line_no"], e, "asm_stock", a.get("stock")))
                for k, (s, en, p) in enumerate(a.get("prices") or []):
                    out.append(("行%s asm.prices[%d]" % (l["line_no"], k), e, "asm_tier", (s, en, p)))
                if l.get("unit_price") is not None:
                    out.append(("行%s unit_price" % l["line_no"], e, "asm_price_any", l["unit_price"]))
            rt = l.get("retail") or {}
            if rt.get("ok") and rt.get("found") and rt.get("evidence"):
                out.append(("行%s retail.stock" % l["line_no"], rt["evidence"], "retail_stock", rt.get("stock")))
            alt = l.get("alternatives") or {}
            for c in alt.get("candidates") or []:
                e = (c.get("evidence") or {}).get("live")
                if e:
                    out.append(("行%s 替代 %s stock" % (l["line_no"], c["code"]), e, "asm_stock", c.get("stock")))
                    if c.get("unit_price") is not None:
                        out.append(("行%s 替代 %s unit_price" % (l["line_no"], c["code"]), e, "asm_price_any", c["unit_price"]))
        # 报告表（rows）里再出现一遍的数值，同样必须能溯源
        lines = res["lines"]
        for i, row in enumerate(rep.get("rows") or []):
            l = lines[i] if i < len(lines) else None
            if not l:
                continue
            a = l.get("asm") or {}
            if row.get("assembly_stock") is not None and a.get("evidence"):
                out.append(("报告行%s assembly_stock" % row["line_no"], a["evidence"], "asm_stock", row["assembly_stock"]))
            if row.get("unit_price") is not None and a.get("evidence"):
                out.append(("报告行%s unit_price" % row["line_no"], a["evidence"], "asm_price_any", row["unit_price"]))
            rt = l.get("retail") or {}
            if row.get("retail_stock") is not None and rt.get("evidence"):
                out.append(("报告行%s retail_stock" % row["line_no"], rt["evidence"], "retail_stock", row["retail_stock"]))
    else:
        for c in res["candidates"]:
            e = (c.get("evidence") or {}).get("live")
            if not e or not c.get("live_verified"):
                continue
            out.append(("候选 %s stock" % c["code"], e, "asm_stock", c.get("stock")))
            if c.get("unit_price") is not None:
                out.append(("候选 %s unit_price" % c["code"], e, "asm_price_any", c["unit_price"]))
    return out


def verify_numbers(rep, manifest):
    raw = _Raw(manifest, rep.get("evidence") or {})
    checks = []
    for where, eid, kind, val in _claims(rep):
        name = "N %s" % where
        if kind in ("asm_stock", "asm_tier", "asm_price_any"):
            it, err = raw.asm_item(eid)
            if err:
                checks.append({"step": 2, "name": name, "pass": False, "detail": "无法取得原始响应（%s）：%s" % (eid, err)})
                continue
            if kind == "asm_stock":
                got = it.get("stockCount")
                ok = got is not None and _dec(got) == _dec(val)
                detail = "报告 %s，原始响应 stockCount=%s" % (val, got)
            elif kind == "asm_tier":
                s, en, p = val
                tiers = [(_dec(x.get("startNumber")), _dec(x.get("endNumber")), _dec(x.get("productPrice")))
                         for x in it.get("componentPrices") or []]
                ok = (_dec(s), _dec(en), _dec(p)) in tiers
                detail = "报告档位 %s-%s 单价 %s %s原始响应 componentPrices" % (s, en, p, "在" if ok else "不在")
            else:
                prices = [_dec(x.get("productPrice")) for x in it.get("componentPrices") or []]
                ok = _dec(val) in prices and _dec(val) is not None
                detail = "报告单价 %s %s原始响应 componentPrices[].productPrice" % (val, "在" if ok else "不在")
        else:
            res, err = raw.retail_result(eid)
            if err or res is None:
                checks.append({"step": 2, "name": name, "pass": False, "detail": "无法取得原始响应（%s）：%s" % (eid, err or "result 为空")})
                continue
            got = res.get("stockNumber")
            ok = got is not None and _dec(got) == _dec(val)
            detail = "报告 %s，原始响应 stockNumber=%s" % (val, got)
        checks.append({"step": 2, "name": name, "pass": bool(ok), "detail": detail})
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
