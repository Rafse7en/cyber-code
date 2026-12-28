"""Parallel Subagent Spawning Manager for Cyber-Code."""
from __future__ import annotations

import asyncio
import time
from typing import Any

from .mcp_client import MCPManager
from .storage import CyberStore, _now_iso

SUBAGENT_TOOL_SCHEMAS: list[dict[str, Any]] = [
    {
        "name": "spawn_subagent",
        "description": "Spawn a dedicated specialist subagent in an isolated context with full workspace & MCP tools to research, audit, write tests, or inspect code, and return its result.",
        "parameters": {
            "type": "object",
            "properties": {
                "role": {"type": "string", "description": "Short role title (e.g. 'Code Researcher', 'Bug Hunter', 'Test Writer')"},
                "task": {"type": "string", "description": "Clear, self-contained instructions for the subagent"},
                "model": {"type": "string", "description": "Optional model override; defaults to current chat model"},
            },
            "required": ["role", "task"],
        },
    },
    {
        "name": "spawn_parallel_subagents",
        "description": "Spawn up to 4 independent subagents in parallel to investigate multiple files, modules, or review angles simultaneously.",
        "parameters": {
            "type": "object",
            "properties": {
                "tasks": {
                    "type": "array",
                    "description": "List of 1 to 4 subagent specs ({role, task})",
                    "items": {
                        "type": "object",
                        "properties": {
                            "role": {"type": "string"},
                            "task": {"type": "string"},
                        },
                        "required": ["role", "task"],
                    },
                }
            },
            "required": ["tasks"],
        },
    },
    {
        "name": "list_subagents",
        "description": "List subagents spawned in the current chat with their status and summaries.",
        "parameters": {"type": "object", "properties": {}},
    },
]


class SubagentManager:
    def __init__(self, store: CyberStore, mcp_manager: MCPManager) -> None:
        self.store = store
        self.mcp = mcp_manager
        self._tasks: dict[str, asyncio.Task[Any]] = {}
        self._cancels: dict[str, asyncio.Event] = {}

    async def _run_subagent(
        self,
        subagent_id: str,
        role: str,
        task_prompt: str,
        workspace: str,
        provider: dict[str, Any] | None,
        model: str,
        tier: str,
        hipaa_enabled: bool,
        cancel_event: asyncio.Event,
    ) -> dict[str, Any]:
        # Lazy import avoids circular dependency with ai_client
        from .ai_client import stream_agent_turn

        t0 = time.perf_counter()
        sys_prompt = (
            f"You are an autonomous specialist subagent ({role}) spawned by Cyber-Code. "
            "Focus strictly on your assigned task using the available workspace and MCP tools. "
            "Return a concise, concrete, evidence-backed summary for the parent agent."
        )
        history = [{"role": "user", "content": task_prompt}]
        output = ""
        thinking = ""
        tool_log: list[dict[str, Any]] = []
        status = "completed"
        tok_per_s = 0.0

        try:
            async for ev in stream_agent_turn(
                provider=provider,
                model=model,
                system_prompt=sys_prompt,
                history=history,
                workspace=workspace,
                mcp_manager=self.mcp,
                tier=tier,
                hipaa_enabled=hipaa_enabled,
                cancel_event=cancel_event,
                store=self.store,
                allow_subagents=False,
            ):
                etype = ev.get("type")
                if etype == "token":
                    output += ev.get("text", "")
                elif etype == "thinking_token":
                    thinking += ev.get("text", "")
                elif etype in ("tool_start", "tool_result", "policy_deny"):
                    tool_log.append(ev)
                elif etype == "error":
                    output = ev.get("message", "Subagent error")
                    status = "failed"
                elif etype == "aborted":
                    status = "cancelled"
                    if not output:
                        output = "[Cancelled by user]"
                elif etype == "done":
                    tok_per_s = float(ev.get("tok_per_s") or 0.0)
        except asyncio.CancelledError:
            status = "cancelled"
            if not output:
                output = "[Cancelled]"
        except Exception as exc:
            status = "failed"
            output = f"Subagent failed: {exc}"
        finally:
            elapsed = round(time.perf_counter() - t0, 2)
            updated = self.store.update_subagent_record(
                subagent_id,
                {
                    "status": status,
                    "thinking": thinking.strip(),
                    "output": output.strip() or "(No output)",
                    "tool_calls": tool_log,
                    "elapsed_s": elapsed,
                    "tok_per_s": tok_per_s,
                    "finished_at": _now_iso(),
                },
            )
            self._tasks.pop(subagent_id, None)
            self._cancels.pop(subagent_id, None)
        return updated or {"id": subagent_id, "status": status, "output": output}

    def spawn_background(
        self,
        parent_thread_id: str,
        role: str,
        task_prompt: str,
        workspace: str,
        provider_id: str,
        model: str,
        tier: str = "user",
        hipaa_enabled: bool = False,
    ) -> dict[str, Any]:
        rec = self.store.create_subagent_record(parent_thread_id, role, task_prompt, workspace, provider_id, model)
        provider = self.store.get_provider(provider_id)
        cancel_ev = asyncio.Event()
        self._cancels[rec["id"]] = cancel_ev
        task = asyncio.create_task(
            self._run_subagent(
                rec["id"], role, task_prompt, workspace, provider, model, tier, hipaa_enabled, cancel_ev
            )
        )
        self._tasks[rec["id"]] = task
        return rec

    async def spawn_and_wait(
        self,
        parent_thread_id: str,
        role: str,
        task_prompt: str,
        workspace: str,
        provider_id: str,
        model: str,
        tier: str = "user",
        hipaa_enabled: bool = False,
    ) -> dict[str, Any]:
        rec = self.spawn_background(parent_thread_id, role, task_prompt, workspace, provider_id, model, tier, hipaa_enabled)
        task = self._tasks.get(rec["id"])
        if task:
            return await task
        return self.store.get_subagent(rec["id"]) or rec

    async def spawn_parallel(
        self,
        parent_thread_id: str,
        specs: list[dict[str, Any]],
        workspace: str,
        provider_id: str,
        model: str,
        tier: str = "user",
        hipaa_enabled: bool = False,
    ) -> list[dict[str, Any]]:
        capped = specs[:4]
        coros = [
            self.spawn_and_wait(
                parent_thread_id=parent_thread_id,
                role=str(s.get("role") or f"Worker {i + 1}"),
                task_prompt=str(s.get("task") or ""),
                workspace=workspace,
                provider_id=provider_id,
                model=str(s.get("model") or model),
                tier=tier,
                hipaa_enabled=hipaa_enabled,
            )
            for i, s in enumerate(capped)
            if str(s.get("task") or "").strip()
        ]
        if not coros:
            return []
        return list(await asyncio.gather(*coros))

    def cancel(self, subagent_id: str) -> bool:
        ev = self._cancels.get(subagent_id)
        task = self._tasks.get(subagent_id)
        if ev:
            ev.set()
        if task and not task.done():
            task.cancel()
            return True
        return False

    async def cancel_all(self) -> None:
        for sid in list(self._cancels.keys()):
            self.cancel(sid)
        tasks = list(self._tasks.values())
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)
