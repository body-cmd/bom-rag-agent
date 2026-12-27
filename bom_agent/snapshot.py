"""jlcparts 夜间快照（cache.sqlite3）：只做候选检索与元数据，不作为库存/价格依据。

注意：快照里的 category/subcategory 与 jlcpcb.com 接口相反。快照 subcategory = 具体类目
（如 "Chip Resistor - Surface Mount"），等于接口的 firstSortName；快照 category = 上级类目。
快照逐条记录有各自的 fetched_at，整库并不是同一时刻（Week 1 实测：76% 的有货记录比快照时间早 60-120 天）。
"""
import glob
import json
import os
import pathlib
import sqlite3
import time

from .util import fmt_ts, ts_from_epoch

DEFAULT_CANDIDATES = [
    os.environ.get("BOM_AGENT_SNAPSHOT", ""),
    os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                 "data", "jlcparts-20261222", "cache.sqlite3"),
]

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FIXTURES_DIR = os.path.join(ROOT, "fixtures")

COLS = ("lcsc, fetched_at, category, subcategory, mfr, package, manufacturer, library_type, "
        "preferred, stock, price, attributes, assembly_process, datasheet")


def find_snapshot(explicit=None):
    for p in [explicit] + DEFAULT_CANDIDATES:
        if p and os.path.exists(p):
            return p
    return None


def find_subset(replay_dir=None):
    """回放/离线模式用的精简子集：<回放目录>/snapshot-subset-*.sqlite3，其次 <项目>/fixtures/snapshot-subset-*.sqlite3。

    环境变量 BOM_AGENT_NO_SUBSET=1 时不使用（重新抽取子集时要读全量快照）。
    """
    if os.environ.get("BOM_AGENT_NO_SUBSET") == "1":
        return None
    dirs = ([replay_dir] if replay_dir else []) + [FIXTURES_DIR]
    for d in dirs:
        hits = sorted(glob.glob(os.path.join(d, "snapshot-subset-*.sqlite3")))
        if hits:
            return hits[-1]
    return None


def _row(r):
    try:
        attrs = json.loads(r[11]) if r[11] else {}
    except Exception:
        attrs = {}
    return {
        "code": "C%d" % r[0], "fetched_at": r[1], "parent_name": r[2], "type_name": r[3],
        "model": r[4], "package": r[5], "brand": r[6], "library_type": r[7],
        "preferred": bool(r[8]), "stock": r[9], "price": r[10], "attrs": attrs,
        "assembly_process": r[12], "datasheet": r[13],
    }


class Snapshot:
    def __init__(self, path, trace=None):
        self.path = path
        self.trace = trace
        uri = pathlib.Path(path).resolve().as_uri() + "?mode=ro&immutable=1"
        self.db = sqlite3.connect(uri, uri=True)
        self._info = None
        self.last_evidence = None
        self.meta = dict(self.db.execute("select key, value from meta").fetchall())
        self.is_subset = self.meta.get("subset") == "1"
        self._rec_path = os.environ.get("BOM_AGENT_SNAPSHOT_RECORD")   # 抽取子集时记录每次查询返回的行

    def info(self):
        if self._info:
            return self._info
        t0 = time.time()
        cur = self.db.cursor()
        rows = cur.execute("select count(*) from jlc_components").fetchone()[0]
        instock = cur.execute("select count(*) from jlc_components where stock>0").fetchone()[0]
        mx = cur.execute("select max(fetched_at) from jlc_components").fetchone()[0]
        fmt = cur.execute("select value from meta where key='format'").fetchone()
        st = os.stat(self.path)
        self._info = {
            "path": self.path, "size_bytes": st.st_size,
            "file_mtime": fmt_ts(ts_from_epoch(st.st_mtime)),
            "format": fmt[0] if fmt else None, "rows": rows, "in_stock_rows": instock,
            "max_fetched_at": fmt_ts(ts_from_epoch(mx)),
            "snapshot_date": ts_from_epoch(mx).strftime("%Y-%m-%d"),
            "probe_seconds": round(time.time() - t0, 2), "is_subset": self.is_subset,
        }
        if self.is_subset:
            # 子集里的最大 fetched_at 不代表快照日期；快照日期和全量规模取自子集头信息
            self._info.update(
                snapshot_date=self.meta["snapshot_date"], max_fetched_at=self.meta["full_max_fetched_at"],
                full_rows=int(self.meta["full_rows"]), full_in_stock_rows=int(self.meta["full_in_stock_rows"]),
                subset_rows=rows)
        return self._info

    def note(self, tool, args, codes, tag=None):
        """抽取子集时的标注：记录某一步实际用到了哪些料号（不影响查询）。"""
        if self._rec_path:
            with open(self._rec_path, "a", encoding="utf-8") as f:
                f.write(json.dumps({"tool": tool, "tag": tag, "args": args, "codes": list(codes)}, ensure_ascii=False) + "\n")

    def _record(self, tool, args, rows, tag=None):
        if self._rec_path:
            with open(self._rec_path, "a", encoding="utf-8") as f:
                f.write(json.dumps({"tool": tool, "tag": tag, "args": args,
                                    "codes": [r["code"] for r in rows]}, ensure_ascii=False) + "\n")

    def _ev(self, tool, args, rows_n, summary=None):
        if not self.trace:
            return None
        info = self._info or {}
        eid = self.trace.add_evidence(
            "snapshot", "jlcparts 快照 %s（只读，仅用于检索）" % (info.get("snapshot_date") or ""),
            fmt_ts(), ok=True, summary=dict(summary or {}, rows=rows_n),
            raw_file=self.path, extra={"snapshot_date": info.get("snapshot_date")})
        self.trace.event("retrieve", "snapshot." + tool, args, {"rows": rows_n}, [eid])
        self.last_evidence = eid
        return eid

    def get(self, code):
        n = int(code.lstrip("Cc"))
        r = self.db.execute("select %s from jlc_components where lcsc=?" % COLS, (n,)).fetchone()
        row = _row(r) if r else None
        self._record("get", {"code": code}, [row] if row else [])
        row_ev = self._ev("get", {"code": code}, 1 if row else 0)
        if row:
            row["evidence"] = row_ev
        return row

    def find_by_model(self, model, limit=20):
        rows = [_row(r) for r in self.db.execute(
            "select %s from jlc_components where mfr = ? collate nocase and stock>0 "
            "order by (library_type='base') desc, stock desc limit ?" % COLS, (model, limit))]
        self._record("find_by_model", {"model": model}, rows)
        ev = self._ev("find_by_model", {"model": model}, len(rows))
        for r in rows:
            r["evidence"] = ev
        return rows

    def search(self, type_name, package=None, package_prefix=None, attr_eq=None,
               min_stock=1, limit=300, extra_sql="", tag=None):
        """按具体类目 + 封装 + 属性等值检索（快照侧预筛），返回按「基础库优先、库存降序」排序的行。"""
        sql = ["select %s from jlc_components where subcategory = ? and stock >= ?" % COLS]
        args = [type_name, min_stock]
        if package:
            sql.append("and package = ?")
            args.append(package)
        elif package_prefix:
            sql.append("and package like ?")
            args.append(package_prefix + "%")
        for k, v in (attr_eq or {}).items():
            sql.append("and json_extract(attributes, '$.\"%s\"') = ?" % k.replace('"', ""))
            args.append(v)
        sql.append(extra_sql)
        sql.append("order by (library_type='base') desc, stock desc limit ?")
        args.append(limit)
        t0 = time.time()
        rows = [_row(r) for r in self.db.execute(" ".join(sql), args)]
        self._record("search", {"type_name": type_name, "package": package, "package_prefix": package_prefix,
                                "attr_eq": attr_eq or {}, "min_stock": min_stock, "limit": limit}, rows, tag)
        ev = self._ev("search", {"type_name": type_name, "package": package or package_prefix,
                                 "attr_eq": attr_eq or {}, "limit": limit},
                      len(rows), {"seconds": round(time.time() - t0, 2)})
        for r in rows:
            r["evidence"] = ev
        return rows
