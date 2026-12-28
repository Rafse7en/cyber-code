"""SQLite persistence for chats, messages, providers, MCP servers, memory, shortcuts, and file rollback snapshots."""
from __future__ import annotations

import hashlib
import json
import os
import sqlite3
import threading
import time
import uuid
from pathlib import Path
from typing import Any

DEFAULT_DB_PATH = Path(__file__).resolve().parent.parent / "data" / "cyber_code.db"


def _now_iso() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


class CyberStore:
    def __init__(self, db_path: Path | str = DEFAULT_DB_PATH) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._undo_cache: dict[str, list[dict[str, Any]]] = {}
        self._init_db()
        self._migrate_schema()
        self._seed_defaults()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path), timeout=10.0, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode = WAL")
        conn.execute("PRAGMA busy_timeout = 5000")
        conn.execute("PRAGMA foreign_keys = ON")
        return conn

    def _init_db(self) -> None:
        with self._lock, self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS settings (
                    key TEXT PRIMARY KEY,
                    value_json TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS providers (
                    id TEXT PRIMARY KEY,
                    name TEXT NOT NULL,
                    kind TEXT NOT NULL,
                    base_url TEXT NOT NULL,
                    api_key TEXT NOT NULL DEFAULT '',
                    default_model TEXT NOT NULL,
                    is_local INTEGER NOT NULL DEFAULT 0,
                    enabled INTEGER NOT NULL DEFAULT 1,
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS mcp_servers (
                    id TEXT PRIMARY KEY,
                    name TEXT NOT NULL,
                    transport TEXT NOT NULL,
                    command TEXT NOT NULL DEFAULT '',
                    args_json TEXT NOT NULL DEFAULT '[]',
                    env_json TEXT NOT NULL DEFAULT '{}',
                    url TEXT NOT NULL DEFAULT '',
                    headers_json TEXT NOT NULL DEFAULT '{}',
                    enabled INTEGER NOT NULL DEFAULT 1,
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS threads (
                    id TEXT PRIMARY KEY,
                    title TEXT NOT NULL,
                    workspace TEXT NOT NULL,
                    provider_id TEXT NOT NULL DEFAULT 'ollama-local',
                    model TEXT NOT NULL DEFAULT 'llama3.2',
                    system_prompt TEXT NOT NULL DEFAULT '',
                    pinned INTEGER NOT NULL DEFAULT 0,
                    context_limit INTEGER NOT NULL DEFAULT 32768,
                    compaction_summary TEXT NOT NULL DEFAULT '',
                    compaction_through INTEGER NOT NULL DEFAULT 0,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS messages (
                    id TEXT PRIMARY KEY,
                    thread_id TEXT NOT NULL REFERENCES threads(id) ON DELETE CASCADE,
                    role TEXT NOT NULL,
                    content TEXT NOT NULL,
                    thinking TEXT NOT NULL DEFAULT '',
                    tool_calls_json TEXT NOT NULL DEFAULT '[]',
                    meta_json TEXT NOT NULL DEFAULT '{}',
                    is_deny INTEGER NOT NULL DEFAULT 0,
                    excluded INTEGER NOT NULL DEFAULT 0,
                    tokens INTEGER NOT NULL DEFAULT 0,
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS memory_notes (
                    scope TEXT PRIMARY KEY,
                    enabled INTEGER NOT NULL DEFAULT 1,
                    content TEXT NOT NULL DEFAULT '',
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS prompt_shortcuts (
                    id TEXT PRIMARY KEY,
                    label TEXT NOT NULL,
                    prompt TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS file_snapshots (
                    id TEXT PRIMARY KEY,
                    workspace TEXT NOT NULL,
                    rel_path TEXT NOT NULL,
                    existed INTEGER NOT NULL DEFAULT 1,
                    sha256 TEXT NOT NULL,
                    content TEXT NOT NULL,
                    reason TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS subagents (
                    id TEXT PRIMARY KEY,
                    parent_thread_id TEXT NOT NULL DEFAULT '',
                    role TEXT NOT NULL,
                    task TEXT NOT NULL,
                    workspace TEXT NOT NULL,
                    provider_id TEXT NOT NULL,
                    model TEXT NOT NULL,
                    status TEXT NOT NULL DEFAULT 'running',
                    thinking TEXT NOT NULL DEFAULT '',
                    output TEXT NOT NULL DEFAULT '',
                    tool_calls_json TEXT NOT NULL DEFAULT '[]',
                    elapsed_s REAL NOT NULL DEFAULT 0.0,
                    tok_per_s REAL NOT NULL DEFAULT 0.0,
                    created_at TEXT NOT NULL,
                    finished_at TEXT NOT NULL DEFAULT ''
                );

                CREATE INDEX IF NOT EXISTS idx_messages_thread
                ON messages(thread_id, created_at);

                CREATE INDEX IF NOT EXISTS idx_subagents_thread
                ON subagents(parent_thread_id, created_at DESC);

                CREATE INDEX IF NOT EXISTS idx_snapshots_ws
                ON file_snapshots(workspace, created_at DESC);
                """
            )

    def _migrate_schema(self) -> None:
        """Safely add new columns to existing DBs created by earlier versions."""
        with self._lock, self._connect() as conn:
            tcols = {r["name"] for r in conn.execute("PRAGMA table_info(threads)").fetchall()}
            if "context_limit" not in tcols:
                conn.execute("ALTER TABLE threads ADD COLUMN context_limit INTEGER NOT NULL DEFAULT 32768")
            if "compaction_summary" not in tcols:
                conn.execute("ALTER TABLE threads ADD COLUMN compaction_summary TEXT NOT NULL DEFAULT ''")
            if "compaction_through" not in tcols:
                conn.execute("ALTER TABLE threads ADD COLUMN compaction_through INTEGER NOT NULL DEFAULT 0")

            mcols = {r["name"] for r in conn.execute("PRAGMA table_info(messages)").fetchall()}
            if "thinking" not in mcols:
                conn.execute("ALTER TABLE messages ADD COLUMN thinking TEXT NOT NULL DEFAULT ''")
            if "excluded" not in mcols:
                conn.execute("ALTER TABLE messages ADD COLUMN excluded INTEGER NOT NULL DEFAULT 0")
            if "attachments_json" not in mcols:
                conn.execute("ALTER TABLE messages ADD COLUMN attachments_json TEXT NOT NULL DEFAULT '[]'")

    def _seed_defaults(self) -> None:
        now = _now_iso()
        default_workspace = str(Path(__file__).resolve().parent.parent)
        default_settings = {
            "active_workspace": default_workspace,
            "hipaa_enabled": False,
            "caller_tier": "user",
            "auto_approve_safe_tools": True,
            "theme": "dark",
            "active_provider_id": "ollama-local",
            "active_model": "llama3.2",
            "context_limit": 128000,
            "secret_shield_enabled": True,
        }
        with self._lock, self._connect() as conn:
            for k, v in default_settings.items():
                conn.execute(
                    "INSERT OR IGNORE INTO settings(key, value_json) VALUES (?, ?)",
                    (k, json.dumps(v)),
                )

            if conn.execute("SELECT COUNT(*) FROM providers").fetchone()[0] == 0:
                presets = [
                    ("ollama-local", "Ollama (Local)", "ollama", "http://127.0.0.1:11434/v1", "", "llama3.2", 1, 1),
                    ("lmstudio-local", "LM Studio (Local)", "lmstudio", "http://127.0.0.1:1234/v1", "lm-studio", "local-model", 1, 1),
                    ("openai", "OpenAI API", "openai", "https://api.openai.com/v1", os.environ.get("OPENAI_API_KEY", ""), "gpt-4.1-mini", 0, 1),
                    ("anthropic", "Anthropic Claude", "anthropic", "https://api.anthropic.com", os.environ.get("ANTHROPIC_API_KEY", ""), "claude-sonnet-4-20250514", 0, 1),
                    ("gemini", "Google Gemini", "gemini", "https://generativelanguage.googleapis.com", os.environ.get("GEMINI_API_KEY", ""), "gemini-2.5-flash", 0, 1),
                    ("openrouter", "OpenRouter", "openrouter", "https://openrouter.ai/api/v1", os.environ.get("OPENROUTER_API_KEY", ""), "anthropic/claude-3.5-sonnet", 0, 1),
                ]
                for row in presets:
                    conn.execute(
                        """
                        INSERT INTO providers(id, name, kind, base_url, api_key, default_model, is_local, enabled, created_at)
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (*row, now),
                    )

            if conn.execute("SELECT COUNT(*) FROM prompt_shortcuts").fetchone()[0] == 0:
                for label, prompt in [
                    ("Explain Code", "Explain how this code works in clear, plain English and highlight any subtle bugs."),
                    ("Review Changes", "Review my current file changes and suggest concrete improvements."),
                    ("Write Tests", "Write concise, high-value automated tests for the current changes."),
                ]:
                    conn.execute(
                        "INSERT INTO prompt_shortcuts(id, label, prompt, created_at) VALUES (?, ?, ?, ?)",
                        ("sc-" + uuid.uuid4().hex[:8], label, prompt, now),
                    )

            if conn.execute("SELECT COUNT(*) FROM threads").fetchone()[0] == 0:
                tid = "thread-" + uuid.uuid4().hex[:8]
                conn.execute(
                    """
                    INSERT INTO threads(id, title, workspace, provider_id, model, system_prompt, pinned, context_limit, created_at, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?, 1, 32768, ?, ?)
                    """,
                    (
                        tid,
                        "Main Workspace",
                        default_workspace,
                        "ollama-local",
                        "llama3.2",
                        "You are Cyber-Code, a clear, helpful local-first AI coding assistant with workspace tools and MCP support.",
                        now,
                        now,
                    ),
                )

    # ---------------- Settings ----------------
    def get_settings(self) -> dict[str, Any]:
        with self._lock, self._connect() as conn:
            rows = conn.execute("SELECT key, value_json FROM settings").fetchall()
            return {r["key"]: json.loads(r["value_json"]) for r in rows}

    def update_settings(self, patch: dict[str, Any]) -> dict[str, Any]:
        with self._lock, self._connect() as conn:
            for k, v in patch.items():
                conn.execute(
                    "INSERT INTO settings(key, value_json) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value_json=excluded.value_json",
                    (k, json.dumps(v)),
                )
        return self.get_settings()

    # ---------------- Memory & Prompt Shortcuts ----------------
    def get_memory(self, scope: str = "global") -> dict[str, Any]:
        with self._lock, self._connect() as conn:
            row = conn.execute("SELECT * FROM memory_notes WHERE scope = ?", (scope,)).fetchone()
            if not row:
                return {"scope": scope, "enabled": True, "content": "", "updated_at": ""}
            d = dict(row)
            d["enabled"] = bool(d["enabled"])
            return d

    def save_memory(self, scope: str, content: str, enabled: bool = True) -> dict[str, Any]:
        now = _now_iso()
        with self._lock, self._connect() as conn:
            conn.execute(
                """
                INSERT INTO memory_notes(scope, enabled, content, updated_at) VALUES (?, ?, ?, ?)
                ON CONFLICT(scope) DO UPDATE SET enabled=excluded.enabled, content=excluded.content, updated_at=excluded.updated_at
                """,
                (scope, 1 if enabled else 0, content, now),
            )
        return self.get_memory(scope)

    def list_shortcuts(self) -> list[dict[str, Any]]:
        with self._lock, self._connect() as conn:
            return [dict(r) for r in conn.execute("SELECT * FROM prompt_shortcuts ORDER BY created_at ASC").fetchall()]

    def add_shortcut(self, label: str, prompt: str) -> dict[str, Any]:
        sid = "sc-" + uuid.uuid4().hex[:8]
        now = _now_iso()
        with self._lock, self._connect() as conn:
            conn.execute(
                "INSERT INTO prompt_shortcuts(id, label, prompt, created_at) VALUES (?, ?, ?, ?)",
                (sid, label.strip(), prompt.strip(), now),
            )
        return {"id": sid, "label": label.strip(), "prompt": prompt.strip(), "created_at": now}

    def delete_shortcut(self, shortcut_id: str) -> bool:
        with self._lock, self._connect() as conn:
            return conn.execute("DELETE FROM prompt_shortcuts WHERE id = ?", (shortcut_id,)).rowcount > 0

    # ---------------- Pre-Write File Rollback Snapshots (Novel Feature #1) ----------------
    def record_file_snapshot(self, workspace: str, rel_path: str, target_path: Path, reason: str = "") -> dict[str, Any]:
        existed = target_path.is_file()
        content = target_path.read_text(encoding="utf-8", errors="replace") if existed else ""
        sha = hashlib.sha256(content.encode("utf-8")).hexdigest()[:16]
        sid = "snap-" + uuid.uuid4().hex[:8]
        now = _now_iso()
        with self._lock, self._connect() as conn:
            conn.execute(
                """
                INSERT INTO file_snapshots(id, workspace, rel_path, existed, sha256, content, reason, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (sid, str(Path(workspace).resolve()), rel_path, 1 if existed else 0, sha, content, reason, now),
            )
            # Keep last 60 snapshots per workspace
            conn.execute(
                """
                DELETE FROM file_snapshots WHERE id IN (
                    SELECT id FROM file_snapshots WHERE workspace = ? ORDER BY created_at DESC, rowid DESC LIMIT -1 OFFSET 60
                )
                """,
                (str(Path(workspace).resolve()),),
            )
        return {"id": sid, "rel_path": rel_path, "existed": existed, "sha256": sha, "reason": reason, "created_at": now}

    def list_file_snapshots(self, workspace: str, limit: int = 30) -> list[dict[str, Any]]:
        ws = str(Path(workspace).resolve())
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                """
                SELECT id, workspace, rel_path, existed, sha256, reason, created_at, LENGTH(content) AS size
                FROM file_snapshots WHERE workspace = ? ORDER BY created_at DESC, rowid DESC LIMIT ?
                """,
                (ws, limit),
            ).fetchall()
            out = []
            for r in rows:
                d = dict(r)
                d["existed"] = bool(d["existed"])
                out.append(d)
            return out

    def get_file_snapshot(self, snapshot_id: str) -> dict[str, Any] | None:
        with self._lock, self._connect() as conn:
            r = conn.execute("SELECT * FROM file_snapshots WHERE id = ?", (snapshot_id,)).fetchone()
            if not r:
                return None
            d = dict(r)
            d["existed"] = bool(d["existed"])
            return d

    # ---------------- Providers ----------------
    def list_providers(self, mask_keys: bool = True) -> list[dict[str, Any]]:
        with self._lock, self._connect() as conn:
            rows = conn.execute("SELECT * FROM providers ORDER BY is_local DESC, name ASC").fetchall()
            out = []
            for r in rows:
                d = dict(r)
                d["is_local"] = bool(d["is_local"])
                d["enabled"] = bool(d["enabled"])
                d["has_key"] = bool(d["api_key"])
                if mask_keys and d["api_key"]:
                    key = d["api_key"]
                    d["api_key_preview"] = f"{key[:4]}...{key[-4:]}" if len(key) > 10 else "configured"
                    d["api_key"] = ""
                else:
                    d["api_key_preview"] = ""
                out.append(d)
            return out

    def get_provider(self, provider_id: str) -> dict[str, Any] | None:
        with self._lock, self._connect() as conn:
            r = conn.execute("SELECT * FROM providers WHERE id = ?", (provider_id,)).fetchone()
            if not r:
                return None
            d = dict(r)
            d["is_local"] = bool(d["is_local"])
            d["enabled"] = bool(d["enabled"])
            return d

    def upsert_provider(self, payload: dict[str, Any]) -> dict[str, Any]:
        pid = payload.get("id") or ("prov-" + uuid.uuid4().hex[:8])
        existing = self.get_provider(pid)
        api_key = payload.get("api_key")
        if api_key is None or api_key == "":
            api_key = existing["api_key"] if existing and not payload.get("clear_key") else ""
        now = existing["created_at"] if existing else _now_iso()
        with self._lock, self._connect() as conn:
            conn.execute(
                """
                INSERT INTO providers(id, name, kind, base_url, api_key, default_model, is_local, enabled, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    name=excluded.name,
                    kind=excluded.kind,
                    base_url=excluded.base_url,
                    api_key=excluded.api_key,
                    default_model=excluded.default_model,
                    is_local=excluded.is_local,
                    enabled=excluded.enabled
                """,
                (
                    pid,
                    payload.get("name", pid),
                    payload.get("kind", "custom"),
                    payload.get("base_url", "http://127.0.0.1:11434/v1").rstrip("/"),
                    api_key,
                    payload.get("default_model", "gpt-4.1-mini"),
                    1 if payload.get("is_local") else 0,
                    1 if payload.get("enabled", True) else 0,
                    now,
                ),
            )
        return next(p for p in self.list_providers(mask_keys=True) if p["id"] == pid)

    def delete_provider(self, provider_id: str) -> bool:
        with self._lock, self._connect() as conn:
            return conn.execute("DELETE FROM providers WHERE id = ?", (provider_id,)).rowcount > 0

    # ---------------- MCP Servers ----------------
    def list_mcp_servers(self) -> list[dict[str, Any]]:
        with self._lock, self._connect() as conn:
            rows = conn.execute("SELECT * FROM mcp_servers ORDER BY name ASC").fetchall()
            out = []
            for r in rows:
                d = dict(r)
                d["args"] = json.loads(d.pop("args_json", "[]"))
                d["env"] = json.loads(d.pop("env_json", "{}"))
                d["headers"] = json.loads(d.pop("headers_json", "{}"))
                d["enabled"] = bool(d["enabled"])
                out.append(d)
            return out

    def get_mcp_server(self, server_id: str) -> dict[str, Any] | None:
        for s in self.list_mcp_servers():
            if s["id"] == server_id:
                return s
        return None

    def upsert_mcp_server(self, payload: dict[str, Any]) -> dict[str, Any]:
        sid = payload.get("id") or ("mcp-" + uuid.uuid4().hex[:8])
        existing = self.get_mcp_server(sid)
        now = existing["created_at"] if existing else _now_iso()
        with self._lock, self._connect() as conn:
            conn.execute(
                """
                INSERT INTO mcp_servers(id, name, transport, command, args_json, env_json, url, headers_json, enabled, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    name=excluded.name,
                    transport=excluded.transport,
                    command=excluded.command,
                    args_json=excluded.args_json,
                    env_json=excluded.env_json,
                    url=excluded.url,
                    headers_json=excluded.headers_json,
                    enabled=excluded.enabled
                """,
                (
                    sid,
                    payload.get("name", sid),
                    payload.get("transport", "stdio"),
                    payload.get("command", ""),
                    json.dumps(payload.get("args", [])),
                    json.dumps(payload.get("env", {})),
                    payload.get("url", ""),
                    json.dumps(payload.get("headers", {})),
                    1 if payload.get("enabled", True) else 0,
                    now,
                ),
            )
        return self.get_mcp_server(sid)  # type: ignore[return-value]

    def delete_mcp_server(self, server_id: str) -> bool:
        with self._lock, self._connect() as conn:
            return conn.execute("DELETE FROM mcp_servers WHERE id = ?", (server_id,)).rowcount > 0

    # ---------------- Threads & Messages ----------------
    def list_threads(self, query: str = "") -> list[dict[str, Any]]:
        with self._lock, self._connect() as conn:
            if query.strip():
                like = f"%{query.strip()}%"
                rows = conn.execute(
                    """
                    SELECT t.*,
                           (SELECT COUNT(*) FROM messages m WHERE m.thread_id = t.id) AS message_count,
                           (SELECT COALESCE(SUM(tokens), 0) FROM messages m WHERE m.thread_id = t.id AND m.excluded = 0) AS total_tokens
                    FROM threads t
                    WHERE t.title LIKE ? OR EXISTS (
                        SELECT 1 FROM messages m WHERE m.thread_id = t.id AND m.content LIKE ?
                    )
                    ORDER BY t.pinned DESC, t.updated_at DESC
                    """,
                    (like, like),
                ).fetchall()
            else:
                rows = conn.execute(
                    """
                    SELECT t.*,
                           (SELECT COUNT(*) FROM messages m WHERE m.thread_id = t.id) AS message_count,
                           (SELECT COALESCE(SUM(tokens), 0) FROM messages m WHERE m.thread_id = t.id AND m.excluded = 0) AS total_tokens
                    FROM threads t
                    ORDER BY t.pinned DESC, t.updated_at DESC
                    """
                ).fetchall()
            out = []
            for r in rows:
                d = dict(r)
                d["pinned"] = bool(d["pinned"])
                out.append(d)
            return out

    def get_thread(self, thread_id: str) -> dict[str, Any] | None:
        with self._lock, self._connect() as conn:
            r = conn.execute(
                """
                SELECT t.*,
                       (SELECT COUNT(*) FROM messages m WHERE m.thread_id = t.id) AS message_count,
                       (SELECT COALESCE(SUM(tokens), 0) FROM messages m WHERE m.thread_id = t.id AND m.excluded = 0) AS total_tokens
                FROM threads t WHERE t.id = ?
                """,
                (thread_id,),
            ).fetchone()
            if not r:
                return None
            d = dict(r)
            d["pinned"] = bool(d["pinned"])
            return d

    def create_thread(
        self,
        title: str = "New Chat",
        workspace: str | None = None,
        provider_id: str | None = None,
        model: str | None = None,
        system_prompt: str = "",
        context_limit: int | None = None,
    ) -> dict[str, Any]:
        settings = self.get_settings()
        tid = "thread-" + uuid.uuid4().hex[:8]
        now = _now_iso()
        ws = workspace or settings.get("active_workspace") or str(Path(__file__).resolve().parent.parent)
        pid = provider_id or settings.get("active_provider_id") or "ollama-local"
        mdl = model or settings.get("active_model") or "llama3.2"
        clim = int(context_limit or settings.get("context_limit") or 32768)
        sys_p = system_prompt or "You are Cyber-Code, a clear, helpful local-first AI coding assistant with workspace tools and MCP support."
        with self._lock, self._connect() as conn:
            conn.execute(
                """
                INSERT INTO threads(id, title, workspace, provider_id, model, system_prompt, pinned, context_limit, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, 0, ?, ?, ?)
                """,
                (tid, title.strip() or "New Chat", ws, pid, mdl, sys_p, clim, now, now),
            )
        return self.get_thread(tid)  # type: ignore[return-value]

    def update_thread(self, thread_id: str, patch: dict[str, Any]) -> dict[str, Any] | None:
        allowed = {"title", "workspace", "provider_id", "model", "system_prompt", "pinned", "context_limit", "compaction_summary", "compaction_through"}
        updates = {k: v for k, v in patch.items() if k in allowed}
        if not updates:
            return self.get_thread(thread_id)
        if "pinned" in updates:
            updates["pinned"] = 1 if updates["pinned"] else 0
        updates["updated_at"] = _now_iso()
        cols = ", ".join(f"{k} = ?" for k in updates)
        vals = list(updates.values()) + [thread_id]
        with self._lock, self._connect() as conn:
            conn.execute(f"UPDATE threads SET {cols} WHERE id = ?", vals)
        return self.get_thread(thread_id)

    def delete_thread(self, thread_id: str) -> bool:
        with self._lock, self._connect() as conn:
            return conn.execute("DELETE FROM threads WHERE id = ?", (thread_id,)).rowcount > 0

    def fork_thread(self, thread_id: str, up_to_message_id: str | None = None, new_title: str | None = None) -> dict[str, Any] | None:
        src = self.get_thread(thread_id)
        if not src:
            return None
        msgs = self.list_messages(thread_id)
        if up_to_message_id:
            cut = []
            for m in msgs:
                cut.append(m)
                if m["id"] == up_to_message_id:
                    break
            msgs = cut
        forked = self.create_thread(
            title=new_title or f"{src['title']} (Branch)",
            workspace=src["workspace"],
            provider_id=src["provider_id"],
            model=src["model"],
            system_prompt=src["system_prompt"],
            context_limit=src["context_limit"],
        )
        for m in msgs:
            self.add_message(
                forked["id"],
                m["role"],
                m["content"],
                thinking=m.get("thinking", ""),
                tool_calls=m.get("tool_calls", []),
                meta=m.get("meta", {}),
                is_deny=m.get("is_deny", False),
                excluded=m.get("excluded", False),
                tokens=m.get("tokens"),
            )
        return self.get_thread(forked["id"])

    def list_messages(self, thread_id: str) -> list[dict[str, Any]]:
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM messages WHERE thread_id = ? ORDER BY created_at ASC, rowid ASC",
                (thread_id,),
            ).fetchall()
            out = []
            for r in rows:
                d = dict(r)
                d["tool_calls"] = json.loads(d.pop("tool_calls_json", "[]"))
                d["meta"] = json.loads(d.pop("meta_json", "{}"))
                d["attachments"] = json.loads(d.pop("attachments_json", "[]") or "[]")
                d["is_deny"] = bool(d["is_deny"])
                d["excluded"] = bool(d.get("excluded", 0))
                d["thinking"] = d.get("thinking") or ""
                out.append(d)
            return out

    def add_message(
        self,
        thread_id: str,
        role: str,
        content: str,
        thinking: str = "",
        tool_calls: list[dict[str, Any]] | None = None,
        meta: dict[str, Any] | None = None,
        attachments: list[dict[str, Any]] | None = None,
        is_deny: bool = False,
        excluded: bool = False,
        tokens: int | None = None,
    ) -> dict[str, Any]:
        mid = "msg-" + uuid.uuid4().hex[:8]
        now = _now_iso()
        atts = attachments or []
        est_tokens = tokens if tokens is not None else max(1, (len(content) + len(thinking)) // 4 + 256 * sum(1 for a in atts if a.get("kind") == "image"))
        with self._lock, self._connect() as conn:
            conn.execute(
                """
                INSERT INTO messages(id, thread_id, role, content, thinking, tool_calls_json, meta_json, attachments_json, is_deny, excluded, tokens, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    mid,
                    thread_id,
                    role,
                    content,
                    thinking,
                    json.dumps(tool_calls or []),
                    json.dumps(meta or {}),
                    json.dumps(atts),
                    1 if is_deny else 0,
                    1 if excluded else 0,
                    est_tokens,
                    now,
                ),
            )
            conn.execute("UPDATE threads SET updated_at = ? WHERE id = ?", (now, thread_id))
        return {
            "id": mid,
            "thread_id": thread_id,
            "role": role,
            "content": content,
            "thinking": thinking,
            "tool_calls": tool_calls or [],
            "meta": meta or {},
            "attachments": atts,
            "is_deny": is_deny,
            "excluded": excluded,
            "tokens": est_tokens,
            "created_at": now,
        }

    # ---------------- Subagent Persistence ----------------
    def create_subagent_record(
        self,
        parent_thread_id: str,
        role: str,
        task: str,
        workspace: str,
        provider_id: str,
        model: str,
    ) -> dict[str, Any]:
        sid = "sub-" + uuid.uuid4().hex[:8]
        now = _now_iso()
        with self._lock, self._connect() as conn:
            conn.execute(
                """
                INSERT INTO subagents(id, parent_thread_id, role, task, workspace, provider_id, model, status, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, 'running', ?)
                """,
                (sid, parent_thread_id, role.strip() or "Specialist", task.strip(), workspace, provider_id, model, now),
            )
        return self.get_subagent(sid)  # type: ignore[return-value]

    def update_subagent_record(self, subagent_id: str, patch: dict[str, Any]) -> dict[str, Any] | None:
        allowed = {"status", "thinking", "output", "tool_calls_json", "elapsed_s", "tok_per_s", "finished_at"}
        updates: dict[str, Any] = {}
        for k, v in patch.items():
            if k == "tool_calls":
                updates["tool_calls_json"] = json.dumps(v)
            elif k in allowed:
                updates[k] = v
        if not updates:
            return self.get_subagent(subagent_id)
        cols = ", ".join(f"{k} = ?" for k in updates)
        vals = list(updates.values()) + [subagent_id]
        with self._lock, self._connect() as conn:
            conn.execute(f"UPDATE subagents SET {cols} WHERE id = ?", vals)
        return self.get_subagent(subagent_id)

    def get_subagent(self, subagent_id: str) -> dict[str, Any] | None:
        with self._lock, self._connect() as conn:
            r = conn.execute("SELECT * FROM subagents WHERE id = ?", (subagent_id,)).fetchone()
            if not r:
                return None
            d = dict(r)
            d["tool_calls"] = json.loads(d.pop("tool_calls_json", "[]") or "[]")
            return d

    def list_subagents(self, parent_thread_id: str = "", limit: int = 40) -> list[dict[str, Any]]:
        with self._lock, self._connect() as conn:
            if parent_thread_id:
                rows = conn.execute(
                    "SELECT * FROM subagents WHERE parent_thread_id = ? ORDER BY created_at DESC, rowid DESC LIMIT ?",
                    (parent_thread_id, limit),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM subagents ORDER BY created_at DESC, rowid DESC LIMIT ?",
                    (limit,),
                ).fetchall()
            out = []
            for r in rows:
                d = dict(r)
                d["tool_calls"] = json.loads(d.pop("tool_calls_json", "[]") or "[]")
                out.append(d)
            return out

    def delete_subagent(self, subagent_id: str) -> bool:
        with self._lock, self._connect() as conn:
            return conn.execute("DELETE FROM subagents WHERE id = ?", (subagent_id,)).rowcount > 0

    # ---------------- Full Portable Backup & Restore ----------------
    def export_backup(self, include_keys: bool = False) -> dict[str, Any]:
        with self._lock, self._connect() as conn:
            threads = self.list_threads()
            all_msgs: dict[str, list[dict[str, Any]]] = {t["id"]: self.list_messages(t["id"]) for t in threads}
            providers = self.list_providers(mask_keys=not include_keys)
            return {
                "format": "cyber-code-backup-v1",
                "exported_at": _now_iso(),
                "settings": self.get_settings(),
                "memory": self.get_memory("global"),
                "shortcuts": self.list_shortcuts(),
                "providers": providers,
                "mcp_servers": self.list_mcp_servers(),
                "threads": threads,
                "messages_by_thread": all_msgs,
            }

    def import_backup(self, data: dict[str, Any]) -> dict[str, Any]:
        if not isinstance(data, dict) or data.get("format") != "cyber-code-backup-v1":
            raise ValueError("Invalid Cyber-Code backup file format.")
        counts = {"threads": 0, "messages": 0, "providers": 0, "mcp_servers": 0, "shortcuts": 0}
        if isinstance(data.get("settings"), dict):
            self.update_settings(data["settings"])
        mem = data.get("memory")
        if isinstance(mem, dict) and "content" in mem:
            self.save_memory(mem.get("scope", "global"), str(mem["content"]), bool(mem.get("enabled", True)))
        for p in data.get("providers") or []:
            if isinstance(p, dict) and p.get("id"):
                self.upsert_provider(p)
                counts["providers"] += 1
        for s in data.get("mcp_servers") or []:
            if isinstance(s, dict) and s.get("id"):
                self.upsert_mcp_server(s)
                counts["mcp_servers"] += 1
        with self._lock, self._connect() as conn:
            for sc in data.get("shortcuts") or []:
                if isinstance(sc, dict) and sc.get("label") and sc.get("prompt"):
                    conn.execute(
                        "INSERT OR REPLACE INTO prompt_shortcuts(id, label, prompt, created_at) VALUES (?, ?, ?, ?)",
                        (sc.get("id") or "sc-" + uuid.uuid4().hex[:8], sc["label"], sc["prompt"], sc.get("created_at") or _now_iso()),
                    )
                    counts["shortcuts"] += 1
            msgs_map = data.get("messages_by_thread") or {}
            for t in data.get("threads") or []:
                if not isinstance(t, dict) or not t.get("id"):
                    continue
                conn.execute(
                    """
                    INSERT OR REPLACE INTO threads(id, title, workspace, provider_id, model, system_prompt, pinned, context_limit, compaction_summary, compaction_through, created_at, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        t["id"],
                        t.get("title", "Restored Chat"),
                        t.get("workspace", str(Path(__file__).resolve().parent.parent)),
                        t.get("provider_id", "ollama-local"),
                        t.get("model", "llama3.2"),
                        t.get("system_prompt", ""),
                        1 if t.get("pinned") else 0,
                        int(t.get("context_limit") or 32768),
                        t.get("compaction_summary", ""),
                        int(t.get("compaction_through") or 0),
                        t.get("created_at") or _now_iso(),
                        t.get("updated_at") or _now_iso(),
                    ),
                )
                counts["threads"] += 1
                for m in msgs_map.get(t["id"], []):
                    conn.execute(
                        """
                        INSERT OR REPLACE INTO messages(id, thread_id, role, content, thinking, tool_calls_json, meta_json, attachments_json, is_deny, excluded, tokens, created_at)
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            m.get("id") or "msg-" + uuid.uuid4().hex[:8],
                            t["id"],
                            m.get("role", "user"),
                            m.get("content", ""),
                            m.get("thinking", ""),
                            json.dumps(m.get("tool_calls", [])),
                            json.dumps(m.get("meta", {})),
                            json.dumps(m.get("attachments", [])),
                            1 if m.get("is_deny") else 0,
                            1 if m.get("excluded") else 0,
                            int(m.get("tokens") or 1),
                            m.get("created_at") or _now_iso(),
                        ),
                    )
                    counts["messages"] += 1
        return {"ok": True, "imported": counts}

    def update_message(self, thread_id: str, message_id: str, patch: dict[str, Any]) -> dict[str, Any] | None:
        with self._lock, self._connect() as conn:
            row = conn.execute("SELECT * FROM messages WHERE id = ? AND thread_id = ?", (message_id, thread_id)).fetchone()
            if not row:
                return None
            content = patch["content"] if "content" in patch else row["content"]
            excluded = (1 if patch["excluded"] else 0) if "excluded" in patch else row["excluded"]
            tokens = max(1, (len(content) + len(row["thinking"] or "")) // 4)
            conn.execute(
                "UPDATE messages SET content = ?, excluded = ?, tokens = ? WHERE id = ?",
                (content, excluded, tokens, message_id),
            )
            conn.execute("UPDATE threads SET updated_at = ? WHERE id = ?", (_now_iso(), thread_id))
        return next((m for m in self.list_messages(thread_id) if m["id"] == message_id), None)

    def delete_message(self, thread_id: str, message_id: str) -> bool:
        with self._lock, self._connect() as conn:
            ok = conn.execute("DELETE FROM messages WHERE id = ? AND thread_id = ?", (message_id, thread_id)).rowcount > 0
            if ok:
                conn.execute("UPDATE threads SET updated_at = ? WHERE id = ?", (_now_iso(), thread_id))
            return ok

    def clear_thread_messages(self, thread_id: str) -> int:
        with self._lock:
            previous = self.list_messages(thread_id)
            self._undo_cache[thread_id] = previous
            with self._connect() as conn:
                cur = conn.execute("DELETE FROM messages WHERE thread_id = ?", (thread_id,))
                conn.execute(
                    "UPDATE threads SET compaction_summary = '', compaction_through = 0, updated_at = ? WHERE id = ?",
                    (_now_iso(), thread_id),
                )
                return cur.rowcount

    def undo_clear_thread_messages(self, thread_id: str) -> list[dict[str, Any]]:
        with self._lock:
            saved = self._undo_cache.pop(thread_id, [])
            if not saved:
                return self.list_messages(thread_id)
            with self._connect() as conn:
                for m in saved:
                    conn.execute(
                        """
                        INSERT OR IGNORE INTO messages(id, thread_id, role, content, thinking, tool_calls_json, meta_json, is_deny, excluded, tokens, created_at)
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            m["id"],
                            thread_id,
                            m["role"],
                            m["content"],
                            m.get("thinking", ""),
                            json.dumps(m.get("tool_calls", [])),
                            json.dumps(m.get("meta", {})),
                            1 if m.get("is_deny") else 0,
                            1 if m.get("excluded") else 0,
                            m.get("tokens", 0),
                            m["created_at"],
                        ),
                    )
                conn.execute("UPDATE threads SET updated_at = ? WHERE id = ?", (_now_iso(), thread_id))
            return self.list_messages(thread_id)
