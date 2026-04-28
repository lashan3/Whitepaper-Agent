"""Whitepaper Agent — Brain/Writer/Critic whitepaper generator with citation threading."""

from whitepaper_agent.agent import WhitepaperAgent
from whitepaper_agent.config import Config
from whitepaper_agent.state import (
    OutlineSection,
    SectionDraft,
    SessionState,
    Whitepaper,
    WhitepaperInputs,
)

__all__ = [
    "WhitepaperAgent",
    "Config",
    "WhitepaperInputs",
    "OutlineSection",
    "SectionDraft",
    "SessionState",
    "Whitepaper",
]
__version__ = "0.1.0"
