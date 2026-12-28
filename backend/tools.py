"""Built-in coding tools with workspace confinement, Policy Guard enforcement, pre-write rollback snapshots, and live Git diff."""
from __future__ import annotations

import os
import re
import subprocess
from pathlib import Path
from typing import Any

import httpx

from .policy import evaluate_policy
from .storage import CyberStore

IGNORED_DIRS = {".git", "node_modules", "__pycache__", ".venv", "venv", "dist", "build", ".next"}


def _resolve_safe_path(workspace: str, rel_path: str) -> Path:
    root = Path(workspace).resolve()
    target = (root / rel_path).resolve() if not Path(rel_path).is_absolute() else Path(rel_path).resolve()
    try:
        target.relative_to(root)
    except ValueError as exc:
        raise ValueError(f"Path '{rel_path}' escapes active workspace '{root}'.") from exc
    return target


def list_workspace_files(workspace: str, limit: int = 250) -> list[dict[str, Any]]:
    root = Path(workspace).resolve()
    if not root.exists():
        return []
    results: list[dict[str, Any]] = []
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(d for d in dirnames if d not in IGNORED_DIRS)
        rel_dir = Path(dirpath).relative_to(root)
        for fname in sorted(filenames):
            rel = str((rel_dir / fname).as_posix()) if str(rel_dir) != "." else fname
            full = Path(dirpath) / fname
            try:
                size = full.stat().st_size
            except OSError:
                size = 0
            results.append({"path": rel, "size": size})
            if len(results) >= limit:
                return results
    return results


def read_workspace_file(workspace: str, path: str, start_line: int = 1, end_line: int | None = None) -> dict[str, Any]:
    target = _resolve_safe_path(workspace, path)
    if not target.is_file():
        raise FileNotFoundError(f"File not found: {path}")
    text = target.read_text(encoding="utf-8", errors="replace")
    lines = text.splitlines()
    s = max(1, start_line)
    e = min(len(lines), end_line) if end_line else min(len(lines), s + 399)
    snippet = "\n".join(f"{i}: {lines[i - 1]}" for i in range(s, e + 1)) if lines else ""
    return {
        "path": str(target.relative_to(Path(workspace).resolve()).as_posix()),
        "total_lines": len(lines),
        "start_line": s,
        "end_line": e,
        "content": snippet,
        "raw": text if len(text) <= 60000 else text[:60000],
    }


def write_workspace_file(
    workspace: str,
    path: str,
    content: str,
    store: CyberStore | None = None,
    reason: str = "write_file",
) -> dict[str, Any]:
    target = _resolve_safe_path(workspace, path)
    rel = str(target.relative_to(Path(workspace).resolve()).as_posix())
    snap = store.record_file_snapshot(workspace, rel, target, reason=reason) if store else None
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(content, encoding="utf-8")
    return {
        "path": rel,
        "bytes_written": len(content.encode("utf-8")),
        "snapshot_id": snap["id"] if snap else None,
    }


def edit_workspace_file(
    workspace: str,
    path: str,
    target_text: str,
    replacement: str,
    store: CyberStore | None = None,
) -> dict[str, Any]:
    target = _resolve_safe_path(workspace, path)
    if not target.is_file():
        raise FileNotFoundError(f"File not found: {path}")
    text = target.read_text(encoding="utf-8")
    count = text.count(target_text)
    if count == 0:
        raise ValueError("Target text not found in file.")
    rel = str(target.relative_to(Path(workspace).resolve()).as_posix())
    snap = store.record_file_snapshot(workspace, rel, target, reason="edit_file") if store else None
    updated = text.replace(target_text, replacement, 1)
    target.write_text(updated, encoding="utf-8")
    return {
        "path": rel,
        "occurrences_found": count,
        "replaced": 1,
        "snapshot_id": snap["id"] if snap else None,
    }


def restore_file_snapshot(store: CyberStore, snapshot_id: str) -> dict[str, Any]:
    snap = store.get_file_snapshot(snapshot_id)
    if not snap:
        raise ValueError(f"Snapshot '{snapshot_id}' not found.")
    target = _resolve_safe_path(snap["workspace"], snap["rel_path"])
    # Save current state before rollback so rollback itself is reversible
    store.record_file_snapshot(snap["workspace"], snap["rel_path"], target, reason=f"before-restore:{snapshot_id}")
    if snap["existed"]:
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(snap["content"], encoding="utf-8")
        action = "restored"
    else:
        if target.exists():
            target.unlink()
        action = "deleted_new_file"
    return {"ok": True, "path": snap["rel_path"], "action": action, "snapshot_id": snapshot_id}


def search_workspace_files(workspace: str, query: str, max_hits: int = 50) -> list[dict[str, Any]]:
    root = Path(workspace).resolve()
    if not root.exists() or not query:
        return []
    try:
        rx = re.compile(query, re.IGNORECASE)
    except re.error:
        rx = re.compile(re.escape(query), re.IGNORECASE)

    hits: list[dict[str, Any]] = []
    for item in list_workspace_files(workspace, limit=500):
        full = root / item["path"]
        if item["size"] > 512_000:
            continue
        try:
            content = full.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue
        for idx, line in enumerate(content.splitlines(), start=1):
            if rx.search(line):
                hits.append({"path": item["path"], "line": idx, "text": line.strip()[:180]})
                if len(hits) >= max_hits:
                    return hits
    return hits


def run_shell_command(workspace: str, command: str, timeout: int = 20) -> dict[str, Any]:
    root = Path(workspace).resolve()
    proc = subprocess.run(
        ["powershell", "-NoProfile", "-Command", command],
        cwd=str(root),
        capture_output=True,
        text=True,
        timeout=max(1, min(timeout, 60)),
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    return {
        "exit_code": proc.returncode,
        "stdout": proc.stdout[:16000],
        "stderr": proc.stderr[:8000],
    }


def get_git_diff(workspace: str) -> dict[str, Any]:
    root = Path(workspace).resolve()
    if not root.exists():
        return {"is_git": False, "branch": "", "hunks": [], "status_lines": []}
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    try:
        chk = subprocess.run(
            ["git", "rev-parse", "--abbrev-ref", "HEAD"],
            cwd=str(root),
            capture_output=True,
            text=True,
            timeout=5,
            creationflags=flags,
        )
        if chk.returncode != 0:
            return {"is_git": False, "branch": "", "hunks": [], "status_lines": []}
        branch = chk.stdout.strip()
        st = subprocess.run(["git", "status", "--porcelain"], cwd=str(root), capture_output=True, text=True, timeout=5, creationflags=flags)
        status_lines = [l for l in st.stdout.splitlines() if l.strip()]
        diff = subprocess.run(["git", "diff", "--no-color"], cwd=str(root), capture_output=True, text=True, timeout=8, creationflags=flags)
        hunks = _parse_unified_diff(diff.stdout)
        return {"is_git": True, "branch": branch, "hunks": hunks, "status_lines": status_lines}
    except Exception:
        return {"is_git": False, "branch": "", "hunks": [], "status_lines": []}


def stage_git_file(workspace: str, path: str) -> dict[str, Any]:
    root = Path(workspace).resolve()
    _resolve_safe_path(workspace, path)
    proc = subprocess.run(
        ["git", "add", "--", path],
        cwd=str(root),
        capture_output=True,
        text=True,
        timeout=8,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    return {"ok": proc.returncode == 0, "stderr": proc.stderr.strip(), "path": path}


def _parse_unified_diff(raw: str) -> list[dict[str, Any]]:
    if not raw.strip():
        return []
    files: list[dict[str, Any]] = []
    cur: dict[str, Any] | None = None
    for line in raw.splitlines():
        if line.startswith("diff --git "):
            if cur:
                files.append(cur)
            parts = line.split(" b/")
            fpath = parts[-1] if len(parts) > 1 else line
            cur = {
                "id": f"git-{len(files)}",
                "path": fpath,
                "status": "Modified",
                "additions": 0,
                "deletions": 0,
                "summary": f"Working tree changes in {fpath}",
                "lines": [],
            }
        elif cur is not None:
            if line.startswith("@@"):
                cur["lines"].append({"kind": "meta", "text": line})
            elif line.startswith("+") and not line.startswith("+++"):
                cur["additions"] += 1
                cur["lines"].append({"kind": "add", "text": line})
            elif line.startswith("-") and not line.startswith("---"):
                cur["deletions"] += 1
                cur["lines"].append({"kind": "del", "text": line})
            elif line.startswith(" "):
                cur["lines"].append({"kind": "ctx", "text": line})
    if cur:
        files.append(cur)
    return files


async def web_fetch(url: str) -> dict[str, Any]:
    async with httpx.AsyncClient(timeout=12.0, follow_redirects=True) as client:
        resp = await client.get(url, headers={"User-Agent": "Cyber-Code/10.0"})
        return {
            "status": resp.status_code,
            "content_type": resp.headers.get("content-type", ""),
            "body": resp.text[:12000],
        }


BUILTIN_TOOL_SCHEMAS: list[dict[str, Any]] = [
    {
        "name": "list_files",
        "description": "List files inside the active project folder.",
        "parameters": {"type": "object", "properties": {"limit": {"type": "integer"}}},
    },
    {
        "name": "read_file",
        "description": "Read a text file inside the project folder.",
        "parameters": {
            "type": "object",
            "properties": {"path": {"type": "string"}, "start_line": {"type": "integer"}, "end_line": {"type": "integer"}},
            "required": ["path"],
        },
    },
    {
        "name": "write_file",
        "description": "Create or save a file in the project folder (automatically saves a rollback checkpoint first).",
        "parameters": {
            "type": "object",
            "properties": {"path": {"type": "string"}, "content": {"type": "string"}},
            "required": ["path", "content"],
        },
    },
    {
        "name": "edit_file",
        "description": "Replace exact text inside a project file (automatically saves a rollback checkpoint first).",
        "parameters": {
            "type": "object",
            "properties": {"path": {"type": "string"}, "target": {"type": "string"}, "replacement": {"type": "string"}},
            "required": ["path", "target", "replacement"],
        },
    },
    {
        "name": "search_files",
        "description": "Search across project files for text or a pattern.",
        "parameters": {"type": "object", "properties": {"query": {"type": "string"}}, "required": ["query"]},
    },
    {
        "name": "run_command",
        "description": "Run a shell command in the project folder (checked by Safety Rules).",
        "parameters": {"type": "object", "properties": {"command": {"type": "string"}}, "required": ["command"]},
    },
    {
        "name": "git_diff",
        "description": "View uncommitted git file changes in the project folder.",
        "parameters": {"type": "object", "properties": {}},
    },
    {
        "name": "web_fetch",
        "description": "Fetch text from a public web URL.",
        "parameters": {"type": "object", "properties": {"url": {"type": "string"}}, "required": ["url"]},
    },
]


async def execute_builtin_tool(
    name: str,
    arguments: dict[str, Any],
    workspace: str,
    tier: str = "user",
    hipaa_enabled: bool = False,
    store: CyberStore | None = None,
) -> dict[str, Any]:
    """Execute a built-in tool after checking Safety Rules."""
    verdict = evaluate_policy(
        event="tool.check",
        tool=name,
        payload=str(arguments),
        tier=tier,
        hipaa_enabled=hipaa_enabled,
    )
    if verdict["decision"] == "deny":
        return {"ok": False, "denied": True, "policy": verdict, "error": verdict["reason"]}

    try:
        if name == "list_files":
            return {"ok": True, "result": list_workspace_files(workspace, int(arguments.get("limit", 100)))}
        if name == "read_file":
            return {
                "ok": True,
                "result": read_workspace_file(
                    workspace,
                    arguments["path"],
                    int(arguments.get("start_line", 1)),
                    int(arguments["end_line"]) if arguments.get("end_line") else None,
                ),
            }
        if name == "write_file":
            return {"ok": True, "result": write_workspace_file(workspace, arguments["path"], arguments["content"], store=store)}
        if name == "edit_file":
            return {
                "ok": True,
                "result": edit_workspace_file(
                    workspace, arguments["path"], arguments["target"], arguments["replacement"], store=store
                ),
            }
        if name == "search_files":
            return {"ok": True, "result": search_workspace_files(workspace, arguments["query"])}
        if name == "run_command":
            return {"ok": True, "result": run_shell_command(workspace, arguments["command"])}
        if name == "git_diff":
            return {"ok": True, "result": get_git_diff(workspace)}
        if name == "web_fetch":
            return {"ok": True, "result": await web_fetch(arguments["url"])}
        return {"ok": False, "error": f"Unknown tool: {name}"}
    except Exception as exc:
        return {"ok": False, "error": str(exc)}
