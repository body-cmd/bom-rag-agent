"""只读契约的静态自检：doctor 每次运行都会执行，并在输出里声明结果。

契约：全流程只读，不调用下单、购物车、登录、支付类接口。
自检三项（都是对本仓库源码的机械检查，不是对外部接口行为的证明）：
  1 端点白名单：live.py 里登记的端点只有 3a 商品详情（GET）与 3b 装配库存查询（POST）；
    每个端点路径的「操作段」（最后一段）必须是只读动词（select/get/query/list/detail 开头）。
  2 禁用词：端点路径的操作段里不得出现 add/create/submit/update/delete/save/pay/checkout/login/signin/passport/order 等词。
    端点路径的命名空间段允许出现 shoppingCart / order（3b 的真实路径就含这两个词，见 live.py 说明），不在禁用词检查范围；
    这一点在报告里如实披露，而不是靠改词绕过。
  3 网络调用范围：只有 live.py（访问 jlcpcb.com / wmsc.lcsc.com）和 llm.py（访问用户配置的模型网关）可以导入网络库；
    其余模块导入 urllib.request / http.client / socket / requests / subprocess 即判失败。
"""
import ast
import os
import re
from urllib.parse import urlparse

from . import live
from .verdict import FAIL, PASS, outcome as O

PKG_DIR = os.path.dirname(os.path.abspath(__file__))
NETWORK_MODULES = {"urllib.request", "http.client", "socket", "requests", "subprocess", "ftplib", "smtplib", "ssl"}
NETWORK_OK_FILES = {"live.py", "llm.py", "readonly.py"}    # readonly.py 只读取源码文本，不导入网络库
READ_VERBS = re.compile(r"^(select|get|query|list|detail|search)", re.I)
FORBIDDEN_OP = re.compile(r"(add|create|submit|update|delete|remove|save|pay|checkout|login|signin|sign-in|passport|order|"
                          r"confirm|cancel|place|insert|upload)", re.I)
ALLOWED_HOSTS = {"jlcpcb.com", "wmsc.lcsc.com"}


def _op_segment(url):
    path = urlparse(url).path.rstrip("/")
    seg = path.split("/")[-1]
    if re.fullmatch(r"v\d+", seg):                 # .../selectSmtComponentList/v2 → 取 v2 之前的一段
        seg = path.split("/")[-2]
    return seg


def _imports(path):
    with open(path, encoding="utf-8") as f:
        tree = ast.parse(f.read())
    mods = set()
    for n in ast.walk(tree):
        if isinstance(n, ast.Import):
            mods |= {a.name for a in n.names}
        elif isinstance(n, ast.ImportFrom) and n.module:
            mods.add(n.module)
            mods |= {"%s.%s" % (n.module, a.name) for a in n.names}
    return mods


def self_check():
    """返回 {state, problems, endpoints, ...}；problems 为空即通过。"""
    problems, endpoints = [], []
    for method, mode, target in live.READONLY_ENDPOINTS:
        host = urlparse(target).hostname
        op = _op_segment(target)
        endpoints.append({"method": method, "host": host, "operation": op})
        if host not in ALLOWED_HOSTS:
            problems.append("端点主机 %s 不在允许列表" % host)
        if not READ_VERBS.match(op):
            problems.append("端点操作段 %r 不是只读动词" % op)
        if FORBIDDEN_OP.search(op):
            problems.append("端点操作段 %r 含禁用词" % op)
        if method not in ("GET", "POST"):
            problems.append("方法 %s 不允许" % method)
    bad_net = []
    for fn in sorted(os.listdir(PKG_DIR)):
        if fn.endswith(".py") and fn not in NETWORK_OK_FILES:
            hit = sorted(m for m in _imports(os.path.join(PKG_DIR, fn)) if m in NETWORK_MODULES)
            if hit:
                bad_net.append("%s 导入 %s" % (fn, ",".join(hit)))
    problems += bad_net
    return {"state": PASS if not problems else FAIL, "problems": problems, "endpoints": endpoints,
            "network_modules_only_in": sorted(NETWORK_OK_FILES - {"readonly.py"})}


def doctor_outcome():
    r = self_check()
    if r["state"] == PASS:
        text = ("只读自检通过：端点白名单 %d 个（%s）；操作段均为只读动词且无写类禁用词；网络库只在 %s 导入。"
                "契约：全流程只读，不调用下单/购物车/登录/支付接口。" % (
                    len(r["endpoints"]), "；".join("%s %s %s" % (e["method"], e["host"], e["operation"]) for e in r["endpoints"]),
                    "、".join(r["network_modules_only_in"])))
        return O("DOC-READONLY", PASS, text, report=r)
    return O("DOC-READONLY", FAIL, "只读自检失败：" + "；".join(r["problems"]), report=r)
