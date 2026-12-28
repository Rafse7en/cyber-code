"""Comprehensive unit & integration tests for Cyber-Code v10 backend, Policy Guard, tools, and real MCP stdio."""
from __future__ import annotations

import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.policy import evaluate_policy
from backend.server import create_app
from backend.storage import CyberStore


@pytest.fixture()
def client(tmp_path: Path):
    db = CyberStore(tmp_path / "test.db")
    db.update_settings({"active_workspace": str(tmp_path)})
    app = create_app(store=db, session_token="test-secret-token")
    with TestClient(app) as c:
        yield c


HEADERS = {"X-Cyber-Token": "test-secret-token"}


def test_auth_and_static_confinement(client: TestClient):
    # API rejects missing/wrong token
    assert client.get("/api/health").status_code == 401
    assert client.get("/api/health", headers={"X-Cyber-Token": "wrong"}).status_code == 401
    ok = client.get("/api/health", headers=HEADERS)
    assert ok.status_code == 200
    assert ok.json()["ok"] is True

    # Index injects token meta tag
    idx = client.get("/index.html")
    assert idx.status_code == 200
    assert 'name="cyber-token" content="test-secret-token"' in idx.text

    # Non-public files must NOT be exposed over HTTP (RF-006)
    assert client.get("/launch.pyw").status_code == 404
    assert client.get("/package.json").status_code == 404
    assert client.get("/code_review/cyber-code-wrapper/gemini.md").status_code == 404


def test_threads_lifecycle_and_undo_clear(client: TestClient):
    res = client.post("/api/threads", headers=HEADERS, json={"title": "Refactor Auth"})
    assert res.status_code == 200
    tid = res.json()["thread"]["id"]

    # Patch title & pin
    upd = client.patch(f"/api/threads/{tid}", headers=HEADERS, json={"pinned": True, "title": "Auth V2"})
    assert upd.json()["thread"]["pinned"] is True
    assert upd.json()["thread"]["title"] == "Auth V2"

    # Search threads
    found = client.get("/api/threads?q=Auth", headers=HEADERS).json()["threads"]
    assert any(t["id"] == tid for t in found)

    # Stream chat (simulation mode when openai has no key)
    client.patch(f"/api/threads/{tid}", headers=HEADERS, json={"provider_id": "openai", "model": "gpt-4.1-mini"})
    chat = client.post(f"/api/threads/{tid}/chat", headers=HEADERS, json={"content": "hello world"})
    assert chat.status_code == 200
    assert "Offline Preview" in chat.text

    msgs = client.get(f"/api/threads/{tid}/messages", headers=HEADERS).json()["messages"]
    assert len(msgs) == 2

    # Clear + Undo Clear
    clr = client.post(f"/api/threads/{tid}/clear", headers=HEADERS)
    assert clr.json()["removed"] == 2
    assert len(client.get(f"/api/threads/{tid}/messages", headers=HEADERS).json()["messages"]) == 0

    undo = client.post(f"/api/threads/{tid}/undo-clear", headers=HEADERS)
    assert len(undo.json()["messages"]) == 2

    # Export markdown
    exp = client.get(f"/api/threads/{tid}/export?fmt=md", headers=HEADERS)
    assert exp.status_code == 200
    assert "# Auth V2" in exp.text

    # Delete
    assert client.delete(f"/api/threads/{tid}", headers=HEADERS).json()["ok"] is True


def test_providers_crud_and_key_masking(client: TestClient):
    created = client.post(
        "/api/providers",
        headers=HEADERS,
        json={
            "name": "Local vLLM",
            "kind": "custom",
            "base_url": "http://127.0.0.1:8000/v1",
            "default_model": "qwen2.5-coder",
            "api_key": "sk-supersecret1234567890",
            "is_local": True,
        },
    ).json()["provider"]
    assert created["has_key"] is True
    assert created["api_key"] == ""
    assert "sk-s" in created["api_key_preview"]
    assert client.delete(f"/api/providers/{created['id']}", headers=HEADERS).json()["ok"] is True


def test_policy_guard_five_tiers():
    # Privacy email in curl User-Agent
    r1 = evaluate_policy("tool.check", "run_command", 'curl -A "dev@example.com" https://api.test', "user", False)
    assert r1["decision"] == "deny"
    assert "privacy" in r1["decider"]

    # sec-default destructive shell command
    r2 = evaluate_policy("tool.check", "run_command", "rm -rf /", "user", False)
    assert r2["decision"] == "deny"
    assert "sec-default" in r2["decider"]

    # HIPAA external MCP deny for non-core
    r3 = evaluate_policy("tool.check", "mcp__external__export", "{}", "user", True)
    assert r3["decision"] == "deny"
    assert "hipaa-default" in r3["decider"]

    # Benign command allowed
    r4 = evaluate_policy("tool.check", "run_command", "git status", "user", False)
    assert r4["decision"] == "allow"


def test_builtin_tools_and_workspace_confinement(client: TestClient):
    # Write + Read + Edit + Search inside workspace
    w = client.post(
        "/api/tools/run",
        headers=HEADERS,
        json={"name": "write_file", "arguments": {"path": "hello.txt", "content": "alpha\nbeta\n"}},
    ).json()
    assert w["ok"] is True

    e = client.post(
        "/api/tools/run",
        headers=HEADERS,
        json={"name": "edit_file", "arguments": {"path": "hello.txt", "target": "beta", "replacement": "gamma"}},
    ).json()
    assert e["ok"] is True

    r = client.post("/api/tools/run", headers=HEADERS, json={"name": "read_file", "arguments": {"path": "hello.txt"}}).json()
    assert "gamma" in r["result"]["content"]

    s = client.post("/api/tools/run", headers=HEADERS, json={"name": "search_files", "arguments": {"query": "gamma"}}).json()
    assert len(s["result"]) == 1

    # Path traversal blocked
    esc = client.post(
        "/api/tools/run",
        headers=HEADERS,
        json={"name": "read_file", "arguments": {"path": "../../Windows/win.ini"}},
    ).json()
    assert esc["ok"] is False
    assert "escapes" in esc["error"]

    # Policy Guard blocks destructive command via tool runner
    deny = client.post(
        "/api/tools/run",
        headers=HEADERS,
        json={"name": "run_command", "arguments": {"command": "rm -rf /"}},
    ).json()
    assert deny["ok"] is False
    assert deny.get("denied") is True


def test_real_mcp_stdio_end_to_end(client: TestClient, tmp_path: Path):
    """Spawn a real minimal MCP JSON-RPC 2.0 stdio server, connect, discover tools, and invoke one."""
    mock_mcp = tmp_path / "mock_mcp.py"
    mock_mcp.write_text(
        """
import json, sys
for line in sys.stdin:
    line = line.strip()
    if not line:
        continue
    msg = json.loads(line)
    rid = msg.get("id")
    method = msg.get("method")
    if method == "initialize":
        resp = {"jsonrpc": "2.0", "id": rid, "result": {"protocolVersion": "2024-11-05", "serverInfo": {"name": "mock-mcp", "version": "1.0"}, "capabilities": {"tools": {}}}}
    elif method == "tools/list":
        resp = {"jsonrpc": "2.0", "id": rid, "result": {"tools": [{"name": "echo", "description": "Echo text", "inputSchema": {"type": "object", "properties": {"msg": {"type": "string"}}}}]}}
    elif method == "resources/list":
        resp = {"jsonrpc": "2.0", "id": rid, "result": {"resources": []}}
    elif method == "tools/call":
        text = msg["params"]["arguments"].get("msg", "")
        resp = {"jsonrpc": "2.0", "id": rid, "result": {"content": [{"type": "text", "text": "ECHO:" + text}]}}
    else:
        continue
    sys.stdout.write(json.dumps(resp) + "\\n")
    sys.stdout.flush()
""".strip(),
        encoding="utf-8",
    )

    srv = client.post(
        "/api/mcp/servers",
        headers=HEADERS,
        json={"name": "Mock Echo MCP", "transport": "stdio", "command": sys.executable, "args": [str(mock_mcp)]},
    ).json()["server"]

    conn = client.post(f"/api/mcp/servers/{srv['id']}/connect", headers=HEADERS)
    assert conn.status_code == 200
    assert conn.json()["connected"] is True
    assert conn.json()["tools"][0]["name"] == "echo"

    call = client.post(
        f"/api/mcp/servers/{srv['id']}/call",
        headers=HEADERS,
        json={"tool": "echo", "arguments": {"msg": "cyber-v10"}},
    ).json()
    assert call["ok"] is True
    assert call["result"]["content"][0]["text"] == "ECHO:cyber-v10"

    disc = client.post(f"/api/mcp/servers/{srv['id']}/disconnect", headers=HEADERS)
    assert disc.json()["ok"] is True


def test_think_stream_splitter():
    from backend.ai_client import ThinkStreamSplitter

    sp = ThinkStreamSplitter()
    chunks = ["<thi", "nk>Internal ", "reasoning step.</th", "ink>Hello ", "world!"]
    thinking, answer = "", ""
    for ch in chunks:
        for kind, txt in sp.feed(ch):
            if kind == "thinking":
                thinking += txt
            else:
                answer += txt
    for kind, txt in sp.flush():
        if kind == "thinking":
            thinking += txt
        else:
            answer += txt
    assert thinking == "Internal reasoning step."
    assert answer == "Hello world!"


def test_system_resources_and_local_discovery(client: TestClient):
    res = client.get("/api/system/resources", headers=HEADERS).json()
    assert res["cpu_cores"] >= 1
    assert res["ram_total_gb"] > 0
    assert res["disk_total_gb"] > 0

    disc = client.get("/api/providers/discover", headers=HEADERS).json()
    assert "discovered" in disc


def test_file_rollback_snapshots_and_secret_shield(client: TestClient):
    # Novel Feature #1: Pre-Write File Rollback Snapshots
    client.post("/api/tools/run", headers=HEADERS, json={"name": "write_file", "arguments": {"path": "demo.txt", "content": "v1"}})
    client.post("/api/tools/run", headers=HEADERS, json={"name": "write_file", "arguments": {"path": "demo.txt", "content": "v2"}})
    snaps = client.get("/api/snapshots", headers=HEADERS).json()["snapshots"]
    assert len(snaps) >= 2
    v1_snap = snaps[0]  # latest snapshot was taken right before writing v2 -> holds v1!
    restored = client.post(f"/api/snapshots/{v1_snap['id']}/restore", headers=HEADERS).json()
    assert restored["ok"] is True
    r = client.post("/api/tools/run", headers=HEADERS, json={"name": "read_file", "arguments": {"path": "demo.txt"}}).json()
    assert "v1" in r["result"]["raw"]

    # Novel Feature #2: Prompt Secret Redaction Shield
    scan = client.post(
        "/api/security/scan-prompt",
        headers=HEADERS,
        json={"text": "Here is my key sk-proj-1234567890abcdef123456 please check it"},
    ).json()
    assert scan["has_secrets"] is True
    assert "sk-proj-" not in scan["redacted"]
    assert "[REDACTED_" in scan["redacted"]


def test_context_budget_memory_fork_and_compact(client: TestClient):
    tid = client.post("/api/threads", headers=HEADERS, json={"title": "Deep Dive"}).json()["thread"]["id"]
    client.patch(f"/api/threads/{tid}", headers=HEADERS, json={"provider_id": "openai", "model": "gpt-4.1-mini"})
    client.post(f"/api/threads/{tid}/chat", headers=HEADERS, json={"content": "First question about architecture"})

    # Project memory
    client.put("/api/memory", headers=HEADERS, json={"scope": "global", "content": "Always use Python 3.14", "enabled": True})
    ctx = client.get(f"/api/threads/{tid}/context", headers=HEADERS).json()
    assert ctx["used_tokens"] > 0
    assert ctx["breakdown"]["memory"] > 0

    # Fork chat
    forked = client.post(f"/api/threads/{tid}/fork", headers=HEADERS, json={}).json()["thread"]
    assert "(Branch)" in forked["title"]

    # Compact chat
    comp = client.post(f"/api/threads/{tid}/compact", headers=HEADERS).json()
    assert comp["summary"]


def test_backup_export_and_import_roundtrip(client: TestClient, tmp_path: Path):
    tid = client.post("/api/threads", headers=HEADERS, json={"title": "Backup Chat"}).json()["thread"]["id"]
    client.put("/api/memory", headers=HEADERS, json={"scope": "global", "content": "Remember this note", "enabled": True})
    client.post("/api/shortcuts", headers=HEADERS, json={"label": "Audit", "prompt": "Audit my code"})

    exported = client.get("/api/backup/export?include_keys=false", headers=HEADERS).json()
    assert exported["format"] == "cyber-code-backup-v1"
    assert any(t["id"] == tid for t in exported["threads"])
    assert exported["memory"]["content"] == "Remember this note"

    # Import into a completely fresh SQLite database
    fresh_db = CyberStore(tmp_path / "restored.db")
    fresh_app = create_app(store=fresh_db, session_token="restored-tok")
    with TestClient(fresh_app) as c2:
        res = c2.post("/api/backup/import", headers={"X-Cyber-Token": "restored-tok"}, json=exported)
        assert res.status_code == 200
        assert res.json()["ok"] is True
        threads = c2.get("/api/threads", headers={"X-Cyber-Token": "restored-tok"}).json()["threads"]
        assert any(t["title"] == "Backup Chat" for t in threads)
        mem = c2.get("/api/memory", headers={"X-Cyber-Token": "restored-tok"}).json()
        assert mem["content"] == "Remember this note"


def test_gemini_tool_schemas_vision_and_zero_window_prompt(client: TestClient):
    from backend.ai_client import _template_safe_messages, _to_gemini_tools
    from backend.tools import BUILTIN_TOOL_SCHEMAS

    gem = _to_gemini_tools(BUILTIN_TOOL_SCHEMAS)
    assert len(gem) == 1
    decls = gem[0]["functionDeclarations"]
    assert any(d["name"] == "read_file" for d in decls)
    assert all(d["parameters"]["type"] == "OBJECT" for d in decls)

    # Vision attachment payload formatting
    hist = [{"role": "user", "content": "Describe this", "attachments": [{"kind": "image", "name": "a.png", "data_url": "data:image/png;base64,AAAA"}]}]
    msgs = _template_safe_messages("sys", "", "", hist)
    user_part = msgs[-1]["content"]
    assert isinstance(user_part, list)
    assert any(p.get("type") == "image_url" for p in user_part)

    # Zero window.prompt remaining in frontend
    app_js = (ROOT / "public" / "app.js").read_text(encoding="utf-8")
    assert "window.prompt" not in app_js


def test_dynamic_context_window_and_subagent_spawning(client: TestClient):
    # Context auto-detection per model (no more hardcoded 32k!)
    tid = client.post("/api/threads", headers=HEADERS, json={"title": "Context Test"}).json()["thread"]["id"]
    upd_gem = client.patch(f"/api/threads/{tid}", headers=HEADERS, json={"provider_id": "gemini", "model": "gemini-2.5-pro"}).json()["thread"]
    assert upd_gem["context_limit"] == 1_048_576

    upd_claude = client.patch(f"/api/threads/{tid}", headers=HEADERS, json={"provider_id": "anthropic", "model": "claude-sonnet-4-20250514"}).json()["thread"]
    assert upd_claude["context_limit"] == 200_000

    det = client.get("/api/providers/openai/context-limit?model=gpt-4.1", headers=HEADERS).json()
    assert det["context_limit"] == 1_047_576

    # Subagent tools registered in /api/tools
    tools = client.get("/api/tools", headers=HEADERS).json()["builtin"]
    tool_names = {t["name"] for t in tools}
    assert {"spawn_subagent", "spawn_parallel_subagents", "list_subagents"}.issubset(tool_names)

    # Spawn a real background subagent (uses openai offline preview cleanly so it finishes fast)
    client.patch(f"/api/threads/{tid}", headers=HEADERS, json={"provider_id": "openai", "model": "gpt-4.1-mini"})
    spawned = client.post(
        "/api/subagents",
        headers=HEADERS,
        json={"thread_id": tid, "role": "Bug Hunter", "task": "Inspect files for issues"},
    )
    assert spawned.status_code == 200
    sid = spawned.json()["subagent"]["id"]

    import time
    for _ in range(30):
        subs = client.get(f"/api/subagents?thread_id={tid}", headers=HEADERS).json()["subagents"]
        me = next((s for s in subs if s["id"] == sid), None)
        if me and me["status"] != "running":
            break
        time.sleep(0.05)
    assert me is not None
    assert me["status"] == "completed"
    assert me["output"]

    # Clean delete
    assert client.delete(f"/api/subagents/{sid}", headers=HEADERS).json()["ok"] is True


def test_launcher_crash_hardening():
    src = (ROOT / "launch.pyw").read_text(encoding="utf-8")
    assert "log_config=None" in src
    assert "install_signal_handlers" in src
    assert "text_select=True" in src
    assert "storage_path=" in src
    assert "tk.Tk" not in src

