/* Whitepaper Agent — chat-style web UI front-end. */

(() => {
  const el = (id) => document.getElementById(id);

  // ── Theme toggle ────────────────────────────────────────────────
  const themeBtn = el("themeBtn");
  const themeIcon = el("themeIcon");
  const SUN_ICON = '<circle cx="12" cy="12" r="5"/><line x1="12" y1="1" x2="12" y2="3"/><line x1="12" y1="21" x2="12" y2="23"/><line x1="4.22" y1="4.22" x2="5.64" y2="5.64"/><line x1="18.36" y1="18.36" x2="19.78" y2="19.78"/><line x1="1" y1="12" x2="3" y2="12"/><line x1="21" y1="12" x2="23" y2="12"/><line x1="4.22" y1="19.78" x2="5.64" y2="18.36"/><line x1="18.36" y1="5.64" x2="19.78" y2="4.22"/>';
  const MOON_ICON = '<path d="M21 12.79A9 9 0 1 1 11.21 3 7 7 0 0 0 21 12.79z"/>';

  const setTheme = (theme) => {
    document.body.dataset.theme = theme;
    localStorage.setItem("theme", theme);
    themeIcon.innerHTML = theme === "dark" ? MOON_ICON : SUN_ICON;
  };
  setTheme(localStorage.getItem("theme") || "dark");
  themeBtn.addEventListener("click", () => {
    setTheme(document.body.dataset.theme === "dark" ? "light" : "dark");
  });

  // ── Markdown ────────────────────────────────────────────────────
  marked.setOptions({ breaks: false, gfm: true, smartypants: false });

  function renderMarkdown(md) {
    const renderer = new marked.Renderer();
    const origCode = renderer.code.bind(renderer);
    renderer.code = (code, lang) => {
      try {
        if (window.hljs && lang && hljs.getLanguage(lang)) {
          return `<pre><code class="hljs language-${lang}">${
            hljs.highlight(code, { language: lang }).value
          }</code></pre>`;
        }
      } catch (_) {}
      return origCode(code, lang);
    };
    return DOMPurify.sanitize(marked.parse(md, { renderer }));
  }

  // ── State ───────────────────────────────────────────────────────
  let sessionId = null;
  let phase = "input";
  let outlineCount = 0;
  let draftsCompleted = 0;
  let hasCompiled = false;

  const chat = el("chat");
  const composer = el("composer");
  const composerInput = el("composerInput");
  const sendBtn = el("sendBtn");
  const statusBar = el("statusBar");
  const composerActions = el("composerActions");

  // Send / Stop button states — same button toggles between submitting a new
  // message and aborting the in-flight one.
  const SEND_SVG_INNER =
    '<line x1="22" y1="2" x2="11" y2="13"/><polygon points="22 2 15 22 11 13 2 9 22 2"/>';
  const STOP_SVG_INNER =
    '<rect x="6" y="6" width="12" height="12" rx="1" fill="currentColor" stroke="none"/>';

  let abortController = null;

  function setRunning(yes) {
    const svg = sendBtn.querySelector("svg");
    if (yes) {
      sendBtn.classList.add("is-stop");
      sendBtn.setAttribute("aria-label", "Stop");
      sendBtn.title = "Stop";
      if (svg) svg.innerHTML = STOP_SVG_INNER;
      sendBtn.disabled = false;
      composerInput.disabled = true;
    } else {
      sendBtn.classList.remove("is-stop");
      sendBtn.setAttribute("aria-label", "Send");
      sendBtn.title = "Send";
      if (svg) svg.innerHTML = SEND_SVG_INNER;
      sendBtn.disabled = false;
      composerInput.disabled = false;
    }
  }

  // ── Phase indicator ─────────────────────────────────────────────
  function updatePhaseIndicator(currentPhase) {
    const order = ["input", "outline", "research", "drafting", "review", "final"];
    const idx = order.indexOf(currentPhase);
    document.querySelectorAll(".phase-step").forEach((step) => {
      const stepPhase = step.dataset.phase;
      const stepIdx = order.indexOf(stepPhase);
      step.classList.remove("is-active", "is-done");
      if (stepIdx === idx) step.classList.add("is-active");
      else if (idx >= 0 && stepIdx < idx) step.classList.add("is-done");
    });
  }

  function updateActionBar() {
    composerActions.innerHTML = "";
    if (hasCompiled || draftsCompleted > 0) {
      const btn = document.createElement("a");
      btn.href = `/api/sessions/${sessionId}/docx`;
      btn.target = "_blank";
      btn.className = "action-btn action-btn--primary";
      btn.innerHTML = `
        <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round">
          <path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"/>
          <polyline points="7 10 12 15 17 10"/>
          <line x1="12" y1="15" x2="12" y2="3"/>
        </svg>
        Download .docx (${draftsCompleted}/${outlineCount || "?"})
      `;
      composerActions.appendChild(btn);
    }
  }

  // ── Session lifecycle ───────────────────────────────────────────
  async function startSession() {
    chat.innerHTML = "";
    chat.classList.remove("chat--empty");
    composerActions.innerHTML = "";
    statusBar.textContent = "";
    statusBar.classList.remove("is-error");
    composerInput.value = "";
    composerInput.disabled = false;
    sendBtn.disabled = false;
    composerInput.focus();

    try {
      const resp = await fetch("/api/sessions", { method: "POST" });
      if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
      const data = await resp.json();
      sessionId = data.session_id;
      phase = data.phase;
      updatePhaseIndicator(phase);
      _renderEmptyState(data.welcome);
    } catch (err) {
      statusBar.textContent = `Failed to start session: ${err.message}`;
      statusBar.classList.add("is-error");
    }
  }

  function _renderEmptyState(welcomeMd) {
    chat.classList.add("chat--empty");
    const wrap = document.createElement("div");
    wrap.className = "chat-empty";
    wrap.innerHTML = `
      <h2 class="chat-empty__title">Build a research-backed whitepaper</h2>
      <p class="chat-empty__subtitle">${renderMarkdown(welcomeMd)}</p>
      <div class="examples">
        <button class="example-chip" data-example="I want to write a whitepaper on generative AI in legal services. Audience: managing partners at UK law firms. Three theses: (1) AI cuts contract review by 70%; (2) AI lets juniors operate at senior speed; (3) early adopters are winning clients faster.">GenAI in legal</button>
        <button class="example-chip" data-example="Whitepaper on AI risk management in European banking. Audience: chief risk officers at Tier-1 banks. Theses: (1) regulatory pressure forces AI explainability investments; (2) model governance is a competitive moat; (3) banks that build now will capture the post-AI Act premium.">AI risk in EU banking</button>
        <button class="example-chip" data-example="Whitepaper on the business case for digital twins in pharma manufacturing. Audience: heads of operations at top-20 pharma. Theses: (1) digital twins cut deviation rates by 30%; (2) the FDA's PCM stance creates a 24-month adoption window; (3) supply chain resilience is the second-order win.">Digital twins in pharma</button>
      </div>
    `;
    chat.appendChild(wrap);
    wrap.querySelectorAll(".example-chip").forEach((b) => {
      b.addEventListener("click", () => {
        composerInput.value = b.dataset.example;
        composerInput.focus();
        autosize();
      });
    });
  }

  // ── Sending messages ────────────────────────────────────────────
  async function sendMessage(message) {
    if (!sessionId) {
      statusBar.textContent = "No active session.";
      return;
    }

    chat.classList.remove("chat--empty");
    if (chat.querySelector(".chat-empty")) chat.innerHTML = "";

    addUserMessage(message);
    const assistantMsg = addAssistantMessage();

    abortController = new AbortController();
    setRunning(true);
    statusBar.textContent = "Thinking…";
    statusBar.classList.remove("is-error");

    try {
      const resp = await fetch(`/api/sessions/${sessionId}/messages`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ message }),
        signal: abortController.signal,
      });

      if (!resp.ok) {
        const err = await resp.json().catch(() => ({}));
        throw new Error(err.error || `HTTP ${resp.status}`);
      }

      const reader = resp.body.getReader();
      const decoder = new TextDecoder();
      let buf = "";
      const ctx = { raw: "", msg: assistantMsg };

      while (true) {
        const { done, value } = await reader.read();
        if (done) break;
        buf += decoder.decode(value, { stream: true });
        let idx;
        while ((idx = buf.indexOf("\n\n")) !== -1) {
          const ev = buf.slice(0, idx);
          buf = buf.slice(idx + 2);
          for (const line of ev.split("\n")) {
            if (!line.startsWith("data: ")) continue;
            try {
              const event = JSON.parse(line.slice(6));
              handleEvent(event, ctx);
            } catch (_) {}
          }
        }
      }
    } catch (err) {
      if (err.name === "AbortError") {
        statusBar.textContent = "Cancelled.";
      } else {
        statusBar.textContent = `Error: ${err.message}`;
        statusBar.classList.add("is-error");
      }
    } finally {
      setRunning(false);
      abortController = null;
      composerInput.focus();
    }
  }

  function handleEvent(event, ctx) {
    if (event.type === "chunk") {
      ctx.raw += event.content;
      renderAssistantMarkdown(ctx.msg, ctx.raw);
      scrollToBottom();
    } else if (event.type === "state") {
      phase = event.phase;
      outlineCount = event.outline_count || 0;
      draftsCompleted = event.drafts_completed || 0;
      hasCompiled = !!event.has_compiled;
      updatePhaseIndicator(phase);
      updateActionBar();
    } else if (event.type === "error") {
      statusBar.textContent = `Error: ${event.content}`;
      statusBar.classList.add("is-error");
    } else if (event.type === "done") {
      statusBar.textContent = "Ready.";
      ctx.msg.querySelectorAll(".think").forEach((t) => t.classList.add("done"));
    }
  }

  // ── Message rendering ───────────────────────────────────────────
  function addUserMessage(text) {
    const wrap = document.createElement("div");
    wrap.className = "msg msg--user";
    wrap.innerHTML = `
      <div class="msg__avatar">YOU</div>
      <div class="msg__body">${renderMarkdown(text)}</div>
    `;
    chat.appendChild(wrap);
    scrollToBottom();
  }

  function addAssistantMessage() {
    const wrap = document.createElement("div");
    wrap.className = "msg msg--assistant";
    wrap.innerHTML = `
      <div class="msg__avatar">A</div>
      <div class="msg__body"></div>
    `;
    chat.appendChild(wrap);
    scrollToBottom();
    return wrap.querySelector(".msg__body");
  }

  function renderAssistantMarkdown(bodyEl, raw) {
    const segments = [];
    let cursor = 0;
    while (cursor < raw.length) {
      const start = raw.indexOf("<think>", cursor);
      if (start === -1) {
        segments.push({ kind: "md", text: raw.slice(cursor) });
        break;
      }
      if (start > cursor) {
        segments.push({ kind: "md", text: raw.slice(cursor, start) });
      }
      const end = raw.indexOf("</think>", start + 7);
      if (end === -1) {
        segments.push({ kind: "think", text: raw.slice(start + 7), open: true });
        cursor = raw.length;
      } else {
        segments.push({ kind: "think", text: raw.slice(start + 7, end), open: false });
        cursor = end + 8;
      }
    }

    bodyEl.innerHTML = segments
      .map((s) => {
        if (s.kind === "md") return renderMarkdown(s.text);
        const cls = s.open ? "open" : "open done";
        return `
          <div class="think ${cls}">
            <div class="think__header">
              <div class="think__title">Thinking</div>
              <svg class="think__chevron" width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><polyline points="6 9 12 15 18 9"/></svg>
            </div>
            <div class="think__body">${renderMarkdown(s.text)}</div>
          </div>`;
      })
      .join("");

    bodyEl.querySelectorAll(".think__header").forEach((h) => {
      if (h.dataset.bound) return;
      h.dataset.bound = "1";
      h.addEventListener("click", () => h.parentElement.classList.toggle("open"));
    });
  }

  function scrollToBottom() {
    requestAnimationFrame(() => {
      chat.scrollTop = chat.scrollHeight;
    });
  }

  // ── Composer / input handling ───────────────────────────────────
  function autosize() {
    composerInput.style.height = "auto";
    composerInput.style.height = Math.min(composerInput.scrollHeight, 200) + "px";
  }
  composerInput.addEventListener("input", autosize);
  composerInput.addEventListener("keydown", (e) => {
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      composer.dispatchEvent(new Event("submit", { cancelable: true }));
    }
  });

  composer.addEventListener("submit", (e) => {
    e.preventDefault();
    // While a turn is in flight the same button acts as a Stop button.
    if (sendBtn.classList.contains("is-stop")) {
      abortController?.abort();
      return;
    }
    const msg = composerInput.value.trim();
    if (!msg) return;
    composerInput.value = "";
    autosize();
    sendMessage(msg);
  });

  el("newSessionBtn").addEventListener("click", startSession);

  // ── Boot ────────────────────────────────────────────────────────
  startSession();
})();
