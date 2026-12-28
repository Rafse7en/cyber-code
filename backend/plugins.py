"""Real discovery of workspace/user plugins, connectors, AGENTS.md/CLAUDE.md, hooks, and slash commands."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any


def scan_workspace_extensions(workspace: str) -> dict[str, Any]:
    root = Path(workspace).resolve()
    home = Path.home()

    instruction_files: list[dict[str, Any]] = []
    for rel in ("AGENTS.md", "CLAUDE.md", ".claude/AGENTS.md", ".claude/CLAUDE.md"):
        p = root / rel
        if p.is_file():
            instruction_files.append({"path": rel, "size": p.stat().st_size, "scope": "workspace"})

    slash_commands: list[dict[str, Any]] = []
    cmd_dir = root / ".claude" / "commands"
    if cmd_dir.is_dir():
        for md in sorted(cmd_dir.glob("*.md")):
            first_line = md.read_text(encoding="utf-8", errors="ignore").splitlines()[:1]
            slash_commands.append(
                {
                    "command": "/" + md.stem,
                    "source": str(md.relative_to(root).as_posix()),
                    "description": first_line[0].lstrip("# ").strip() if first_line else "Custom workspace command",
                }
            )

    discovered_mcp: list[dict[str, Any]] = []
    for cfg_path, scope in ((root / ".mcp.json", "workspace"), (home / ".claude.json", "user")):
        if not cfg_path.is_file():
            continue
        try:
            raw = json.loads(cfg_path.read_text(encoding="utf-8", errors="ignore"))
            servers = raw.get("mcpServers", {})
            if isinstance(servers, dict):
                for name, spec in servers.items():
                    if not isinstance(spec, dict):
                        continue
                    discovered_mcp.append(
                        {
                            "name": name,
                            "scope": scope,
                            "source": str(cfg_path),
                            "transport": "http" if spec.get("url") else "stdio",
                            "command": spec.get("command", ""),
                            "args": spec.get("args", []),
                            "url": spec.get("url", ""),
                        }
                    )
        except Exception:
            continue

    installed_plugins: list[dict[str, Any]] = []
    for plug_root, ecosystem in (
        (home / ".gemini" / "config" / "plugins", "antigravity"),
        (home / ".claude" / "plugins", "claude-code"),
    ):
        if not plug_root.is_dir():
            continue
        for entry in sorted(plug_root.iterdir()):
            if entry.is_dir():
                skills_count = len(list((entry / "skills").glob("*/SKILL.md"))) if (entry / "skills").is_dir() else 0
                rules_count = len(list((entry / "rules").glob("*.md"))) if (entry / "rules").is_dir() else 0
                installed_plugins.append(
                    {
                        "name": entry.name,
                        "ecosystem": ecosystem,
                        "path": str(entry),
                        "skills": skills_count,
                        "rules": rules_count,
                    }
                )

    hooks_configured: list[dict[str, Any]] = []
    for settings_path, scope in ((root / ".claude" / "settings.json", "workspace"), (home / ".claude" / "settings.json", "user")):
        if not settings_path.is_file():
            continue
        try:
            raw = json.loads(settings_path.read_text(encoding="utf-8", errors="ignore"))
            hooks = raw.get("hooks", {})
            if isinstance(hooks, dict):
                for event_name, entries in hooks.items():
                    count = len(entries) if isinstance(entries, list) else 1
                    hooks_configured.append({"event": event_name, "count": count, "scope": scope})
        except Exception:
            continue

    return {
        "workspace": str(root),
        "instruction_files": instruction_files,
        "slash_commands": slash_commands,
        "discovered_mcp": discovered_mcp,
        "installed_plugins": installed_plugins,
        "hooks_configured": hooks_configured,
    }
