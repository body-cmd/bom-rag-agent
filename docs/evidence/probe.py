#!/usr/bin/env python3
"""Week1 data spike probe. Read-only, no login, no cookies, single attempt per request, >=0.6s gap."""
import json, time, sys, datetime, requests

BJ = datetime.timezone(datetime.timedelta(hours=8))
UA = "eda-ai-week1-spike/0.1 (read-only research; no login)"
CODES = ["C25804", "C14663", "C8734"]
OUT = sys.argv[1]
records = []
last = [0.0]

def gap():
    d = time.time() - last[0]
    if d < 0.6:
        time.sleep(0.6 - d)

def call(route, name, method, url, **kw):
    gap()
    t = datetime.datetime.now(BJ).strftime("%Y-%m-%d %H:%M:%S UTC+8")
    rec = {"route": route, "name": name, "method": method, "url": url, "time_bj": t,
           "req_body": kw.get("json")}
    try:
        s = requests.Session()  # fresh session, no cookies persisted across calls
        r = s.request(method, url, timeout=15, allow_redirects=False,
                      headers={"User-Agent": UA, "Accept": "application/json",
                               **kw.pop("headers", {})}, **kw)
        rec.update(status=r.status_code, content_type=r.headers.get("content-type"),
                   resp_headers={k: v for k, v in r.headers.items()
                                 if k.lower() in ("server", "location", "x-cache", "via", "retry-after", "www-authenticate")},
                   body=r.text[:200000])
    except Exception as e:
        rec.update(error=repr(e))
    last[0] = time.time()
    records.append(rec)
    print(route, name, rec.get("status"), rec.get("error", ""), len(rec.get("body", "") or ""))
    return rec

# Route 1: official Open API, unsigned probe (no credentials exist) - one request only
call("route1", "official-unsigned", "POST",
     "https://open.jlcpcb.com/overseas/openapi/component/getComponentDetailByCode",
     json={"componentCodes": ["C25804"]})

# Route 3a: wmsc.lcsc.com (LCSC retail)
for c in CODES:
    call("route3a", c, "GET", f"https://wmsc.lcsc.com/ftps/wm/product/detail?productCode={c}",
         headers={"Referer": "https://jlcpcb.com/"})

# Route 3b: jlcpcb.com SMT list (JLCPCB assembly)
for c in CODES:
    call("route3b", c, "POST",
         "https://jlcpcb.com/api/overseas-pcb-order/v1/shoppingCart/smtGood/selectSmtComponentList/v2",
         json={"keyword": c, "currentPage": 1, "pageSize": 10})

json.dump(records, open(OUT, "w"), ensure_ascii=False, indent=1)
