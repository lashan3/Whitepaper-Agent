# Architecture

This document is the technical companion to the README. It describes the
internals — how the brain orchestrates writer/critic, what gets persisted
between turns, the memory-wipe protocol, and the citation threading pipeline.

---

## High-level data flow

```
┌──────────┐    ┌────────────┐    ┌────────────┐    ┌──────────┐    ┌────────┐
│  user    │ ─► │ Brain      │ ─► │ Brain      │ ─► │ Writer   │ ─► │ Critic │
│  topic   │    │ inputs +   │    │ research   │    │ drafting │    │ pass/  │
│          │    │ outline    │    │            │    │          │    │ fail   │
└──────────┘    └────────────┘    └─────┬──────┘    └────┬─────┘    └───┬────┘
                                        │                │              │
                                        ▼                ▼              ▼
                                  Citation         Drafts +        Auto-revision
                                  registry         visuals         loop (cap=3)
                                        │                │              │
                                        └────────────────┴──────────────┘
                                                         │
                                                         ▼
                                                 Compile + Export
                                                  (DOCX, sources)
```

Each role is a separate module:

- `agent.py`           — orchestrator, runs the brain ReAct loop
- `research.py`        — Perplexity helpers (deep + quick)
- `writer.py`          — section authoring (Sonnet)
- `critic.py`          — silent QA (Gemini Flash)
- `compiler.py`        — section assembly + citation renumbering + visual collection
- `docx_export.py`     — final Word document rendering
- `state.py`           — pydantic models + in-memory store
- `prompts.py`         — system prompts for brain / writer / critic
- `tool_schemas.py`    — OpenAI tool-call schemas exposed to the brain

---

## Brain / Writer / Critic roles

| Role | Default model | Why |
|---|---|---|
| **Brain** | Claude Sonnet | ReAct orchestrator. Decides which section to draft next, calls research / generation / critic tools, manages phase transitions. Needs strong tool-use + reasoning. |
| **Writer** | Claude Sonnet | Drafts publication-ready prose for one section at a time. Big context window, high output quality. |
| **Critic** | Gemini Flash | Silent QA. Runs after every section is drafted. Fast + cheap; the same call would cost 5-10× on Sonnet. The critic returns structured pass/fail JSON. |

Roles are configured per-role, not per-call. To swap one (e.g. use GPT-4 for
the writer), set `WRITER_MODEL` and downstream code is untouched.

---

## Brain ReAct loop with memory wipes

`agent.py :: _react_loop`

The brain runs in a streaming ReAct loop. Each iteration:

1. Stream a brain LLM call (system prompt + accumulated `brain_messages`).
2. Capture text + any tool-call deltas.
3. If no tool calls were emitted → final text, return.
4. Otherwise dispatch every tool call, append the assistant message + tool
   result messages to `brain_messages`.
5. **If the tool was `set_phase("outline")` or `set_phase("research")` and
   succeeded**, perform a memory wipe:
   - Keep: the last user message + the assistant `set_phase` call + the tool
     result.
   - Drop: everything else from `brain_messages`.
6. Continue with the next iteration.

The loop has a hard cap (`REACT_MAX_ITERATIONS`, default 180).

### Why memory wipes?

A whitepaper run accumulates a lot of conversation:

- Many `get_whitepaper_state()` calls (snapshots, large JSON)
- Multiple `perplexity_deep_research` calls (each result stored briefly in the
  brain's context as the tool-result message)
- Per-section `generate_section` + `run_critic_check` pairs (potentially with
  revision loops)
- Compile + present calls

By the time the document hits review, brain history could easily exceed 200K
tokens. The wipe at phase boundaries forces the brain to re-read canonical
state via `get_whitepaper_state()` — which returns a *minimal* snapshot, not
the full draft text. Net effect: even very long sessions don't blow the
context window.

The wipe never breaks the OpenAI tool-call contract: it always preserves the
assistant `tool_calls` message paired with its tool-result, so no orphan IDs.

---

## Auto-revision loop

The brain's prompt contains the **critic revision protocol**:

```
When run_critic_check() returns passed: false:
1. You MUST run at least one revision pass — do NOT dismiss flags based on
   your own judgment.
2. Include ONLY the critical flags in revision_instructions.
3. Set revision_source = "critic".
4. Call generate_section() again.
5. Run run_critic_check() again.
6. Check generation_attempts — if it reaches 3, STOP retrying. Present the
   section with a manual-review note.
7. The attempt counter resets to 0 each time the user sees a section
   (via present_section or present_whitepaper).
```

The orchestrator enforces the cap by tracking `generation_attempts` on each
`SectionDraft`. The writer's `generate_section()` increments it on every call
and the brain sees the count in the tool result. Resetting to 0 happens
inside the orchestrator dispatch for `present_*` tools.

User-triggered revisions (during the review phase) reset the counter on every
"present" call, so each round of user feedback gets a fresh budget of 3
critic attempts.

---

## Citation threading

This is the most subtle piece of the agent — getting from "Perplexity gave us
some sources" to "the final document has a clean numbered footnote list".

### Stage 1 — Perplexity to `[SRC-X]`

`research.py :: _replace_citation_markers`

When Perplexity returns content with `[1]`, `[2]`, `[3]` markers, we:

1. Walk the citation list (URLs Perplexity emitted).
2. For each URL, call `register_citation(state, url=...)` → returns `SRC-X`.
   Duplicate URLs (across different research calls) collapse to the same
   `SRC-X` tag — the registry is keyed on canonical URL.
3. Replace `[1]` in content with `[SRC-1]`, `[2]` with `[SRC-2]`, etc.,
   mapping Perplexity's local indices to our globally-unique tags.

Net result: every research call produces content with `[SRC-X]` tags that are
unique within the *session*, not just within the call.

### Stage 2 — Writer preserves `[SRC-X]`

The writer prompt is explicit: "Cite from these `[SRC-X]` markers exactly as
they appear. Never invent citations." The writer's research-block input
contains the Perplexity content with `[SRC-X]` markers already substituted,
so it just copies them through verbatim.

### Stage 3 — Compile to `[N]`

`compiler.py :: compile_whitepaper`

When the brain calls `compile_whitepaper()`:

1. Walk the outline in order, collecting drafted sections.
2. Concatenate all section bodies.
3. Find every `SRC-X` marker in order of first appearance — build a remap
   table `{SRC-7 → 1, SRC-3 → 2, ...}`.
4. Replace all `[SRC-X]` (and `[SRC-X, SRC-Y]`) markers with `[N]` (or
   `[N, M]`) using the remap.
5. Build the Sources section: walk `state.citations_master`, filter to only
   tags that appear in the remap, output them in numbered order.

The result: a clean `[1], [2], [3], …` sequence in the body, matching a
numbered Sources & References section. No invented citations, no broken
numbering, no redundant entries.

### Why renumber at compile time?

Citation numbers in the writer's view are session-global (`[SRC-7]`) not
document-local. Different drafts cite different subsets — a renumber in
order of first appearance is the only way to get clean, contiguous footnotes
in the final document.

---

## Visual placeholder collection

The writer prompt instructs:

> When a chart, diagram, or table would strengthen the argument, insert a
> block in this exact format (do NOT generate the visual yourself):
>
>     [VISUAL PLACEHOLDER]
>     Type: <Bar Chart | Line Chart | …>
>     Content: <description>
>     Key Message: <what to convey>
>     Source: <[SRC-X]>
>     Design Notes: <optional>
>     [END PLACEHOLDER]

`writer.py :: _extract_placeholders` runs a regex against the writer's output:

1. Captures every `[VISUAL PLACEHOLDER]…[END PLACEHOLDER]` block.
2. Parses the inside into a `VisualPlaceholder` (type, content, key_message,
   source, design_notes).
3. **Replaces the block in the body** with an inline marker:
   `*[See visual: <type> — <key_message>]*`. The body still flows.
4. Stores the parsed placeholders on `SectionDraft.visual_placeholders`.

The compiler aggregates placeholders from every drafted section into a
**Design Brief appendix** at the end of the document. This gives a designer
an instant TODO list — type, key message, data source, design notes per
visual.

---

## State management

`state.py`

`SessionState` is a single pydantic model holding everything for one session:
`brain_history`, `inputs`, `outline`, per-section `research`, per-section
`drafts`, `citations_master`, compiled output. The store is a process-local
dict keyed by session ID.

### What's persisted across turns

- `brain_history` — full ReAct trace including assistant text, assistant
  tool_calls, and tool-result messages. Truncated to
  `BRAIN_HISTORY_MAX_MESSAGES` at user-message boundaries to preserve the
  OpenAI tool-call contract.
- `inputs`, `outline`, `outline_approved`, `narrative_pitch_approved`,
  `full_draft_approved`, `needs_recompile`.
- `research[label]` — full Perplexity content with `[SRC-X]` markers.
- `drafts[label]` — body markdown, sources, attempt count, last critic
  result, visual placeholders.
- `citations_master` — global `SRC-X` → metadata.
- Compiled output: `final_whitepaper_md`, `final_visual_placeholders`,
  `final_citations`, `final_sections`.

### Tool result truncation

Long tool results (`get_whitepaper_state` snapshots especially) are truncated
to `BRAIN_TOOL_RESULT_MAX_CHARS` (2500) at persistence time. The brain
re-fetches state on the next turn rather than relying on a stale snapshot.

---

## Streaming protocol

The web UI talks to the server via Server-Sent Events. Each event is a JSON:

```json
{"type": "chunk", "content": "..."}                  // body chunk
{"type": "state", "phase": "drafting", "drafts_completed": 3, ...}  // snapshot
{"type": "error", "content": "..."}                  // server-side error
{"type": "done"}                                      // end of stream
```

The chat UI splits at `<think>...</think>` boundaries and renders the inside
as a collapsible block — letting the user inspect tool calls and intermediate
state without cluttering the conversation.

---

## DOCX export

`docx_export.py`

Built from scratch with `python-docx` — no external template:

- **Cover page** — topic + objective + audience + date
- **Table of contents** — auto-updating Word field (`{ TOC \o "1-3" \h \z \u }`).
  Word generates the actual list when the user opens the document and runs
  "Update Field". This means the TOC always reflects the actual heading
  structure, even if Word adds page breaks differently.
- **Section bodies** — H1 for section title, H2/H3 from inline `##`/`###`
  markdown, bullet lists from `-`/`*` markdown, inline runs handle `**bold**`,
  `*italic*`, and `[N]` (rendered as superscript accent text).
- **Visual placeholder markers** — rendered as `📊 [See visual: …]` callouts
  in the section body.
- **Sources & References** — numbered list with `[N]` accent + title + URL.
- **Design Brief appendix** — full description of every visual placeholder.

The default style palette is navy + accent blue + Calibri. To brand the
output, override `_set_default_styles()` and the cover-page constants.

---

## Configuration philosophy

Three layers, in priority order:

1. **CLI / library arguments** — explicit overrides for one run.
2. **Environment variables** — set in `.env` or the deployment environment.
3. **Code defaults** in `config.py`.

`Config.resolved()` merges them. The fully-populated `ResolvedConfig` is what
every module operates on — there's no hidden global state once a run starts.

---

## Trade-offs and known limitations

- **No document upload.** Online research only. Paste excerpts into chat or
  add them as `core_thesis` strings.
- **In-memory sessions.** Sessions disappear on server restart. The state
  module is isolated, so disk persistence is a future change.
- **Single search backend.** Perplexity Sonar is the only research engine.
  Pluggable backends (Brave / Tavily / DuckDuckGo) on the roadmap.
- **No external template support yet.** The DOCX export is fully programmatic.
  To use a branded template, override `docx_export.build_docx`.
- **No multi-language.** All prompts and outputs are English. Add multi-lang
  support by parameterising the prompt blocks.
- **Critic uses one model only.** A multi-critic ensemble (e.g. Sonnet for
  off-thesis + Flash for citation format) would be more robust but doubles
  the QA cost.
