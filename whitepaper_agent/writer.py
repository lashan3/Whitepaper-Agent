"""Section writer — calls the Writer LLM (typically Sonnet) to draft prose.

Builds the WRITER_SYSTEM_PROMPT context block from session state, fires a
single non-streaming call, parses out any `[VISUAL PLACEHOLDER]` blocks, and
saves the draft to `state.drafts[section_label]`.
"""

from __future__ import annotations

import re
from typing import List, Optional

from whitepaper_agent.config import (
    ResolvedConfig,
    WORDS_PER_PAGE,
    WRITER_MAX_TOKENS,
    WRITER_TEMPERATURE,
    WRITER_TIMEOUT,
)
from whitepaper_agent.llm import call_llm_with_retry
from whitepaper_agent.prompts import WRITER_SYSTEM_PROMPT
from whitepaper_agent.state import (
    OutlineSection,
    SectionDraft,
    SessionState,
    VisualPlaceholder,
)


# Visual placeholder block format — must match the writer prompt's instructions.
_PLACEHOLDER_RE = re.compile(
    r"\[VISUAL PLACEHOLDER\]\s*(.*?)\s*\[END PLACEHOLDER\]",
    re.DOTALL | re.IGNORECASE,
)


def generate_section(
    state: SessionState,
    config: ResolvedConfig,
    section_label: str,
    section_brief: dict,
) -> dict:
    """Draft (or revise) a section. Returns a summary dict for the brain."""
    # Resolve the outline section to confirm it's a valid label.
    outline_section = next(
        (s for s in state.outline if s.label == section_label), None
    )
    if not outline_section:
        return {
            "success": False,
            "error": f"Unknown section label: {section_label}",
        }

    title = section_brief.get("title") or outline_section.title
    intent = section_brief.get("intent") or outline_section.intent
    key_points = section_brief.get("key_points") or outline_section.key_points
    revision_instructions = section_brief.get("revision_instructions") or []
    revision_source = section_brief.get("revision_source", "")

    # Compute word target from page_estimate.
    word_target = _word_target_from_estimate(outline_section.page_estimate)

    # Build context blocks.
    inputs = state.inputs
    thesis_block = "\n".join(f"  - {t}" for t in inputs.core_thesis) or "  -"

    if outline_section.thesis_points:
        assigned = "; ".join(outline_section.thesis_points)
        thesis_assignment_block = f"\n\nTHIS SECTION reinforces specifically: {assigned}\n"
    else:
        thesis_assignment_block = ""

    if outline_section.company_focus and inputs.company_product_focus:
        company_focus_block = (
            f"\nWeave in a natural reference to the company / product focus: "
            f"{inputs.company_product_focus}\n"
        )
    else:
        company_focus_block = ""

    cross_section_block = _build_cross_section_block(state, exclude_label=section_label)
    research_block = _build_research_block(state, section_label)

    if revision_instructions:
        rev_lines = "\n".join(f"  - {r}" for r in revision_instructions)
        revision_block = (
            f"This is REVISION #{state.drafts.get(section_label, SectionDraft(label='', title='')).generation_attempts + 1}.\n"
            f"Source: {revision_source or 'unspecified'}\n"
            f"Issues to fix:\n{rev_lines}\n"
            f"Keep what works; fix only the listed issues."
        )
    else:
        revision_block = "(none — first draft)"

    prompt = WRITER_SYSTEM_PROMPT.format(
        section_title=title,
        section_label=section_label,
        section_intent=intent,
        key_points_block="\n".join(f"  {i+1}. {kp}" for i, kp in enumerate(key_points)) or "  (none)",
        word_target=word_target,
        page_estimate=outline_section.page_estimate,
        topic=inputs.topic or "(not set)",
        objective=inputs.objective or "(not set)",
        target_audience=inputs.target_audience or "(not set)",
        tone=inputs.tone_style or "MBB consulting",
        thesis_block=thesis_block,
        thesis_assignment_block=thesis_assignment_block,
        company_focus_block=company_focus_block,
        cross_section_block=cross_section_block,
        research_block=research_block,
        revision_block=revision_block,
    )

    try:
        response = call_llm_with_retry(
            api_key=config.openai_api_key,
            base_url=config.openai_base_url,
            model=config.writer_model,
            messages=[
                {"role": "system", "content": prompt},
                {
                    "role": "user",
                    "content": f"Write the section '{title}'.",
                },
            ],
            temperature=WRITER_TEMPERATURE,
            max_tokens=WRITER_MAX_TOKENS,
            timeout=WRITER_TIMEOUT,
            max_retries=2,
        )
    except Exception as e:
        return {"success": False, "error": f"Writer LLM call failed: {e}"}

    body_md = response["choices"][0]["message"].get("content", "").strip()
    if not body_md:
        return {"success": False, "error": "Writer returned empty content."}

    # Extract visual placeholders + clean them out of the body.
    visuals, body_clean = _extract_placeholders(body_md, section_label)

    # Compute word count + collect SRC-X tags used.
    word_count = len(body_clean.split())
    sources = sorted(set(re.findall(r"SRC-\d+", body_clean)))

    # Save / update the draft.
    existing = state.drafts.get(section_label)
    attempts = (existing.generation_attempts if existing else 0) + 1

    state.drafts[section_label] = SectionDraft(
        label=section_label,
        title=title,
        intent=intent,
        body_md=body_clean,
        sources=sources,
        word_count=word_count,
        generation_attempts=attempts,
        last_critic_passed=None,                 # cleared — next critic run will set
        last_critic_flags=[],
        visual_placeholders=visuals,
    )
    state.needs_recompile = True
    state.touch()

    return {
        "success": True,
        "section_label": section_label,
        "word_count": word_count,
        "generation_attempts": attempts,
        "visual_placeholders": len(visuals),
    }


def reset_attempt_counter(state: SessionState, section_label: str) -> None:
    """Reset the attempt counter when the user has just seen a section."""
    if section_label in state.drafts:
        state.drafts[section_label].generation_attempts = 0


# =============================================================================
# Context block builders
# =============================================================================


def _build_research_block(state: SessionState, section_label: str) -> str:
    payloads = state.research.get(section_label, [])
    if not payloads:
        return "(no research saved for this section yet)"

    parts = []
    for i, p in enumerate(payloads, start=1):
        parts.append(f"--- Research call {i} (query: {p.query[:120]}) ---")
        parts.append(p.content_md.strip())
        parts.append("")
    return "\n".join(parts)


def _build_cross_section_block(state: SessionState, exclude_label: str) -> str:
    """Compact summary of already-drafted sections so the writer can avoid repetition."""
    if not state.drafts:
        return "(nothing drafted yet)"

    parts = []
    for label, draft in state.drafts.items():
        if label == exclude_label:
            continue
        if not draft.body_md:
            continue
        # First 400 chars of each prior draft's body
        snippet = draft.body_md.strip()[:400].replace("\n", " ")
        parts.append(f"- **{draft.title}** ({label}, {draft.word_count} words)")
        parts.append(f"  {snippet}…")
    return "\n".join(parts) or "(nothing drafted yet)"


def _extract_placeholders(
    body_md: str, section_label: str
) -> tuple[List[VisualPlaceholder], str]:
    """Pull `[VISUAL PLACEHOLDER]…[END PLACEHOLDER]` blocks out of body_md.

    Returns (visuals, body_with_placeholders_replaced_by_inline_marker).
    The replacement marker is `*[See visual: <type> — <key_message>]*` so the
    document still flows after the block is moved to the design brief.
    """
    visuals: List[VisualPlaceholder] = []

    def _repl(m: re.Match) -> str:
        block = m.group(1).strip()
        v = _parse_placeholder_block(block, section_label)
        visuals.append(v)
        label = v.visual_type or "visual"
        msg = v.key_message or "data visualisation"
        return f"\n\n*[See visual: {label} — {msg}]*\n\n"

    body_clean = _PLACEHOLDER_RE.sub(_repl, body_md)
    return visuals, body_clean


def _parse_placeholder_block(block: str, section_label: str) -> VisualPlaceholder:
    """Parse the inside of a [VISUAL PLACEHOLDER] block."""
    fields = {"Type": "", "Content": "", "Key Message": "", "Source": "", "Design Notes": ""}
    current_field: Optional[str] = None
    buf: dict = {k: [] for k in fields}

    for line in block.splitlines():
        match = re.match(r"^\s*(Type|Content|Key Message|Source|Design Notes)\s*:\s*(.*)$", line)
        if match:
            current_field = match.group(1)
            value = match.group(2).strip()
            if value:
                buf[current_field].append(value)
        elif current_field:
            text = line.strip()
            if text:
                buf[current_field].append(text)

    return VisualPlaceholder(
        section_label=section_label,
        visual_type=" ".join(buf["Type"]).strip(),
        content=" ".join(buf["Content"]).strip(),
        key_message=" ".join(buf["Key Message"]).strip(),
        source=" ".join(buf["Source"]).strip(),
        design_notes=" ".join(buf["Design Notes"]).strip(),
    )


def _word_target_from_estimate(page_estimate: str) -> int:
    """Convert '1' / '1-2' / '0.5' to a word target."""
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
