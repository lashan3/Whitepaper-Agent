"""Perplexity research helpers.

Two flavours:
  - perplexity_deep_research()   → sonar-reasoning-pro, deep + slow + cited
  - perplexity_quick_search()    → sonar, fast + uncited (outline phase only)

Both replace Perplexity's [1], [2] markers with our globally-unique [SRC-X]
tags before returning, and register URLs in the session's citations_master.
"""

from __future__ import annotations

import re
import urllib.parse
from typing import List, Tuple

import requests

from whitepaper_agent.config import (
    DEEP_RESEARCH_MODEL,
    DEEP_RESEARCH_TIMEOUT_SECONDS,
    PERPLEXITY_BASE_URL,
    QUICK_SEARCH_MODEL,
    QUICK_SEARCH_TIMEOUT_SECONDS,
)
from whitepaper_agent.state import (
    ResearchPayload,
    SessionState,
    register_citation,
)


# =============================================================================
# Public functions — called by the brain's tool dispatcher
# =============================================================================


def deep_research(
    state: SessionState,
    perplexity_api_key: str,
    query: str,
    section_label: str,
) -> dict:
    """Run a Perplexity deep research call. Saves results to state.research.

    Returns a summary dict for the brain (not the full content).
    """
    if not perplexity_api_key:
        return {"error": "PERPLEXITY_API_KEY is not set."}

    try:
        content, citations = _call_perplexity(
            api_key=perplexity_api_key,
            model=DEEP_RESEARCH_MODEL,
            query=query,
            timeout=DEEP_RESEARCH_TIMEOUT_SECONDS,
        )
    except Exception as e:
        return {"error": f"Perplexity deep research failed: {e}"}

    # Replace [1], [2] with [SRC-X], registering URLs in citations_master.
    content_with_src, src_ids = _replace_citation_markers(state, content, citations)

    payload = ResearchPayload(
        section_label=section_label,
        query=query,
        content_md=content_with_src,
        citation_ids=src_ids,
    )
    state.research.setdefault(section_label, []).append(payload)
    state.deep_research_calls += 1
    state.touch()

    return {
        "success": True,
        "section_label": section_label,
        "char_count": len(content_with_src),
        "citations_added": len(src_ids),
        "total_research_calls": state.deep_research_calls,
    }


def quick_search(
    state: SessionState,
    perplexity_api_key: str,
    query: str,
) -> dict:
    """Run a Perplexity quick search call. Returns short body to the brain."""
    if not perplexity_api_key:
        return {"error": "PERPLEXITY_API_KEY is not set."}

    try:
        content, citations = _call_perplexity(
            api_key=perplexity_api_key,
            model=QUICK_SEARCH_MODEL,
            query=query,
            timeout=QUICK_SEARCH_TIMEOUT_SECONDS,
        )
    except Exception as e:
        return {"error": f"Perplexity quick search failed: {e}"}

    state.quick_search_calls += 1
    state.touch()

    # For quick search, we return content directly (truncated) — the brain
    # uses these to inform outline structure or answer ad-hoc questions.
    return {
        "success": True,
        "content": content[:6000],
        "citations_summary": [
            {"url": c.get("url", ""), "title": c.get("title", "")}
            for c in citations[:10]
        ],
    }


# =============================================================================
# Internals
# =============================================================================


def _call_perplexity(
    api_key: str, model: str, query: str, timeout: int
) -> Tuple[str, List[dict]]:
    """Call Perplexity. Returns (content, normalized_citations).

    Citations are normalized to [{url, title, domain}] regardless of whether
    Perplexity returned them as strings or dicts.
    """
    resp = requests.post(
        PERPLEXITY_BASE_URL,
        headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
        },
        json={
            "model": model,
            "messages": [
                {
                    "role": "system",
                    "content": (
                        "You are a research assistant. Answer comprehensively, "
                        "include numeric specifics, and cite sources."
                    ),
                },
                {"role": "user", "content": query},
            ],
        },
        timeout=(60, timeout),
    )
    if resp.status_code != 200:
        raise RuntimeError(f"Perplexity {resp.status_code}: {resp.text[:300]}")

    data = resp.json()
    content = data["choices"][0]["message"]["content"]
    raw_citations = data.get("citations", []) or []

    citations: List[dict] = []
    for c in raw_citations:
        if isinstance(c, str):
            citations.append({
                "url": c,
                "title": _domain_from_url(c) or c,
                "domain": _domain_from_url(c),
            })
        elif isinstance(c, dict):
            citations.append({
                "url": c.get("url", ""),
                "title": c.get("title", "") or c.get("url", ""),
                "domain": _domain_from_url(c.get("url", "")),
            })

    return content, citations


def _replace_citation_markers(
    state: SessionState, content: str, citations: List[dict]
) -> Tuple[str, List[str]]:
    """Replace Perplexity's [1], [2] markers with [SRC-X] tags.

    Registers each unique URL in state.citations_master. Returns the rewritten
    content + the list of SRC-X tags introduced (in order of first appearance).
    """
    index_to_src: dict = {}
    src_ids_introduced: List[str] = []
    for i, c in enumerate(citations, start=1):
        src_tag = register_citation(
            state,
            title=c.get("title", ""),
            url=c.get("url", ""),
            domain=c.get("domain", ""),
        )
        index_to_src[i] = src_tag
        if src_tag not in src_ids_introduced:
            src_ids_introduced.append(src_tag)

    def _repl(m: re.Match) -> str:
        nums = [int(n) for n in re.findall(r"\d+", m.group(0))]
        tags = [index_to_src.get(n) for n in nums if n in index_to_src]
        tags = [t for t in tags if t]
        if not tags:
            return ""
        return "[" + ", ".join(tags) + "]"

    rewritten = re.sub(r"\[(\d+(?:\s*,\s*\d+)*)\]", _repl, content)
    return rewritten, src_ids_introduced


def _domain_from_url(url: str) -> str:
    if not url:
        return ""
    try:
        return urllib.parse.urlparse(url).netloc.removeprefix("www.")
    except Exception:
        return ""
