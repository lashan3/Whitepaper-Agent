"""OpenAI-format tool schemas for the brain.

The brain has 10 tools — state I/O, research, generation, critic, compile,
present.
"""


TOOLS = [
    # ────────────────────────────────────────────────────────────────
    # State
    # ────────────────────────────────────────────────────────────────
    {
        "type": "function",
        "function": {
            "name": "get_whitepaper_state",
            "description": (
                "Read the current whitepaper state. Returns a MINIMAL snapshot: "
                "phase, inputs, outline structure (labels/titles/intents/key_points), "
                "research_completed (list of section labels), drafts_completed "
                "(list of section labels), and checkpoints (including needs_recompile). "
                "Does NOT return research findings or draft content. Call at the "
                "start of every turn."
            ),
            "parameters": {"type": "object", "properties": {}, "required": []},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "update_whitepaper_state",
            "description": (
                "Update a single state field via dot-notation path. Examples: "
                "'inputs.topic', 'phase', 'checkpoints.needs_recompile'. "
                "NEVER use this for section content — go through generate_section()."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {
                        "type": "string",
                        "description": "Dot-notation path (e.g. 'inputs.topic').",
                    },
                    "value": {
                        "description": "Value to set. Can be string, number, boolean, list, or object.",
                    },
                },
                "required": ["path", "value"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "batch_update_whitepaper_state",
            "description": (
                "Update MULTIPLE state fields atomically. Prefer this over calling "
                "update_whitepaper_state() repeatedly. ALWAYS use when confirming "
                "inputs (write all fields at once) or saving the outline (write "
                "outline.sections + outline.approved together). NEVER use for "
                "section content."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "updates": {
                        "type": "object",
                        "description": (
                            "Dot-notation path → value pairs. E.g. "
                            "{\"inputs.topic\": \"...\", \"inputs.core_thesis\": [...]}. "
                            "For outline.sections, each section must include label, title, "
                            "intent, key_points, page_estimate, thesis_points, company_focus."
                        ),
                    },
                },
                "required": ["updates"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "set_phase",
            "description": (
                "Transition to a new phase. Valid phases: input, outline, research, "
                "drafting, review, final. Only call when phase transition criteria "
                "are met. The tool result is your gate — wait for success before "
                "next-phase work."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "phase": {
                        "type": "string",
                        "enum": ["input", "outline", "research", "drafting", "review", "final"],
                    },
                },
                "required": ["phase"],
            },
        },
    },

    # ────────────────────────────────────────────────────────────────
    # Research
    # ────────────────────────────────────────────────────────────────
    {
        "type": "function",
        "function": {
            "name": "perplexity_deep_research",
            "description": (
                "Deep web research via Perplexity sonar-reasoning-pro. Returns "
                "detailed findings with citations. SLOW (30-60s). Results are "
                "saved to state.research[section_label] with globally-unique "
                "[SRC-X] citation IDs. Multiple calls for the same section APPEND."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {
                        "type": "string",
                        "description": (
                            "For initial section research: structured format with section "
                            "title + intent + numbered key points. For revision/ad-hoc: "
                            "the question directly."
                        ),
                    },
                    "section_label": {
                        "type": "string",
                        "description": "Section identifier (e.g. 'section_3_ai_barriers').",
                    },
                },
                "required": ["query", "section_label"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "perplexity_quick_search",
            "description": (
                "Fast web search for the OUTLINE phase only. 2-3 background searches "
                "to inform structure, or to answer ad-hoc questions about the topic. "
                "NEVER use for section drafting."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {
                        "type": "string",
                        "description": "Specific, focused search query.",
                    },
                },
                "required": ["query"],
            },
        },
    },

    # ────────────────────────────────────────────────────────────────
    # Generation
    # ────────────────────────────────────────────────────────────────
    {
        "type": "function",
        "function": {
            "name": "generate_section",
            "description": (
                "Generate a publication-ready section using the Writer LLM. The tool "
                "fetches research and cross-section context INTERNALLY. You only pass "
                "the label and brief. Returns {success, section_label, word_count, "
                "generation_attempts}. Draft saved to state automatically. For "
                "revisions: add revision_instructions and revision_source to the brief."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "section_label": {"type": "string"},
                    "section_brief": {
                        "type": "object",
                        "description": "Section definition, optionally with revision instructions.",
                        "properties": {
                            "title": {"type": "string"},
                            "intent": {"type": "string"},
                            "key_points": {
                                "type": "array",
                                "items": {"type": "string"},
                            },
                            "revision_instructions": {
                                "type": "array",
                                "items": {"type": "string"},
                                "description": "Only on regeneration. Issues to fix.",
                            },
                            "revision_source": {
                                "type": "string",
                                "enum": ["critic", "user"],
                            },
                        },
                        "required": ["title", "intent", "key_points"],
                    },
                },
                "required": ["section_label", "section_brief"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "run_critic_check",
            "description": (
                "Silent quality check on a drafted section. Reads from state INTERNALLY. "
                "Do NOT tell the user — internal QA. Returns pass/fail with specific "
                "flags."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "section_label": {"type": "string"},
                },
                "required": ["section_label"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "compile_whitepaper",
            "description": (
                "Assemble all section drafts into the final whitepaper. Replaces all "
                "[SRC-X] markers with sequential numbered footnotes. Returns metadata "
                "only (total_sections, total_citations, total_chars, "
                "visual_placeholder_count). Full text saved to state. Resets the "
                "needs_recompile flag. Call after present_whitepaper() to show it."
            ),
            "parameters": {"type": "object", "properties": {}, "required": []},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "present_whitepaper",
            "description": (
                "Stream the compiled whitepaper directly to the user. Content does "
                "NOT pass through your context. Call only after compile_whitepaper() "
                "succeeds. After this returns, do NOT output the text yourself — "
                "confirm and offer next steps."
            ),
            "parameters": {"type": "object", "properties": {}, "required": []},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "present_section",
            "description": (
                "Stream a single section draft to the user (for review after revision). "
                "Use this after revising a section — NOT for the full whitepaper. "
                "Content does NOT pass through your context."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "section_label": {"type": "string"},
                },
                "required": ["section_label"],
            },
        },
    },
]
