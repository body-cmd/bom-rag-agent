"""可追溯：每一步的工具调用写入 trace.jsonl，每个数据点登记为 evidence（E 编号）。"""
import hashlib
import json
import os

from .util import fmt_ts


class Trace:
    def __init__(self, out_dir):
        self.out_dir = out_dir
        os.makedirs(out_dir, exist_ok=True)
        self.path = os.path.join(out_dir, "trace.jsonl")
        self._fh = open(self.path, "w", encoding="utf-8")
        self.events = []
        self.evidence = {}
        self._e = 0
        self._t = 0

    def close(self):
        try:
            self._fh.close()
        except Exception:
            pass

    def add_evidence(self, kind, source, query_time=None, ok=True, summary=None,
                     raw_file=None, url=None, extra=None):
        """登记一条证据。kind: live_assembly / live_retail / snapshot / rule / user_input / computed。"""
        self._e += 1
        eid = "E%04d" % self._e
        rec = {
            "id": eid, "kind": kind, "source": source, "ok": ok,
            "query_time": query_time or fmt_ts(), "url": url, "raw_file": raw_file,
            "summary": summary or {},
        }
        if extra:
            rec.update(extra)
        self.evidence[eid] = rec
        return eid

    def event(self, step, tool, args=None, summary=None, evidence=None):
        self._t += 1
        tid = "T%04d" % self._t
        rec = {
            "id": tid, "time": fmt_ts(), "step": step, "tool": tool,
            "args": args or {}, "summary": summary or {},
            "evidence": list(evidence or []),
        }
        self.events.append(rec)
        self._fh.write(json.dumps(rec, ensure_ascii=False, default=str) + "\n")
        self._fh.flush()
        return tid


def sha256_bytes(b):
    return hashlib.sha256(b).hexdigest()


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()
