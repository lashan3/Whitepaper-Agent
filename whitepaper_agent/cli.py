"""Command-line entry point.

    whitepaper serve                       # web UI
    whitepaper create --topic ... -o paper.docx     # one-shot end-to-end
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

from whitepaper_agent import WhitepaperAgent
from whitepaper_agent.config import Config
from whitepaper_agent.state import WhitepaperInputs


def main() -> None:
    parser = argparse.ArgumentParser(
        prog="whitepaper",
        description="MBB-style AI whitepaper generator with brain/writer/critic separation.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    # ── serve ───────────────────────────────────────────────────────
    serve_p = sub.add_parser("serve", help="Run the web UI server.")
    serve_p.add_argument("--host", default=os.getenv("HOST", "0.0.0.0"))
    serve_p.add_argument("--port", type=int, default=int(os.getenv("PORT", "8000")))

    # ── create (end-to-end) ─────────────────────────────────────────
    create_p = sub.add_parser(
        "create", help="Skip the wizard and generate a whitepaper end-to-end."
    )
    create_p.add_argument("--topic", required=True, help="Whitepaper topic.")
    create_p.add_argument("--objective", required=True, help="What the reader should do/believe.")
    create_p.add_argument("--audience", required=True, help="Target audience description.")
    create_p.add_argument(
        "--thesis", action="append", default=[],
        help="Core thesis point. Pass at least 3 times: --thesis '...' --thesis '...'.",
    )
    create_p.add_argument("--pages", type=int, default=8, help="Target page count (default 8).")
    create_p.add_argument("--tone", default="MBB consulting", help="Writing tone.")
    create_p.add_argument(
        "--company-focus", default="",
        help="Optional product/company to weave in naturally.",
    )
    create_p.add_argument(
        "--output", "-o", default="whitepaper.docx",
        help="Output file path (default: whitepaper.docx).",
    )
    create_p.add_argument("--brain-model", help="Override BRAIN_MODEL.")
    create_p.add_argument("--writer-model", help="Override WRITER_MODEL.")
    create_p.add_argument("--critic-model", help="Override CRITIC_MODEL.")

    args = parser.parse_args()

    if args.command == "serve":
        _serve(args.host, args.port)
        return

    if args.command == "create":
        _create(args)
        return


def _serve(host: str, port: int) -> None:
    try:
        import uvicorn

        from whitepaper_agent.server.app import app
    except ImportError as e:
        sys.stderr.write(f"Server dependencies missing: {e}\n")
        sys.stderr.write("Re-run `pip install -e .` from the repo root.\n")
        sys.exit(1)

    sys.stdout.write(f"Starting Whitepaper Agent on http://{host}:{port}\n")
    uvicorn.run(app, host=host, port=port, log_level="info")


def _create(args) -> None:
    if len(args.thesis) < 3:
        sys.stderr.write(
            "ERROR: --thesis must be passed at least 3 times.\n"
            "Example:\n"
            "  --thesis 'AI cuts contract review by 70%'\n"
            "  --thesis 'AI lets juniors operate at senior speed'\n"
            "  --thesis 'Early adopters are winning clients'\n"
        )
        sys.exit(1)

    inputs = WhitepaperInputs(
        topic=args.topic,
        objective=args.objective,
        target_audience=args.audience,
        core_thesis=args.thesis,
        page_target=args.pages,
        tone_style=args.tone,
        company_product_focus=args.company_focus,
    )

    config = Config(
        brain_model=args.brain_model or None,
        writer_model=args.writer_model or None,
        critic_model=args.critic_model or None,
    )
    agent = WhitepaperAgent(config=config)

    def _on_progress(phase: str, chunk: str) -> None:
        sys.stdout.write(chunk)
        sys.stdout.flush()

    sys.stdout.write(f"Generating whitepaper: {inputs.topic}\n")
    sys.stdout.write("This will take 10-30 minutes for a typical document…\n\n")

    try:
        paper = agent.create_whitepaper(inputs, on_progress=_on_progress)
    except KeyboardInterrupt:
        sys.stdout.write("\n[interrupted]\n")
        sys.exit(130)
    except Exception as e:
        sys.stderr.write(f"\n\nFailed: {e}\n")
        sys.exit(1)

    if not paper.sections:
        sys.stderr.write("\nNo sections produced. Check the brain logs above.\n")
        sys.exit(1)

    out_path = Path(args.output).expanduser().resolve()
    paper.save_docx(str(out_path))
    sys.stdout.write(
        f"\n\n✓ {len(paper.sections)} sections drafted, "
        f"{len(paper.citations)} citations · saved to {out_path}\n"
    )


if __name__ == "__main__":
    main()
