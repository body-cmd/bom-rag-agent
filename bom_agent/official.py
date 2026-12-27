"""官方 Open API（getComponentDetailByCode）：备用路，MVP 只做凭证状态检测。

只检查环境变量是否存在（不读取、不打印值）。不构造或发送任何签名请求：
签名规范（JOP / HMAC-SHA256）目前只来自第三方文档，未经官方文档核实，也没有可用凭证做验证。
"""
import os

ENV_ALIASES = {
    "app_id": ["JLCPCB_APP_ID"],
    "access_key": ["JLCPCB_ACCESS_KEY", "JLCPCB_API_KEY"],
    "secret_key": ["JLCPCB_SECRET_KEY", "JLCPCB_API_SECRET"],
}
APPLY_URL = "https://api.jlcpcb.com"


def status():
    missing = [k for k, names in ENV_ALIASES.items() if not any(os.environ.get(n) for n in names)]
    configured = not missing
    return {
        "configured": configured,
        "missing": missing,
        "label": ("已检测到凭证变量，但 MVP 不发起签名请求" if configured else "未配置"),
        "apply_url": APPLY_URL,
        "note": ("MVP 不实现签名请求（签名规范未经官方文档核实）；官方 API 获批后再接入。"),
    }
