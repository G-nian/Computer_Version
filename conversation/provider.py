"""Optional server-side adapter for an approved chat/completions service.

Only the server reads this configuration. Generation and review are two separate
requests; the review call is never merged into the generation call, so a single
model failure cannot silently approve itself.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

from .deadline import provider_deadline, remaining

PROMPTS = Path(__file__).with_name("prompts")


def _unique_fields(pairs):
    obj = {}
    for key, value in pairs:
        if key in obj:
            raise ValueError("供应商的 JSON 包含重复字段。")
        obj[key] = value
    return obj


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class ChatProvider:
    def __init__(self, endpoint, model, *, reviewer_model=None, token=None,
                 timeout=5.0, extended_timeout=60.0, transport=None):
        url = urlsplit(endpoint)
        local = url.hostname in {"localhost", "127.0.0.1", "::1"}
        if (url.scheme != "https" and not (local and url.scheme == "http")) or not url.hostname:
            raise ValueError("远程服务使用 HTTPS，本机回环端口可使用 HTTP。")
        if url.username or url.password or url.fragment or url.query or not model.strip():
            raise ValueError("请单独配置凭据，并指定模型别名与完整接口。")
        if not 0 < timeout <= 60 or not 0 < extended_timeout <= 60:
            raise ValueError("每次请求的超时须大于 0 且最多 60 秒。")
        self.endpoint, self.model, self.reviewer_model = endpoint, model, reviewer_model or model
        self.token, self.timeout = token, timeout
        self.extended_timeout = extended_timeout
        self.transport = transport or build_opener(NoRedirect()).open
        self.generate_prompt = (PROMPTS / "generate.txt").read_text(encoding="utf-8")
        self.review_prompt = (PROMPTS / "review.txt").read_text(encoding="utf-8")

    @classmethod
    def from_environment(cls):
        return cls(os.environ["CONVERSATION_ENDPOINT"], os.environ["CONVERSATION_MODEL"],
                   reviewer_model=os.getenv("CONVERSATION_REVIEW_MODEL"),
                   token=os.getenv("CONVERSATION_TOKEN"),
                   timeout=float(os.getenv("CONVERSATION_TIMEOUT", "5")),
                   extended_timeout=float(os.getenv("CONVERSATION_EXTENDED_TIMEOUT", "60")))

    def _chat(self, model, prompt, data, max_tokens, temperature=0, timeout=None):
        payload = {"model": model, "temperature": temperature, "max_tokens": max_tokens,
                   "stream": False, "messages": [
                       {"role": "system", "content": prompt},
                       {"role": "user", "content": json.dumps(data, ensure_ascii=False)}]}
        headers = {"Content-Type": "application/json", "Accept": "application/json"}
        if self.token:
            headers["Authorization"] = "Bearer " + self.token
        req = Request(self.endpoint, data=json.dumps(payload).encode(), headers=headers, method="POST")
        timeout = min(timeout or self.timeout, remaining(provider_deadline.get()))
        if timeout <= 0:
            raise TimeoutError("回复模型预算已用完。")
        with self.transport(req, timeout=timeout) as response:
            body = response.read(262145)
        if len(body) > 262144:
            raise ValueError("供应商响应过大。")
        envelope = json.loads(body, object_pairs_hook=_unique_fields)
        text = envelope["choices"][0]["message"]["content"]
        result = json.loads(text, object_pairs_hook=_unique_fields)
        if not isinstance(result, dict):
            raise ValueError("供应商需要返回 JSON 对象。")
        return result

    def generate(self, context):
        # 0.5：保留人格感和措辞变化，又不至于跑题；审核仍用 temperature=0。
        # extended 需要 300–600 字，600 token 会被截断成不合规的半段；单次
        # 请求也需要比 brief 更长的超时，否则 12 秒预算外的生成必被砍断。
        if context.get("reply_mode") == "extended":
            return self._chat(self.model, self.generate_prompt, context, 2000,
                              temperature=0.5, timeout=self.extended_timeout)
        return self._chat(self.model, self.generate_prompt, context, 600, temperature=0.5)

    def review(self, context, candidate):
        # extended 的候选本身可能到 600 字、上下文含摘要；若仍用 brief 的 5 秒
        # 超时，生成花了 50 秒后审核会在 5 秒处被砍掉，白白退回固定短句。
        timeout = (self.extended_timeout
                   if context.get("reply_mode") == "extended" else None)
        decision = self._chat(self.reviewer_model, self.review_prompt,
                              {"context": context, "candidate": candidate}, 40,
                              timeout=timeout)
        return set(decision) == {"allow"} and decision["allow"] is True
