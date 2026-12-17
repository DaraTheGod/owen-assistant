"""Phase 6 long-term memory tools: remember / forget / what_do_you_remember."""
from __future__ import annotations

import re
from typing import Any

from owen.core.safety import Safety
from owen.skills.base import Tool

# Never store secrets. A fact that mentions these words, or holds a long digit run, is refused.
SECRET = re.compile(r"pass(word|wd|code|phrase)|\bpins?\b|pin code|\botp\b|one.?time code|\bcvv\b|\bcvc\b|"
                    r"security code|credit card|debit card|card number|bank account|account number|"
                    r"\biban\b|api key|secret key|private key|seed phrase|recovery phrase|login code", re.I)
LONG_DIGITS = re.compile(r"(?:\d[\s-]?){12,}")

REFUSE = "I won't store passwords, codes or card and account numbers. Keep those in a password manager."


def is_secret(text: str) -> bool:
    return bool(SECRET.search(text) or LONG_DIGITS.search(text))


async def _embed(llm: Any, text: str) -> list[float] | None:
    fn = getattr(llm, "embed", None)
    if fn is None:
        return None
    try:
        vecs = await fn([text])
    except Exception:  # noqa: BLE001
        return None
    return vecs[0] if vecs else None


def make_tools(memory: Any, llm: Any, cfg: dict | None = None) -> list[Tool]:
    mcfg = (cfg or {}).get("memory", {}) or {}
    min_score = float(mcfg.get("min_score", 0.3))

    async def remember(fact: str) -> str:
        fact = " ".join((fact or "").split())
        if not fact:
            return "Nothing to remember."
        if is_secret(fact):
            return REFUSE
        _, status = memory.add_fact(fact, await _embed(llm, fact))
        return {"added": "Got it, I'll remember that.",
                "updated": "Updated what I remembered about that.",
                "exists": "I already remember that."}[status]

    async def _best(query: str) -> dict | None:
        hits = memory.search_facts(query, await _embed(llm, query), k=1, min_score=min_score)
        return hits[0] if hits else None

    async def forget(query: str) -> str:
        # The confirm prompt already showed the best match; look it up again and delete it.
        hit = await _best(query)
        if hit is None:
            return f"I don't remember anything about '{query}'."
        memory.delete_fact(hit["id"])
        return f"Forgotten: {hit['text']}"

    def what_do_you_remember() -> str:
        facts = memory.list_facts()
        if not facts:
            return "I don't have any saved facts about you yet."
        return "Saved facts: " + "; ".join(f["text"] for f in facts)

    obj = lambda props, req: {"type": "object", "properties": props, "required": req}  # noqa: E731
    remember_t = Tool(
        "remember",
        "Save a long-term fact about the user: their name, people in their life, preferences, routines, "
        "important dates. One short self-contained sentence, e.g. 'The user's sister is called Sophea.' "
        "Never passwords, codes or card numbers.",
        obj({"fact": {"type": "string"}}, ["fact"]), remember, Safety.AUTO, essential=False)
    forget_t = Tool(
        "forget", "Delete the saved fact that best matches the query, when the user asks you to forget something.",
        obj({"query": {"type": "string"}}, ["query"]), forget, Safety.CONFIRM,
        describe=lambda a: f"Forget what I know about {a.get('query', '')}", essential=False)
    list_t = Tool(
        "what_do_you_remember", "List the facts the user asked you to remember. Their profile is in about_me.",
        obj({}, []), what_do_you_remember, Safety.AUTO, essential=False)
    return [remember_t, forget_t, list_t]


def setup(context: dict) -> list[Tool]:
    memory = context.get("memory")
    if memory is None or not hasattr(memory, "add_fact"):
        return []
    tools = make_tools(memory, context.get("llm"), context.get("cfg"))
    profile = context.get("profile")
    if profile is not None:
        async def about(question: str) -> str:
            from owen.memory.profile import about_me
            profile.keep_fresh()
            return await about_me(profile, question)
        tools.append(Tool(
            "about_me", "Look something up in the profile the user wrote about themselves: studies, skills, projects, goals, laptop, "
            "interests, how they like to work. Use it when the answer, text or advice should fit them (a CV, a bio, an introduction, "
            "a study or project plan, 'what do you know about me') and it isn't in front of you already.",
            {"type": "object", "properties": {"question": {"type": "string"}}, "required": ["question"]}, about, Safety.AUTO))
    return tools
