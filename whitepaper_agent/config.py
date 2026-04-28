"""Configuration — env-driven defaults plus a Config dataclass."""

from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Optional

try:
    from dotenv import load_dotenv

    load_dotenv()
except ImportError:
    pass


# =============================================================================
# Module-level defaults
# =============================================================================

OPENAI_API_KEY = os.getenv("OPENAI_API_KEY", "")
OPENAI_BASE_URL = os.getenv("OPENAI_BASE_URL", "https://api.openai.com/v1")

PERPLEXITY_API_KEY = os.getenv("PERPLEXITY_API_KEY", "")
PERPLEXITY_BASE_URL = "https://api.perplexity.ai/chat/completions"
DEEP_RESEARCH_MODEL = "sonar-reasoning-pro"
QUICK_SEARCH_MODEL = "sonar"

# ── Brain (orchestrator, ReAct loop) ────────────────────────────────
BRAIN_MODEL = os.getenv("BRAIN_MODEL", "anthropic/claude-sonnet-4-5")
BRAIN_TEMPERATURE = 0.4
BRAIN_MAX_TOKENS = 50000
BRAIN_TIMEOUT = 240

# ── Writer (heavy section drafting) ─────────────────────────────────
WRITER_MODEL = os.getenv("WRITER_MODEL", "anthropic/claude-sonnet-4-5")
WRITER_TEMPERATURE = 0.5
WRITER_MAX_TOKENS = 16384
WRITER_TIMEOUT = 360

# ── Critic (silent QA) ──────────────────────────────────────────────
CRITIC_MODEL = os.getenv("CRITIC_MODEL", "google/gemini-2.5-flash")
CRITIC_TEMPERATURE = 0.1
CRITIC_MAX_TOKENS = 14096
CRITIC_TIMEOUT = 180

# ── Research (Perplexity) ───────────────────────────────────────────
DEEP_RESEARCH_TIMEOUT_SECONDS = 600
QUICK_SEARCH_TIMEOUT_SECONDS = 120
DEEP_RESEARCH_SLEEP_SECONDS = 8           # Rate-limit pause between sequential calls

MAX_DEEP_RESEARCH_CALLS = int(os.getenv("MAX_DEEP_RESEARCH_CALLS", "20"))
MAX_QUICK_SEARCH_CALLS = int(os.getenv("MAX_QUICK_SEARCH_CALLS", "50"))

# ── Brain ReAct loop limits ─────────────────────────────────────────
REACT_MAX_ITERATIONS = int(os.getenv("REACT_MAX_ITERATIONS", "180"))
BRAIN_HISTORY_MAX_MESSAGES = 200
BRAIN_TOOL_RESULT_MAX_CHARS = 2500

# ── Auto-revision cap (critic-triggered loop) ───────────────────────
MAX_REVISION_ATTEMPTS = int(os.getenv("MAX_REVISION_ATTEMPTS", "3"))

# ── Whitepaper structure ────────────────────────────────────────────
DEFAULT_PAGE_TARGET = int(os.getenv("DEFAULT_PAGE_TARGET", "8"))
MAX_PAGE_TARGET = int(os.getenv("MAX_PAGE_TARGET", "15"))
WORDS_PER_PAGE = 380
DEFAULT_TONE = "MBB consulting"

# Mandatory section labels (the brain's outline must follow this skeleton).
MANDATORY_SECTION_LABELS = (
    "executive_summary",
    "chapter_overview",
    "context_problem_framing",
    # 2-4 dynamic analytical chapters here
    "implications_recommendations",
    "conclusion_outlook",
    "sources_references",
)

REQUIRED_INPUT_FIELDS = ("topic", "objective", "target_audience", "core_thesis")
OPTIONAL_INPUT_FIELDS = (
    "context_problem_framing",
    "analytical_building_blocks",
    "implications_recommendations",
    "tone_style",
    "company_product_focus",
    "page_target",
)


# =============================================================================
# Programmatic config
# =============================================================================


@dataclass
class Config:
    """Explicit configuration — leave a field None to fall back to the env var."""

    openai_api_key: Optional[str] = None
    openai_base_url: Optional[str] = None
    perplexity_api_key: Optional[str] = None

    brain_model: Optional[str] = None
    writer_model: Optional[str] = None
    critic_model: Optional[str] = None

    default_page_target: Optional[int] = None
    max_page_target: Optional[int] = None
    react_max_iterations: Optional[int] = None
    max_revision_attempts: Optional[int] = None
    max_deep_research_calls: Optional[int] = None
    max_quick_search_calls: Optional[int] = None

    def resolved(self) -> "ResolvedConfig":
        return ResolvedConfig(
            openai_api_key=self.openai_api_key or OPENAI_API_KEY,
            openai_base_url=self.openai_base_url or OPENAI_BASE_URL,
            perplexity_api_key=self.perplexity_api_key or PERPLEXITY_API_KEY,
            brain_model=self.brain_model or BRAIN_MODEL,
            writer_model=self.writer_model or WRITER_MODEL,
            critic_model=self.critic_model or CRITIC_MODEL,
            default_page_target=(
                self.default_page_target
                if self.default_page_target is not None
                else DEFAULT_PAGE_TARGET
            ),
            max_page_target=(
                self.max_page_target if self.max_page_target is not None else MAX_PAGE_TARGET
            ),
            react_max_iterations=(
                self.react_max_iterations
                if self.react_max_iterations is not None
                else REACT_MAX_ITERATIONS
            ),
            max_revision_attempts=(
                self.max_revision_attempts
                if self.max_revision_attempts is not None
                else MAX_REVISION_ATTEMPTS
            ),
            max_deep_research_calls=(
                self.max_deep_research_calls
                if self.max_deep_research_calls is not None
                else MAX_DEEP_RESEARCH_CALLS
            ),
            max_quick_search_calls=(
                self.max_quick_search_calls
                if self.max_quick_search_calls is not None
                else MAX_QUICK_SEARCH_CALLS
            ),
        )


@dataclass
class ResolvedConfig:
    openai_api_key: str
    openai_base_url: str
    perplexity_api_key: str

    brain_model: str
    writer_model: str
    critic_model: str

    default_page_target: int
    max_page_target: int
    react_max_iterations: int
    max_revision_attempts: int
    max_deep_research_calls: int
    max_quick_search_calls: int
