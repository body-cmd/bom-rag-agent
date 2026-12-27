#!/usr/bin/env python3
"""生成 TC6 的合成数据：变异 BOM、干净对照 BOM、合成原始响应、expected.json。

全部是合成数据：C 码 C9990xxxxx（9 位数字，不对应任何真实 LCSC 编号），型号 SYN-*，价格与库存是编出来的整数/小数。
不含任何来自 LCSC/JLCPCB 的真实价格、库存或响应内容，所以可以随仓库提交，并在 CI 里无网络回放。
响应结构只保留工具实际读取的字段，外加 "synthetic": true 标记，格式与真实记录 {route, code, request, query_time,
http_status, error, body} 一致。

用法：python3 test_cases/tc6_mutants/make_synthetic.py        （重新生成，结果确定、可复现）
"""
import json
import os

HERE = os.path.dirname(os.path.abspath(__file__))
RAW = os.path.join(HERE, "synthetic", "raw")
QUERY_TIME = "2026-12-28 10:00:00 UTC+8"
URL_ASM = "https://jlcpcb.com/api/overseas-pcb-order/v1/shoppingCart/smtGood/selectSmtComponentList/v2"

TIERS = [(1, 9, "0.0100"), (10, 99, "0.0080"), (100, -1, "0.0050")]


def part(code, model, pkg, lib, stock, attrs, preferred=False, tiers=TIERS, type_name="Synthetic"):
    return {"code": code, "model": model, "pkg": pkg, "lib": lib, "stock": stock, "attrs": attrs,
            "preferred": preferred, "tiers": tiers, "type_name": type_name}


# ---- 干净对照：6 行，全部一致 ----
CLEAN = [
    # (designators, BOM 型号/值, BOM 封装, C 码, 数量, BOM 声明库类型, 备注, 合成件)
    ("R1,R2", "10kΩ", "0603", "C999000101", 2, "base", "", part("C999000101", "SYN-R-10K", "0603", "base", 90000, {"Resistance": "10kΩ"})),
    ("C1,C2,C3", "100nF", "0402", "C999000102", 3, "base", "", part("C999000102", "SYN-C-100N", "0402", "base", 80000, {"Capacitance": "100nF"})),
    ("U1", "SYN-LDO33", "SOT-23-5", "C999000103", 1, "expand", "", part("C999000103", "SYN-LDO33", "SOT-23-5", "expand", 5000, {}, preferred=True)),
    ("U2", "SYN-MCU48", "LQFP-48", "C999000104", 1, "扩展库", "", part("C999000104", "SYN-MCU48", "LQFP-48", "expand", 3000, {})),
    ("D1,D2", "SYN-LED-G", "0603", "C999000105", 2, "base", "", part("C999000105", "SYN-LED-G", "0603", "base", 70000, {})),
    ("J1", "SYN-CONN4", "HDR-1x4", "C999000106", 1, "基础库", "", part("C999000106", "SYN-CONN4", "HDR-1x4", "base", 20000, {})),
]

# ---- 变异：每行一个注入的故障，带 ground truth（期望的 rule_id + 三态）----
MUTANTS = [
    dict(id="M01", fault="封装写错：BOM 写 0805，库内是 0603", expect=[["PKG-01", "FAIL"]],
         row=("R10", "10kΩ", "0805", "C999000201", 1, "base", "", part("C999000201", "SYN-R-10K-B", "0603", "base", 90000, {"Resistance": "10kΩ"}))),
    dict(id="M02", fault="库存为 0", expect=[["STK-01", "FAIL"]],
         row=("R11", "SYN-R-ZERO", "0603", "C999000202", 1, "base", "", part("C999000202", "SYN-R-ZERO", "0603", "base", 0, {}))),
    dict(id="M03", fault="需求量 200 大于装配库存 50", expect=[["STK-01", "FAIL"]],
         row=("R12", "SYN-R-LOW", "0603", "C999000203", 200, "base", "", part("C999000203", "SYN-R-LOW", "0603", "base", 50, {}))),
    dict(id="M04", fault="接口返回的价格档为空（缺价格字段）", expect=[["PRC-01", "UNMEASURED"]],
         row=("R13", "SYN-R-NOPRICE", "0603", "C999000204", 1, "base", "", part("C999000204", "SYN-R-NOPRICE", "0603", "base", 90000, {}, tiers=[]))),
    dict(id="M05", fault="库类型标注错误：BOM 声明基础库，接口返回扩展库", expect=[["LIB-01", "FAIL"]],
         row=("U10", "SYN-IC-EXT", "SOIC-8", "C999000205", 1, "base", "", part("C999000205", "SYN-IC-EXT", "SOIC-8", "expand", 9000, {}))),
    dict(id="M06", fault="疑似停产：BOM 备注写停产，且装配库按该 C 码查不到", expect=[["STK-03", "FAIL"], ["LCY-01", "UNMEASURED"]],
         row=("U11", "SYN-IC-OLD", "SOIC-8", "C999000206", 1, "base", "疑似停产 EOL", None)),   # None = 返回空列表
    dict(id="M07", fault="接口失败：没有这个 C 码的响应记录", expect=[["STK-01", "UNMEASURED"]],
         row=("U12", "SYN-IC-DOWN", "SOIC-8", "C999000207", 1, "base", "", "MISSING")),
    dict(id="M08", fault="值与 C 码不符：BOM 写 10kΩ，C 码对应 1kΩ", expect=[["MAT-01", "FAIL"]],
         row=("R14", "10kΩ", "0603", "C999000208", 1, "base", "", part("C999000208", "SYN-R-1K", "0603", "base", 90000, {"Resistance": "1kΩ"}))),
    dict(id="M09", fault="C 码格式非法（CXYZ）", expect=[["BOM-05", "UNMEASURED"]],
         row=("U13", "SYN-IC-BADCODE", "SOIC-8", "CXYZ", 1, "base", "", "NONE")),
    dict(id="M10", fault="畸形行：字段数多于表头（位号逗号未加引号）", expect=[["BOM-01", "FAIL"]],
         row="MALFORMED"),
]
HEADER = "Designator,Comment,Footprint,LCSC Part #,Quantity,Library,Note"


def asm_record(p):
    """合成的 3b 响应：只含工具读取的字段。p 为 None 表示「接口正常但查不到」（空列表）。"""
    items = []
    if p is not None:
        items.append({
            "synthetic": True, "componentCode": p["code"], "componentModelEn": p["model"],
            "componentBrandEn": "SYN-BRAND", "componentSpecificationEn": p["pkg"],
            "componentLibraryType": p["lib"], "preferredComponentFlag": bool(p["preferred"]),
            "stockCount": p["stock"], "canPresaleNumber": 0, "leastPatchNumber": 1, "lossNumber": 0,
            "firstSortName": p["type_name"], "secondSortName": "Synthetic",
            "lcscGoodsUrl": "https://example.invalid/synthetic/%s" % p["code"],
            "componentPrices": [{"startNumber": a, "endNumber": b, "productPrice": float(pr)} for a, b, pr in p["tiers"]],
            "attributes": [{"attribute_name_en": k, "attribute_value_name": v} for k, v in p["attrs"].items()],
        })
    return {"route": "assembly", "code": (p or {}).get("code"), "synthetic": True,
            "request": {"method": "POST", "url": URL_ASM, "body": {"keyword": (p or {}).get("code"), "currentPage": 1, "pageSize": 10}},
            "query_time": QUERY_TIME, "http_status": 200, "error": None,
            "body": {"code": 200, "message": "SYNTHETIC FIXTURE", "data": {"componentPageInfo": {"total": len(items), "list": items}}}}


def retail_record(p):
    return {"route": "retail", "code": p["code"], "synthetic": True,
            "request": {"method": "GET", "url": "https://wmsc.lcsc.com/ftps/wm/product/detail?productCode=%s" % p["code"], "body": None},
            "query_time": QUERY_TIME, "http_status": 200, "error": None,
            "body": {"code": 200, "msg": "SYNTHETIC FIXTURE", "ok": True,
                     "result": {"productCode": p["code"], "stockNumber": p["stock"] * 3 + 7,
                                "productPriceList": [{"ladder": a, "usdPrice": float(pr) * 2} for a, b, pr in p["tiers"]]}}}


def write_json(path, obj):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=1)
        f.write("\n")


def csv_line(r):
    d, model, fp, code, qty, lib, note = r[:7]
    return ",".join([d if "," not in d else '"%s"' % d, model, fp, code, str(qty), lib, note])


def build_bom(rows):
    """rows: 行元组或 "MALFORMED"。返回 (文本, 每行对应的文件行号列表)。"""
    lines = [HEADER]
    nos = []
    for r in rows:
        if r == "MALFORMED":
            lines.append("R15,R16,SYN-R-MULTI,0603,C999000210,2,base,")     # 位号未加引号：9 个字段 > 表头 7 个
        else:
            lines.append(csv_line(r))
        nos.append(len(lines))
    return "\n".join(lines) + "\n", nos


def main():
    for fn in os.listdir(RAW) if os.path.isdir(RAW) else []:
        os.remove(os.path.join(RAW, fn))
    # 干净对照
    clean_rows = [c[:7] for c in CLEAN]
    clean_text, clean_nos = build_bom(clean_rows)
    for c in CLEAN:
        write_json(os.path.join(RAW, "assembly_%s.json" % c[3]), asm_record(c[7]))
        write_json(os.path.join(RAW, "retail_%s.json" % c[3]), retail_record(c[7]))
    open(os.path.join(HERE, "input_clean.csv"), "w", encoding="utf-8").write(clean_text)
    # 变异
    rows = []
    for m in MUTANTS:
        rows.append(m["row"])
        r = m["row"]
        if r == "MALFORMED":
            continue
        p = r[7]
        if isinstance(p, dict):
            write_json(os.path.join(RAW, "assembly_%s.json" % r[3]), asm_record(p))
        elif p is None:
            rec = asm_record(None)
            rec["code"] = r[3]
            write_json(os.path.join(RAW, "assembly_%s.json" % r[3]), rec)
        # "MISSING"/"NONE"：故意不生成响应文件
    text, nos = build_bom([r if r == "MALFORMED" else r[:7] for r in rows])
    open(os.path.join(HERE, "input_mutants.csv"), "w", encoding="utf-8").write(text)
    # 只含「未测」类变异的子集 BOM：用来断言退出码 2
    um = [m for m in MUTANTS if m["id"] in ("M04", "M07", "M09")]
    utext, unos = build_bom([m["row"][:7] for m in um])
    open(os.path.join(HERE, "input_unmeasured.csv"), "w", encoding="utf-8").write(utext)
    exp = {
        "case": "tc6_mutants", "kind": "mutants",
        "description": "变异 BOM 故障注入集（合成数据）：10 种注入故障各一行，ground truth 为期望的 rule_id 与三态；另有 6 行全部正确的对照 BOM，期望零误报",
        "header": HEADER,
        "mutants": [{"id": m["id"], "fault": m["fault"], "line_no": nos[i], "expect": m["expect"]} for i, m in enumerate(MUTANTS)],
        "clean_line_nos": clean_nos,
        "unmeasured_subset": [{"id": m["id"], "line_no": unos[i]} for i, m in enumerate(um)],
        "trace_steps": ["plan", "retrieve", "check"],
    }
    write_json(os.path.join(HERE, "expected.json"), exp)
    print("生成：变异 BOM %d 行、对照 BOM %d 行、合成响应 %d 个" % (len(rows), len(clean_rows), len(os.listdir(RAW))))


if __name__ == "__main__":
    main()
