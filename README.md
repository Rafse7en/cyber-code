<p align="center">
  <img src="docs/hero.png" alt="Cyber-Code: a local-first coding agent that runs on your machine" width="100%">
</p>

<h1 align="center">Cyber-Code</h1>

<p align="center">
  <strong>A local-first coding agent that runs on your machine.</strong><br>
  Your models, your files, your rules. Cloud APIs when you want them, never because you have to.
</p>

<p align="center">
  <img src="https://img.shields.io/badge/version-10.5.0-00acc1" alt="Version 10.5.0">
  <img src="https://img.shields.io/badge/platform-Windows%20desktop-0a1929" alt="Windows desktop">
  <img src="https://img.shields.io/badge/backend-FastAPI-009688" alt="FastAPI backend">
  <img src="https://img.shields.io/badge/tests-14%20passing-brightgreen" alt="14 backend tests passing">
  <img src="https://img.shields.io/badge/local--first-yes-22f3ff" alt="Local-first">
</p>

<p align="center">
  <a href="https://cybersalazar.com">Website</a> ·
  <a href="#quick-start">Quick start</a> ·
  <a href="#screenshots">Screenshots</a> ·
  <a href="#safety-model">Safety model</a>
</p>

---

## Why Cyber-Code

Most coding agents live in someone else's cloud, on someone else's terms. Cyber-Code is a native desktop harness that runs the whole loop on your own machine: chat, file tools, git diffs, MCP connections, and parallel subagents, with a policy layer that checks every action before it runs.

Point it at a local model through Ollama or LM Studio and nothing leaves the box. Point it at OpenAI, Anthropic, or Gemini when you want a bigger brain. Either way, the workspace, the history, and the rules stay yours.

<p align="center">
  <img src="docs/feature-strip.png" alt="Chat with local models, parallel subagents, and safety rules in one window" width="100%">
</p>

## Features

- **Any model, one window.** OpenAI-compatible APIs, Anthropic, and Gemini streaming, plus automatic discovery of local Ollama and LM Studio models with real context-window detection.
- **Real tools, not chat about tools.** Read, write, and search workspace files, run commands, view and stage git diffs, and restore file snapshots.
- **MCP client built in.** Connect GitHub, Filesystem, Notion, or any MCP server and use its tools from the same chat.
- **Parallel subagents.** Spawn isolated background agents for research, bug hunting, test writing, or security audit, each with its own thread and one-click cancel.
- **Safety Rules with teeth.** A five-tier policy guard evaluates tool calls before they execute, and a prompt scanner redacts API keys, AWS keys, private keys, and JWTs before anything is sent.
- **Local persistence.** Chats, memory notes, shortcuts, and settings live in a local SQLite database. The server binds to `127.0.0.1` and every API call requires a per-session token.
- **Dark and light themes**, a live AI Neural Core activity view, project insights charts, and an extensions panel that scans your workspace for guides, hooks, and plugins.
- **Your data, portable.** One-click backup and restore of chats, providers, and connections, exported with or without API keys. Transcripts export per chat.
- **Chats that keep up.** Pin, search, rename, and fork any conversation from any message. Clear with undo. A live context meter with one-click compaction keeps long sessions inside the window, with custom limits up to 1M tokens.
- **Memory and shortcuts.** Per-project memory notes the agent carries between sessions, saved prompt shortcuts, and slash commands.
- **See it run.** Live sandboxed preview of generated HTML and SVG, attach files or images by click or drag, and copy or save any code block.
- **Strict HIPAA mode.** One toggle tightens the privacy guard for sensitive work.
- **Full telemetry.** Live CPU, RAM, disk, and GPU VRAM in the status strip, project insights exportable to SVG and CSV, and a Developer Docs tab documenting every extension hook.

## Screenshots

| Chat (dark) | Chat (light) |
| --- | --- |
| ![Chat, dark theme](docs/screenshots/dark/01-chat.png) | ![Chat, light theme](docs/screenshots/light/01-chat.png) |

| Subagents | Connections & Tools (MCP) |
| --- | --- |
| ![Parallel subagents](docs/screenshots/dark/02-subagents.png) | ![MCP connections and built-in tools](docs/screenshots/dark/03-connections-tools.png) |

| Safety Rules | Insights |
| --- | --- |
| ![Safety Rules and Privacy Guard](docs/screenshots/dark/05-safety-rules.png) | ![Project and module insights](docs/screenshots/dark/06-insights.png) |

![Extensions and permission layers](docs/screenshots/dark/04-extensions.png)

### Light theme

Every tab, light mode. The full set lives in `docs/screenshots/light/`, mirrored by `docs/screenshots/dark/`.

| Subagents (light) | Safety Rules (light) |
| --- | --- |
| ![Subagents, light theme](docs/screenshots/light/02-subagents.png) | ![Safety Rules, light theme](docs/screenshots/light/05-safety-rules.png) |

| Connections & Tools (light) | Insights (light) |
| --- | --- |
| ![Connections and tools, light theme](docs/screenshots/light/03-connections-tools.png) | ![Insights, light theme](docs/screenshots/light/06-insights.png) |

## Quick start

Requirements: Python 3.11+ on Windows for the desktop shell. The backend itself runs anywhere Python does.

```powershell
git clone https://github.com/Rafse7en/cyber-code.git
cd cyber-code
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
pythonw launch.pyw
```

The launcher starts the local FastAPI backend on a free loopback port and opens the native pywebview window. No account, no telemetry, no cloud round-trip to open your own project.

To run the backend alone, for development:

```bash
uvicorn backend.server:create_app --factory --host 127.0.0.1 --port 8899
```

## Connect a model

1. **Local:** start Ollama or LM Studio. Cyber-Code probes `127.0.0.1:11434` and `127.0.0.1:1234` and lists the models it finds, with the real loaded context length.
2. **Cloud:** add an OpenAI-compatible, Anthropic, or Gemini API key in Connections & Tools. Keys stay in your local database and are scanned out of prompts before sending.

## Safety model

Every tool call passes the policy guard first. Five permission layers, from organization policy down to the engine runtime, decide what may run, what needs approval, and what is blocked outright. Destructive commands, credential exfiltration, and private data in outbound requests are stopped before execution, and the Safety Rules tab lets you test any command or prompt against the guard before an agent ever tries it.

The backend binds to loopback only, static files are confined to `public/`, subprocesses run without a shell, and API access requires a random per-session token compared in constant time.

## Architecture

```
launch.pyw            Native desktop shell (pywebview) + backend bootstrap
backend/
  server.py           FastAPI app, session-token auth, streaming endpoints
  ai_client.py        OpenAI-compatible / Anthropic / Gemini streaming
  mcp_client.py       MCP client (stdio servers, argument-list spawn, no shell)
  subagents.py        Parallel subagent manager with cancel
  tools.py            Built-in coding tools, git diff/stage, snapshots
  policy.py           Five-tier policy guard + prompt secret scanning
  resources.py        Local model discovery, context detection, system stats
  storage.py          SQLite persistence (chats, memory, settings)
public/               Single-page UI (chat, subagents, MCP, safety, insights)
docs/                 Hero, social preview, mascot, icons, screenshots
tests/                Backend suite (14 tests) + Playwright UI end-to-end
```

## Tests

```bash
pip install pytest httpx
python -m pytest tests/test_backend.py -q
```

The backend suite covers auth, policy decisions, secret scanning, storage, subagents, and local discovery. The Playwright end-to-end test in `tests/test_ui_e2e.py` drives the real UI.

## Status

Cyber-Code v10.5.0 is in active development by CyberSage Technologies. It is used daily on real projects; expect fast iteration. Released under the [MIT License](LICENSE).

<p align="center">
  <img src="docs/mascot.png" alt="The Cyber-Code mascot" width="220">
</p>

<p align="center">
  Built by <a href="https://cybersalazar.com">CyberSage Technologies</a> · Local-first software, measured not marketed.
</p>
