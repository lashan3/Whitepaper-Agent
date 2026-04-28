"""FastAPI app — chat-style web UI with conversational sessions.

Endpoints:
  GET  /                              → static index.html
  GET  /static/{file}                 → CSS / JS
  POST /api/sessions                  → create a new session
  POST /api/sessions/{id}/messages    → SSE stream of assistant reply
  GET  /api/sessions/{id}             → current session snapshot
  GET  /api/sessions/{id}/docx        → download whitepaper as .docx
  GET  /api/health                    → liveness probe
"""

from __future__ import annotations

import asyncio
import io
import json
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Optional

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from whitepaper_agent import WhitepaperAgent
from whitepaper_agent.compiler import compile_whitepaper, to_whitepaper
from whitepaper_agent.state import SessionStore


_STATIC_DIR = Path(__file__).parent / "static"


app = FastAPI(
    title="Whitepaper Agent",
    description="Brain/Writer/Critic whitepaper generator with citation threading.",
    version="0.1.0",
)

if _STATIC_DIR.exists():
    app.mount("/static", StaticFiles(directory=str(_STATIC_DIR)), name="static")


# Module-level singletons
_store = SessionStore()
_agent = WhitepaperAgent(store=_store)
_executor = ThreadPoolExecutor(max_workers=8)


class CreateSessionResponse(BaseModel):
    session_id: str
    phase: str
    welcome: str


class MessageRequest(BaseModel):
    message: str = Field(..., min_length=1)


@app.get("/api/health")
def health() -> dict:
    return {"status": "ok", "active_sessions": len(_store.list())}


@app.get("/")
def index() -> FileResponse:
    if not _STATIC_DIR.exists():
        raise HTTPException(status_code=500, detail="Static UI not bundled.")
    return FileResponse(_STATIC_DIR / "index.html")


@app.post("/api/sessions", response_model=CreateSessionResponse)
def create_session() -> CreateSessionResponse:
    state = _agent.start_session()
    welcome = (
        "Welcome to the Whitepaper Agent. Tell me what you have so far — meeting "
        "notes, a rough idea, a topic — and I'll guide you through scoping, "
        "structuring, researching, drafting, and finalising the document."
    )
    return CreateSessionResponse(
        session_id=state.session_id,
        phase=state.phase,
        welcome=welcome,
    )


@app.get("/api/sessions/{session_id}")
def get_session(session_id: str) -> dict:
    state = _store.get(session_id)
    if state is None:
        raise HTTPException(status_code=404, detail="Session not found.")
    return {
        "session_id": state.session_id,
        "phase": state.phase,
        "outline_approved": state.outline_approved,
        "narrative_pitch_approved": state.narrative_pitch_approved,
        "drafts_completed": len([d for d in state.drafts.values() if d.body_md]),
        "outline_count": len(state.outline),
        "needs_recompile": state.needs_recompile,
        "has_compiled": bool(state.final_whitepaper_md),
    }


@app.post("/api/sessions/{session_id}/messages")
async def post_message(request: Request, session_id: str, req: MessageRequest):
    state = _store.get(session_id)
    if state is None:
        raise HTTPException(status_code=404, detail="Session not found.")

    if not _agent.config.openai_api_key:
        return JSONResponse(
            {"error": "OPENAI_API_KEY is not set on the server."}, status_code=400
        )

    queue: asyncio.Queue = asyncio.Queue()
    loop = asyncio.get_running_loop()
    cancel_event = threading.Event()

    def _produce() -> None:
        try:
            for chunk in _agent.handle_message(
                session_id, req.message, cancel_event=cancel_event
            ):
                asyncio.run_coroutine_threadsafe(
                    queue.put({"type": "chunk", "content": chunk}), loop
                )
            current = _store.get(session_id)
            if current:
                asyncio.run_coroutine_threadsafe(
                    queue.put({
                        "type": "state",
                        "phase": current.phase,
                        "outline_approved": current.outline_approved,
                        "narrative_pitch_approved": current.narrative_pitch_approved,
                        "drafts_completed": len(
                            [d for d in current.drafts.values() if d.body_md]
                        ),
                        "outline_count": len(current.outline),
                        "needs_recompile": current.needs_recompile,
                        "has_compiled": bool(current.final_whitepaper_md),
                    }),
                    loop,
                )
        except Exception as e:
            asyncio.run_coroutine_threadsafe(
                queue.put({"type": "error", "content": str(e)}), loop
            )
        finally:
            asyncio.run_coroutine_threadsafe(queue.put({"type": "done"}), loop)

    _executor.submit(_produce)

    async def _events():
        while True:
            # Detect client disconnect (Stop button) and signal the agent
            # thread to wind down. Poll on a 0.5s queue timeout so disconnects
            # are caught quickly without busy-waiting.
            if await request.is_disconnected():
                cancel_event.set()
                break
            try:
                event = await asyncio.wait_for(queue.get(), timeout=0.5)
            except asyncio.TimeoutError:
                continue
            yield f"data: {json.dumps(event)}\n\n"
            if event.get("type") == "done":
                break

    return StreamingResponse(
        _events(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@app.get("/api/sessions/{session_id}/docx")
def download_docx(session_id: str) -> StreamingResponse:
    state = _store.get(session_id)
    if state is None:
        raise HTTPException(status_code=404, detail="Session not found.")

    # Compile (or recompile) the latest drafts.
    if not any(d.body_md for d in state.drafts.values()):
        raise HTTPException(status_code=400, detail="No sections drafted yet.")

    if state.needs_recompile or not state.final_whitepaper_md:
        compile_whitepaper(state)

    paper = to_whitepaper(state)

    import os as _os
    import tempfile

    tmp_path = tempfile.NamedTemporaryFile(suffix=".docx", delete=False).name
    paper.save_docx(tmp_path)
    with open(tmp_path, "rb") as f:
        data = f.read()
    _os.unlink(tmp_path)

    fname = (paper.inputs.topic or "whitepaper").replace(" ", "_")[:80] + ".docx"
    return StreamingResponse(
        io.BytesIO(data),
        media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        headers={"Content-Disposition": f'attachment; filename="{fname}"'},
    )
