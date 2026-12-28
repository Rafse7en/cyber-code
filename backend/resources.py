"""Real-time System Resource Monitor (CPU, RAM, Disk, GPU VRAM) + Local AI Auto-Discovery."""
from __future__ import annotations

import shutil
import subprocess
import time
from pathlib import Path
from typing import Any

import httpx
import psutil

_CACHE: dict[str, Any] = {"ts": 0.0, "data": None}


def _query_nvidia_gpu() -> list[dict[str, Any]]:
    try:
        proc = subprocess.run(
            [
                "nvidia-smi",
                "--query-gpu=name,memory.used,memory.total,utilization.gpu,temperature.gpu",
                "--format=csv,noheader,nounits",
            ],
            capture_output=True,
            text=True,
            timeout=2.0,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        if proc.returncode != 0 or not proc.stdout.strip():
            return []
        gpus: list[dict[str, Any]] = []
        for line in proc.stdout.strip().splitlines():
            parts = [p.strip() for p in line.split(",")]
            if len(parts) < 4:
                continue
            used_mb = float(parts[1])
            total_mb = max(1.0, float(parts[2]))
            util = float(parts[3]) if parts[3].replace(".", "", 1).isdigit() else 0.0
            temp = int(float(parts[4])) if len(parts) > 4 and parts[4].replace(".", "", 1).isdigit() else None
            gpus.append(
                {
                    "name": parts[0],
                    "vram_used_gb": round(used_mb / 1024.0, 2),
                    "vram_total_gb": round(total_mb / 1024.0, 2),
                    "vram_percent": round((used_mb / total_mb) * 100.0, 1),
                    "gpu_percent": round(util, 1),
                    "temp_c": temp,
                }
            )
        return gpus
    except Exception:
        return []


def get_system_resources(workspace: str | None = None) -> dict[str, Any]:
    now = time.time()
    if _CACHE["data"] is not None and (now - _CACHE["ts"]) < 1.5:
        return _CACHE["data"]

    vm = psutil.virtual_memory()
    cpu_pct = psutil.cpu_percent(interval=None)
    cpu_cores = psutil.cpu_count(logical=True) or 1

    target_path = workspace if workspace and Path(workspace).exists() else str(Path.cwd())
    try:
        du = shutil.disk_usage(target_path)
        disk_total_gb = round(du.total / (1024**3), 1)
        disk_free_gb = round(du.free / (1024**3), 1)
        disk_used_gb = round(du.used / (1024**3), 1)
        disk_pct = round((du.used / max(1, du.total)) * 100.0, 1)
    except Exception:
        disk_total_gb = disk_free_gb = disk_used_gb = disk_pct = 0.0

    gpus = _query_nvidia_gpu()
    data = {
        "cpu_percent": round(cpu_pct, 1),
        "cpu_cores": cpu_cores,
        "ram_used_gb": round((vm.total - vm.available) / (1024**3), 2),
        "ram_total_gb": round(vm.total / (1024**3), 2),
        "ram_percent": round(vm.percent, 1),
        "disk_free_gb": disk_free_gb,
        "disk_used_gb": disk_used_gb,
        "disk_total_gb": disk_total_gb,
        "disk_percent": disk_pct,
        "gpus": gpus,
        "gpu": gpus[0] if gpus else None,
    }
    _CACHE["ts"] = now
    _CACHE["data"] = data
    return data


LOCAL_ENDPOINTS = [
    {"id": "ollama-local", "name": "Ollama (Local)", "kind": "ollama", "base_url": "http://127.0.0.1:11434/v1", "probe": "http://127.0.0.1:11434/v1/models"},
    {"id": "lmstudio-local", "name": "LM Studio (Local)", "kind": "lmstudio", "base_url": "http://127.0.0.1:1234/v1", "probe": "http://127.0.0.1:1234/v1/models"},
    {"id": "vllm-local", "name": "vLLM (Local :8000)", "kind": "custom", "base_url": "http://127.0.0.1:8000/v1", "probe": "http://127.0.0.1:8000/v1/models"},
    {"id": "llamacpp-local", "name": "llama.cpp (Local :8080)", "kind": "custom", "base_url": "http://127.0.0.1:8080/v1", "probe": "http://127.0.0.1:8080/v1/models"},
]


async def discover_local_ai() -> list[dict[str, Any]]:
    """Probe common local AI ports and return online engines with their loaded models."""
    found: list[dict[str, Any]] = []
    async with httpx.AsyncClient(timeout=1.4, trust_env=False) as client:
        for ep in LOCAL_ENDPOINTS:
            try:
                resp = await client.get(ep["probe"])
                if resp.status_code < 400:
                    payload = resp.json()
                    models = [m["id"] for m in payload.get("data", []) if isinstance(m, dict) and m.get("id")]
                    found.append(
                        {
                            "id": ep["id"],
                            "name": ep["name"],
                            "kind": ep["kind"],
                            "base_url": ep["base_url"],
                            "online": True,
                            "models": models[:25],
                        }
                    )
            except Exception:
                continue
    return found


KNOWN_CONTEXT_WINDOWS: list[tuple[str, int]] = [
    ("gemini-2.5", 1_048_576),
    ("gemini-2.0", 1_048_576),
    ("gemini-1.5-pro", 2_097_152),
    ("gemini-1.5", 1_048_576),
    ("gpt-4.1", 1_047_576),
    ("gpt-5", 400_000),
    ("claude-sonnet-4", 200_000),
    ("claude-opus-4", 200_000),
    ("claude-3-7", 200_000),
    ("claude-3-5", 200_000),
    ("claude-3", 200_000),
    ("o3", 200_000),
    ("o4", 200_000),
    ("gpt-4o", 128_000),
    ("deepseek", 128_000),
    ("qwen3", 128_000),
    ("qwen2.5", 128_000),
    ("llama-3.3", 128_000),
    ("llama3.2", 128_000),
    ("llama3.1", 128_000),
    ("gemma-3", 128_000),
    ("mistral", 128_000),
]


async def detect_model_context_limit(provider: dict[str, Any] | None, model: str) -> dict[str, Any]:
    """Auto-detect the real context window for local (LM Studio, Ollama) or cloud models."""
    mdl = (model or "").strip()
    mdl_l = mdl.lower()
    kind = (provider.get("kind") or "").lower() if provider else ""
    base_url = (provider.get("base_url") or "").rstrip("/") if provider else ""

    # 1. LM Studio exposes exact loaded_context_length / max_context_length on /api/v0/models
    if kind == "lmstudio" or ":1234" in base_url:
        root_url = base_url[:-3] if base_url.endswith("/v1") else base_url
        try:
            async with httpx.AsyncClient(timeout=2.0) as client:
                r = await client.get(f"{root_url}/api/v0/models")
                if r.status_code < 400:
                    for item in r.json().get("data", []):
                        if item.get("id") == mdl or (not mdl and item.get("state") == "loaded"):
                            ctx = item.get("loaded_context_length") or item.get("max_context_length")
                            if isinstance(ctx, int) and ctx >= 1024:
                                return {
                                    "context_limit": ctx,
                                    "source": "lmstudio-live",
                                    "max_context_length": item.get("max_context_length") or ctx,
                                }
        except Exception:
            pass

    # 2. Ollama exposes model_info.*.context_length on POST /api/show
    if kind == "ollama" or ":11434" in base_url:
        root_url = base_url[:-3] if base_url.endswith("/v1") else base_url
        try:
            async with httpx.AsyncClient(timeout=2.5) as client:
                r = await client.post(f"{root_url}/api/show", json={"name": mdl})
                if r.status_code < 400:
                    info = r.json().get("model_info") or {}
                    for k, v in info.items():
                        if k.endswith(".context_length") and isinstance(v, int) and v >= 1024:
                            return {"context_limit": v, "source": "ollama-live", "max_context_length": v}
        except Exception:
            pass

    # 3. Cloud / known model catalog lookup
    for prefix, limit in KNOWN_CONTEXT_WINDOWS:
        if prefix in mdl_l:
            return {"context_limit": limit, "source": "model-catalog", "max_context_length": limit}

    # 4. Modern sensible default (128K instead of cramped 32K)
    return {"context_limit": 128_000, "source": "default", "max_context_length": 128_000}
