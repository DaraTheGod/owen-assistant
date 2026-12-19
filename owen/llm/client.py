"""One door to every LLM: OpenAI-compatible providers, fallback chain, cost log, budget."""
from __future__ import annotations

import asyncio
import datetime as dt
import json
import logging
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

from openai import AsyncOpenAI

from owen.core.config import DATA

log = logging.getLogger(__name__)


# Used when config.yaml has no entry (an installed copy keeps its old config.yaml on upgrade).
DEFAULT_ROUTES = {"control": "meta/muse-ember-1.1",      # sees the screen and picks the next action
                  "ears": "xiaomi/mimo-v2.6-flash"}             # hears the recording itself
ROUTE_OPTIONS: dict[str, dict] = {"control": {"max_tokens": 1200, "temperature": 0.2, "timeout": 15},
                                  "task": {"max_tokens": 6000, "temperature": 0.3, "timeout": 60},
                                  "check": {"max_tokens": 1000, "temperature": 0.0, "timeout": 30},
                                  "reading": {"max_tokens": 1500, "temperature": 0.3, "timeout": 60},
                                  "search": {"max_tokens": 1000, "temperature": 0.0, "timeout": 20},
                                  "ears": {"max_tokens": 300, "temperature": 0.0},
                                  "design": {"max_tokens": 9000, "temperature": 0.7, "timeout": 150}}
# Routes without a model of their own borrow one (config.yaml can still name one).
SAME_AS = {"design": "smart"}
ROUTE_FALLBACK = {"ears": ["qwen/qwen3.8-omni-flash"]}          # the normal fallbacks can't hear
# Thinking before answering costs seconds. These models are told how much of it we want.
REASONING = {"xiaomi/mimo-v2.6-flash": {"enabled": False}, "qwen/qwen3.8-omni-flash": {"enabled": False},
             "meta/muse-ember-1.1": {"effort": "minimal"}}
# Planning a whole task and judging its result are worth a moment of thought.
THINK_MORE = {"task": {"effort": "low"}, "check": {"effort": "low"}}
# Routes whose model (any model) should think only briefly. 2026-12-19: the design model thought ~5,000 tokens before an
# 8 KB picture, 86 s, and twice ran out of room before the picture was written.
THINK_LESS = {"design": {"effort": "low"}}


class BudgetExceeded(RuntimeError):
    pass


class AllModelsFailed(RuntimeError):
    pass


@dataclass
class ChatResult:
    message: Any          # openai ChatCompletionMessage (has .content and .tool_calls)
    model: str
    cost_usd: float


class ChatBackend(Protocol):
    async def chat(self, route: str, messages: list[dict], tools: list[dict] | None = None,
                   essential: bool = True) -> ChatResult: ...


class LLMClient:
    def __init__(self, cfg: dict, usage_path: Path | None = None) -> None:
        self.cfg = cfg
        self.usage_path = usage_path or DATA / "usage.jsonl"
        self._clients: dict[str, AsyncOpenAI] = {}
        self._warned_month: str | None = None
        self.on_budget_warning = None   # optional callable(str)

    # ---------- providers ----------
    def _split(self, spec: str) -> tuple[str, str]:
        """'ollama:llama3.2' -> ('ollama', 'llama3.2'); 'qwen/x:free' -> ('openrouter', 'qwen/x:free')."""
        head, sep, rest = spec.partition(":")
        if sep and head in self.cfg["providers"]:
            return head, rest
        return "openrouter", spec

    def _client(self, provider: str) -> AsyncOpenAI:
        if provider not in self._clients:
            p = self.cfg["providers"][provider]
            self._clients[provider] = AsyncOpenAI(
                base_url=p["base_url"],
                api_key=p.get("api_key") or "not-needed",
                timeout=self.cfg.get("timeout_seconds", 30),
                max_retries=0,
            )
        return self._clients[provider]

    async def embed(self, texts: list[str]) -> list[list[float]] | None:
        """Embedding vectors for memory search, or None (no embed_model / any error -> keyword search)."""
        spec = self.cfg.get("embed_model")
        if not spec or not texts:
            return None
        try:
            provider, model = self._split(spec)
            resp = await self._client(provider).embeddings.create(model=model, input=texts)
            return [list(d.embedding) for d in resp.data]
        except Exception as e:  # noqa: BLE001 - memory must never break a turn
            log.info("embedding unavailable (%s); using keyword search", type(e).__name__)
            return None

    def chain(self, route: str) -> list[str]:
        routes = self.cfg["routes"]
        first = routes.get(route) or DEFAULT_ROUTES.get(route) or routes.get(SAME_AS.get(route, "fast")) or routes["fast"]
        rest = ROUTE_FALLBACK.get(route) or self.cfg.get("fallback", [])
        return [first] + [m for m in rest if m != first]

    # ---------- spending ----------
    def month_spend(self, month: str | None = None) -> float:
        month = month or dt.date.today().strftime("%Y-%m")
        total = 0.0
        if self.usage_path.exists():
            with open(self.usage_path, encoding="utf-8") as f:
                for line in f:
                    try:
                        rec = json.loads(line)
                    except ValueError:
                        continue
                    if rec.get("month") == month:
                        total += rec.get("cost_usd", 0.0)
        return total

    def _check_budget(self, essential: bool) -> None:
        budget = float(self.cfg.get("monthly_budget_usd", 0) or 0)
        if budget <= 0:
            return
        spent = self.month_spend()
        if spent >= budget and not essential:
            raise BudgetExceeded(f"Monthly budget of ${budget:.2f} reached.")
        month = dt.date.today().strftime("%Y-%m")
        if spent >= budget * float(self.cfg.get("budget_warn_at", 0.8)) and self._warned_month != month:
            self._warned_month = month
            msg = f"LLM spending is ${spent:.2f} of the ${budget:.2f} monthly budget."
            log.warning(msg)
            if self.on_budget_warning:
                self.on_budget_warning(msg)

    def _cost(self, model: str, usage: Any) -> float:
        if usage is None:
            return 0.0
        reported = getattr(usage, "cost", None)
        if reported is None and getattr(usage, "model_extra", None):
            reported = usage.model_extra.get("cost")
        if reported is not None:
            return float(reported)
        price = self.cfg.get("prices", {}).get(model)
        if not price:
            return 0.0
        return (usage.prompt_tokens * price[0] + usage.completion_tokens * price[1]) / 1_000_000

    def _log_usage(self, route: str, model: str, usage: Any, cost: float, seconds: float) -> None:
        rec = {
            "ts": dt.datetime.now().isoformat(timespec="seconds"),
            "month": dt.date.today().strftime("%Y-%m"),
            "route": route,
            "model": model,
            "prompt_tokens": getattr(usage, "prompt_tokens", 0),
            "completion_tokens": getattr(usage, "completion_tokens", 0),
            "cost_usd": round(cost, 8),
            "seconds": round(seconds, 2),
        }
        self.usage_path.parent.mkdir(exist_ok=True)
        with open(self.usage_path, "a", encoding="utf-8") as f:
            f.write(json.dumps(rec) + "\n")
        from owen.core.request import CURRENT
        if (req := CURRENT.get()) is not None:   # what this one request costs, over everything it started
            req.calls += 1
            req.tokens += rec["prompt_tokens"] + rec["completion_tokens"]
            req.cost += cost

    # ---------- the call ----------
    async def chat(self, route: str, messages: list[dict], tools: list[dict] | None = None,
                   essential: bool = True, plugins: list[dict] | None = None) -> ChatResult:
        self._check_budget(essential)
        errors: list[str] = []
        for spec in self.chain(route):
            provider, model = self._split(spec)
            kwargs: dict[str, Any] = dict(
                model=model, messages=messages,
                max_tokens=self.cfg.get("max_tokens", 2000),
                temperature=self.cfg.get("temperature", 0.6),
            )
            kwargs.update(ROUTE_OPTIONS.get(route, {}))
            if tools:
                kwargs["tools"] = tools
            if provider == "openrouter":
                kwargs["extra_body"] = {"usage": {"include": True}}
                if plugins:
                    kwargs["extra_body"]["plugins"] = plugins
                if model in REASONING:
                    more = THINK_MORE.get(route) if "effort" in REASONING[model] else None
                    kwargs["extra_body"]["reasoning"] = more or REASONING[model]
                elif route in THINK_LESS:
                    kwargs["extra_body"]["reasoning"] = THINK_LESS[route]
            start = time.monotonic()
            try:
                # the library's timeout restarts with every byte (keep-alives), so the whole call gets a limit too
                limit = kwargs.get("timeout") or self.cfg.get("timeout_seconds", 30)
                resp = await asyncio.wait_for(self._client(provider).chat.completions.create(**kwargs), limit)
                if not resp.choices:
                    raise RuntimeError("empty response")
            except Exception as e:  # noqa: BLE001 - any provider error -> next model
                meta = (getattr(e, "body", None) or {}).get("metadata") if isinstance(getattr(e, "body", None), dict) else None
                why = f" [{meta.get('provider_name', '')}: {str(meta.get('raw') or meta.get('reasons') or '')[:160]}]" if isinstance(meta, dict) else ""
                errors.append(f"{spec}: {type(e).__name__}: {e}{why}"[:400])
                log.warning("model %s failed: %s", spec, errors[-1])
                continue
            cost = self._cost(model, resp.usage)
            self._log_usage(route, spec, resp.usage, cost, time.monotonic() - start)
            return ChatResult(resp.choices[0].message, spec, cost)
        raise AllModelsFailed("; ".join(errors))


    async def web_search(self, query: str, n: int = 8) -> list[tuple[str, str, str]]:
        """Web results as (title, url, excerpt), through OpenRouter's search (about $0.001 each)."""
        res = await self.chat("search", [{"role": "user", "content": f"{query}\n\nReply with only: ok"}],
                              essential=False,
                              plugins=[{"id": "web", "engine": "parallel", "mode": "fast", "max_results": n}])
        out = []
        for a in getattr(res.message, "annotations", None) or []:
            a = a if isinstance(a, dict) else a.model_dump()
            c = a.get("url_citation") or {}
            if str(c.get("url") or "").startswith("http"):
                out.append((str(c.get("title") or ""), c["url"], str(c.get("content") or "")))
        return out


async def _selftest(cfg: dict) -> str:
    """Used by --setup: one tiny call to prove the key and model work."""
    client = LLMClient(cfg)
    res = await asyncio.wait_for(
        client.chat("fast", [{"role": "user", "content": "Reply with the single word: ready"}]),
        timeout=60,
    )
    return f"{res.model} replied {res.message.content!r} (cost ${res.cost_usd:.6f})"


def text_of(res: Any) -> str:
    """Reply text from a ChatResult whose message is an object or a dict."""
    m = getattr(res, "message", None)
    c = m.get("content") if isinstance(m, dict) else getattr(m, "content", None)
    return (c or "").strip()
