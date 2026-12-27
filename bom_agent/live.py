"""路 3：免登录实时补查。

- 3a  wmsc.lcsc.com 商品详情：LCSC **零售库存**（stockNumber），只作参考，不用于可贴性。
- 3b  jlcpcb.com selectSmtComponentList/v2：JLCPCB **装配库存**（stockCount），可贴性只看它。

合规：只读；不登录；每次请求用全新无 cookie 连接；请求间隔 >= 0.5 秒（默认 0.6）；
每个请求只发 1 次，不重试；同一路由连续失败 3 次后熔断，本次运行不再请求该路由（降级）。
不触碰订单、购物车、账号接口：运行时有端点白名单（assert_request_allowed），doctor 带静态自检（readonly.py）。
注意：3b 端点路径里含 shoppingCart / order 字样，那是该站接口的命名空间；实际调用的是 selectSmtComponentList（只读查询，
请求体只有关键词和分页），工具不会调用任何新增/修改/提交类接口。User-Agent 如实标明工具身份，不伪装浏览器。
"""
import json
import os
import re
import threading
import time
import urllib.error
import urllib.request
from decimal import Decimal

from .util import TOOL_UA, fmt_ts

URL_RETAIL = "https://wmsc.lcsc.com/ftps/wm/product/detail?productCode=%s"
URL_ASSEMBLY = ("https://jlcpcb.com/api/overseas-pcb-order/v1/shoppingCart/"
                "smtGood/selectSmtComponentList/v2")
MIN_INTERVAL = 0.6          # 秒，要求 >= 0.5
MAX_CONSECUTIVE_FAILS = 3
CODE_RE = re.compile(r"^C\d{2,9}$")

# 运行时只读白名单：_http 只放行这两个端点，其余一律抛 ReadOnlyViolation（不发请求）。
# 方法也受限：3b 只允许 POST 到固定 URL（请求体只有 keyword/currentPage/pageSize 的查询），3a 只允许 GET 商品详情。
READONLY_ENDPOINTS = (
    ("POST", "exact", URL_ASSEMBLY),
    ("GET", "prefix", URL_RETAIL % ""),
)


class ReadOnlyViolation(RuntimeError):
    """试图访问白名单之外的地址或使用白名单之外的方法。"""


def assert_request_allowed(method, url):
    for m, mode, target in READONLY_ENDPOINTS:
        if method != m:
            continue
        if mode == "exact" and url == target:
            return
        if mode == "prefix" and url.startswith(target) and CODE_RE.match(url[len(target):] or ""):
            return
    raise ReadOnlyViolation("只读契约：不允许 %s %s（白名单只有 3a 商品详情 GET 与 3b 装配库存查询 POST）" % (method, url[:120]))


# 响应里可能夹带带签名/令牌的临时链接，落盘前清除
_SIGNED_RE = re.compile(r"(x-oss-security-token|x-oss-signature|X-Amz-Signature|Signature=)", re.I)


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _scrub(obj):
    if isinstance(obj, dict):
        return {k: _scrub(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_scrub(v) for v in obj]
    if isinstance(obj, str) and _SIGNED_RE.search(obj):
        return "<已清除：带签名的临时链接>"
    return obj


class LiveClient:
    def __init__(self, trace, raw_dir, replay_dir=None, min_interval=MIN_INTERVAL,
                 timeout=15, enable_retail=True, enable_live=True):
        self.trace = trace
        self.raw_dir = raw_dir
        self.replay_dir = replay_dir
        self.min_interval = max(0.5, float(min_interval))
        self.timeout = timeout
        self.enable_retail = enable_retail
        self.enable_live = enable_live
        self._last = 0.0
        self._lock = threading.Lock()
        self._fails = {"assembly": 0, "retail": 0}
        self._open = {"assembly": False, "retail": False}
        self._cache = {}
        self.requests_made = 0
        self.opener = urllib.request.build_opener(_NoRedirect)  # 无 cookie 处理器
        os.makedirs(raw_dir, exist_ok=True)

    # ---------- 底层 ----------
    def _wait(self):
        with self._lock:
            d = time.time() - self._last
            if d < self.min_interval:
                time.sleep(self.min_interval - d)
            self._last = time.time()

    def _http(self, method, url, body=None, headers=None):
        assert_request_allowed(method, url)   # 先检查白名单，再限速、再发请求
        self._wait()
        self.requests_made += 1
        hdrs = {"User-Agent": TOOL_UA, "Accept": "application/json"}
        hdrs.update(headers or {})
        data = None
        if body is not None:
            data = json.dumps(body).encode("utf-8")
            hdrs["Content-Type"] = "application/json"
        req = urllib.request.Request(url, data=data, method=method, headers=hdrs)
        try:
            with self.opener.open(req, timeout=self.timeout) as r:
                return r.status, r.read().decode("utf-8", "replace"), None
        except urllib.error.HTTPError as e:
            try:
                txt = e.read().decode("utf-8", "replace")[:300]
            except Exception:
                txt = ""
            return e.code, txt, "HTTP %s %s" % (e.code, e.reason)
        except Exception as e:  # 超时 / DNS / SSL 等
            return None, "", "%s: %s" % (type(e).__name__, e)
        finally:
            self._last = time.time()   # 间隔从上一个请求「结束」算起，慢响应不会压缩间隔

    def _raw_path(self, route, code):
        return os.path.join(self.raw_dir, "%s_%s.json" % (route, code))

    def _load_replay(self, route, code):
        p = os.path.join(self.replay_dir, "raw", "%s_%s.json" % (route, code))
        if not os.path.exists(p):
            return None
        with open(p, encoding="utf-8") as f:
            return json.load(f)

    def _fetch(self, route, code):
        """返回 (record, error)。record 含 query_time/status/body。"""
        if self.replay_dir:
            rec = self._load_replay(route, code)
            if rec is None:
                return None, "回放目录中没有 %s_%s 的记录" % (route, code)
            rec = dict(rec)
            rec["replayed"] = True
            return rec, rec.get("error")
        if not self.enable_live:
            return None, "已禁用实时请求（--no-live）"
        if self._open[route]:
            return None, "熔断：该路由连续失败 %d 次，本次运行不再请求" % MAX_CONSECUTIVE_FAILS
        t = fmt_ts()
        if route == "assembly":
            req = {"method": "POST", "url": URL_ASSEMBLY,
                   "body": {"keyword": code, "currentPage": 1, "pageSize": 10}}
            status, text, err = self._http("POST", URL_ASSEMBLY, body=req["body"])
        else:
            req = {"method": "GET", "url": URL_RETAIL % code, "body": None}
            status, text, err = self._http("GET", req["url"],
                                           headers={"Referer": "https://jlcpcb.com/"})
        rec = {"route": route, "code": code, "request": req, "query_time": t,
               "http_status": status, "error": err, "body": None}
        if err is None:
            try:
                rec["body"] = _scrub(json.loads(text))
            except Exception as e:
                rec["error"] = "响应不是合法 JSON: %s" % e
        if rec["error"]:
            self._fails[route] += 1
            if self._fails[route] >= MAX_CONSECUTIVE_FAILS:
                self._open[route] = True
        else:
            self._fails[route] = 0
        with open(self._raw_path(route, code), "w", encoding="utf-8") as f:
            json.dump(rec, f, ensure_ascii=False, indent=1)
        return rec, rec["error"]

    # ---------- 3b 装配库存 ----------
    def assembly(self, code):
        key = ("assembly", code)
        if key in self._cache:
            return self._cache[key]
        out = {"code": code, "route": "3b", "found": False, "ok": False, "error": None,
               "stock": None, "presale": None, "library_type": None, "preferred": None,
               "prices": [], "attrs": {}, "model": None, "brand": None, "package": None,
               "type_name": None, "parent_name": None, "query_time": None, "evidence": None,
               "least_patch": None, "loss": None, "url": None, "replayed": False}
        if not CODE_RE.match(code or ""):
            out["error"] = "C 码格式不合法"
            self._cache[key] = out
            return out
        rec, err = self._fetch("assembly", code)
        raw_file = self._raw_path("assembly", code) if (rec and not rec.get("replayed")) else (
            os.path.join(self.replay_dir, "raw", "assembly_%s.json" % code) if rec else None)
        out["query_time"] = (rec or {}).get("query_time") or fmt_ts()
        out["replayed"] = bool(rec and rec.get("replayed"))
        if err:
            out["error"] = err
        else:
            body = rec["body"] or {}
            if body.get("code") != 200:
                out["error"] = "接口返回 code=%r message=%r" % (body.get("code"), body.get("message"))
            else:
                out["ok"] = True
                lst = (((body.get("data") or {}).get("componentPageInfo") or {}).get("list")) or []
                item = next((x for x in lst if x.get("componentCode") == code), None)
                if item:
                    out["found"] = True
                    out["stock"] = int(item.get("stockCount") or 0)
                    out["presale"] = item.get("canPresaleNumber")
                    out["library_type"] = item.get("componentLibraryType")
                    out["preferred"] = bool(item.get("preferredComponentFlag"))
                    out["model"] = item.get("componentModelEn")
                    out["brand"] = item.get("componentBrandEn")
                    out["package"] = item.get("componentSpecificationEn")
                    out["type_name"] = item.get("firstSortName")
                    out["parent_name"] = item.get("secondSortName")
                    out["least_patch"] = item.get("leastPatchNumber")
                    out["loss"] = item.get("lossNumber")
                    out["url"] = item.get("lcscGoodsUrl")
                    out["prices"] = [
                        (int(p["startNumber"]), int(p["endNumber"]), Decimal(str(p["productPrice"])))
                        for p in (item.get("componentPrices") or [])]
                    out["attrs"] = {a.get("attribute_name_en"): a.get("attribute_value_name")
                                    for a in (item.get("attributes") or []) if a.get("attribute_name_en")}
        summ = {k: out[k] for k in ("found", "stock", "library_type", "preferred", "model", "package")}
        summ["error"] = out["error"]
        out["evidence"] = self.trace.add_evidence(
            "live_assembly", "jlcpcb.com selectSmtComponentList/v2（JLCPCB 装配库存）",
            out["query_time"], ok=out["ok"] and out["found"], summary=summ,
            raw_file=raw_file, url=URL_ASSEMBLY,
            extra={"code": code, "replayed": out["replayed"]})
        self.trace.event("retrieve", "live.assembly", {"code": code}, summ, [out["evidence"]])
        self._cache[key] = out
        return out

    # ---------- 3a 零售库存 ----------
    def retail(self, code):
        key = ("retail", code)
        if key in self._cache:
            return self._cache[key]
        out = {"code": code, "route": "3a", "found": False, "ok": False, "error": None,
               "stock": None, "prices": [], "datasheet": None, "query_time": None,
               "evidence": None, "replayed": False, "skipped": False}
        if not self.enable_retail:
            out["skipped"] = True
            out["error"] = "已跳过（--no-retail）"
            self._cache[key] = out
            return out
        if not CODE_RE.match(code or ""):
            out["error"] = "C 码格式不合法"
            self._cache[key] = out
            return out
        rec, err = self._fetch("retail", code)
        raw_file = self._raw_path("retail", code) if (rec and not rec.get("replayed")) else (
            os.path.join(self.replay_dir, "raw", "retail_%s.json" % code) if rec else None)
        out["query_time"] = (rec or {}).get("query_time") or fmt_ts()
        out["replayed"] = bool(rec and rec.get("replayed"))
        if err:
            out["error"] = err
        else:
            body = rec["body"] or {}
            res = body.get("result")
            if body.get("code") != 200:
                out["error"] = "接口返回 code=%r msg=%r" % (body.get("code"), body.get("msg"))
            else:
                out["ok"] = True
                if res:
                    out["found"] = True
                    out["stock"] = int(res.get("stockNumber") or 0)
                    out["datasheet"] = res.get("pdfUrl")
                    out["prices"] = [(int(p["ladder"]), Decimal(str(p["usdPrice"])))
                                     for p in (res.get("productPriceList") or [])]
        summ = {"found": out["found"], "stock": out["stock"], "error": out["error"]}
        out["evidence"] = self.trace.add_evidence(
            "live_retail", "wmsc.lcsc.com product/detail（LCSC 零售库存，非装配库存）",
            out["query_time"], ok=out["ok"] and out["found"], summary=summ,
            raw_file=raw_file, url=URL_RETAIL % code,
            extra={"code": code, "replayed": out["replayed"]})
        self.trace.event("retrieve", "live.retail", {"code": code}, summ, [out["evidence"]])
        self._cache[key] = out
        return out

    def status(self):
        return {"requests_made": self.requests_made, "fails": dict(self._fails),
                "circuit_open": dict(self._open), "min_interval_s": self.min_interval,
                "replay": self.replay_dir}
