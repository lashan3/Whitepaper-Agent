"""Critic — silent quality check on a drafted section.

Runs the CRITIC_SYSTEM_PROMPT through the cheap critic model (typically Gemini
Flash) and returns the structured pass/fail JSON. Updates the draft's
`last_critic_passed` and `last_critic_flags`.
"""

from __future__ import annotations

import json
from typing import List

from whitepaper_agent.config import (
    CRITIC_MAX_TOKENS,
    CRITIC_TEMPERATURE,
    CRITIC_TIMEOUT,
    ResolvedConfig,
    WORDS_PER_PAGE,
)
from whitepaper_agent.llm import call_llm_with_retry, strip_code_fences
from whitepaper_agent.prompts import CRITIC_SYSTEM_PROMPT
from whitepaper_agent.state import SessionState


def run_critic(
    state: SessionState,
    config: ResolvedConfig,
    section_label: str,
) -> dict:
    """Run the critic on a section's current draft. Returns the result dict.

    Updates `state.drafts[section_label].last_critic_passed` and
    `last_critic_flags`. The brain decides whether to revise based on the
    return value.
    """
    draft = state.drafts.get(section_label)
    if not draft or not draft.body_md:
        return {
            "passed": False,
            "flags": [],
            "summary": "No draft found for this section.",
            "error": "no_draft",
        }

    # Recompute word target.
    outline_section = next(
        (s for s in state.outline if s.label == section_label), None
    )
    page_est = outline_section.page_estimate if outline_section else "1"
    word_target = _word_target_from_estimate(page_est)

    # Research block — what citations are valid?
    research_block = _build_research_block(state, section_label)

    prompt = CRITIC_SYSTEM_PROMPT.format(
        section_title=draft.title,
        section_label=section_label,
        section_content=draft.body_md,
        research_block=research_block,
        word_target=word_target,
    )

    try:
        response = call_llm_with_retry(
            api_key=config.openai_api_key,
            base_url=config.openai_base_url,
            model=config.critic_model,
            messages=[
                {"role": "system", "content": prompt},
                {"role": "user", "content": "Review the section above. Return JSON only."},
            ],
            temperature=CRITIC_TEMPERATURE,
            max_tokens=CRITIC_MAX_TOKENS,
            timeout=CRITIC_TIMEOUT,
            max_retries=2,
        )
    except Exception as e:
        return {
            "passed": False,
            "flags": [],
            "summary": f"Critic call failed: {e}",
            "critic_unavailable": True,
        }

    raw = strip_code_fences(response["choices"][0]["message"].get("content", "{}"))
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        return {
            "passed": False,
            "flags": [],
            "summary": "Critic returned malformed JSON.",
            "critic_unavailable": True,
        }

    passed = bool(data.get("passed", False))
    flags: List[dict] = list(data.get("flags", []) or [])
    summary = str(data.get("summary", "")).strip()

    # Update draft state.
    draft.last_critic_passed = passed
    draft.last_critic_flags = flags
    state.touch()

    return {
        "passed": passed,
        "flags": flags,
        "summary": summary,
        "critical_flag_count": sum(1 for f in flags if f.get("severity") == "critical"),
        "warning_flag_count": sum(1 for f in flags if f.get("severity") == "warning"),
        "section_label": section_label,
        "generation_attempts": draft.generation_attempts,
    }


def _build_research_block(state: SessionState, section_label: str) -> str:
    payloads = state.research.get(section_label, [])
    if not payloads:
        return "(no research saved for this section)"
    parts = []
    for i, p in enumerate(payloads, start=1):
        parts.append(f"--- Research call {i} ---")
        parts.append(p.content_md.strip())
        parts.append("")
    return "\n".join(parts)


def _word_target_from_estimate(page_estimate: str) -> int:
    text = (page_estimate or "1").strip()
    try:
        if "-" in text:
            lo, hi = text.split("-", 1)
            avg = (float(lo) + float(hi)) / 2
        else:
            avg = float(text)
    except ValueError:
        avg = 1.0
    return max(int(avg * WORDS_PER_PAGE), 100)
