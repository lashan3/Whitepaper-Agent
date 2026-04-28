"""WhitepaperAgent — the top-level orchestrator.

Public API:
  - start_session()                                  → SessionState
  - handle_message(session_id, message)              → Generator[str, None, None]
  - get_session(session_id)                          → Optional[SessionState]
  - compile(session_id)                              → Whitepaper
  - create_whitepaper(inputs)                        → Whitepaper   (all-in-one)

Internal:
  - _react_loop drives the brain (Sonnet) with the full tool surface.
  - Memory wipes on set_phase("outline" | "research") keep brain context lean.
  - Auto-revision dispatch is implemented inside the brain prompt — the brain
    calls run_critic_check, sees the result, and decides whether to call
    generate_section again with revision_instructions.
"""

from __future__ import annotations

import json
import threading
import time
from typing import Generator, List, Optional, Union

from whitepaper_agent import compiler, critic as critic_mod, research as research_mod, writer
from whitepaper_agent.config import (
    BRAIN_HISTORY_MAX_MESSAGES,
    BRAIN_MAX_TOKENS,
    BRAIN_TEMPERATURE,
    BRAIN_TIMEOUT,
    BRAIN_TOOL_RESULT_MAX_CHARS,
    Config,
    ResolvedConfig,
)
from whitepaper_agent.llm import stream_llm_with_tools
from whitepaper_agent.prompts import build_brain_system_prompt
from whitepaper_agent.state import (
    OutlineSection,
    SessionState,
    SessionStore,
    Whitepaper,
    WhitepaperInputs,
    get_state_snapshot,
    update_state_path,
)
from whitepaper_agent.tool_schemas import TOOLS as BRAIN_TOOLS


_VALID_PHASE_TRANSITIONS = {
    "input":    ["outline"],
    "outline":  ["research"],
    "research": ["drafting"],
    "drafting": ["review"],
    "review":   ["final"],
    "final":    [],
}


class WhitepaperAgent:
    """MBB-style whitepaper generator with brain/writer/critic separation."""

    def __init__(
        self,
        config: Optional[Union[Config, ResolvedConfig]] = None,
        store: Optional[SessionStore] = None,
    ) -> None:
        if config is None:
            config = Config()
        if isinstance(config, Config):
            config = config.resolved()
        self.config: ResolvedConfig = config
        self.store = store or SessionStore()

    # ────────────────────────────────────────────────────────────────
    # Public API
    # ────────────────────────────────────────────────────────────────

    def start_session(self) -> SessionState:
        return self.store.create()

    def get_session(self, session_id: str) -> Optional[SessionState]:
        return self.store.get(session_id)

    def handle_message(
        self,
        session_id: str,
        message: str,
        *,
        cancel_event: Optional[threading.Event] = None,
    ) -> Generator[str, None, None]:
        """Drive the brain through one user turn. Yields markdown chunks.

        `cancel_event` is checked at each ReAct iteration boundary so the
        agent (and its in-flight LLM calls) wind down cleanly when the
        client clicks Stop.
        """
        state = self.store.get(session_id)
        if state is None:
            yield "⚠️ Session not found. Please start a new session.\n"
            return

        msg = (message or "").strip()
        if not msg:
            return

        try:
            yield from self._react_loop(state, msg, cancel_event=cancel_event)
        except Exception as e:
            yield f"\n\n⚠️ Pipeline error: {e}\n"

    def compile(self, session_id: str) -> Whitepaper:
        """Compile the latest drafts into a Whitepaper object."""
        state = self.store.get(session_id)
        if state is None:
            raise ValueError(f"Session not found: {session_id}")
        compiler.compile_whitepaper(state)
        return compiler.to_whitepaper(state)

    def create_whitepaper(
        self,
        inputs: WhitepaperInputs,
        on_progress: Optional[callable] = None,
    ) -> Whitepaper:
        """All-in-one mode used by the CLI's `create` command.

        Drives the brain end-to-end starting from a populated WhitepaperInputs,
        skipping the conversational input collection.
        """
        state = self.store.create()
        state.inputs = inputs
        state.phase = "input"
        # Seed the brain with confirmed inputs already.
        primer = (
            "All inputs below are pre-confirmed by the user. Skip input "
            "collection — set phase to 'outline' immediately and draft the "
            "Narrative Pitch.\n\n"
            f"Topic: {inputs.topic}\n"
            f"Objective: {inputs.objective}\n"
            f"Target audience: {inputs.target_audience}\n"
            f"Core thesis: {inputs.core_thesis}\n"
            f"Page target: {inputs.page_target}\n"
            f"Tone: {inputs.tone_style}\n"
        )
        if inputs.context_problem_framing:
            primer += f"Context: {inputs.context_problem_framing}\n"
        if inputs.company_product_focus:
            primer += f"Company focus: {inputs.company_product_focus}\n"
        primer += (
            "\nProceed automatically: build the outline, approve it, run "
            "research for every section, draft every section (Executive "
            "Summary last), critic-check each, compile, and finalise. Do not "
            "ask the user any questions — go end-to-end."
        )

        chunks: list = []
        for chunk in self._react_loop(state, primer):
            chunks.append(chunk)
            if on_progress:
                on_progress(state.phase, chunk)

        compiler.compile_whitepaper(state)
        return compiler.to_whitepaper(state)

    # ────────────────────────────────────────────────────────────────
    # Brain ReAct loop
    # ────────────────────────────────────────────────────────────────

    def _react_loop(
        self,
        state: SessionState,
        user_msg: str,
        *,
        cancel_event: Optional[threading.Event] = None,
    ) -> Generator[str, None, None]:
        """One user turn → brain reasoning + tool dispatch → assistant response.

        Memory wipes happen inside the loop right after a successful
        `set_phase("outline" | "research")` call — the wipe preserves the user
        message, the assistant set_phase call, and the tool result, then drops
        everything before.

        `cancel_event` is checked at the top of each ReAct iteration so the
        loop exits cleanly between brain turns when the client clicks Stop.
        """
        c = self.config
        system_prompt = build_brain_system_prompt()

        # Build/extend brain history.
        brain_messages = list(state.brain_history) + [
            {"role": "user", "content": user_msg}
        ]
        turn_start_idx = max(0, len(brain_messages) - 1)

        think_open = False

        try:
            for iteration in range(c.react_max_iterations):
                if cancel_event is not None and cancel_event.is_set():
                    if think_open:
                        yield "</think>\n\n"
                    yield "\n_[Cancelled]_\n"
                    return
                stream = stream_llm_with_tools(
                    api_key=c.openai_api_key,
                    base_url=c.openai_base_url,
                    model=c.brain_model,
                    messages=[{"role": "system", "content": system_prompt}] + brain_messages,
                    tools=BRAIN_TOOLS,
                    temperature=BRAIN_TEMPERATURE,
                    max_tokens=BRAIN_MAX_TOKENS,
                    timeout=BRAIN_TIMEOUT,
                )

                current_text = ""
                tool_calls: dict = {}

                for chunk_type, chunk_data in stream:
                    if chunk_type == "text":
                        if think_open and not current_text:
                            yield "</think>\n\n"
                            think_open = False
                        current_text += chunk_data
                        yield chunk_data
                    elif chunk_type == "tool_call":
                        idx = chunk_data.get("index", 0)
                        tc = tool_calls.setdefault(
                            idx,
                            {"id": chunk_data.get("id", ""), "name": "", "arguments": ""},
                        )
                        if chunk_data.get("id"):
                            tc["id"] = chunk_data["id"]
                        fn = chunk_data.get("function", {})
                        if fn.get("name"):
                            tc["name"] = fn["name"]
                        if "arguments" in fn:
                            tc["arguments"] += fn["arguments"]

                if not tool_calls:
                    if think_open:
                        yield "</think>\n\n"
                    if current_text:
                        brain_messages.append({"role": "assistant", "content": current_text})
                    return

                assistant_entry = {
                    "role": "assistant",
                    "content": current_text or None,
                    "tool_calls": [
                        {
                            "id": tc["id"],
                            "type": "function",
                            "function": {"name": tc["name"], "arguments": tc["arguments"]},
                        }
                        for tc in tool_calls.values()
                    ],
                }
                brain_messages.append(assistant_entry)

                if not think_open:
                    yield "\n<think>\n"
                    think_open = True

                # Parse args.
                parsed_calls = []
                for tc in tool_calls.values():
                    try:
                        args = json.loads(tc["arguments"]) if tc["arguments"] else {}
                    except json.JSONDecodeError:
                        args = {}
                    parsed_calls.append((tc, args))

                for tc, args in parsed_calls:
                    yield self._format_think_call(tc["name"], args) + "\n\n"

                # Dispatch each tool serially. (Whitepaper tools mutate shared
                # state; serial execution keeps things deterministic.)
                results_map: dict = {}
                memory_wipe_phase: Optional[str] = None

                for tc, args in parsed_calls:
                    try:
                        result, wipe_phase = self._dispatch_tool(state, tc["name"], args)
                    except Exception as e:
                        result, wipe_phase = {"success": False, "error": str(e)}, None
                    results_map[tc["id"]] = result
                    if wipe_phase:
                        memory_wipe_phase = wipe_phase

                # Yield results into the think block + append to brain history.
                for tc, args in parsed_calls:
                    result = results_map[tc["id"]]

                    user_visible = None
                    if isinstance(result, dict) and "__stream_to_user__" in result:
                        user_visible = result.pop("__stream_to_user__")

                    yield self._format_think_result(tc["name"], args, result) + "\n\n---\n\n"

                    if user_visible:
                        yield "</think>\n\n"
                        yield user_visible
                        yield "\n\n<think>\n"

                    brain_messages.append({
                        "role": "tool",
                        "tool_call_id": tc["id"],
                        "content": json.dumps(result, default=str),
                    })

                # Memory wipe (after a successful set_phase to outline / research).
                if memory_wipe_phase:
                    brain_messages = self._memory_wipe(brain_messages)
                    # turn_start_idx is now stale — but we've already persisted
                    # the wipe-target turn, so we just reset to capture only
                    # what comes after.
                    turn_start_idx = len(brain_messages)

            # Loop exhausted iterations.
            if think_open:
                yield "</think>\n\n"
            yield "\n\n⚠️ Reached maximum reasoning depth. Try a more specific request.\n"
        finally:
            self._persist_brain_turn(state, brain_messages, turn_start_idx)

    # ────────────────────────────────────────────────────────────────
    # Memory wipe
    # ────────────────────────────────────────────────────────────────

    @staticmethod
    def _memory_wipe(brain_messages: list[dict]) -> list[dict]:
        """Trim brain history right after a successful phase transition.

        Preserve: last user message + the set_phase assistant call + the
        set_phase tool result. Drop everything else from the front. The brain
        re-reads canonical state via get_whitepaper_state on the next turn.
        """
        if len(brain_messages) < 3:
            return brain_messages

        # Find the last user message before the set_phase call.
        last_user_msg = None
        for msg in brain_messages[:-2]:
            if msg.get("role") == "user":
                last_user_msg = msg

        # Keep the last 2 messages (assistant set_phase + tool result) +
        # the user message that triggered them.
        tail = brain_messages[-2:]
        return ([last_user_msg] + tail) if last_user_msg else tail

    # ────────────────────────────────────────────────────────────────
    # Tool dispatch
    # ────────────────────────────────────────────────────────────────

    def _dispatch_tool(
        self, state: SessionState, name: str, args: dict
    ) -> tuple[dict, Optional[str]]:
        """Dispatch one tool. Returns (result_dict, optional_phase_for_memory_wipe)."""
        if name == "get_whitepaper_state":
            return get_state_snapshot(state), None

        if name == "update_whitepaper_state":
            ok = update_state_path(state, args.get("path", ""), args.get("value"))
            state.touch()
            return {"success": ok}, None

        if name == "batch_update_whitepaper_state":
            updates = args.get("updates", {}) or {}
            applied = []
            failed = []
            for path, value in updates.items():
                if update_state_path(state, path, value):
                    applied.append(path)
                else:
                    failed.append(path)
            state.touch()
            return {
                "success": len(failed) == 0,
                "applied": applied,
                "failed_paths": failed,
            }, None

        if name == "set_phase":
            target = args.get("phase", "")
            return self._tool_set_phase(state, target)

        if name == "perplexity_deep_research":
            if state.deep_research_calls >= self.config.max_deep_research_calls:
                return {
                    "success": False,
                    "error": f"Deep research call limit reached ({self.config.max_deep_research_calls}).",
                }, None
            return research_mod.deep_research(
                state=state,
                perplexity_api_key=self.config.perplexity_api_key,
                query=args.get("query", ""),
                section_label=args.get("section_label", ""),
            ), None

        if name == "perplexity_quick_search":
            if state.quick_search_calls >= self.config.max_quick_search_calls:
                return {
                    "success": False,
                    "error": f"Quick search call limit reached ({self.config.max_quick_search_calls}).",
                }, None
            return research_mod.quick_search(
                state=state,
                perplexity_api_key=self.config.perplexity_api_key,
                query=args.get("query", ""),
            ), None

        if name == "generate_section":
            return writer.generate_section(
                state=state,
                config=self.config,
                section_label=args.get("section_label", ""),
                section_brief=args.get("section_brief", {}) or {},
            ), None

        if name == "run_critic_check":
            return critic_mod.run_critic(
                state=state,
                config=self.config,
                section_label=args.get("section_label", ""),
            ), None

        if name == "compile_whitepaper":
            return compiler.compile_whitepaper(state), None

        if name == "present_whitepaper":
            md = state.final_whitepaper_md
            if not md:
                return {
                    "success": False,
                    "error": "No compiled whitepaper. Call compile_whitepaper() first.",
                }, None
            # Reset all attempt counters — user has just seen this version.
            for d in state.drafts.values():
                d.generation_attempts = 0
            return {
                "success": True,
                "presented": True,
                "total_chars": len(md),
                "__stream_to_user__": "\n\n---\n\n" + md + "\n\n---\n\n",
            }, None

        if name == "present_section":
            label = args.get("section_label", "")
            draft = state.drafts.get(label)
            if not draft or not draft.body_md:
                return {"success": False, "error": f"No draft for '{label}'."}, None
            # Reset attempt counter for this section.
            draft.generation_attempts = 0
            heading = f"\n\n**Revised: {draft.title}**\n\n"
            return {
                "success": True,
                "section_label": label,
                "total_chars": len(draft.body_md),
                "__stream_to_user__": heading + draft.body_md + "\n\n",
            }, None

        return {"success": False, "error": f"Unknown tool: {name}"}, None

    def _tool_set_phase(self, state: SessionState, target: str) -> tuple[dict, Optional[str]]:
        current = state.phase
        allowed = _VALID_PHASE_TRANSITIONS.get(current, [])
        if target not in allowed:
            return {
                "success": False,
                "reason": (
                    f"Cannot go from '{current}' to '{target}'. Allowed: {allowed}"
                ),
            }, None

        # Phase-specific gates.
        if target == "research" and not state.outline_approved:
            return {"success": False, "reason": "Outline not approved."}, None

        state.phase = target  # type: ignore
        state.touch()

        # Memory wipe on outline / research entry only.
        wipe = target if target in ("outline", "research") else None
        return {"success": True, "phase": target}, wipe

    # ────────────────────────────────────────────────────────────────
    # Brain history persistence
    # ────────────────────────────────────────────────────────────────

    @staticmethod
    def _persist_brain_turn(
        state: SessionState, brain_messages: list[dict], turn_start_idx: int
    ) -> None:
        """Persist this turn's brain messages with truncation of long tool results."""
        compact = []
        for m in brain_messages[turn_start_idx:]:
            mm = dict(m)
            if mm.get("role") == "tool":
                content = mm.get("content", "")
                if isinstance(content, str) and len(content) > BRAIN_TOOL_RESULT_MAX_CHARS:
                    mm["content"] = content[:BRAIN_TOOL_RESULT_MAX_CHARS] + "\n…[truncated]"
            compact.append(mm)

        history = state.brain_history + compact
        if len(history) > BRAIN_HISTORY_MAX_MESSAGES:
            target_drop = len(history) - BRAIN_HISTORY_MAX_MESSAGES
            cut_at = None
            for i in range(target_drop, len(history)):
                if history[i].get("role") == "user":
                    cut_at = i
                    break
            history = history[cut_at:] if cut_at is not None else history[-BRAIN_HISTORY_MAX_MESSAGES:]

        state.brain_history = history
        state.touch()

    # ────────────────────────────────────────────────────────────────
    # Think-block formatters
    # ────────────────────────────────────────────────────────────────

    @staticmethod
    def _format_think_call(name: str, args: dict) -> str:
        if name == "get_whitepaper_state":
            return "🔍 **Reading session state**"
        if name == "update_whitepaper_state":
            return f"📝 **Updating** `{args.get('path', '?')}`"
        if name == "batch_update_whitepaper_state":
            paths = list((args.get("updates") or {}).keys())
            return f"📝 **Batch update** ({len(paths)} fields): {', '.join(paths[:5])}"
        if name == "set_phase":
            return f"🔄 **Transition to {args.get('phase', '?')} phase**"
        if name == "perplexity_deep_research":
            label = args.get("section_label", "?")
            return f"🌐 **Deep research** → `{label}`"
        if name == "perplexity_quick_search":
            return f"🔎 **Quick search**: {args.get('query', '')[:120]}"
        if name == "generate_section":
            label = args.get("section_label", "?")
            brief = args.get("section_brief", {}) or {}
            rev = brief.get("revision_instructions") or []
            note = f" (revision, {len(rev)} fix{'es' if len(rev) != 1 else ''})" if rev else ""
            return f"✍️ **Generating section** `{label}`{note}"
        if name == "run_critic_check":
            return f"🧪 **Critic check** → `{args.get('section_label', '?')}`"
        if name == "compile_whitepaper":
            return "🧩 **Compiling whitepaper**"
        if name == "present_whitepaper":
            return "📄 **Presenting whitepaper**"
        if name == "present_section":
            return f"📄 **Presenting section** `{args.get('section_label', '?')}`"
        return f"⚙ **{name}**"

    @staticmethod
    def _format_think_result(name: str, args: dict, result: dict) -> str:
        if isinstance(result, dict) and result.get("error"):
            return f"❌ **Error:** {result['error']}"

        if name == "get_whitepaper_state":
            phase = result.get("phase", "?")
            done_drafts = len(result.get("drafts_completed", []))
            done_research = len(result.get("research_completed", []))
            return (
                f"✓ Phase: **{phase}** · drafts: {done_drafts} · "
                f"research: {done_research}"
            )

        if name in ("update_whitepaper_state", "batch_update_whitepaper_state"):
            if result.get("success"):
                applied = result.get("applied", [])
                if applied:
                    return f"✓ Wrote {len(applied)} field{'s' if len(applied) != 1 else ''}"
                return "✓ Updated"
            return f"⚠ Some failed: {result.get('failed_paths')}"

        if name == "set_phase":
            return f"✓ Now in **{result.get('phase', '?')}** phase" if result.get("success") else f"❌ {result.get('reason', '?')}"

        if name == "perplexity_deep_research":
            return (
                f"✓ {result.get('char_count', 0)} chars saved · "
                f"{result.get('citations_added', 0)} citations registered"
            )

        if name == "perplexity_quick_search":
            return f"✓ Returned ~{len(result.get('content', ''))} chars"

        if name == "generate_section":
            wc = result.get("word_count", 0)
            atts = result.get("generation_attempts", 0)
            visuals = result.get("visual_placeholders", 0)
            return (
                f"✓ Drafted {wc} words (attempt {atts}, "
                f"{visuals} visual placeholder{'s' if visuals != 1 else ''})"
            )

        if name == "run_critic_check":
            passed = result.get("passed")
            if passed:
                return "✓ **Passed** critic check"
            crit = result.get("critical_flag_count", 0)
            warn = result.get("warning_flag_count", 0)
            return f"⚠ **Failed** critic check ({crit} critical, {warn} warnings)"

        if name == "compile_whitepaper":
            return (
                f"✓ Compiled · {result.get('total_sections', 0)} sections · "
                f"{result.get('total_citations', 0)} citations · "
                f"{result.get('visual_placeholder_count', 0)} visuals"
            )

        if name in ("present_whitepaper", "present_section"):
            return f"✓ Streamed {result.get('total_chars', 0)} chars to user"

        raw = json.dumps(result, default=str)
        return f"← {raw[:300]}"
