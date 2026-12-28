"""Real Model Context Protocol (MCP) JSON-RPC 2.0 client supporting stdio and HTTP transports."""
from __future__ import annotations

import asyncio
import json
import os
from typing import Any

import httpx

from .policy import evaluate_policy


class MCPStdioSession:
    def __init__(self, server_cfg: dict[str, Any]) -> None:
        self.cfg = server_cfg
        self.proc: asyncio.subprocess.Process | None = None
        self._req_id = 0
        self._lock = asyncio.Lock()
        self.tools: list[dict[str, Any]] = []
        self.resources: list[dict[str, Any]] = []
        self.server_info: dict[str, Any] = {}

    async def connect(self) -> dict[str, Any]:
        cmd = self.cfg.get("command", "").strip()
        if not cmd:
            raise ValueError("MCP stdio server requires a 'command'.")
        args = [str(a) for a in (self.cfg.get("args") or [])]
        env = os.environ.copy()
        for k, v in (self.cfg.get("env") or {}).items():
            env[str(k)] = str(v)

        self.proc = await asyncio.create_subprocess_exec(
            cmd,
            *args,
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            env=env,
        )
        init_res = await self.request(
            "initialize",
            {
                "protocolVersion": "2024-11-05",
                "capabilities": {"tools": {}, "resources": {}},
                "clientInfo": {"name": "Cyber-Code", "version": "10.0.0"},
            },
        )
        self.server_info = init_res.get("serverInfo", {})
        await self.notify("notifications/initialized", {})
        await self.refresh()
        return {"connected": True, "server_info": self.server_info, "tools": self.tools, "resources": self.resources}

    async def notify(self, method: str, params: dict[str, Any]) -> None:
        if not self.proc or not self.proc.stdin:
            return
        msg = json.dumps({"jsonrpc": "2.0", "method": method, "params": params}) + "\n"
        self.proc.stdin.write(msg.encode("utf-8"))
        await self.proc.stdin.drain()

    async def request(self, method: str, params: dict[str, Any] | None = None, timeout: float = 12.0) -> dict[str, Any]:
        if not self.proc or not self.proc.stdin or not self.proc.stdout:
            raise RuntimeError("MCP stdio process is not running.")
        async with self._lock:
            self._req_id += 1
            rid = self._req_id
            payload = {"jsonrpc": "2.0", "id": rid, "method": method, "params": params or {}}
            self.proc.stdin.write((json.dumps(payload) + "\n").encode("utf-8"))
            await self.proc.stdin.drain()

            async def _read_until_match() -> dict[str, Any]:
                assert self.proc and self.proc.stdout
                while True:
                    raw = await self.proc.stdout.readline()
                    if not raw:
                        err = ""
                        if self.proc.stderr:
                            try:
                                err = (await asyncio.wait_for(self.proc.stderr.read(2048), timeout=0.4)).decode(
                                    "utf-8", errors="ignore"
                                )
                            except Exception:
                                pass
                        raise RuntimeError(f"MCP server closed stdout unexpectedly. {err}".strip())
                    line = raw.decode("utf-8", errors="ignore").strip()
                    if not line:
                        continue
                    try:
                        data = json.loads(line)
                    except json.JSONDecodeError:
                        continue
                    if data.get("id") == rid:
                        if "error" in data:
                            raise RuntimeError(str(data["error"]))
                        return data.get("result", {})

            return await asyncio.wait_for(_read_until_match(), timeout=timeout)

    async def refresh(self) -> None:
        try:
            res = await self.request("tools/list", {})
            self.tools = res.get("tools", [])
        except Exception:
            self.tools = []
        try:
            rres = await self.request("resources/list", {})
            self.resources = rres.get("resources", [])
        except Exception:
            self.resources = []

    async def call_tool(self, tool_name: str, arguments: dict[str, Any]) -> dict[str, Any]:
        return await self.request("tools/call", {"name": tool_name, "arguments": arguments}, timeout=30.0)

    async def close(self) -> None:
        if self.proc and self.proc.returncode is None:
            try:
                self.proc.terminate()
                await asyncio.wait_for(self.proc.wait(), timeout=2.0)
            except Exception:
                try:
                    self.proc.kill()
                except Exception:
                    pass
        self.proc = None


class MCPHttpSession:
    def __init__(self, server_cfg: dict[str, Any]) -> None:
        self.cfg = server_cfg
        self._req_id = 0
        self.tools: list[dict[str, Any]] = []
        self.resources: list[dict[str, Any]] = []
        self.server_info: dict[str, Any] = {}
        self.session_id: str | None = None

    async def connect(self) -> dict[str, Any]:
        url = self.cfg.get("url", "").strip()
        if not url:
            raise ValueError("MCP HTTP server requires a 'url'.")
        init_res = await self.request(
            "initialize",
            {
                "protocolVersion": "2024-11-05",
                "capabilities": {"tools": {}, "resources": {}},
                "clientInfo": {"name": "Cyber-Code", "version": "10.0.0"},
            },
        )
        self.server_info = init_res.get("serverInfo", {})
        await self.refresh()
        return {"connected": True, "server_info": self.server_info, "tools": self.tools, "resources": self.resources}

    async def request(self, method: str, params: dict[str, Any] | None = None, timeout: float = 15.0) -> dict[str, Any]:
        self._req_id += 1
        headers = {
            "Content-Type": "application/json",
            "Accept": "application/json, text/event-stream",
            **{str(k): str(v) for k, v in (self.cfg.get("headers") or {}).items()},
        }
        if self.session_id:
            headers["Mcp-Session-Id"] = self.session_id
        payload = {"jsonrpc": "2.0", "id": self._req_id, "method": method, "params": params or {}}
        async with httpx.AsyncClient(timeout=timeout) as client:
            resp = await client.post(self.cfg["url"], headers=headers, json=payload)
            resp.raise_for_status()
            if "mcp-session-id" in resp.headers:
                self.session_id = resp.headers["mcp-session-id"]
            ctype = resp.headers.get("content-type", "")
            if "text/event-stream" in ctype:
                for line in resp.text.splitlines():
                    if line.startswith("data:"):
                        body = line[5:].strip()
                        if body:
                            data = json.loads(body)
                            if "error" in data:
                                raise RuntimeError(str(data["error"]))
                            if "result" in data:
                                return data["result"]
                return {}
            data = resp.json()
            if "error" in data:
                raise RuntimeError(str(data["error"]))
            return data.get("result", {})

    async def refresh(self) -> None:
        try:
            res = await self.request("tools/list", {})
            self.tools = res.get("tools", [])
        except Exception:
            self.tools = []
        try:
            rres = await self.request("resources/list", {})
            self.resources = rres.get("resources", [])
        except Exception:
            self.resources = []

    async def call_tool(self, tool_name: str, arguments: dict[str, Any]) -> dict[str, Any]:
        return await self.request("tools/call", {"name": tool_name, "arguments": arguments}, timeout=30.0)

    async def close(self) -> None:
        return None


class MCPManager:
    def __init__(self) -> None:
        self._sessions: dict[str, MCPStdioSession | MCPHttpSession] = {}
        self._errors: dict[str, str] = {}

    async def connect(self, server_cfg: dict[str, Any]) -> dict[str, Any]:
        sid = server_cfg["id"]
        await self.disconnect(sid)
        transport = (server_cfg.get("transport") or "stdio").lower()
        session: MCPStdioSession | MCPHttpSession = (
            MCPHttpSession(server_cfg) if transport == "http" else MCPStdioSession(server_cfg)
        )
        try:
            info = await session.connect()
            self._sessions[sid] = session
            self._errors.pop(sid, None)
            return info
        except Exception as exc:
            await session.close()
            self._errors[sid] = str(exc)
            raise

    async def disconnect(self, server_id: str) -> None:
        sess = self._sessions.pop(server_id, None)
        if sess:
            await sess.close()

    async def disconnect_all(self) -> None:
        for sid in list(self._sessions.keys()):
            await self.disconnect(sid)

    def get_status(self, server_id: str) -> dict[str, Any]:
        sess = self._sessions.get(server_id)
        if not sess:
            return {"connected": False, "tools": [], "resources": [], "error": self._errors.get(server_id, "")}
        return {
            "connected": True,
            "server_info": sess.server_info,
            "tools": sess.tools,
            "resources": sess.resources,
            "error": "",
        }

    def list_all_tool_schemas(self) -> list[dict[str, Any]]:
        schemas: list[dict[str, Any]] = []
        for sid, sess in self._sessions.items():
            safe_sid = "".join(ch if ch.isalnum() or ch == "_" else "_" for ch in sid)
            for t in sess.tools:
                tname = t.get("name", "")
                if not tname:
                    continue
                schemas.append(
                    {
                        "name": f"mcp__{safe_sid}__{tname}",
                        "mcp_server_id": sid,
                        "mcp_tool_name": tname,
                        "description": f"[MCP:{sess.cfg.get('name', sid)}] {t.get('description', '')}".strip(),
                        "parameters": t.get("inputSchema") or {"type": "object", "properties": {}},
                    }
                )
        return schemas

    async def call_tool(
        self,
        server_id: str,
        tool_name: str,
        arguments: dict[str, Any],
        tier: str = "user",
        hipaa_enabled: bool = False,
    ) -> dict[str, Any]:
        qualified = f"mcp__{server_id}__{tool_name}"
        verdict = evaluate_policy(
            event="tool.check",
            tool=qualified,
            payload=json.dumps(arguments),
            tier=tier,
            hipaa_enabled=hipaa_enabled,
        )
        if verdict["decision"] == "deny":
            return {"ok": False, "denied": True, "policy": verdict, "error": verdict["reason"]}
        sess = self._sessions.get(server_id)
        if not sess:
            return {"ok": False, "error": f"MCP server '{server_id}' is not connected."}
        try:
            result = await sess.call_tool(tool_name, arguments)
            return {"ok": True, "result": result}
        except Exception as exc:
            return {"ok": False, "error": str(exc)}
