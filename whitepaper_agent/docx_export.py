"""DOCX export — render a Whitepaper to a professional Word document.

Uses python-docx with a clean default theme:
  - Calibri body, Calibri heading
  - Navy primary, accent blue
  - Title page, ToC entries, message-driven section headers
  - Numbered footnotes, sources section, design-brief appendix

No external template required — everything is constructed programmatically.
"""

from __future__ import annotations

import re
from datetime import datetime

from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml.ns import qn
from docx.oxml import OxmlElement
from docx.shared import Inches, Pt, RGBColor

from whitepaper_agent.state import (
    Citation,
    Section,
    VisualPlaceholder,
    Whitepaper,
)


# Theme palette
NAVY = RGBColor(0x0F, 0x17, 0x2A)
ACCENT = RGBColor(0x3B, 0x82, 0xF6)
TEXT = RGBColor(0x1F, 0x29, 0x37)
MUTED = RGBColor(0x64, 0x74, 0x8B)


def build_docx(paper: Whitepaper, path: str) -> str:
    """Render `paper` to a .docx file at `path`. Returns the path."""
    doc = Document()
    _set_page_layout(doc)
    _set_default_styles(doc)

    # Cover page
    _add_cover_page(doc, paper)

    # Page break before TOC
    doc.add_page_break()

    # Auto-updating Table of Contents (Word generates the list when opened)
    _add_toc(doc)
    doc.add_page_break()

    # Section bodies
    for i, section in enumerate(paper.sections):
        _add_section(doc, section, is_first=(i == 0))

    # Sources
    if paper.citations:
        _add_sources_section(doc, paper.citations)

    # Design brief appendix
    if paper.visual_placeholders:
        _add_design_brief(doc, paper.visual_placeholders)

    doc.save(path)
    return path


# =============================================================================
# Page setup + styles
# =============================================================================


def _set_page_layout(doc: Document) -> None:
    section = doc.sections[0]
    section.left_margin = Inches(1.0)
    section.right_margin = Inches(1.0)
    section.top_margin = Inches(1.0)
    section.bottom_margin = Inches(1.0)


def _set_default_styles(doc: Document) -> None:
    normal = doc.styles["Normal"]
    normal.font.name = "Calibri"
    normal.font.size = Pt(11)
    normal.font.color.rgb = TEXT

    for level, size, color, bold in (
        ("Heading 1", 22, NAVY, True),
        ("Heading 2", 16, NAVY, True),
        ("Heading 3", 13, ACCENT, True),
    ):
        style = doc.styles[level]
        style.font.name = "Calibri"
        style.font.size = Pt(size)
        style.font.color.rgb = color
        style.font.bold = bold


# =============================================================================
# Cover page
# =============================================================================


def _add_cover_page(doc: Document, paper: Whitepaper) -> None:
    inputs = paper.inputs

    # Top spacer
    for _ in range(4):
        doc.add_paragraph()

    title_p = doc.add_paragraph()
    title_p.alignment = WD_ALIGN_PARAGRAPH.LEFT
    title_run = title_p.add_run(inputs.topic or "Untitled Whitepaper")
    title_run.font.size = Pt(36)
    title_run.font.bold = True
    title_run.font.color.rgb = NAVY
    title_run.font.name = "Calibri"

    if inputs.objective:
        sub_p = doc.add_paragraph()
        sub_run = sub_p.add_run(inputs.objective)
        sub_run.font.size = Pt(16)
        sub_run.font.color.rgb = MUTED
        sub_run.font.italic = True

    # Spacer + meta
    for _ in range(8):
        doc.add_paragraph()

    if inputs.target_audience:
        meta_p = doc.add_paragraph()
        run = meta_p.add_run("Audience: ")
        run.font.bold = True
        run.font.color.rgb = ACCENT
        meta_p.add_run(inputs.target_audience)

    date_p = doc.add_paragraph()
    run = date_p.add_run("Date: ")
    run.font.bold = True
    run.font.color.rgb = ACCENT
    date_p.add_run(datetime.now().strftime("%B %Y"))


# =============================================================================
# Table of Contents (auto-updating)
# =============================================================================


def _add_toc(doc: Document) -> None:
    p = doc.add_paragraph()
    run = p.add_run("Table of Contents")
    run.font.size = Pt(16)
    run.font.bold = True
    run.font.color.rgb = NAVY

    toc_p = doc.add_paragraph()
    fld_char_begin = OxmlElement("w:fldChar")
    fld_char_begin.set(qn("w:fldCharType"), "begin")
    instr_text = OxmlElement("w:instrText")
    instr_text.set(qn("xml:space"), "preserve")
    instr_text.text = 'TOC \\o "1-3" \\h \\z \\u'
    fld_char_separate = OxmlElement("w:fldChar")
    fld_char_separate.set(qn("w:fldCharType"), "separate")
    fld_char_text = OxmlElement("w:t")
    fld_char_text.text = "Right-click here and select 'Update Field' in Word to generate the TOC."
    fld_char_end = OxmlElement("w:fldChar")
    fld_char_end.set(qn("w:fldCharType"), "end")

    run = toc_p.add_run()
    run._r.append(fld_char_begin)
    run._r.append(instr_text)
    run._r.append(fld_char_separate)
    run._r.append(fld_char_text)
    run._r.append(fld_char_end)


# =============================================================================
# Section
# =============================================================================


_BULLET_RE = re.compile(r"^\s*[-*•]\s+(.+?)\s*$")
_SUBHEADING_RE = re.compile(r"^\s*###\s+(.+?)\s*$")
_HEADING_RE = re.compile(r"^\s*##\s+(.+?)\s*$")


def _add_section(doc: Document, section: Section, is_first: bool) -> None:
    if not is_first:
        doc.add_page_break()

    # Section heading (H1)
    p = doc.add_paragraph(style="Heading 1")
    p.add_run(section.title)

    body = section.body_md.strip()
    # Drop a leading "## Title" the writer may have included — we use section.title.
    body = re.sub(r"^\s*##\s+.+?\n", "", body, count=1)

    paragraph_buffer: list = []

    def _flush_paragraph() -> None:
        if not paragraph_buffer:
            return
        text = " ".join(paragraph_buffer).strip()
        paragraph_buffer.clear()
        if text:
            _add_rich_paragraph(doc, text)

    for line in body.splitlines():
        if not line.strip():
            _flush_paragraph()
            continue

        m_h2 = _HEADING_RE.match(line)
        if m_h2:
            _flush_paragraph()
            p = doc.add_paragraph(style="Heading 2")
            p.add_run(m_h2.group(1))
            continue

        m_h3 = _SUBHEADING_RE.match(line)
        if m_h3:
            _flush_paragraph()
            p = doc.add_paragraph(style="Heading 3")
            p.add_run(m_h3.group(1))
            continue

        m_bullet = _BULLET_RE.match(line)
        if m_bullet:
            _flush_paragraph()
            p = doc.add_paragraph(style="List Bullet")
            _add_inline_runs(p, m_bullet.group(1))
            continue

        # Visual placeholder marker — render as an italicized callout
        if line.strip().startswith("*[See visual:") and line.strip().endswith("]*"):
            _flush_paragraph()
            text = line.strip().lstrip("*[").rstrip("]*").strip()
            p = doc.add_paragraph()
            run = p.add_run("📊 ")
            run.font.color.rgb = ACCENT
            run.font.bold = True
            run = p.add_run(text)
            run.font.italic = True
            run.font.color.rgb = MUTED
            continue

        paragraph_buffer.append(line.strip())

    _flush_paragraph()


def _add_rich_paragraph(doc: Document, text: str) -> None:
    p = doc.add_paragraph()
    _add_inline_runs(p, text)


_BOLD_RE = re.compile(r"\*\*([^*]+)\*\*")
_ITALIC_RE = re.compile(r"(?<!\*)\*([^*]+)\*(?!\*)")
_CITATION_RE = re.compile(r"\[((?:\d+\s*,?\s*)+)\]")


def _add_inline_runs(paragraph, text: str) -> None:
    """Add a paragraph's worth of text to `paragraph`, handling **bold**, *italic*,
    and [N] citation runs."""
    # Tokenise — keep it simple: a single pass over text, alternating between
    # plain runs and styled runs.
    pos = 0
    pattern = re.compile(
        r"(\*\*[^*]+\*\*)"          # bold
        r"|(\*[^*]+\*)"             # italic
        r"|(\[(?:\d+\s*,?\s*)+\])"  # citations
    )
    for m in pattern.finditer(text):
        if m.start() > pos:
            paragraph.add_run(text[pos : m.start()])
        token = m.group(0)
        if token.startswith("**"):
            run = paragraph.add_run(token[2:-2])
            run.font.bold = True
        elif token.startswith("*"):
            run = paragraph.add_run(token[1:-1])
            run.font.italic = True
        elif token.startswith("["):
            run = paragraph.add_run(token)
            run.font.size = Pt(9)
            run.font.color.rgb = ACCENT
            run.font.superscript = True
        pos = m.end()
    if pos < len(text):
        paragraph.add_run(text[pos:])


# =============================================================================
# Sources & References
# =============================================================================


def _add_sources_section(doc: Document, citations: list[Citation]) -> None:
    doc.add_page_break()
    p = doc.add_paragraph(style="Heading 1")
    p.add_run("Sources & References")

    for c in sorted(citations, key=lambda x: x.num):
        para = doc.add_paragraph()
        run = para.add_run(f"[{c.num}]  ")
        run.font.bold = True
        run.font.color.rgb = ACCENT

        title_run = para.add_run(c.title or c.url or "(untitled)")
        title_run.font.color.rgb = TEXT

        if c.url and c.url != c.title:
            sep_run = para.add_run("  ·  ")
            sep_run.font.color.rgb = MUTED
            url_run = para.add_run(c.url)
            url_run.font.color.rgb = MUTED
            url_run.font.size = Pt(10)


# =============================================================================
# Design Brief appendix
# =============================================================================


def _add_design_brief(doc: Document, visuals: list[VisualPlaceholder]) -> None:
    doc.add_page_break()
    p = doc.add_paragraph(style="Heading 1")
    p.add_run("Appendix: Design Brief")

    intro = doc.add_paragraph()
    intro_run = intro.add_run(
        "The following visual elements were flagged during drafting and "
        "require design work before publication. Each entry maps to a "
    )
    intro_run.font.color.rgb = MUTED
    code_run = intro.add_run("[See visual: …]")
    code_run.font.color.rgb = ACCENT
    code_run.font.italic = True
    intro.add_run(" marker in the body.").font.color.rgb = MUTED

    for i, v in enumerate(visuals, start=1):
        h = doc.add_paragraph(style="Heading 3")
        h.add_run(f"Visual {i} — {v.visual_type or 'Untitled'}")

        for label, value in [
            ("Section", f"`{v.section_label}`" if v.section_label else ""),
            ("Key message", v.key_message),
            ("Content", v.content),
            ("Source", v.source),
            ("Design notes", v.design_notes),
        ]:
            if not value:
                continue
            p = doc.add_paragraph()
            run = p.add_run(f"{label}: ")
            run.font.bold = True
            run.font.color.rgb = ACCENT
            p.add_run(value)
