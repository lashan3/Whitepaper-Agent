"""Session state — pydantic models + an in-memory store.

Each session captures: user inputs, the approved outline, per-section
research, drafts (with revision history), the citation registry, the
compiled final document, and any visual placeholders flagged for design.

For v1 the store is a process-local dict — sessions evaporate on restart.
The model boundaries are clean enough that swapping in disk/DB storage is
a future change with no surface impact.
"""

from __future__ import annotations

import time
import uuid
from typing import Dict, List, Literal, Optional

from pydantic import BaseModel, Field


# =============================================================================
# Public API surface
# =============================================================================


class WhitepaperInputs(BaseModel):
    """Scoping inputs for a whitepaper."""

    topic: str = ""
    objective: str = ""
    target_audience: str = ""
    core_thesis: List[str] = Field(default_factory=list)        # ≥3 distinct arguments
    page_target: int = 8                                         # default 8
    tone_style: str = "MBB consulting"

    # Optional context fields
    context_problem_framing: str = ""
    analytical_building_blocks: str = ""
    implications_recommendations: str = ""
    company_product_focus: str = ""


class OutlineSection(BaseModel):
    """A section in the approved outline (before drafting)."""

    label: str                               # slug — e.g. "section_3_ai_adoption_barriers"
    title: str                               # message-driven heading
    intent: str = ""                         # 1-2 sentences on this section's role
    key_points: List[str] = Field(default_factory=list)          # 2-3 sub-topics
    page_estimate: str = "1"                 # e.g. "1", "1-2", "0.5"
    thesis_points: List[str] = Field(default_factory=list)       # exact strings from inputs.core_thesis
    company_focus: bool = False              # reference inputs.company_product_focus?


class VisualPlaceholder(BaseModel):
    """A chart / diagram the writer flagged for the design team."""

    section_label: str
    visual_type: str = ""                    # "Bar Chart", "Process Flow", etc.
    content: str = ""                        # Description of the data / structure
    key_message: str = ""                    # What the visual should convey
    source: str = ""                         # Which research finding it draws on
    design_notes: str = ""                   # Optional design guidance


class CitationEntry(BaseModel):
    """One entry in the global citation registry."""

    id: str                                  # SRC-1, SRC-2, ...
    title: str = ""
    url: str = ""
    domain: str = ""


class Citation(BaseModel):
    """Renumbered citation in the final whitepaper output."""

    num: int                                 # 1-based, in order of first appearance
    title: str
    url: str
    domain: str = ""


class SectionDraft(BaseModel):
    """A drafted section with critic state and revision history."""

    label: str
    title: str
    intent: str = ""
    body_md: str = ""
    sources: List[str] = Field(default_factory=list)            # SRC-X tags
    word_count: int = 0
    generation_attempts: int = 0
    last_critic_passed: Optional[bool] = None
    last_critic_flags: List[dict] = Field(default_factory=list)
    visual_placeholders: List[VisualPlaceholder] = Field(default_factory=list)


class Section(BaseModel):
    """A finalised section with citations remapped to clean 1..N numbers."""

    label: str
    title: str
    intent: str = ""
    body_md: str = ""                                            # Body with [N] citations
    sources: List[int] = Field(default_factory=list)             # 1-based indices into citations


class Whitepaper(BaseModel):
    """The compiled output — sections + global citation registry + visuals."""

    inputs: WhitepaperInputs
    sections: List[Section] = Field(default_factory=list)
    citations: List[Citation] = Field(default_factory=list)
    visual_placeholders: List[VisualPlaceholder] = Field(default_factory=list)
    full_markdown: str = ""

    def save_docx(self, path: str) -> str:
        from whitepaper_agent.docx_export import build_docx

        return build_docx(self, path)


# =============================================================================
# Internal session state
# =============================================================================


class ResearchPayload(BaseModel):
    """Raw research result for one section."""

    section_label: str
    query: str
    content_md: str = ""                      # Result body with [SRC-X] markers
    citation_ids: List[str] = Field(default_factory=list)        # SRC-X tags introduced


class SessionState(BaseModel):
    """Everything carried between turns of one whitepaper session."""

    session_id: str
    created_at: str = Field(default_factory=lambda: time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()))
    last_updated: str = Field(default_factory=lambda: time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()))

    # Phase: input → outline → research → drafting → review → final
    phase: Literal["input", "outline", "research", "drafting", "review", "final"] = "input"

    # Brain conversation history (the tool-using ReAct trace).
    brain_history: List[dict] = Field(default_factory=list)

    # User-facing data
    inputs: WhitepaperInputs = Field(default_factory=WhitepaperInputs)
    outline: List[OutlineSection] = Field(default_factory=list)
    outline_approved: bool = False
    narrative_pitch_approved: bool = False
    full_draft_approved: bool = False
    needs_recompile: bool = False

    # Research data — keyed by section label
    research: Dict[str, List[ResearchPayload]] = Field(default_factory=dict)
    deep_research_calls: int = 0
    quick_search_calls: int = 0

    # Drafts — keyed by section label
    drafts: Dict[str, SectionDraft] = Field(default_factory=dict)

    # Citation registry — global to the session.
    citations_master: List[CitationEntry] = Field(default_factory=list)
    next_src_id: int = 1

    # Compiled output
    final_whitepaper_md: str = ""
    final_visual_placeholders: List[VisualPlaceholder] = Field(default_factory=list)
    final_citations: List[Citation] = Field(default_factory=list)
    final_sections: List[Section] = Field(default_factory=list)

    def touch(self) -> None:
        self.last_updated = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


# =============================================================================
# Mutation helpers
# =============================================================================


def register_citation(state: SessionState, *, title: str, url: str, domain: str = "") -> str:
    """Register or look up a citation by URL. Returns the SRC-X tag."""
    if url:
        url_lower = url.strip().lower().rstrip("/")
        for existing in state.citations_master:
            if (existing.url or "").strip().lower().rstrip("/") == url_lower:
                return existing.id

    src_tag = f"SRC-{state.next_src_id}"
    state.next_src_id += 1
    state.citations_master.append(
        CitationEntry(id=src_tag, title=title, url=url, domain=domain)
    )
    return src_tag


def update_state_path(state: SessionState, path: str, value) -> bool:
    """Update a state field via dot-notation path.

    Used by the brain's `batch_update_state` tool. Supports:
      - "inputs.topic"
      - "inputs.core_thesis"
      - "outline.approved"
      - "phase"
      - "checkpoints.narrative_pitch_approved" (alias for narrative_pitch_approved)
      - "checkpoints.full_draft_approved"      (alias for full_draft_approved)
      - "checkpoints.needs_recompile"          (alias for needs_recompile)
    """
    keys = path.split(".")

    # Aliases for the brain's checkpoint field names
    alias_map = {
        "checkpoints.narrative_pitch_approved": "narrative_pitch_approved",
        "checkpoints.full_draft_approved":      "full_draft_approved",
        "checkpoints.needs_recompile":          "needs_recompile",
        "outline.approved":                     "outline_approved",
    }
    if path in alias_map:
        setattr(state, alias_map[path], bool(value))
        return True

    # Top-level scalar fields
    if len(keys) == 1:
        if keys[0] in {"phase"}:
            setattr(state, keys[0], value)
            return True

    # Inputs sub-fields
    if keys[0] == "inputs" and len(keys) == 2:
        if hasattr(state.inputs, keys[1]):
            setattr(state.inputs, keys[1], value)
            return True

    # Outline replacement
    if path == "outline.sections":
        # Expect a list of dicts.
        if isinstance(value, list):
            state.outline = [
                OutlineSection(**s) if isinstance(s, dict) else s for s in value
            ]
            return True

    return False


def get_state_snapshot(state: SessionState) -> dict:
    """Compact snapshot used by the brain's `get_state` tool."""
    return {
        "phase": state.phase,
        "inputs": state.inputs.model_dump(),
        "outline": {
            "approved": state.outline_approved,
            "sections": [s.model_dump() for s in state.outline],
        },
        "research_completed": [
            label for label, drafts in state.research.items() if drafts
        ],
        "drafts_completed": [
            label for label, d in state.drafts.items() if d.body_md
        ],
        "checkpoints": {
            "narrative_pitch_approved": state.narrative_pitch_approved,
            "full_draft_approved": state.full_draft_approved,
            "needs_recompile": state.needs_recompile,
        },
        "deep_research_calls": state.deep_research_calls,
        "quick_search_calls": state.quick_search_calls,
        "visual_placeholders_count": sum(
            len(d.visual_placeholders) for d in state.drafts.values()
        ),
    }


# =============================================================================
# In-memory store
# =============================================================================


class SessionStore:
    """Process-local session storage."""

    def __init__(self) -> None:
        self._sessions: Dict[str, SessionState] = {}

    def create(self) -> SessionState:
        sid = f"wp_{uuid.uuid4().hex[:12]}"
        state = SessionState(session_id=sid)
        self._sessions[sid] = state
        return state

    def get(self, session_id: str) -> Optional[SessionState]:
        return self._sessions.get(session_id)

    def delete(self, session_id: str) -> None:
        self._sessions.pop(session_id, None)

    def list(self) -> List[str]:
        return list(self._sessions.keys())
