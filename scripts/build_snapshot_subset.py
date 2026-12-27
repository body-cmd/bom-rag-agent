#!/usr/bin/env python3
"""从全量 jlcparts 快照本地生成精简子集，写入 fixtures/（已被 .gitignore 排除，不随仓库分发），供回放/离线模式跑通 TC1-TC5。只用标准库。
子集源自 LCSC/JLCPCB 的数据，按其条款不进公开仓库；克隆后用本脚本在本地生成。

抽取规则（只收测试实际用到的行，不多抽）：
  1 get      各用例 BOM 里的每个 C 码（审计用的快照元数据）
  2 select   select 候选池：LDO + SOT-223 前缀 + 输出电压 3.3V + 固定输出 的全部预筛行（TC2、TC4）
  3 alts     替代件检索：每次检索的有序结果里，取到「实际送去实时核实的最后一个候选」为止的前缀
             （前缀之后的行不会被用到；前缀之前被跳过/排除的行必须保留，才能让候选顺序与全量一致）
  4 find_by_model  按型号精确匹配返回的行（现有用例没有用到）
做法：在全量快照上以回放模式（--replay，不联网）跑 5 个用例，记录每次快照查询返回的料号，再按规则取并集。
每行附加来源字段 source 与 snapshot_date；meta 表写明数据来源、抽取日期、抽取规则、全量规模。
不修改全量快照（只读、immutable 打开）。

用法：scripts/build_snapshot_subset.py [--full 全量快照路径]
"""
import glob
import json
import os
import sqlite3
import subprocess
import sys
import tempfile
import pathlib

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from bom_agent.snapshot import find_snapshot  # noqa: E402
from bom_agent.util import fmt_ts  # noqa: E402

CASES = ["tc1_stm32_audit", "tc2_ldo_select", "tc3_shortage_alt", "tc4_nl_select", "tc5_alt_review"]
SOURCE = "jlcparts 夜间快照 cache.sqlite3（https://yaqwsx.github.io/jlcparts/data/ ，cache.z01-z09 + cache.zip）"
RULE = ("只收 TC1-TC5 回放时实际用到的行：(1) BOM 中每个 C 码的 get；(2) select 候选池（LDO、SOT-223 前缀、输出电压 3.3V、固定输出）全部预筛行；"
        "(3) 替代件检索：每次检索有序结果里取到最后一个送去实时核实的候选为止的前缀；(4) 按型号精确匹配的结果。"
        "行内容原样复制，不做任何修改，只多两列 source 与 snapshot_date；按 lcsc 升序存放以保持与全量相同的扫描顺序。")


def main():
    full = None
    if "--full" in sys.argv:
        full = sys.argv[sys.argv.index("--full") + 1]
    full = find_snapshot(full)
    if not full:
        sys.exit("找不到全量快照")
    rec = tempfile.NamedTemporaryFile(delete=False, suffix=".jsonl").name
    open(rec, "w").close()
    env = dict(os.environ, BOM_AGENT_NO_SUBSET="1", BOM_AGENT_SNAPSHOT=full, BOM_AGENT_SNAPSHOT_RECORD=rec)
    for tc in CASES:
        print("== 回放 %s（全量快照，记录查询）" % tc, flush=True)
        r = subprocess.run([os.path.join(ROOT, "test_cases", tc, "run.sh"), "--replay"], env=env,
                           capture_output=True, text=True)
        tail = [l for l in r.stdout.splitlines() if l.startswith("== 汇总")]
        print("   ", tail[-1] if tail else r.stdout[-300:], flush=True)
    recs = [json.loads(x) for x in open(rec, encoding="utf-8") if x.strip()]
    os.unlink(rec)

    purposes = {}   # code -> set(purpose)

    def add(code, why):
        purposes.setdefault(code, set()).add(why)

    n_alt_q = 0
    pending = None
    for r in recs:
        if r["tool"] == "get":
            for c in r["codes"]:
                add(c, "bom_get")
        elif r["tool"] == "find_by_model":
            for c in r["codes"]:
                add(c, "find_by_model")
        elif r["tool"] == "search" and r["tag"] == "select":
            for c in r["codes"]:
                add(c, "select_pool")
        elif r["tool"] == "search" and r["tag"] == "alts":
            pending = r
        elif r["tool"] == "alts_verified" and pending is not None:
            used = set(r["codes"])
            idx = [i for i, c in enumerate(pending["codes"]) if c in used]
            if idx:
                n_alt_q += 1
                for c in pending["codes"][:max(idx) + 1]:
                    add(c, "alts_prefix")
            pending = None
    codes = sorted(purposes, key=lambda c: int(c[1:]))
    print("需要的料号 %d 个：%s" % (len(codes), {p: sum(1 for c in codes if p in purposes[c]) for p in
                                              ("bom_get", "select_pool", "alts_prefix", "find_by_model")}))

    src = sqlite3.connect(pathlib.Path(full).resolve().as_uri() + "?mode=ro&immutable=1", uri=True)
    full_rows = src.execute("select count(*) from jlc_components").fetchone()[0]
    full_instock = src.execute("select count(*) from jlc_components where stock>0").fetchone()[0]
    full_max = src.execute("select max(fetched_at) from jlc_components").fetchone()[0]
    ddl = src.execute("select sql from sqlite_master where name='jlc_components'").fetchone()[0]
    snap_date = "2026-12-22"
    out_dir = os.path.join(ROOT, "fixtures")
    os.makedirs(out_dir, exist_ok=True)
    out = os.path.join(out_dir, "snapshot-subset-%s.sqlite3" % snap_date.replace("-", ""))
    if os.path.exists(out):
        os.unlink(out)
    dst = sqlite3.connect(out)
    dst.execute("create table meta (key TEXT PRIMARY KEY NOT NULL, value TEXT NOT NULL)")
    dst.execute(ddl)
    dst.execute("alter table jlc_components add column source TEXT")
    dst.execute("alter table jlc_components add column snapshot_date TEXT")
    cols = [r[1] for r in src.execute("pragma table_info(jlc_components)")]
    for i in range(0, len(codes), 500):
        chunk = [int(c[1:]) for c in codes[i:i + 500]]
        q = "select %s from jlc_components where lcsc in (%s) order by lcsc" % (",".join(cols), ",".join("?" * len(chunk)))
        for row in src.execute(q, chunk):
            dst.execute("insert into jlc_components (%s, source, snapshot_date) values (%s)" % (
                ",".join(cols), ",".join("?" * (len(cols) + 2))), list(row) + ["jlcparts-cache.sqlite3", snap_date])
    n = dst.execute("select count(*) from jlc_components").fetchone()[0]
    full_size = os.path.getsize(full)
    meta = {
        "format": "source-db-v2", "subset": "1", "source": SOURCE, "snapshot_date": snap_date,
        "full_max_fetched_at": __import__("datetime").datetime.fromtimestamp(
            full_max, __import__("datetime").timezone(__import__("datetime").timedelta(hours=8))).strftime("%Y-%m-%d %H:%M:%S UTC+8"),
        "full_rows": str(full_rows), "full_in_stock_rows": str(full_instock), "full_size_bytes": str(full_size),
        "extracted_at": fmt_ts(), "extraction_rule": RULE, "cases": ",".join(CASES),
        "subset_rows": str(n),
        "note": "本文件是子集，不是完整快照。子集里没有的料号必须按「未核实」处理，不得回落到全量快照。",
    }
    for k, v in meta.items():
        dst.execute("insert into meta values (?,?)", (k, v))
    dst.commit()
    dst.execute("vacuum")
    dst.close()
    size = os.path.getsize(out)
    manifest = {"file": os.path.basename(out), "rows": n, "bytes": size, "full_rows": full_rows, "full_bytes": full_size,
                "ratio_rows": round(n / full_rows * 100, 5), "ratio_bytes": round(size / full_size * 100, 4),
                "by_purpose": {p: sum(1 for c in codes if p in purposes[c]) for p in
                               ("bom_get", "select_pool", "alts_prefix", "find_by_model")},
                "alts_queries": n_alt_q, "meta": meta,
                "codes": {c: sorted(purposes[c]) for c in codes}}
    with open(out.replace(".sqlite3", ".manifest.json"), "w", encoding="utf-8") as f:
        json.dump(manifest, f, ensure_ascii=False, indent=1)
    print("子集：%s 行，%s 字节；全量：%s 行，%s 字节；行数占比 %.5f%%，大小占比 %.4f%%" % (
        format(n, ","), format(size, ","), format(full_rows, ","), format(full_size, ","),
        manifest["ratio_rows"], manifest["ratio_bytes"]))
    print(out)


if __name__ == "__main__":
    main()
