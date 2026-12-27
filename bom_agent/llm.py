"""大模型客户端（OpenAI 兼容 /chat/completions，仅标准库）。

默认通道：本机 Magpie 网关 http://127.0.0.1:3425/v1（OpenAI 兼容；本机访问不需要密钥），模型 auto/deepseek-v4.1-flash（低成本）。
可用环境变量覆盖：BOM_AGENT_LLM_BASE_URL、BOM_AGENT_LLM_MODEL、BOM_AGENT_LLM_API_KEY（可选，设置后以 Bearer 发送，
不会写入任何记录或日志）。

每次调用都写运行记录：
  <run>/llm_calls.jsonl     一行一次调用：厂商、通道、请求/返回模型、时间、耗时、输入/输出摘要、token、状态、校验结果
  <run>/llm/<key>.<n>.json  完整请求与响应（不含密钥），key = sha256(模型+消息+参数)，n = 第几次尝试
--replay 时按同样的 key 读取这些文件，不访问模型，结果可复现。

模型输出只当作「待校验的建议」：解析结果要通过原文落地校验，解读文字要通过证据校验，否则丢弃并标注。
"""
import hashlib
import json
import os
import re
import time
import urllib.error
import urllib.request

from .util import fmt_ts

DEFAULT_BASE = "http://127.0.0.1:3425/v1"
DEFAULT_MODEL = "auto/deepseek-v4.1-flash"
MAX_ATTEMPTS = 2   # 输出不是合法 JSON 时最多重试 1 次


def provider_label(base_url, model):
    host = re.sub(r"^https?://", "", base_url).split("/")[0]
    vendor = "DeepSeek" if "deepseek" in model else (
        "智谱 GLM" if "glm" in model else ("MiniMax" if "minimax" in model else (
            "通义千问" if "qwen" in model else "未知")))
    gw = "Magpie 本地网关（OpenAI 兼容）" if host.startswith(("127.0.0.1:3425", "localhost:3425")) else host
    return "%s（模型名所属厂商）经 %s" % (vendor, gw)


def _extract_json(text):
    t = (text or "").strip()
    t = re.sub(r"^```(?:json)?\s*|\s*```$", "", t, flags=re.S).strip()
    try:
        return json.loads(t)
    except Exception:
        pass
    m = re.search(r"\{.*\}", t, re.S)
    if m:
        try:
            return json.loads(m.group(0))
        except Exception:
            return None
    return None


def _summ(s, n=160):
    s = re.sub(r"\s+", " ", str(s))
    return s if len(s) <= n else s[:n] + "…"


class LlmClient:
    def __init__(self, run_dir, mode="auto", base_url=None, model=None, replay_dir=None, timeout=90, temperature=0):
        self.run_dir = run_dir
        self.mode = mode            # auto / on / off
        self.base_url = (base_url or os.environ.get("BOM_AGENT_LLM_BASE_URL") or DEFAULT_BASE).rstrip("/")
        self.model = model or os.environ.get("BOM_AGENT_LLM_MODEL") or DEFAULT_MODEL
        self._key = os.environ.get("BOM_AGENT_LLM_API_KEY")   # 只在内存中，不落盘不打印
        self.replay_dir = replay_dir
        self.timeout = timeout
        self.temperature = temperature   # 正常运行恒为 0；只有 A/B 实验为了得到多个独立样本才调高，并如实记录
        self.unavailable_reason = None
        os.makedirs(os.path.join(run_dir, "llm"), exist_ok=True)
        self.calls = len(load_calls(run_dir))   # 同一运行目录多次调用时编号连续

    # ---------- 可用性 ----------
    def enabled(self):
        return self.mode != "off"

    def check_available(self):
        """返回 (可用, 原因)。replay 时只看 fixtures/llm 是否存在。"""
        if self.mode == "off":
            return False, "已用 --llm off 关闭"
        if self.replay_dir:
            d = os.path.join(self.replay_dir, "llm")
            ok = os.path.isdir(d) and bool(os.listdir(d))
            return ok, None if ok else "回放目录中没有 llm/ 记录"
        try:
            req = urllib.request.Request(self.base_url + "/models", headers=self._headers())
            with urllib.request.urlopen(req, timeout=8) as r:
                json.load(r)
            return True, None
        except Exception as e:
            return False, "模型通道不可达：%s: %s" % (type(e).__name__, e)

    def _headers(self):
        h = {"Content-Type": "application/json"}
        if self._key:
            h["Authorization"] = "Bearer " + self._key
        return h

    # ---------- 调用 ----------
    def chat_json(self, purpose, system, user, max_tokens=1500, validate=None):
        """调用模型，要求返回 JSON 对象。validate(data)->(ok, 说明) 可选。

        返回 {ok, data, call_ids, error, model_returned}。永不抛异常；失败时 ok=False 并写明原因。
        """
        result = {"ok": False, "data": None, "call_ids": [], "error": None, "model_returned": None}
        msgs = [{"role": "system", "content": system}, {"role": "user", "content": user}]
        for attempt in range(1, MAX_ATTEMPTS + 1):
            body = {"model": self.model, "messages": msgs, "temperature": self.temperature, "max_tokens": max_tokens,
                    "response_format": {"type": "json_object"}}
            key = hashlib.sha256(json.dumps({"b": body, "a": attempt}, ensure_ascii=False, sort_keys=True)
                                 .encode("utf-8")).hexdigest()
            self.calls += 1
            call_id = "L%04d" % self.calls
            t0 = time.time()
            started = fmt_ts()
            status, text, returned, usage, err, finish = "ok", None, None, {}, None, None
            if self.replay_dir:
                p = os.path.join(self.replay_dir, "llm", "%s.%d.json" % (key, attempt))
                if not os.path.exists(p):
                    status, err = "replay_missing", "回放目录中没有这次调用的记录（%s.%d）" % (key[:12], attempt)
                else:
                    with open(p, encoding="utf-8") as f:
                        rec = json.load(f)
                    text, returned, usage = rec["response_text"], rec.get("model_returned"), rec.get("usage") or {}
                    finish = rec.get("finish_reason")
                    err = rec.get("error")
                    status = "replayed" if not err else "replayed_error"
            else:
                try:
                    req = urllib.request.Request(self.base_url + "/chat/completions",
                                                 data=json.dumps(body).encode("utf-8"), headers=self._headers())
                    with urllib.request.urlopen(req, timeout=self.timeout) as r:
                        resp = json.load(r)
                    text = resp["choices"][0]["message"].get("content") or ""
                    finish = resp["choices"][0].get("finish_reason")
                    returned, usage = resp.get("model"), resp.get("usage") or {}
                except Exception as e:
                    status, err = "error", "%s: %s" % (type(e).__name__, e)
            data = _extract_json(text) if text is not None else None
            vmsg = None
            if err is None and data is None:
                status = "invalid_json"
                err = ("输出被截断（finish_reason=length，max_tokens=%d）" % max_tokens if finish == "length"
                       else "返回内容不是合法 JSON：%s" % _summ(text, 120))
            elif err is None and validate:
                ok, vmsg = validate(data)
                if not ok:
                    status, err = "invalid_content", vmsg
            latency = round(time.time() - t0, 2)
            # 完整请求/响应（不含密钥）
            if not self.replay_dir:
                with open(os.path.join(self.run_dir, "llm", "%s.%d.json" % (key, attempt)), "w", encoding="utf-8") as f:
                    json.dump({"call_id": call_id, "purpose": purpose, "key": key, "attempt": attempt,
                               "request": body, "response_text": text, "model_returned": returned,
                               "usage": usage, "error": err, "time": started, "finish_reason": finish},
                              f, ensure_ascii=False, indent=1)
            line = {
                "call_id": call_id, "purpose": purpose, "time": started, "attempt": attempt, "key": key,
                "provider": provider_label(self.base_url, self.model), "channel": self.base_url,
                "model_requested": self.model, "model_returned": returned, "temperature": self.temperature, "max_tokens": max_tokens,
                "latency_s": latency, "replayed": bool(self.replay_dir), "status": status,
                "input_summary": {"system": _summ(system, 80), "user_chars": len(user), "user_head": _summ(user, 160),
                                  "sha256": hashlib.sha256(user.encode("utf-8")).hexdigest()[:16]},
                "output_summary": _summ(text if text is not None else "", 200),
                "tokens": {"prompt": usage.get("prompt_tokens"), "completion": usage.get("completion_tokens"),
                           "total": usage.get("total_tokens")},
                "error": err,
            }
            with open(os.path.join(self.run_dir, "llm_calls.jsonl"), "a", encoding="utf-8") as f:
                f.write(json.dumps(line, ensure_ascii=False) + "\n")
            result["call_ids"].append(call_id)
            result["model_returned"] = returned or result["model_returned"]
            if err is None:
                result.update(ok=True, data=data, error=None)
                return result
            result["error"] = err
            if status == "error" and "429" in (err or "") and attempt < MAX_ATTEMPTS and not self.replay_dir:
                time.sleep(6)  # 网关限流（HTTP 429）：等 6 秒后重试 1 次，两次都记录
                continue
            if status in ("error", "replay_missing", "replayed_error"):
                break          # 其他通道故障不重试
        return result


def load_calls(run_dir):
    p = os.path.join(run_dir, "llm_calls.jsonl")
    if not os.path.exists(p):
        return []
    with open(p, encoding="utf-8") as f:
        return [json.loads(x) for x in f if x.strip()]
