# VERONICA — Unified Application

**VERONICA — Powered by PRANORA** · *Dream • Learn • Assist • Evolve*

One application, one design system, one backend, running on Windows desktop
(Electron) and in a web browser.

---

## 1. What was built

The unified app is an **addition** to the existing project. Nothing was deleted
or overwritten in place:

| Existing (preserved) | New (unified app) |
| --- | --- |
| `main.py` — legacy FastAPI/WebSocket server | `veronica/` — modular API server |
| `ui/src/index.html`, `neural_network.html`, `waveform.html` — legacy pages | `ui/index.html` + `ui/assets/` — unified SPA |
| `core/`, `memory/`, `tools/`, agent modules, voice modules | Reused where safe (`core/pranav_adapter.py`, `win_notify.py`) |
| `agent/data/*.json` — memory, facts, reminders | Imported once into SQLite (read-only) |
| `desktop/main.js` — old shell | Rewritten to launch the backend and load the unified UI |

Run either server — only one binds port 8765 at a time.

## 2. Architecture

```
VERONICA/
├── veronica/                 # unified backend (FastAPI)
│   ├── config.py             # env-driven settings, no secrets
│   ├── db.py                 # SQLite: conversations, memories, automations, documents
│   ├── providers.py          # Ollama, PRANAV, Gemini, Anthropic, OpenAI-compatible
│   ├── voice.py              # faster-whisper STT, pyttsx3/SAPI5 TTS
│   ├── documents.py          # PDF / DOCX / text extraction + validation
│   ├── automation.py         # scheduler with real execution logs
│   ├── metrics.py            # psutil sampler (3 s interval)
│   ├── routes.py             # REST + SSE API under /api
│   └── server.py             # app assembly + static UI mount
├── ui/
│   ├── index.html            # application shell
│   └── assets/
│       ├── css/app.css       # design system
│       └── js/               # core.js, app.js (router), pages/*.js
├── desktop/                  # Electron shell (same UI, native window)
├── start-veronica.bat        # Windows launcher
└── requirements-unified.txt  # extra dependencies
```

The backend serves the UI from the same origin (`http://127.0.0.1:8765/`), so the
browser and the desktop shell use identical code and identical API calls.

## 3. Pages

| Page | Data sources |
| --- | --- |
| Dashboard | `/api/dashboard`, `/api/system/history` |
| AI Chat | `/api/conversations`, `/api/chat/stream` (SSE) |
| Voice Assistant | `/api/voice/status`, `/api/voice/transcribe`, `/api/voice/speak` |
| Neural Network | `/api/neural/telemetry` |
| Model Manager | `/api/models`, `/api/models/pranav`, `/api/models/active` |
| Memory | `/api/memory` CRUD |
| Automation & Tasks | `/api/automations`, `/api/automations/{id}/run`, `/api/automations/runs` |
| Files & Documents | `/api/documents` upload, summarise, ask |
| System Analytics | `/api/analytics`, `/api/system/history` |
| Settings | `/api/settings`, `/api/settings/export`, `/api/settings/clear` |
| System Status | `/api/status`, `/api/logs` |

## 4. Running

### Web

```bash
cd PRANORA/VERONICA
python -m veronica.server          # or double-click start-veronica.bat
# then open http://127.0.0.1:8765/
```

Requirements: `pip install -r requirements.txt -r requirements-unified.txt`.

### Desktop

```bash
cd PRANORA/VERONICA/desktop
npm install     # electron is already a devDependency
npm start
```

The shell looks for a Python interpreter in this order:
`VERONICA_PYTHON` → `%USERPROFILE%\anaconda3\envs\ai\python.exe` →
Miniconda equivalents → `python` → `py -3`. If the backend is already running it
is reused instead of starting a second one. Native window controls
(minimise / maximise / close) come from the standard Electron frame.

## 5. Models

- **Ollama** — unchanged default local integration (`http://127.0.0.1:11434`).
  Models are listed live from `/api/tags`.
- **PRANAV-LLM** — experimental. The page reports the real checkpoint metadata
  (step, parameters, vocabulary, dimensions) and only says *loaded* after a real
  load attempt. The bundled checkpoint was trained on a tiny sample corpus, so
  its output is not meaningful — this is stated in the UI.
- **Gemini / Groq / OpenAI / OpenRouter / Anthropic** — enabled only when their
  API key exists in the environment. Keys never reach the browser.

On a fresh install the server probes providers once and selects the first one
that actually answers, so the app is usable immediately.

## 6. Real vs illustrative

- Every statistic shown comes from the backend or a database query.
- When a value cannot be measured it renders **"Not available"**.
- The animated neural graph is labelled **illustrative**; live telemetry beside
  it is labelled **live**.
- Automations are only marked successful when their action really ran; delivery
  failures are recorded as `failed` with the reason.
- PRANAV returns complete text, so the chat labels its output `buffered output`.

## 7. Configuration

| Variable | Default | Purpose |
| --- | --- | --- |
| `VERONICA_HOST` | `127.0.0.1` | Bind address |
| `VERONICA_PORT` | `8765` | Port |
| `VERONICA_OLLAMA_URL` | `http://127.0.0.1:11434` | Ollama endpoint |
| `VERONICA_MODEL` | `llama3.2` | Default model (first run) |
| `VERONICA_DATA_DIR` | `agent/data` | Database, documents, logs |
| `VERONICA_MAX_UPLOAD_MB` | `25` | Upload limit |
| `VERONICA_WHISPER_MODEL` | `tiny` | STT model size |
| `GEMINI_API_KEY`, `GROQ_API_KEY`, `OPENAI_API_KEY`, `OPENROUTER_API_KEY`, `ANTHROPIC_API_KEY` | unset | Cloud providers |

`.env` in `PRANORA/VERONICA/` is read at startup and is never served to clients.

## 8. Verification performed

`tests/smoke_api.sh` exercises: health, memory CRUD, automation
creation/validation, document upload for TXT and PDF, upload rejection, TTS
synthesis, STT round-trip, metrics, telemetry, settings validation, and
conversation CRUD. PRANAV loading and generation were tested against the
bundled checkpoint; Gemini streaming was tested against the configured key.

## 9. Known limitations

- Tamil speech synthesis needs a Tamil SAPI voice installed on Windows; when it
  is missing the UI says so and falls back to the default voice.
- Tamil speech recognition depends on the Whisper model size (`small` or larger
  is noticeably better than `tiny`).
- PRANAV-LLM quality is limited by its training data; it is not production-ready.
- Semantic (embedding) memory search from the legacy ChromaDB path is not wired
  into the new UI; memory search is textual.
