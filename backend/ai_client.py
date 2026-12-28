"""Unified async streaming + thinking-block parser + tool-calling AI client for all local and cloud models."""
from __future__ import annotations

import asyncio
import json
import time
from typing import Any, AsyncIterator

import httpx

from .mcp_client import MCPManager
from .storage import CyberStore
from .subagents import SUBAGENT_TOOL_SCHEMAS, SubagentManager
from .tools import BUILTIN_TOOL_SCHEMAS, execute_builtin_tool


class ThinkStreamSplitter:
    """Streaming state machine that cleanly separates <think>...</think> blocks from normal answer text."""

    OPEN_TAG = "<think>"
    CLOSE_TAG = "</think>"

    def __init__(self) -> None:
        self.in_think = False
        self.buf = ""

    def feed(self, chunk: str) -> list[tuple[str, str]]:
        """Returns a list of ('thinking' | 'token', text) pairs."""
        self.buf += chunk
        events: list[tuple[str, str]] = []
        while self.buf:
            if not self.in_think:
                idx = self.buf.lower().find(self.OPEN_TAG)
                if idx != -1:
                    if idx > 0:
                        events.append(("token", self.buf[:idx]))
                    self.buf = self.buf[idx + len(self.OPEN_TAG) :]
                    self.in_think = True
                    continue
                # Hold back possible partial "<think>" prefix at end of buffer
                hold = 0
                low = self.buf.lower()
                for n in range(1, len(self.OPEN_TAG)):
                    if low.endswith(self.OPEN_TAG[:n]):
                        hold = n
                emit = self.buf[: len(self.buf) - hold] if hold else self.buf
                if emit:
                    events.append(("token", emit))
                self.buf = self.buf[len(emit) :]
                break
            else:
                idx = self.buf.lower().find(self.CLOSE_TAG)
                if idx != -1:
                    if idx > 0:
                        events.append(("thinking", self.buf[:idx]))
                    self.buf = self.buf[idx + len(self.CLOSE_TAG) :]
                    self.in_think = False
                    continue
                hold = 0
                low = self.buf.lower()
                for n in range(1, len(self.CLOSE_TAG)):
                    if low.endswith(self.CLOSE_TAG[:n]):
                        hold = n
                emit = self.buf[: len(self.buf) - hold] if hold else self.buf
                if emit:
                    events.append(("thinking", emit))
                self.buf = self.buf[len(emit) :]
                break
        return events

    def flush(self) -> list[tuple[str, str]]:
        if not self.buf:
            return []
        kind = "thinking" if self.in_think else "token"
        out = [(kind, self.buf)]
        self.buf = ""
        return out


def _parse_data_url(data_url: str) -> tuple[str, str]:
    """Split 'data:image/png;base64,...' -> ('image/png', '<b64>')."""
    if data_url.startswith("data:") and "," in data_url:
        head, b64 = data_url.split(",", 1)
        mime = head[5:].split(";")[0] or "image/png"
        return mime, b64
    return "image/png", data_url


def _template_safe_messages(system_prompt: str, memory_text: str, compaction_summary: str, history: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Keep a single leading system prompt (so local Gemma/Qwen/LM Studio templates never throw 500) + multimodal images."""
    sys_parts = [p.strip() for p in (system_prompt, f"Saved Project Memory:\n{memory_text}" if memory_text.strip() else "") if p and p.strip()]
    messages: list[dict[str, Any]] = []
    if sys_parts:
        messages.append({"role": "system", "content": "\n\n".join(sys_parts)})
    if compaction_summary.strip():
        messages.append({"role": "user", "content": f"[Earlier conversation summary]\n{compaction_summary.strip()}"})
        messages.append({"role": "assistant", "content": "Understood, I have the summary of our earlier conversation."})
    for m in history[-28:]:
        if m.get("excluded"):
            continue
        if m["role"] not in ("user", "assistant"):
            continue
        imgs = [a for a in (m.get("attachments") or []) if a.get("kind") == "image" and a.get("data_url")]
        if m["role"] == "user" and imgs:
            parts: list[dict[str, Any]] = [{"type": "text", "text": m["content"]}]
            for img in imgs:
                parts.append({"type": "image_url", "image_url": {"url": img["data_url"]}})
            messages.append({"role": "user", "content": parts})
        else:
            messages.append({"role": m["role"], "content": m["content"]})
    return messages


def _sanitize_gemini_schema(schema: Any) -> Any:
    """Clean JSON Schema into Gemini OpenAPI functionDeclaration subset."""
    if not isinstance(schema, dict):
        return {"type": "OBJECT", "properties": {}}
    type_map = {
        "object": "OBJECT",
        "string": "STRING",
        "integer": "INTEGER",
        "number": "NUMBER",
        "boolean": "BOOLEAN",
        "array": "ARRAY",
    }
    raw_type = str(schema.get("type", "object")).lower()
    out: dict[str, Any] = {"type": type_map.get(raw_type, "STRING")}
    if schema.get("description"):
        out["description"] = str(schema["description"])
    if out["type"] == "OBJECT":
        props = schema.get("properties") or {}
        if props:
            out["properties"] = {k: _sanitize_gemini_schema(v) for k, v in props.items()}
        else:
            out["properties"] = {"_unused": {"type": "STRING", "description": "Optional placeholder"}}
        if schema.get("required"):
            out["required"] = [r for r in schema["required"] if r in out["properties"]]
    elif out["type"] == "ARRAY" and schema.get("items"):
        out["items"] = _sanitize_gemini_schema(schema["items"])
    return out


def _to_gemini_tools(tools: list[dict[str, Any]]) -> list[dict[str, Any]]:
    if not tools:
        return []
    decls = [
        {
            "name": t["name"],
            "description": t.get("description", ""),
            "parameters": _sanitize_gemini_schema(t.get("parameters", {"type": "object", "properties": {}})),
        }
        for t in tools
    ]
    return [{"functionDeclarations": decls}]


async def list_provider_models(provider: dict[str, Any]) -> list[str]:
    kind = (provider.get("kind") or "custom").lower()
    base_url = (provider.get("base_url") or "").rstrip("/")
    api_key = provider.get("api_key") or ""

    if kind == "anthropic":
        return ["claude-sonnet-4-20250514", "claude-3-7-sonnet-latest", "claude-3-5-haiku-latest"]

    if kind == "gemini":
        if not api_key:
            return ["gemini-2.5-flash", "gemini-2.5-pro", "gemini-2.0-flash"]
        url = f"{base_url}/v1beta/models?key={api_key}"
        async with httpx.AsyncClient(timeout=8.0) as client:
            r = await client.get(url)
            r.raise_for_status()
            models = [
                m["name"].replace("models/", "")
                for m in r.json().get("models", [])
                if "generateContent" in (m.get("supportedGenerationMethods") or [])
            ]
            return models[:30] or ["gemini-2.5-flash", "gemini-2.5-pro"]

    headers: dict[str, str] = {}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"
    async with httpx.AsyncClient(timeout=8.0) as client:
        r = await client.get(f"{base_url}/models", headers=headers)
        r.raise_for_status()
        data = r.json().get("data", [])
        ids = [m["id"] for m in data if isinstance(m, dict) and m.get("id")]
        return sorted(ids)[:50]


async def test_provider_connection(provider: dict[str, Any]) -> dict[str, Any]:
    kind = (provider.get("kind") or "custom").lower()
    if not provider.get("is_local") and not provider.get("api_key"):
        return {"ok": False, "error": "Please enter an API key for this cloud provider first."}
    try:
        if kind == "anthropic":
            headers = {"x-api-key": provider["api_key"], "anthropic-version": "2023-06-01", "content-type": "application/json"}
            async with httpx.AsyncClient(timeout=8.0) as client:
                r = await client.get(f"{provider['base_url'].rstrip('/')}/v1/models", headers=headers)
                if r.status_code < 400:
                    models = [m.get("id") for m in r.json().get("data", []) if m.get("id")]
                    return {"ok": True, "models": models[:25]}
                return {"ok": False, "error": f"HTTP {r.status_code}: {r.text[:200]}"}
        models = await list_provider_models(provider)
        return {"ok": True, "models": models}
    except Exception as exc:
        return {"ok": False, "error": str(exc)}


def _build_all_tools(mcp_manager: MCPManager, allow_subagents: bool = False) -> list[dict[str, Any]]:
    base = list(BUILTIN_TOOL_SCHEMAS) + mcp_manager.list_all_tool_schemas()
    if allow_subagents:
        base.extend(SUBAGENT_TOOL_SCHEMAS)
    return base


def _to_openai_tools(tools: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [
        {
            "type": "function",
            "function": {
                "name": t["name"],
                "description": t.get("description", ""),
                "parameters": t.get("parameters", {"type": "object", "properties": {}}),
            },
        }
        for t in tools
    ]


def _to_anthropic_tools(tools: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [
        {"name": t["name"], "description": t.get("description", ""), "input_schema": t.get("parameters", {"type": "object", "properties": {}})}
        for t in tools
    ]


async def _dispatch_tool(
    name: str,
    arguments: dict[str, Any],
    workspace: str,
    mcp_manager: MCPManager,
    tier: str,
    hipaa_enabled: bool,
    store: CyberStore | None = None,
    subagent_manager: SubagentManager | None = None,
    parent_thread_id: str = "",
    provider_id: str = "",
    model: str = "",
) -> dict[str, Any]:
    if subagent_manager is not None:
        if name == "spawn_subagent":
            res = await subagent_manager.spawn_and_wait(
                parent_thread_id=parent_thread_id,
                role=str(arguments.get("role") or "Specialist"),
                task_prompt=str(arguments.get("task") or ""),
                workspace=workspace,
                provider_id=str(arguments.get("provider_id") or provider_id),
                model=str(arguments.get("model") or model),
                tier=tier,
                hipaa_enabled=hipaa_enabled,
            )
            return {"ok": res.get("status") == "completed", "subagent": res}
        if name == "spawn_parallel_subagents":
            results = await subagent_manager.spawn_parallel(
                parent_thread_id=parent_thread_id,
                specs=arguments.get("tasks") or [],
                workspace=workspace,
                provider_id=provider_id,
                model=model,
                tier=tier,
                hipaa_enabled=hipaa_enabled,
            )
            return {"ok": True, "subagents": results}
        if name == "list_subagents" and store is not None:
            return {"ok": True, "subagents": store.list_subagents(parent_thread_id)}

    for s in mcp_manager.list_all_tool_schemas():
        if s["name"] == name:
            return await mcp_manager.call_tool(
                s["mcp_server_id"], s["mcp_tool_name"], arguments, tier=tier, hipaa_enabled=hipaa_enabled
            )
    return await execute_builtin_tool(name, arguments, workspace, tier=tier, hipaa_enabled=hipaa_enabled, store=store)


async def summarize_conversation(provider: dict[str, Any] | None, model: str, messages: list[dict[str, Any]]) -> str:
    """Create a concise factual summary of older messages to compact context."""
    active = [m for m in messages if not m.get("excluded") and m["role"] in ("user", "assistant")]
    if not active:
        return ""
    transcript = "\n\n".join(f"{m['role'].upper()}: {m['content'][:1200]}" for m in active)
    # Deterministic local fallback if no remote/local AI reachable
    fallback = "Key points from earlier messages:\n" + "\n".join(
        f"- {m['role']}: {m['content'].splitlines()[0][:140]}" for m in active[-8:]
    )
    if not provider or (not provider.get("is_local") and not provider.get("api_key")):
        return fallback
    kind = (provider.get("kind") or "custom").lower()
    if kind in ("anthropic", "gemini"):
        return fallback
    try:
        headers = {"Content-Type": "application/json"}
        if provider.get("api_key"):
            headers["Authorization"] = f"Bearer {provider['api_key']}"
        body = {
            "model": model,
            "stream": False,
            "messages": [
                {"role": "system", "content": "Summarize this coding conversation concisely. Preserve goals, file paths, decisions, and open tasks."},
                {"role": "user", "content": transcript[:14000]},
            ],
        }
        async with httpx.AsyncClient(timeout=25.0) as client:
            r = await client.post(f"{provider['base_url'].rstrip('/')}/chat/completions", headers=headers, json=body)
            if r.status_code < 400:
                raw = (r.json().get("choices") or [{}])[0].get("message", {}).get("content", "")
                splitter = ThinkStreamSplitter()
                clean = "".join(t for k, t in splitter.feed(raw) + splitter.flush() if k == "token").strip()
                if clean:
                    return clean
    except Exception:
        pass
    return fallback


async def stream_agent_turn(
    provider: dict[str, Any] | None,
    model: str,
    system_prompt: str,
    history: list[dict[str, Any]],
    workspace: str,
    mcp_manager: MCPManager,
    tier: str,
    hipaa_enabled: bool,
    cancel_event: asyncio.Event,
    store: CyberStore | None = None,
    memory_text: str = "",
    compaction_summary: str = "",
    subagent_manager: SubagentManager | None = None,
    parent_thread_id: str = "",
    allow_subagents: bool = True,
) -> AsyncIterator[dict[str, Any]]:
    t0 = time.perf_counter()
    if not provider:
        yield {"type": "error", "message": "No AI model selected. Click 'Model & API' in the top bar to pick a local model or enter an API key."}
        return

    kind = (provider.get("kind") or "custom").lower()
    if not provider.get("is_local") and not provider.get("api_key"):
        yield {
            "type": "token",
            "text": (
                f"[Offline Preview: {provider['name']} has no API key yet]\n\n"
                "Click **Model & API** in the top bar to paste an API key or click **Scan Local Models** to auto-connect Ollama / LM Studio."
            ),
        }
        yield {"type": "done", "mode": "simulation", "elapsed_s": round(time.perf_counter() - t0, 2), "tok_per_s": 0}
        return

    tools = _build_all_tools(mcp_manager, allow_subagents=allow_subagents and subagent_manager is not None)
    ctx_kwargs = {
        "subagent_manager": subagent_manager if allow_subagents else None,
        "parent_thread_id": parent_thread_id,
    }
    if kind == "anthropic":
        async for ev in _stream_anthropic(
            provider, model, system_prompt, memory_text, compaction_summary, history, tools, workspace, mcp_manager, tier, hipaa_enabled, cancel_event, store, t0, **ctx_kwargs
        ):
            yield ev
    elif kind == "gemini":
        async for ev in _stream_gemini(
            provider, model, system_prompt, memory_text, compaction_summary, history, tools, workspace, mcp_manager, tier, hipaa_enabled, cancel_event, store, t0, **ctx_kwargs
        ):
            yield ev
    else:
        async for ev in _stream_openai_compat(
            provider, model, system_prompt, memory_text, compaction_summary, history, tools, workspace, mcp_manager, tier, hipaa_enabled, cancel_event, store, t0, **ctx_kwargs
        ):
            yield ev


async def _stream_openai_compat(
    provider: dict[str, Any],
    model: str,
    system_prompt: str,
    memory_text: str,
    compaction_summary: str,
    history: list[dict[str, Any]],
    tools: list[dict[str, Any]],
    workspace: str,
    mcp_manager: MCPManager,
    tier: str,
    hipaa_enabled: bool,
    cancel_event: asyncio.Event,
    store: CyberStore | None,
    t0: float,
    subagent_manager: SubagentManager | None = None,
    parent_thread_id: str = "",
) -> AsyncIterator[dict[str, Any]]:
    base_url = provider["base_url"].rstrip("/")
    headers = {"Content-Type": "application/json"}
    if provider.get("api_key"):
        headers["Authorization"] = f"Bearer {provider['api_key']}"

    messages = _template_safe_messages(system_prompt, memory_text, compaction_summary, history)
    oa_tools = _to_openai_tools(tools)
    char_count = 0

    async with httpx.AsyncClient(timeout=httpx.Timeout(120.0, connect=10.0)) as client:
        for _round in range(6):
            if cancel_event.is_set():
                yield {"type": "aborted"}
                return
            yield {"type": "thinking", "hub": "nexus"}
            body: dict[str, Any] = {"model": model, "messages": messages, "stream": True}
            if oa_tools:
                body["tools"] = oa_tools

            assistant_text = ""
            tool_calls_acc: dict[int, dict[str, Any]] = {}
            splitter = ThinkStreamSplitter()

            try:
                async with client.stream("POST", f"{base_url}/chat/completions", headers=headers, json=body) as resp:
                    if resp.status_code >= 400:
                        err_body = (await resp.aread()).decode("utf-8", errors="ignore")
                        if resp.status_code == 400 and oa_tools and "tool" in err_body.lower():
                            oa_tools = []
                            continue
                        yield {"type": "error", "message": f"{provider['name']} error (HTTP {resp.status_code}): {err_body[:320]}"}
                        return

                    async for line in resp.aiter_lines():
                        if cancel_event.is_set():
                            yield {"type": "aborted"}
                            return
                        if not line.startswith("data:"):
                            continue
                        data_str = line[5:].strip()
                        if data_str == "[DONE]":
                            break
                        try:
                            chunk = json.loads(data_str)
                        except json.JSONDecodeError:
                            continue
                        choices = chunk.get("choices") or []
                        if not choices:
                            continue
                        delta = choices[0].get("delta") or {}

                        # Explicit reasoning_content / reasoning field (DeepSeek, Qwen, LM Studio, Ollama)
                        rc = delta.get("reasoning_content") or delta.get("reasoning")
                        if rc:
                            char_count += len(rc)
                            yield {"type": "thinking_token", "text": rc}

                        if delta.get("content"):
                            for kind_ev, txt in splitter.feed(delta["content"]):
                                char_count += len(txt)
                                if kind_ev == "thinking":
                                    yield {"type": "thinking_token", "text": txt}
                                else:
                                    assistant_text += txt
                                    yield {"type": "token", "text": txt}

                        for tc in delta.get("tool_calls") or []:
                            idx = int(tc.get("index", 0))
                            slot = tool_calls_acc.setdefault(idx, {"id": tc.get("id") or f"call_{idx}", "name": "", "arguments": ""})
                            if tc.get("id"):
                                slot["id"] = tc["id"]
                            fn = tc.get("function") or {}
                            if fn.get("name"):
                                slot["name"] += fn["name"]
                            if fn.get("arguments"):
                                slot["arguments"] += fn["arguments"]

                    for kind_ev, txt in splitter.flush():
                        if kind_ev == "thinking":
                            yield {"type": "thinking_token", "text": txt}
                        else:
                            assistant_text += txt
                            yield {"type": "token", "text": txt}
            except httpx.ConnectError:
                yield {
                    "type": "error",
                    "message": f"Could not reach {provider['name']} at {base_url}. Make sure your local AI app (Ollama or LM Studio) is running, or pick another model in 'Model & API'.",
                }
                return
            except Exception as exc:
                yield {"type": "error", "message": f"{provider['name']} error: {exc}"}
                return

            if not tool_calls_acc:
                elapsed = max(0.05, time.perf_counter() - t0)
                est_toks = max(1, char_count // 4)
                yield {"type": "done", "mode": "live", "elapsed_s": round(elapsed, 2), "tok_per_s": round(est_toks / elapsed, 1)}
                return

            ordered_calls = [tool_calls_acc[k] for k in sorted(tool_calls_acc.keys())]
            messages.append(
                {
                    "role": "assistant",
                    "content": assistant_text or None,
                    "tool_calls": [
                        {"id": c["id"], "type": "function", "function": {"name": c["name"], "arguments": c["arguments"]}}
                        for c in ordered_calls
                    ],
                }
            )
            for c in ordered_calls:
                if cancel_event.is_set():
                    yield {"type": "aborted"}
                    return
                try:
                    parsed_args = json.loads(c["arguments"]) if c["arguments"] else {}
                except json.JSONDecodeError:
                    parsed_args = {}
                yield {"type": "tool_start", "name": c["name"], "arguments": parsed_args}
                result = await _dispatch_tool(
                    c["name"], parsed_args, workspace, mcp_manager, tier, hipaa_enabled,
                    store=store, subagent_manager=subagent_manager, parent_thread_id=parent_thread_id,
                    provider_id=provider["id"], model=model,
                )
                if result.get("denied"):
                    yield {"type": "policy_deny", "name": c["name"], "reason": result.get("error", "Blocked by Safety Rule")}
                yield {"type": "tool_result", "name": c["name"], "result": result}
                messages.append({"role": "tool", "tool_call_id": c["id"], "content": json.dumps(result)[:12000]})

    elapsed = max(0.05, time.perf_counter() - t0)
    est_toks = max(1, char_count // 4)
    yield {"type": "done", "mode": "live", "elapsed_s": round(elapsed, 2), "tok_per_s": round(est_toks / elapsed, 1)}


async def _stream_anthropic(
    provider: dict[str, Any],
    model: str,
    system_prompt: str,
    memory_text: str,
    compaction_summary: str,
    history: list[dict[str, Any]],
    tools: list[dict[str, Any]],
    workspace: str,
    mcp_manager: MCPManager,
    tier: str,
    hipaa_enabled: bool,
    cancel_event: asyncio.Event,
    store: CyberStore | None,
    t0: float,
    subagent_manager: SubagentManager | None = None,
    parent_thread_id: str = "",
) -> AsyncIterator[dict[str, Any]]:
    base_url = provider["base_url"].rstrip("/")
    headers = {"x-api-key": provider["api_key"], "anthropic-version": "2023-06-01", "content-type": "application/json"}
    sys_full = system_prompt + (f"\n\nSaved Project Memory:\n{memory_text}" if memory_text.strip() else "")
    messages = []
    for m in history[-28:]:
        if m.get("excluded") or m["role"] not in ("user", "assistant"):
            continue
        imgs = [a for a in (m.get("attachments") or []) if a.get("kind") == "image" and a.get("data_url")]
        if m["role"] == "user" and imgs:
            blocks: list[dict[str, Any]] = [{"type": "text", "text": m["content"]}]
            for img in imgs:
                mime, b64 = _parse_data_url(img["data_url"])
                blocks.append({"type": "image", "source": {"type": "base64", "media_type": mime, "data": b64}})
            messages.append({"role": "user", "content": blocks})
        else:
            messages.append({"role": m["role"], "content": m["content"]})
    if compaction_summary.strip():
        messages.insert(0, {"role": "user", "content": f"[Earlier summary]\n{compaction_summary.strip()}"})
    ant_tools = _to_anthropic_tools(tools)
    char_count = 0

    async with httpx.AsyncClient(timeout=httpx.Timeout(120.0, connect=10.0)) as client:
        for _round in range(6):
            if cancel_event.is_set():
                yield {"type": "aborted"}
                return
            yield {"type": "thinking", "hub": "nexus"}
            body = {"model": model, "max_tokens": 4096, "system": sys_full, "messages": messages, "tools": ant_tools, "stream": True}
            content_blocks: list[dict[str, Any]] = []
            current_tool: dict[str, Any] | None = None
            text_acc = ""
            splitter = ThinkStreamSplitter()

            try:
                async with client.stream("POST", f"{base_url}/v1/messages", headers=headers, json=body) as resp:
                    if resp.status_code >= 400:
                        err_body = (await resp.aread()).decode("utf-8", errors="ignore")
                        yield {"type": "error", "message": f"Anthropic error (HTTP {resp.status_code}): {err_body[:320]}"}
                        return
                    async for line in resp.aiter_lines():
                        if cancel_event.is_set():
                            yield {"type": "aborted"}
                            return
                        if not line.startswith("data:"):
                            continue
                        try:
                            ev = json.loads(line[5:].strip())
                        except json.JSONDecodeError:
                            continue
                        etype = ev.get("type")
                        if etype == "content_block_start":
                            blk = ev.get("content_block") or {}
                            if blk.get("type") == "tool_use":
                                current_tool = {"id": blk["id"], "name": blk["name"], "input_json": ""}
                        elif etype == "content_block_delta":
                            delta = ev.get("delta") or {}
                            if delta.get("type") == "thinking_delta" and delta.get("thinking"):
                                char_count += len(delta["thinking"])
                                yield {"type": "thinking_token", "text": delta["thinking"]}
                            elif delta.get("type") == "text_delta" and delta.get("text"):
                                for kind_ev, txt in splitter.feed(delta["text"]):
                                    char_count += len(txt)
                                    if kind_ev == "thinking":
                                        yield {"type": "thinking_token", "text": txt}
                                    else:
                                        text_acc += txt
                                        yield {"type": "token", "text": txt}
                            elif delta.get("type") == "input_json_delta" and current_tool is not None:
                                current_tool["input_json"] += delta.get("partial_json", "")
                        elif etype == "content_block_stop" and current_tool is not None:
                            try:
                                parsed = json.loads(current_tool["input_json"]) if current_tool["input_json"] else {}
                            except json.JSONDecodeError:
                                parsed = {}
                            content_blocks.append({"type": "tool_use", "id": current_tool["id"], "name": current_tool["name"], "input": parsed})
                            current_tool = None
                    for kind_ev, txt in splitter.flush():
                        if kind_ev == "thinking":
                            yield {"type": "thinking_token", "text": txt}
                        else:
                            text_acc += txt
                            yield {"type": "token", "text": txt}
            except Exception as exc:
                yield {"type": "error", "message": f"Anthropic error: {exc}"}
                return

            if not content_blocks:
                elapsed = max(0.05, time.perf_counter() - t0)
                yield {"type": "done", "mode": "live", "elapsed_s": round(elapsed, 2), "tok_per_s": round(max(1, char_count // 4) / elapsed, 1)}
                return

            asst_content = ([{"type": "text", "text": text_acc}] if text_acc else []) + content_blocks
            messages.append({"role": "assistant", "content": asst_content})
            tool_results = []
            for blk in content_blocks:
                yield {"type": "tool_start", "name": blk["name"], "arguments": blk["input"]}
                res = await _dispatch_tool(
                    blk["name"], blk["input"], workspace, mcp_manager, tier, hipaa_enabled,
                    store=store, subagent_manager=subagent_manager, parent_thread_id=parent_thread_id,
                    provider_id=provider["id"], model=model,
                )
                if res.get("denied"):
                    yield {"type": "policy_deny", "name": blk["name"], "reason": res.get("error", "Blocked by Safety Rule")}
                yield {"type": "tool_result", "name": blk["name"], "result": res}
                tool_results.append({"type": "tool_result", "tool_use_id": blk["id"], "content": json.dumps(res)[:12000]})
            messages.append({"role": "user", "content": tool_results})

    elapsed = max(0.05, time.perf_counter() - t0)
    yield {"type": "done", "mode": "live", "elapsed_s": round(elapsed, 2), "tok_per_s": round(max(1, char_count // 4) / elapsed, 1)}


async def _stream_gemini(
    provider: dict[str, Any],
    model: str,
    system_prompt: str,
    memory_text: str,
    compaction_summary: str,
    history: list[dict[str, Any]],
    tools: list[dict[str, Any]],
    workspace: str,
    mcp_manager: MCPManager,
    tier: str,
    hipaa_enabled: bool,
    cancel_event: asyncio.Event,
    store: CyberStore | None,
    t0: float,
    subagent_manager: SubagentManager | None = None,
    parent_thread_id: str = "",
) -> AsyncIterator[dict[str, Any]]:
    base_url = provider["base_url"].rstrip("/")
    api_key = provider["api_key"]
    url = f"{base_url}/v1beta/models/{model}:streamGenerateContent?alt=sse&key={api_key}"
    sys_full = system_prompt + (f"\n\nSaved Project Memory:\n{memory_text}" if memory_text.strip() else "")

    contents: list[dict[str, Any]] = []
    if compaction_summary.strip():
        contents.append({"role": "user", "parts": [{"text": f"[Earlier summary]\n{compaction_summary.strip()}"}]})
    for m in history[-28:]:
        if m.get("excluded") or m["role"] not in ("user", "assistant"):
            continue
        parts: list[dict[str, Any]] = [{"text": m["content"]}]
        if m["role"] == "user":
            for img in (m.get("attachments") or []):
                if img.get("kind") == "image" and img.get("data_url"):
                    mime, b64 = _parse_data_url(img["data_url"])
                    parts.append({"inlineData": {"mimeType": mime, "data": b64}})
        contents.append({"role": "model" if m["role"] == "assistant" else "user", "parts": parts})

    gem_tools = _to_gemini_tools(tools)
    char_count = 0

    async with httpx.AsyncClient(timeout=httpx.Timeout(120.0, connect=10.0)) as client:
        for _round in range(6):
            if cancel_event.is_set():
                yield {"type": "aborted"}
                return
            yield {"type": "thinking", "hub": "nexus"}
            body: dict[str, Any] = {
                "contents": contents,
                "systemInstruction": {"parts": [{"text": sys_full}]},
            }
            if gem_tools:
                body["tools"] = gem_tools

            splitter = ThinkStreamSplitter()
            model_parts: list[dict[str, Any]] = []
            fn_calls: list[dict[str, Any]] = []

            try:
                async with client.stream("POST", url, json=body) as resp:
                    if resp.status_code >= 400:
                        err_body = (await resp.aread()).decode("utf-8", errors="ignore")
                        yield {"type": "error", "message": f"Gemini error (HTTP {resp.status_code}): {err_body[:320]}"}
                        return
                    async for line in resp.aiter_lines():
                        if cancel_event.is_set():
                            yield {"type": "aborted"}
                            return
                        if not line.startswith("data:"):
                            continue
                        try:
                            chunk = json.loads(line[5:].strip())
                        except json.JSONDecodeError:
                            continue
                        for cand in chunk.get("candidates") or []:
                            for part in (cand.get("content") or {}).get("parts") or []:
                                if part.get("functionCall"):
                                    fc = part["functionCall"]
                                    fn_calls.append({"name": fc.get("name", ""), "args": fc.get("args") or {}})
                                    model_parts.append({"functionCall": fc})
                                elif part.get("thought") and part.get("text"):
                                    char_count += len(part["text"])
                                    yield {"type": "thinking_token", "text": part["text"]}
                                elif part.get("text"):
                                    model_parts.append({"text": part["text"]})
                                    for kind_ev, txt in splitter.feed(part["text"]):
                                        char_count += len(txt)
                                        yield {"type": "thinking_token" if kind_ev == "thinking" else "token", "text": txt}
                    for kind_ev, txt in splitter.flush():
                        yield {"type": "thinking_token" if kind_ev == "thinking" else "token", "text": txt}
            except Exception as exc:
                yield {"type": "error", "message": f"Gemini error: {exc}"}
                return

            if not fn_calls:
                elapsed = max(0.05, time.perf_counter() - t0)
                yield {"type": "done", "mode": "live", "elapsed_s": round(elapsed, 2), "tok_per_s": round(max(1, char_count // 4) / elapsed, 1)}
                return

            contents.append({"role": "model", "parts": model_parts})
            resp_parts: list[dict[str, Any]] = []
            for fc in fn_calls:
                if cancel_event.is_set():
                    yield {"type": "aborted"}
                    return
                yield {"type": "tool_start", "name": fc["name"], "arguments": fc["args"]}
                res = await _dispatch_tool(
                    fc["name"], fc["args"], workspace, mcp_manager, tier, hipaa_enabled,
                    store=store, subagent_manager=subagent_manager, parent_thread_id=parent_thread_id,
                    provider_id=provider["id"], model=model,
                )
                if res.get("denied"):
                    yield {"type": "policy_deny", "name": fc["name"], "reason": res.get("error", "Blocked by Safety Rule")}
                yield {"type": "tool_result", "name": fc["name"], "result": res}
                resp_parts.append({"functionResponse": {"name": fc["name"], "response": {"result": res}}})
            contents.append({"role": "user", "parts": resp_parts})

    elapsed = max(0.05, time.perf_counter() - t0)
    yield {"type": "done", "mode": "live", "elapsed_s": round(elapsed, 2), "tok_per_s": round(max(1, char_count // 4) / elapsed, 1)}
