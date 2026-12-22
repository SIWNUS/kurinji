"""One interface over four kinds of provider.

Messages are plain dictionaries: {"role": "user", "text", "images": [(type, base64)]}, {"role": "assistant", "raw"} and
{"role": "tools", "results": [{"id", "name", "content", "error"}]}. Each adapter keeps its own reply in "raw" and sends it back unchanged.
"""
import json
from dataclasses import dataclass, field

import anthropic
import httpx

from core import net

TIMEOUT = 120


class ProviderError(Exception):
    """The message is safe to show. It never contains a key or a prompt."""


@dataclass
class Reply:
    text: str = ""
    calls: list = field(default_factory=list)  # {"id", "name", "input"}
    raw: object = None
    tokens_in: int = 0
    tokens_out: int = 0


class Provider:
    def __init__(self, secret, base_url="", allow_private=False):
        self.secret, self.base_url, self.allow_private = secret, base_url.rstrip("/"), allow_private

    def models(self):
        raise NotImplementedError

    def complete(self, model, system, messages, tools=None, schema=None, max_tokens=16000):
        raise NotImplementedError

    def embed(self, model, texts, dims):
        return None


def explain(status):
    return {400: "The provider did not accept the request. Check that the chosen model supports this feature.", 401: "The key was not accepted.", 403: "The key is not allowed to do this.", 404: "The model was not found. Choose another one.",
            413: "The text is too long for this model.", 429: "The provider's limit was reached. Try again in a few minutes."}.get(status, f"The provider had a problem ({status}). Try again later.")


class Anthropic(Provider):
    def client(self):
        return anthropic.Anthropic(api_key=self.secret, timeout=TIMEOUT, max_retries=2)

    def run(self, fn):
        try:
            return fn(self.client())
        except anthropic.APITimeoutError:
            raise ProviderError("The provider took too long to answer. Try again.") from None
        except anthropic.APIConnectionError:
            raise ProviderError("The provider could not be reached.") from None
        except anthropic.APIStatusError as e:
            raise ProviderError(explain(e.status_code)) from None

    def models(self):
        return self.run(lambda c: [m.id for m in c.models.list(limit=100)])

    def convert(self, messages):
        out = []
        for m in messages:
            if m["role"] == "assistant":
                out.append({"role": "assistant", "content": m["raw"] if m.get("raw") is not None else m["text"]})
            elif m["role"] == "tools":
                out.append({"role": "user", "content": [{"type": "tool_result", "tool_use_id": r["id"], "content": r["content"], **({"is_error": True} if r.get("error") else {})} for r in m["results"]]})
            else:
                images = [{"type": "image", "source": {"type": "base64", "media_type": t, "data": d}} for t, d in m.get("images", [])]
                out.append({"role": "user", "content": [*images, {"type": "text", "text": m["text"]}] if images else m["text"]})
        return out

    def complete(self, model, system, messages, tools=None, schema=None, max_tokens=16000):
        kw = {}
        if tools:
            kw["tools"] = [{"name": t["name"], "description": t["description"], "input_schema": t["schema"]} for t in tools]
        if schema:
            kw["output_config"] = {"format": {"type": "json_schema", "schema": schema}}
        r = self.run(lambda c: c.messages.create(model=model, max_tokens=max_tokens, system=system, messages=self.convert(messages), **kw))
        if r.stop_reason == "refusal":
            raise ProviderError("The model declined to answer this.")
        if r.stop_reason == "schema_enforcement_failed":
            raise ProviderError("The model's answer was not in the expected form. Try again.")
        if r.stop_reason == "max_tokens":
            raise ProviderError("The answer was too long and was cut off. Ask for something shorter.")
        calls = [{"id": b.id, "name": b.name, "input": b.input} for b in r.content if b.type == "tool_use"] if r.stop_reason == "tool_use" else []
        used = r.usage.input_tokens + (r.usage.cache_read_input_tokens or 0) + (r.usage.cache_creation_input_tokens or 0)
        return Reply("".join(b.text for b in r.content if b.type == "text"), calls, r.content, used, r.usage.output_tokens)


class Http(Provider):
    def call(self, method, url, headers, body=None):
        try:
            r = net.request(method, url, allow_private=self.allow_private, timeout=TIMEOUT, headers=headers, **({"json": body} if body is not None else {}))
        except httpx.TimeoutException:
            raise ProviderError("The provider took too long to answer. Try again.") from None
        except httpx.HTTPError:
            raise ProviderError("The provider could not be reached.") from None
        if r.status_code >= 300:
            raise ProviderError(explain(r.status_code))
        try:
            return r.json()
        except ValueError:
            raise ProviderError("The provider's answer could not be read.") from None


class OpenAI(Http):
    limit_name = "max_completion_tokens"
    root = "https://api.openai.com/v1"

    @property
    def url(self):
        return self.base_url or self.root

    @property
    def headers(self):
        return {"Authorization": f"Bearer {self.secret}"}

    def models(self):
        return sorted(m["id"] for m in self.call("GET", f"{self.url}/models", self.headers).get("data", []))

    def convert(self, system, messages):
        out = [{"role": "system", "content": system}]
        for m in messages:
            if m["role"] == "assistant":
                out.append(m["raw"] if m.get("raw") is not None else {"role": "assistant", "content": m["text"]})
            elif m["role"] == "tools":
                out += [{"role": "tool", "tool_call_id": r["id"], "content": r["content"]} for r in m["results"]]
            else:
                images = [{"type": "image_url", "image_url": {"url": f"data:{t};base64,{d}"}} for t, d in m.get("images", [])]
                out.append({"role": "user", "content": [{"type": "text", "text": m["text"]}, *images] if images else m["text"]})
        return out

    def format(self, schema):
        return {"type": "json_schema", "json_schema": {"name": "answer", "strict": True, "schema": schema}}

    def complete(self, model, system, messages, tools=None, schema=None, max_tokens=16000):
        body = {"model": model, "messages": self.convert(system, messages), self.limit_name: max_tokens}
        if tools:
            body["tools"] = [{"type": "function", "function": {"name": t["name"], "description": t["description"], "parameters": t["schema"]}} for t in tools]
        if schema:
            body["response_format"] = self.format(schema)
        r = self.call("POST", f"{self.url}/chat/completions", self.headers, body)
        try:
            c = r["choices"][0]
            m = c["message"]
        except (KeyError, IndexError):
            raise ProviderError("The provider sent an empty answer.") from None
        if c.get("finish_reason") == "length":
            raise ProviderError("The answer was too long and was cut off. Ask for something shorter.")
        if m.get("refusal") or c.get("finish_reason") == "content_filter":
            raise ProviderError("The model declined to answer this.")
        calls = []
        for t in m.get("tool_calls") or []:
            try:
                args = json.loads(t["function"]["arguments"] or "{}")
            except ValueError:
                args = None
            calls.append({"id": t["id"], "name": t["function"]["name"], "input": args})
        raw = {"role": "assistant", "content": m.get("content"), **({"tool_calls": m["tool_calls"]} if m.get("tool_calls") else {})}
        u = r.get("usage") or {}
        return Reply(m.get("content") or "", calls, raw, u.get("prompt_tokens", 0), u.get("completion_tokens", 0))

    def embed(self, model, texts, dims):
        out = []
        for i in range(0, len(texts), 64):
            r = self.call("POST", f"{self.url}/embeddings", self.headers, {"model": model, "input": texts[i:i + 64], "dimensions": dims})
            out += [d["embedding"] for d in sorted(r["data"], key=lambda d: d["index"])]
        return out


class Compatible(OpenAI):
    """Servers that copy the OpenAI interface. Many know only the older names, so those are used."""

    limit_name = "max_tokens"

    @property
    def url(self):
        if not self.base_url:
            raise ProviderError("Enter the address of the endpoint.")
        return self.base_url

    def format(self, schema):
        return {"type": "json_object"}

    def complete(self, model, system, messages, tools=None, schema=None, max_tokens=8000):
        if schema:
            system = f"{system}\n\nAnswer only with JSON that matches this schema:\n{json.dumps(schema)}"
        return super().complete(model, system, messages, tools, schema, max_tokens)


class Gemini(Http):
    root = "https://generativelanguage.googleapis.com/v1beta"

    @property
    def headers(self):
        return {"x-goog-api-key": self.secret}

    def models(self):
        r = self.call("GET", f"{self.root}/models?pageSize=200", self.headers)
        return sorted(m["name"].removeprefix("models/") for m in r.get("models", []))

    def complete(self, model, system, messages, tools=None, schema=None, max_tokens=16000):
        contents = []
        for m in messages:
            if m["role"] == "assistant":
                contents.append(m["raw"] if m.get("raw") is not None else {"role": "model", "parts": [{"text": m["text"]}]})
            elif m["role"] == "tools":
                contents.append({"role": "user", "parts": [{"functionResponse": {"name": r["name"], "response": {"error" if r.get("error") else "result": r["content"]}}} for r in m["results"]]})
            else:
                contents.append({"role": "user", "parts": [*({"inlineData": {"mimeType": t, "data": d}} for t, d in m.get("images", [])), {"text": m["text"]}]})
        body = {"systemInstruction": {"parts": [{"text": system}]}, "contents": contents, "generationConfig": {"maxOutputTokens": max_tokens}}
        if tools:
            body["tools"] = [{"functionDeclarations": [{"name": t["name"], "description": t["description"], "parametersJsonSchema": t["schema"]} for t in tools]}]
        if schema:
            body["generationConfig"] |= {"responseMimeType": "application/json", "responseJsonSchema": schema}
        r = self.call("POST", f"{self.root}/models/{model}:generateContent", self.headers, body)
        c = (r.get("candidates") or [{}])[0]
        parts = c.get("content", {}).get("parts")
        if c.get("finishReason") == "MAX_TOKENS":
            raise ProviderError("The answer was too long and was cut off. Ask for something shorter.")
        if not parts:
            raise ProviderError("The model declined to answer this.")
        calls = [{"id": str(i), "name": p["functionCall"]["name"], "input": p["functionCall"].get("args", {})} for i, p in enumerate(parts) if "functionCall" in p]
        u = r.get("usageMetadata", {})
        return Reply("".join(p.get("text", "") for p in parts if not p.get("thought")), calls, c["content"], u.get("promptTokenCount", 0), u.get("candidatesTokenCount", 0) + u.get("thoughtsTokenCount", 0))

    def embed(self, model, texts, dims):
        out = []
        for i in range(0, len(texts), 64):
            r = self.call("POST", f"{self.root}/models/{model}:batchEmbedContents", self.headers, {"requests": [{"model": f"models/{model}", "content": {"parts": [{"text": t}]}, "outputDimensionality": dims} for t in texts[i:i + 64]]})
            out += [e["values"] for e in r["embeddings"]]
        return out


ADAPTERS = {"anthropic": Anthropic, "openai": OpenAI, "gemini": Gemini, "compatible": Compatible}


def get(key):
    from django.conf import settings

    return ADAPTERS[key.provider](key.secret, key.base_url if key.provider == "compatible" else "", settings.AI_ALLOW_PRIVATE_ENDPOINTS and key.provider == "compatible")
