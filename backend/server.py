"""FastAPI local backend server for Cyber-Code native desktop app."""
from __future__ import annotations

import asyncio
import json
import os
import secrets
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse, PlainTextResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles

from .ai_client import list_provider_models, stream_agent_turn, summarize_conversation, test_provider_connection
from .mcp_client import MCPManager
from .plugins import scan_workspace_extensions
from .policy import evaluate_policy, scan_prompt_secrets
from .resources import detect_model_context_limit, discover_local_ai, get_system_resources
from .storage import CyberStore
from .subagents import SUBAGENT_TOOL_SCHEMAS, SubagentManager
from .tools import (
    BUILTIN_TOOL_SCHEMAS,
    execute_builtin_tool,
    get_git_diff,
    list_workspace_files,
    read_workspace_file,
    restore_file_snapshot,
    stage_git_file,
    write_workspace_file,
)

APP_ROOT = Path(__file__).resolve().parent.parent
PUBLIC_DIR = APP_ROOT / "public"


def create_app(store: CyberStore | None = None, session_token: str | None = None) -> FastAPI:
    db = store or CyberStore()
    mcp = MCPManager()
    subagents = SubagentManager(db, mcp)
    token = session_token if session_token is not None else secrets.token_urlsafe(24)
    disable_auth = os.environ.get("CYBER_DISABLE_AUTH") == "1"
    active_cancels: dict[str, asyncio.Event] = {}

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        yield
        await subagents.cancel_all()
        await mcp.disconnect_all()

    app = FastAPI(title="Cyber-Code Engine", docs_url=None, redoc_url=None, lifespan=lifespan)
    app.state.store = db
    app.state.mcp = mcp
    app.state.subagents = subagents
    app.state.session_token = token

    @app.middleware("http")
    async def auth_guard(request: Request, call_next):
        if request.url.path.startswith("/api/") and not disable_auth:
            hdr = request.headers.get("x-cyber-token", "")
            qtok = request.query_params.get("token", "")
            if not secrets.compare_digest(hdr or qtok, token):
                return JSONResponse({"detail": "Unauthorized local session token."}, status_code=401)
        return await call_next(request)

    @app.get("/", response_class=HTMLResponse)
    @app.get("/index.html", response_class=HTMLResponse)
    async def serve_index():
        index_path = PUBLIC_DIR / "index.html"
        if not index_path.is_file():
            raise HTTPException(404, "Frontend index.html missing.")
        html = index_path.read_text(encoding="utf-8")
        injected = f'<meta name="cyber-token" content="{token}">'
        html = html.replace("</head>", f"  {injected}\n</head>", 1)
        return HTMLResponse(html)

    # ---------------- Health, System Resources, Settings ----------------
    @app.get("/api/health")
    async def health():
        settings = db.get_settings()
        return {
            "ok": True,
            "version": "10.5.0",
            "workspace": settings.get("active_workspace"),
            "connected_mcp": sum(1 for s in db.list_mcp_servers() if mcp.get_status(s["id"])["connected"]),
        }

    @app.get("/api/system/resources")
    async def system_resources():
        ws = db.get_settings().get("active_workspace")
        return get_system_resources(ws)

    @app.get("/api/settings")
    async def get_settings():
        return db.get_settings()

    @app.patch("/api/settings")
    async def patch_settings(payload: dict[str, Any]):
        return db.update_settings(payload)

    # ---------------- Secret Redaction Pre-Flight (Novel Feature #2) ----------------
    @app.post("/api/security/scan-prompt")
    async def api_scan_prompt(payload: dict[str, Any]):
        return scan_prompt_secrets(str(payload.get("text", "")))

    # ---------------- Memory & Prompt Shortcuts ----------------
    @app.get("/api/memory")
    async def get_memory(scope: str = "global"):
        return db.get_memory(scope)

    @app.put("/api/memory")
    async def put_memory(payload: dict[str, Any]):
        return db.save_memory(
            payload.get("scope", "global"),
            str(payload.get("content", "")),
            bool(payload.get("enabled", True)),
        )

    @app.get("/api/shortcuts")
    async def get_shortcuts():
        return {"shortcuts": db.list_shortcuts()}

    @app.post("/api/shortcuts")
    async def post_shortcut(payload: dict[str, Any]):
        label = str(payload.get("label", "")).strip()
        prompt = str(payload.get("prompt", "")).strip()
        if not label or not prompt:
            raise HTTPException(400, "Label and prompt are required.")
        return {"shortcut": db.add_shortcut(label, prompt)}

    @app.delete("/api/shortcuts/{shortcut_id}")
    async def del_shortcut(shortcut_id: str):
        return {"ok": db.delete_shortcut(shortcut_id)}

    # ---------------- Backup & Restore All Data ----------------
    @app.get("/api/backup/export")
    async def api_export_backup(include_keys: bool = False):
        return db.export_backup(include_keys=include_keys)

    @app.post("/api/backup/import")
    async def api_import_backup(payload: dict[str, Any]):
        try:
            return db.import_backup(payload)
        except Exception as exc:
            raise HTTPException(400, str(exc)) from exc

    # ---------------- File Rollback Snapshots (Novel Feature #1) ----------------
    @app.get("/api/snapshots")
    async def list_snapshots(workspace: str = ""):
        ws = workspace or db.get_settings().get("active_workspace", str(APP_ROOT))
        return {"snapshots": db.list_file_snapshots(ws)}

    @app.post("/api/snapshots/{snapshot_id}/restore")
    async def api_restore_snapshot(snapshot_id: str):
        try:
            return restore_file_snapshot(db, snapshot_id)
        except Exception as exc:
            raise HTTPException(400, str(exc)) from exc

    # ---------------- Threads & Messages ----------------
    @app.get("/api/threads")
    async def list_threads(q: str = ""):
        return {"threads": db.list_threads(q)}

    @app.post("/api/threads")
    async def create_thread(payload: dict[str, Any]):
        t = db.create_thread(
            title=payload.get("title", "New Chat"),
            workspace=payload.get("workspace"),
            provider_id=payload.get("provider_id"),
            model=payload.get("model"),
            system_prompt=payload.get("system_prompt", ""),
            context_limit=payload.get("context_limit"),
        )
        return {"thread": t}

    @app.patch("/api/threads/{thread_id}")
    async def patch_thread(thread_id: str, payload: dict[str, Any]):
        # Auto-detect real model context window when switching model/provider unless user explicitly sets context_limit
        if ("model" in payload or "provider_id" in payload) and "context_limit" not in payload:
            existing = db.get_thread(thread_id)
            if existing:
                pid = payload.get("provider_id") or existing["provider_id"]
                mdl = payload.get("model") or existing["model"]
                prov = db.get_provider(pid)
                det = await detect_model_context_limit(prov, mdl)
                payload = {**payload, "context_limit": det["context_limit"]}
        t = db.update_thread(thread_id, payload)
        if not t:
            raise HTTPException(404, "Chat not found")
        return {"thread": t}

    @app.delete("/api/threads/{thread_id}")
    async def delete_thread(thread_id: str):
        ok = db.delete_thread(thread_id)
        if not ok:
            raise HTTPException(404, "Chat not found")
        if not db.list_threads():
            db.create_thread("Main Workspace")
        return {"ok": True}

    @app.post("/api/threads/{thread_id}/fork")
    async def fork_thread(thread_id: str, payload: dict[str, Any]):
        t = db.fork_thread(thread_id, payload.get("up_to_message_id"), payload.get("title"))
        if not t:
            raise HTTPException(404, "Chat not found")
        return {"thread": t}

    @app.post("/api/threads/{thread_id}/compact")
    async def compact_thread(thread_id: str):
        t = db.get_thread(thread_id)
        if not t:
            raise HTTPException(404, "Chat not found")
        msgs = db.list_messages(thread_id)
        provider = db.get_provider(t["provider_id"])
        summary = await summarize_conversation(provider, t["model"], msgs)
        if not summary:
            raise HTTPException(400, "No messages to summarize.")
        updated = db.update_thread(
            thread_id, {"compaction_summary": summary, "compaction_through": len(msgs)}
        )
        return {"thread": updated, "summary": summary}

    @app.get("/api/threads/{thread_id}/context")
    async def thread_context_budget(thread_id: str):
        """Context window breakdown & estimated cost (Novel Feature #4)."""
        t = db.get_thread(thread_id)
        if not t:
            raise HTTPException(404, "Chat not found")
        msgs = db.list_messages(thread_id)
        mem = db.get_memory("global")
        sys_toks = max(1, len(t.get("system_prompt", "")) // 4)
        mem_toks = (len(mem["content"]) // 4) if (mem.get("enabled") and mem.get("content")) else 0
        comp_toks = len(t.get("compaction_summary", "")) // 4
        through = int(t.get("compaction_through") or 0)
        active_msgs = [m for i, m in enumerate(msgs) if not m.get("excluded") and (not comp_toks or i >= through)]
        msg_toks = sum(int(m.get("tokens", 0)) for m in active_msgs)
        used = sys_toks + mem_toks + comp_toks + msg_toks
        limit = max(2048, int(t.get("context_limit") or 32768))
        pct = min(100.0, round((used / limit) * 100.0, 1))
        provider = db.get_provider(t["provider_id"])
        is_local = bool(provider and provider.get("is_local"))
        est_cost_usd = 0.0 if is_local else round((used / 1_000_000) * 2.5, 5)
        return {
            "used_tokens": used,
            "context_limit": limit,
            "percent": pct,
            "breakdown": {
                "system": sys_toks,
                "memory": mem_toks,
                "summary": comp_toks,
                "messages": msg_toks,
            },
            "is_local": is_local,
            "est_cost_usd": est_cost_usd,
            "compaction_active": bool(comp_toks),
        }

    @app.get("/api/threads/{thread_id}/messages")
    async def get_messages(thread_id: str):
        t = db.get_thread(thread_id)
        if not t:
            raise HTTPException(404, "Chat not found")
        return {"thread": t, "messages": db.list_messages(thread_id)}

    @app.patch("/api/threads/{thread_id}/messages/{message_id}")
    async def patch_message(thread_id: str, message_id: str, payload: dict[str, Any]):
        m = db.update_message(thread_id, message_id, payload)
        if not m:
            raise HTTPException(404, "Message not found")
        return {"message": m}

    @app.delete("/api/threads/{thread_id}/messages/{message_id}")
    async def del_message(thread_id: str, message_id: str):
        ok = db.delete_message(thread_id, message_id)
        if not ok:
            raise HTTPException(404, "Message not found")
        return {"ok": True}

    @app.post("/api/threads/{thread_id}/clear")
    async def clear_messages(thread_id: str):
        removed = db.clear_thread_messages(thread_id)
        return {"ok": True, "removed": removed}

    @app.post("/api/threads/{thread_id}/undo-clear")
    async def undo_clear(thread_id: str):
        msgs = db.undo_clear_thread_messages(thread_id)
        return {"ok": True, "messages": msgs}

    @app.get("/api/threads/{thread_id}/export")
    async def export_thread(thread_id: str, fmt: str = "md"):
        t = db.get_thread(thread_id)
        if not t:
            raise HTTPException(404, "Chat not found")
        msgs = db.list_messages(thread_id)
        if fmt == "json":
            return JSONResponse({"thread": t, "messages": msgs})
        lines = [f"# {t['title']}", "", f"- Project Folder: `{t['workspace']}`", f"- Model: `{t['model']}`", ""]
        for m in msgs:
            lines.append(f"## {m['role'].upper()} ({m['created_at']})")
            lines.append("")
            if m.get("thinking"):
                lines.append("<details><summary>Thinking</summary>\n\n" + m["thinking"] + "\n\n</details>\n")
            lines.append(m["content"])
            lines.append("")
        return PlainTextResponse("\n".join(lines), media_type="text/markdown")

    @app.post("/api/threads/{thread_id}/abort")
    async def abort_chat(thread_id: str):
        ev = active_cancels.get(thread_id)
        if ev:
            ev.set()
            return {"ok": True, "aborted": True}
        return {"ok": True, "aborted": False}

    @app.post("/api/threads/{thread_id}/chat")
    async def chat_stream(thread_id: str, payload: dict[str, Any]):
        thread = db.get_thread(thread_id)
        if not thread:
            raise HTTPException(404, "Chat not found")
        prompt = str(payload.get("content", "")).strip()
        attachments = payload.get("attachments") if isinstance(payload.get("attachments"), list) else []
        regenerate = bool(payload.get("regenerate", False))
        if not prompt and not attachments and not regenerate:
            raise HTTPException(400, "Message content is required.")

        user_msg = None
        if not regenerate:
            if thread["title"] in ("New Chat", "New Thread") and thread["message_count"] == 0:
                db.update_thread(thread_id, {"title": (prompt or "Image Chat")[:42]})
            user_msg = db.add_message(thread_id, "user", prompt or "(Attached image)", attachments=attachments)

        settings = db.get_settings()
        provider_id = payload.get("provider_id") or thread["provider_id"]
        model = payload.get("model") or thread["model"]
        workspace = payload.get("workspace") or thread["workspace"] or settings.get("active_workspace")
        tier = settings.get("caller_tier", "user")
        hipaa = bool(settings.get("hipaa_enabled", False))
        provider = db.get_provider(provider_id)
        mem = db.get_memory("global")
        memory_text = mem["content"] if (mem.get("enabled") and mem.get("content")) else ""

        prev_cancel = active_cancels.get(thread_id)
        if prev_cancel:
            prev_cancel.set()
        cancel_ev = asyncio.Event()
        active_cancels[thread_id] = cancel_ev

        all_msgs = db.list_messages(thread_id)
        through = int(thread.get("compaction_through") or 0)
        comp_sum = thread.get("compaction_summary") or ""
        history = all_msgs[through:] if comp_sum else all_msgs

        async def event_gen():
            acc_text = ""
            acc_thinking = ""
            tool_log: list[dict[str, Any]] = []
            mode = "live"
            is_deny = False
            speed_meta: dict[str, Any] = {}
            try:
                if user_msg:
                    yield f"data: {json.dumps({'type': 'user_saved', 'message': user_msg})}\n\n"
                async for ev in stream_agent_turn(
                    provider=provider,
                    model=model,
                    system_prompt=thread["system_prompt"],
                    history=history,
                    workspace=workspace,
                    mcp_manager=mcp,
                    tier=tier,
                    hipaa_enabled=hipaa,
                    cancel_event=cancel_ev,
                    store=db,
                    memory_text=memory_text,
                    compaction_summary=comp_sum,
                    subagent_manager=subagents,
                    parent_thread_id=thread_id,
                    allow_subagents=True,
                ):
                    if ev["type"] == "token":
                        acc_text += ev["text"]
                    elif ev["type"] == "thinking_token":
                        acc_thinking += ev["text"]
                    elif ev["type"] in ("tool_start", "tool_result"):
                        tool_log.append(ev)
                    elif ev["type"] == "policy_deny":
                        is_deny = True
                        tool_log.append(ev)
                    elif ev["type"] == "done":
                        mode = ev.get("mode", "live")
                        speed_meta = {"elapsed_s": ev.get("elapsed_s", 0), "tok_per_s": ev.get("tok_per_s", 0)}
                    elif ev["type"] == "error":
                        acc_text = ev["message"]
                        mode = "error"
                    elif ev["type"] == "aborted":
                        if not acc_text:
                            acc_text = "[Stopped by user]"
                        mode = "aborted"
                    yield f"data: {json.dumps(ev)}\n\n"

                if acc_text or acc_thinking or tool_log:
                    saved = db.add_message(
                        thread_id,
                        "assistant",
                        acc_text or "(Completed)",
                        thinking=acc_thinking.strip(),
                        tool_calls=tool_log,
                        meta={"mode": mode, "model": model, "provider": provider["name"] if provider else "none", **speed_meta},
                        is_deny=is_deny,
                    )
                    yield f"data: {json.dumps({'type': 'assistant_saved', 'message': saved})}\n\n"
            finally:
                if active_cancels.get(thread_id) is cancel_ev:
                    active_cancels.pop(thread_id, None)

        return StreamingResponse(event_gen(), media_type="text/event-stream")

    # ---------------- Providers + Local AI Auto-Discovery (Novel Feature #5) ----------------
    @app.get("/api/providers")
    async def list_providers():
        return {"providers": db.list_providers(mask_keys=True)}

    @app.get("/api/providers/discover")
    async def api_discover_local():
        discovered = await discover_local_ai()
        return {"discovered": discovered}

    @app.post("/api/providers")
    async def create_provider(payload: dict[str, Any]):
        return {"provider": db.upsert_provider(payload)}

    @app.patch("/api/providers/{provider_id}")
    async def update_provider(provider_id: str, payload: dict[str, Any]):
        payload["id"] = provider_id
        return {"provider": db.upsert_provider(payload)}

    @app.delete("/api/providers/{provider_id}")
    async def delete_provider(provider_id: str):
        return {"ok": db.delete_provider(provider_id)}

    @app.post("/api/providers/{provider_id}/test")
    async def test_provider(provider_id: str):
        p = db.get_provider(provider_id)
        if not p:
            raise HTTPException(404, "Provider not found")
        return await test_provider_connection(p)

    @app.get("/api/providers/{provider_id}/models")
    async def provider_models(provider_id: str):
        p = db.get_provider(provider_id)
        if not p:
            raise HTTPException(404, "Provider not found")
        try:
            models = await list_provider_models(p)
            return {"ok": True, "models": models}
        except Exception as exc:
            return {"ok": False, "models": [p["default_model"]], "error": str(exc)}

    @app.get("/api/providers/{provider_id}/context-limit")
    async def provider_context_limit(provider_id: str, model: str = ""):
        p = db.get_provider(provider_id)
        if not p:
            raise HTTPException(404, "Provider not found")
        return await detect_model_context_limit(p, model or p["default_model"])

    # ---------------- Subagents (Parallel Autonomous Workers) ----------------
    @app.get("/api/subagents")
    async def list_subagents(thread_id: str = ""):
        return {"subagents": db.list_subagents(thread_id)}

    @app.post("/api/subagents")
    async def spawn_subagent_api(payload: dict[str, Any]):
        settings = db.get_settings()
        tid = str(payload.get("thread_id") or "")
        thread = db.get_thread(tid) if tid else None
        role = str(payload.get("role") or "Specialist").strip()
        task_prompt = str(payload.get("task") or "").strip()
        if not task_prompt:
            raise HTTPException(400, "Subagent task is required.")
        pid = payload.get("provider_id") or (thread["provider_id"] if thread else settings.get("active_provider_id", "ollama-local"))
        mdl = payload.get("model") or (thread["model"] if thread else settings.get("active_model", "llama3.2"))
        ws = payload.get("workspace") or (thread["workspace"] if thread else settings.get("active_workspace", str(APP_ROOT)))
        rec = subagents.spawn_background(
            parent_thread_id=tid,
            role=role,
            task_prompt=task_prompt,
            workspace=ws,
            provider_id=pid,
            model=mdl,
            tier=settings.get("caller_tier", "user"),
            hipaa_enabled=bool(settings.get("hipaa_enabled", False)),
        )
        return {"subagent": rec}

    @app.post("/api/subagents/{subagent_id}/cancel")
    async def cancel_subagent_api(subagent_id: str):
        cancelled = subagents.cancel(subagent_id)
        return {"ok": True, "cancelled": cancelled}

    @app.delete("/api/subagents/{subagent_id}")
    async def delete_subagent_api(subagent_id: str):
        subagents.cancel(subagent_id)
        return {"ok": db.delete_subagent(subagent_id)}

    # ---------------- MCP Servers ----------------
    @app.get("/api/mcp/servers")
    async def list_mcp():
        servers = [{**s, "runtime": mcp.get_status(s["id"])} for s in db.list_mcp_servers()]
        return {"servers": servers}

    @app.post("/api/mcp/servers")
    async def create_mcp(payload: dict[str, Any]):
        s = db.upsert_mcp_server(payload)
        return {"server": {**s, "runtime": mcp.get_status(s["id"])}}

    @app.delete("/api/mcp/servers/{server_id}")
    async def delete_mcp(server_id: str):
        await mcp.disconnect(server_id)
        return {"ok": db.delete_mcp_server(server_id)}

    @app.post("/api/mcp/servers/{server_id}/connect")
    async def connect_mcp(server_id: str):
        s = db.get_mcp_server(server_id)
        if not s:
            raise HTTPException(404, "Connection not found")
        try:
            info = await mcp.connect(s)
            return {"ok": True, **info}
        except Exception as exc:
            return JSONResponse({"ok": False, "error": str(exc)}, status_code=400)

    @app.post("/api/mcp/servers/{server_id}/disconnect")
    async def disconnect_mcp(server_id: str):
        await mcp.disconnect(server_id)
        return {"ok": True}

    @app.post("/api/mcp/servers/{server_id}/call")
    async def call_mcp(server_id: str, payload: dict[str, Any]):
        settings = db.get_settings()
        return await mcp.call_tool(
            server_id,
            payload.get("tool", ""),
            payload.get("arguments") or {},
            tier=settings.get("caller_tier", "user"),
            hipaa_enabled=bool(settings.get("hipaa_enabled", False)),
        )

    # ---------------- Workspace, Git Diff, Tools, Plugins, Policy ----------------
    @app.get("/api/workspace/files")
    async def workspace_files(workspace: str = ""):
        ws = workspace or db.get_settings().get("active_workspace", str(APP_ROOT))
        return {"workspace": ws, "files": list_workspace_files(ws)}

    @app.get("/api/workspace/file")
    async def workspace_read(path: str, workspace: str = ""):
        ws = workspace or db.get_settings().get("active_workspace", str(APP_ROOT))
        try:
            return read_workspace_file(ws, path)
        except Exception as exc:
            raise HTTPException(400, str(exc)) from exc

    @app.post("/api/workspace/file")
    async def workspace_write(payload: dict[str, Any]):
        ws = payload.get("workspace") or db.get_settings().get("active_workspace", str(APP_ROOT))
        try:
            return write_workspace_file(ws, payload["path"], payload["content"], store=db, reason="user_save_code")
        except Exception as exc:
            raise HTTPException(400, str(exc)) from exc

    @app.get("/api/workspace/diff")
    async def workspace_diff(workspace: str = ""):
        ws = workspace or db.get_settings().get("active_workspace", str(APP_ROOT))
        return get_git_diff(ws)

    @app.post("/api/workspace/diff/stage")
    async def workspace_stage(payload: dict[str, Any]):
        ws = payload.get("workspace") or db.get_settings().get("active_workspace", str(APP_ROOT))
        try:
            return stage_git_file(ws, payload["path"])
        except Exception as exc:
            raise HTTPException(400, str(exc)) from exc

    @app.get("/api/tools")
    async def list_tools():
        return {"builtin": BUILTIN_TOOL_SCHEMAS + SUBAGENT_TOOL_SCHEMAS, "mcp": mcp.list_all_tool_schemas()}

    @app.post("/api/tools/run")
    async def run_tool(payload: dict[str, Any]):
        settings = db.get_settings()
        ws = payload.get("workspace") or settings.get("active_workspace", str(APP_ROOT))
        return await execute_builtin_tool(
            payload.get("name", ""),
            payload.get("arguments") or {},
            ws,
            tier=settings.get("caller_tier", "user"),
            hipaa_enabled=bool(settings.get("hipaa_enabled", False)),
            store=db,
        )

    @app.get("/api/plugins")
    async def list_plugins(workspace: str = ""):
        ws = workspace or db.get_settings().get("active_workspace", str(APP_ROOT))
        return scan_workspace_extensions(ws)

    @app.post("/api/policy/evaluate")
    async def policy_eval(payload: dict[str, Any]):
        return evaluate_policy(
            event=payload.get("event", "tool.check"),
            tool=payload.get("tool", "run_command"),
            payload=payload.get("payload", ""),
            tier=payload.get("tier", "user"),
            hipaa_enabled=bool(payload.get("hipaa_enabled", False)),
        )

    if PUBLIC_DIR.is_dir():
        app.mount("/", StaticFiles(directory=str(PUBLIC_DIR), html=False), name="public")

    return app
