"""Compiler — assembles section drafts into a finished whitepaper.

Two responsibilities:
  1. Walk the outline in order, pull each section's draft, and concatenate.
  2. Replace global `[SRC-X]` markers with sequential numbered footnotes
     `[1], [2], ...` in the order of FIRST appearance across the document.
     Generates the matching `Sources & References` section.

Also collects every visual placeholder into a Design Brief appendix.
"""

from __future__ import annotations

import re
from typing import Dict, List

from whitepaper_agent.state import (
    Citation,
    Section,
    SessionState,
    VisualPlaceholder,
    Whitepaper,
)


def compile_whitepaper(state: SessionState) -> dict:
    """Build the final document. Mutates state.final_* fields.

    Returns metadata for the brain (the full markdown stays in state).
    """
    # Walk the outline in order. Skip sections without a draft.
    drafts_in_order: List = []
    for outline_section in state.outline:
        draft = state.drafts.get(outline_section.label)
        if draft and draft.body_md:
            drafts_in_order.append((outline_section, draft))

    if not drafts_in_order:
        return {"success": False, "error": "No drafts to compile."}

    # Build full markdown body first (with [SRC-X] markers preserved), then
    # do a single pass to remap them to [1], [2], ... in order of appearance.
    body_parts: List[str] = []
    for outline_section, draft in drafts_in_order:
        body_parts.append(draft.body_md.strip())
        body_parts.append("")

    raw_body = "\n\n".join(body_parts)

    # Find every SRC-X in order of first appearance.
    seen_src: List[str] = []
    for match in re.finditer(r"SRC-(\d+)", raw_body):
        tag = f"SRC-{match.group(1)}"
        if tag not in seen_src:
            seen_src.append(tag)

    # Build remap: SRC-7 → 1, SRC-3 → 2, etc.
    remap: Dict[str, int] = {tag: i + 1 for i, tag in enumerate(seen_src)}

    # Replace [SRC-X], [SRC-Y, SRC-Z] etc. with [N] / [N, M].
    def _repl(m: re.Match) -> str:
        inner = m.group(1)
        tags = re.findall(r"SRC-\d+", inner)
        nums = [remap[t] for t in tags if t in remap]
        if not nums:
            return ""
        return "[" + ", ".join(str(n) for n in sorted(set(nums))) + "]"

    rewritten_body = re.sub(
        r"\[((?:SRC-\d+\s*,?\s*)+)\]", _repl, raw_body
    )

    # Build the Section list with renumbered citation indices.
    final_sections: List[Section] = []
    for outline_section, draft in drafts_in_order:
        section_body = _rewrite_section_body(draft.body_md, remap)
        section_sources = sorted(
            set(remap.get(t, 0) for t in draft.sources if t in remap)
        )
        section_sources = [s for s in section_sources if s]
        final_sections.append(
            Section(
                label=outline_section.label,
                title=outline_section.title,
                intent=outline_section.intent,
                body_md=section_body,
                sources=section_sources,
            )
        )

    # Build the Citation list in numbered order.
    src_id_to_entry = {c.id: c for c in state.citations_master}
    final_citations: List[Citation] = []
    for tag, num in remap.items():
        entry = src_id_to_entry.get(tag)
        if entry is None:
            continue
        final_citations.append(
            Citation(num=num, title=entry.title, url=entry.url, domain=entry.domain)
        )
    final_citations.sort(key=lambda c: c.num)

    # Collect visual placeholders from every drafted section.
    visuals: List[VisualPlaceholder] = []
    for _, draft in drafts_in_order:
        visuals.extend(draft.visual_placeholders)

    # Compose the full markdown — body + sources + design brief.
    full_md_parts: List[str] = [rewritten_body.rstrip(), ""]

    if final_citations:
        full_md_parts.append("## Sources & References")
        full_md_parts.append("")
        for c in final_citations:
            line = f"[{c.num}] {c.title}"
            if c.url and c.url != c.title:
                line += f" — {c.url}"
            full_md_parts.append(line)
        full_md_parts.append("")

    if visuals:
        full_md_parts.append("## Appendix: Design Brief")
        full_md_parts.append("")
        full_md_parts.append(
            "The following visual elements were flagged during drafting and require "
            "design work before publication. Each entry maps to a `*[See visual: …]*` "
            "marker in the body."
        )
        full_md_parts.append("")
        for i, v in enumerate(visuals, start=1):
            full_md_parts.append(f"### Visual {i} — {v.visual_type or 'Untitled'}")
            full_md_parts.append(f"- **Section:** `{v.section_label}`")
            if v.key_message:
                full_md_parts.append(f"- **Key message:** {v.key_message}")
            if v.content:
                full_md_parts.append(f"- **Content:** {v.content}")
            if v.source:
                full_md_parts.append(f"- **Source:** {v.source}")
            if v.design_notes:
                full_md_parts.append(f"- **Design notes:** {v.design_notes}")
            full_md_parts.append("")

    full_markdown = "\n".join(full_md_parts).strip() + "\n"

    state.final_whitepaper_md = full_markdown
    state.final_visual_placeholders = visuals
    state.final_citations = final_citations
    state.final_sections = final_sections
    state.needs_recompile = False
    state.touch()

    return {
        "success": True,
        "total_sections": len(final_sections),
        "total_citations": len(final_citations),
        "total_chars": len(full_markdown),
        "visual_placeholder_count": len(visuals),
    }


def to_whitepaper(state: SessionState) -> Whitepaper:
    """Build a Whitepaper object from the compiled session state."""
    return Whitepaper(
        inputs=state.inputs,
        sections=list(state.final_sections),
        citations=list(state.final_citations),
        visual_placeholders=list(state.final_visual_placeholders),
        full_markdown=state.final_whitepaper_md,
    )


def _rewrite_section_body(body_md: str, remap: Dict[str, int]) -> str:
    """Rewrite [SRC-X] in a section body to [N]."""
    def _repl(m: re.Match) -> str:
        inner = m.group(1)
        tags = re.findall(r"SRC-\d+", inner)
        nums = [remap[t] for t in tags if t in remap]
        if not nums:
            return ""
        return "[" + ", ".join(str(n) for n in sorted(set(nums))) + "]"

    return re.sub(r"\[((?:SRC-\d+\s*,?\s*)+)\]", _repl, body_md)
