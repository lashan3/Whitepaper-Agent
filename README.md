# Whitepaper Agent

> An AI agent that takes a topic and produces a publication-ready, MBB-style whitepaper — Brain orchestrator, Writer LLM, silent Critic LLM, citation-threaded research, and a downloadable .docx at the end.

[![Python](https://img.shields.io/badge/python-3.11+-blue.svg)](https://www.python.org/)
[![License](https://img.shields.io/badge/license-MIT-green.svg)](LICENSE)
[![FastAPI](https://img.shields.io/badge/FastAPI-009688?logo=fastapi&logoColor=white)](https://fastapi.tiangolo.com/)

---

## What it does

You describe a whitepaper topic — the agent walks you through to a finished document:

1. **Inputs** — collects topic, objective, target audience, core thesis (≥3 distinct arguments), and optional context. Pushes back on vague inputs.
2. **Outline + Narrative Pitch** — structures the document along the mandatory MBB sections (Executive Summary → Chapter Overview → Context → 2–4 analytical chapters → Implications → Conclusion → Sources). Each chapter is mapped to specific thesis points so coverage is explicit.
3. **Research** — deep Perplexity research per section. Findings are tagged with globally-unique `[SRC-X]` citation IDs that thread through the whole document.
4. **Drafting** — the **Writer** LLM (Claude Sonnet) drafts each section, then the **Critic** LLM (Gemini Flash) silently checks for invented data, vague language, missing citations, off-thesis content. If the critic fails, the brain regenerates with the critic's flags as `revision_instructions` — capped at 3 attempts.
5. **Review** — full document streamed for review. Revise any section with natural language ("section 4 needs more data on cost savings"); the agent regenerates that section without touching the others.
6. **Export** — a real `.docx` with title page, ToC, message-driven section headers, numbered footnotes, and a Design Brief appendix listing every visual placeholder the writer flagged.

The Executive Summary is always written **last** — it can only synthesise once the rest of the document exists.

---

## What it looks like

The UI is chat-style — the agent walks through scoping, drafts each section, runs the silent critic between drafts, and exports a downloadable `.docx`. Sketch of the drafting flow:

```
┌──────────────────────────────────────────────────────────────┐
│  Whitepaper Agent                          Phase 4/6    🌙  │
├──────────────────────────────────────────────────────────────┤
│  ────────────────────────────────────────────────────────    │
│                                                              │
│  💬 Agent  Drafting: Context & Problem Framing…              │
│            *Running tool: generate_section…*                  │
│            *Running tool: run_critic_check…*                  │
│            ✓ Passed  →  next: AI Productivity Paradox        │
│                                                              │
│  💬 Agent  Drafting: AI Productivity Paradox…                │
│            *Running tool: generate_section…*                  │
│            *Running tool: run_critic_check…*                  │
│            ✗ Failed (2 critical flags)                       │
│            *Running tool: generate_section… (revision 1/3)*  │
│            *Running tool: run_critic_check…*                  │
│            ✓ Passed                                           │
│  ────────────────────────────────────────────────────────    │
│                                                              │
│   [Download .docx]                                           │
└──────────────────────────────────────────────────────────────┘
```

---

## Highlights

- **Brain / Writer / Critic separation.** Three roles, three different LLMs. The brain decides *what* to write next; the writer produces prose; the critic silently QAs every section. Each role has its own prompt, temperature, and (typically) model — Sonnet for reasoning + writing, Gemini Flash for the critic. Swappable per role via env vars.
- **Auto-revision loop with hard cap.** When the critic flags a section as failing, the brain MUST run at least one revision pass with the critic's flags as `revision_instructions` — it can't dismiss flags based on its own judgment. After 3 attempts the section is presented to the user with a manual-review note.
- **Memory wipes on phase transitions.** When the brain calls `set_phase("outline")` or `set_phase("research")`, its conversation history is wiped — only the last user message + the `set_phase` call + its tool result survive. The brain re-reads the now-canonical state via `get_state()`. Net effect: even very long sessions don't blow the context window.
- **Citation threading.** Every Perplexity result gets a globally-unique `[SRC-X]` tag at extraction time. The writer preserves them verbatim. At compile time, the orchestrator replaces `[SRC-1]`, `[SRC-3]` (etc., in order of first appearance) with `[1]`, `[2]`, `[3]` — and emits the matching numbered Sources & References section. No invented citations, no broken numbering.
- **One compile, one presentation.** "Looks good" or "approve" after a single section revision means the *section* is accepted — not the whole document. The brain keeps collecting changes until the user explicitly closes the loop ("finalise", "compile", "I'm done"), then runs ONE recompile + ONE presentation.
- **Visual placeholder collection.** When the writer needs a chart/diagram it can't generate, it inserts a `[VISUAL PLACEHOLDER]` block (type, content, source). The compiler pulls every placeholder into a Design Brief appendix at the end of the document — instant TODO list for a designer.
- **Real .docx export.** Final output is a real Word document with title page, message-driven section headers, in-line `[N]` citations, and a numbered Sources section. No external template — fully programmatic via python-docx.
- **Provider-agnostic.** Any OpenAI-compatible chat-completions endpoint works. Set `OPENAI_BASE_URL` to OpenAI / OpenRouter / Together / your own gateway.

---

## How it works

```
┌─────────────────────────────────────────────────────────────────┐
│  Phase 1 — Inputs                                                │
│  Brain (Sonnet) collects topic, objective, audience, ≥3 thesis  │
│  points, page target, tone, optional company focus.              │
└──────────────────────────┬──────────────────────────────────────┘
                           ▼
┌─────────────────────────────────────────────────────────────────┐
│  Phase 2 — Outline & Narrative Pitch                            │
│  Brain drafts the chapter structure following MBB mandatory     │
│  sections. Each chapter is tagged with the thesis points it     │
│  reinforces. User approves before research begins.              │
│                                                                  │
│  ─── memory wipe on set_phase("research") ───                  │
└──────────────────────────┬──────────────────────────────────────┘
                           ▼
┌─────────────────────────────────────────────────────────────────┐
│  Phase 3 — Research                                              │
│  perplexity_deep_research per section. Each call uses a         │
│  structured query (section title + intent + numbered key        │
│  points). Results are saved with globally-unique [SRC-X] IDs.  │
└──────────────────────────┬──────────────────────────────────────┘
                           ▼
┌─────────────────────────────────────────────────────────────────┐
│  Phase 4 — Drafting (per section)                               │
│                                                                  │
│   ┌─────────────────┐  generate     ┌──────────────────┐       │
│   │ Brain           │ ────────────► │ Writer (Sonnet)  │       │
│   │ orchestrator    │               └────────┬─────────┘       │
│   │                 │                        │                  │
│   │                 │ ◄───── draft ──────────┘                  │
│   │                 │                                            │
│   │                 │  run_critic   ┌──────────────────┐       │
│   │                 │ ────────────► │ Critic (Flash)   │       │
│   │                 │               └────────┬─────────┘       │
│   │                 │ ◄── pass/fail+flags ───┘                  │
│   │                 │                                            │
│   │ if failed:      │                                            │
│   │   regenerate    │ ────► (up to 3 attempts)                  │
│   └─────────────────┘                                            │
│                                                                  │
│  Executive Summary is drafted LAST — synthesises everything.    │
└──────────────────────────┬──────────────────────────────────────┘
                           ▼
┌─────────────────────────────────────────────────────────────────┐
│  Phase 5 — Review                                                │
│  compile_whitepaper renumbers [SRC-X] → [1], [2], …             │
│  present_whitepaper streams the full document.                  │
│  User can revise specific sections with natural language;       │
│  each revision goes through generate_section → critic loop.     │
│  needs_recompile flag lights up after every revision.           │
└──────────────────────────┬──────────────────────────────────────┘
                           ▼
┌─────────────────────────────────────────────────────────────────┐
│  Phase 6 — Final → DOCX                                         │
│  python-docx → real Word file with title page, ToC, sections,  │
│  numbered footnotes, sources section, design-brief appendix.    │
└─────────────────────────────────────────────────────────────────┘
```

Long-form architecture write-up: [`docs/architecture.md`](docs/architecture.md).

---

## Quick start

### Docker (one command)

```bash
git clone https://github.com/lashan3/whitepaper-agent.git
cd whitepaper-agent
cp .env.example .env
# edit .env — set OPENAI_API_KEY and PERPLEXITY_API_KEY
docker compose up --build
```

Open <http://localhost:8000>.

### Manual install

```bash
git clone https://github.com/lashan3/whitepaper-agent.git
cd whitepaper-agent

python -m venv .venv
source .venv/bin/activate   # on Windows: .venv\Scripts\activate
pip install -e .

cp .env.example .env
# edit .env — at minimum set OPENAI_API_KEY and PERPLEXITY_API_KEY

# Web UI:
whitepaper serve
# Single-shot CLI:
whitepaper create \
  --topic "Generative AI in legal services" \
  --objective "Build the business case for AI investment at mid-size law firms" \
  --audience "Managing partners at UK law firms with 50-500 employees" \
  --thesis "AI contract review reduces review time by 70%" \
  --thesis "AI lets juniors operate at senior speed" \
  --thesis "Early adopters are winning clients with faster turnaround" \
  --pages 10 \
  --output legal_ai.docx
```

---

## Configuration

| Variable | Required | Default | What it controls |
|---|---|---|---|
| `OPENAI_API_KEY` | yes | — | Key for the OpenAI-compatible LLM gateway. |
| `OPENAI_BASE_URL` | no | `https://api.openai.com/v1` | Any OpenAI-compatible endpoint. |
| `PERPLEXITY_API_KEY` | yes | — | Powers `perplexity_deep_research` and `perplexity_quick_search`. |
| `BRAIN_MODEL` | no | `anthropic/claude-sonnet-4-5` | Brain orchestrator. Must support tool calling. |
| `WRITER_MODEL` | no | `anthropic/claude-sonnet-4-5` | High-volume section drafting. |
| `CRITIC_MODEL` | no | `google/gemini-2.5-flash` | Silent QA. Cheap & fast. |
| `DEFAULT_PAGE_TARGET` | no | `8` | Default whitepaper length in pages. |
| `MAX_PAGE_TARGET` | no | `15` | Hard cap on page target. |
| `MAX_DEEP_RESEARCH_CALLS` | no | `20` | Safety limit per session. |
| `MAX_QUICK_SEARCH_CALLS` | no | `50` | Safety limit per session. |
| `REACT_MAX_ITERATIONS` | no | `180` | Brain ReAct loop cap. |
| `MAX_REVISION_ATTEMPTS` | no | `3` | Auto-revision cap before giving up on a section. |
| `HOST` / `PORT` | no | `0.0.0.0` / `8000` | Web server bind. |

> Model IDs are written in `provider/model` form. If you're hitting OpenAI directly, set `BRAIN_MODEL=gpt-4o`, `WRITER_MODEL=gpt-4o`, `CRITIC_MODEL=gpt-4o-mini`.

---

## Usage

### Web UI

```bash
whitepaper serve
# → open http://localhost:8000
```

The UI is chat-style. The agent asks one question at a time during input collection, presents the Narrative Pitch for approval, runs research and drafting in the background (with live tool-call status), and lets you revise any section after the full document is presented. The "Download .docx" button appears when the document is ready.

### CLI (one-shot mode)

```bash
whitepaper create \
  --topic "Adoption of generative AI in legal services" \
  --objective "Help managing partners at mid-size firms build the business case" \
  --audience "Managing partners at UK law firms (50-500 employees)" \
  --thesis "AI contract review reduces review time by 70%" \
  --thesis "AI doesn't replace lawyers — it lets juniors operate at senior speed" \
  --thesis "Early adopters are winning clients with faster turnaround" \
  --pages 10 \
  --tone "MBB consulting" \
  --output legal_ai_whitepaper.docx
```

Pass `--thesis` once per core argument (minimum 3).

### Library

```python
from whitepaper_agent import WhitepaperAgent, WhitepaperInputs

agent = WhitepaperAgent()  # picks up env vars from .env

paper = agent.create_whitepaper(
    inputs=WhitepaperInputs(
        topic="Generative AI in legal services",
        objective="Build the business case for AI investment",
        target_audience="Managing partners at UK law firms",
        core_thesis=[
            "AI contract review reduces review time by 70%",
            "AI lets juniors operate at senior speed",
            "Early adopters are winning clients with faster turnaround",
        ],
        page_target=10,
    ),
)

# paper.sections   → list of Section(label, title, intent, body_md, sources)
# paper.citations  → numbered list with full URLs
# paper.visual_placeholders → list flagged for the design team
paper.save_docx("legal_ai.docx")
```

---

## What you get in the .docx

- **Title page** — title, subtitle, author placeholder, date
- **Table of Contents** — auto-generated from heading styles
- **Each section** — message-driven heading, framing paragraph, body prose with inline `[N]` citations
- **Sources & References** — numbered list with title + URL, one entry per source used
- **Design Brief appendix** (if any visual placeholders) — full description of every chart / diagram the writer flagged: type, key message, data source, design notes

---

## Question types this agent handles best

The agent is calibrated for **opinion-driven, thesis-led** documents — the kind a consulting firm publishes to make a specific argument. It works less well for:

- Pure literature reviews (no thesis to build around)
- Personal narratives (no research scaffolding)
- Highly technical specifications (no prose flow)

If your "core thesis" feels like a topic ("AI in healthcare") rather than an argument ("Hospitals that adopt diagnostic AI cut readmissions by 20%+ within 12 months"), the agent will push back and ask you to sharpen.

---

## What's *not* in scope (yet)

- **Document uploads.** The agent researches the live web only. Reference materials (existing reports, internal memos) can be pasted into the chat.
- **Multi-author voices.** One consistent voice across the whole document.
- **Custom .docx templates.** The export uses a clean professional default. To use a branded template, override the export module.
- **Persistent sessions.** Sessions live in server memory and disappear on restart. State module is isolated, so disk persistence is a future change.

---

## Roadmap

- [ ] Document upload + Docling extraction (PDF/DOCX context)
- [ ] Disk-persisted sessions (resume after restart)
- [ ] Custom .docx template support (drop-in template file)
- [ ] Inline charts (Mermaid → image rasterisation embedded in Word)
- [ ] Multi-language support (write in non-English while researching in English)
- [ ] Co-author with reviewer feedback ingestion (mark up draft, agent revises)

PRs welcome.

---

## License

MIT — see [LICENSE](LICENSE).

## Author

**Muhammad Lashan Ali Zahid**
GitHub: [@lashan3](https://github.com/lashan3)
