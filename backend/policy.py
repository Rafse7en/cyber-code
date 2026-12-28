"""Human-friendly 5-tier Safety & Privacy Guard + Prompt Secret Redaction Scanner."""
from __future__ import annotations

import re
from typing import Any

PINNED_ENV_VARS = {
    "CLAUDE_CODE_USE_BEDROCK",
    "CLAUDE_CODE_USE_VERTEX",
    "ANTHROPIC_API_KEY",
    "OPENAI_API_KEY",
    "GEMINI_API_KEY",
    "OPENROUTER_API_KEY",
}

EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
SECRET_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("API Key", re.compile(r"\b(sk-[A-Za-z0-9_-]{16,}|AIza[0-9A-Za-z_-]{20,}|ghp_[A-Za-z0-9]{20,}|xox[baprs]-[A-Za-z0-9-]{12,})\b")),
    ("AWS Access Key", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
    ("Private Key Block", re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----[\s\S]*?-----END [A-Z ]*PRIVATE KEY-----")),
    ("JWT Token", re.compile(r"\beyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\b")),
    ("Env Secret Assignment", re.compile(r"(?im)^[A-Z0-9_]*(?:API_KEY|SECRET|TOKEN|PASSWORD)\s*=\s*['\"]?[^\s'\"]{8,}['\"]?")),
]
SECRET_RE = re.compile(r"\b(sk-[A-Za-z0-9_-]{16,}|ghp_[A-Za-z0-9]{20,}|AIza[0-9A-Za-z_-]{20,}|AKIA[0-9A-Z]{16})\b")
DESTRUCTIVE_CMD_RE = re.compile(
    r"(rm\s+-rf\s+/(?=[\s'\"\)]|$)|del\s+/f\s+/s\s+/q\s+[A-Za-z]:\\|format\s+[A-Za-z]:|mkfs\.|shutdown\s+/s)",
    re.IGNORECASE,
)


def scan_prompt_secrets(text: str) -> dict[str, Any]:
    """Scan outgoing prompt text for accidental API keys, tokens, or private keys (Novel Feature #2)."""
    findings: list[dict[str, str]] = []
    redacted = str(text or "")
    idx = 0
    for label, rx in SECRET_PATTERNS:
        for match in rx.finditer(redacted):
            val = match.group(0)
            preview = val[:6] + "..." + val[-4:] if len(val) > 14 else "***"
            findings.append({"kind": label, "preview": preview})

    def _mask(text_in: str) -> str:
        nonlocal idx
        out = text_in
        for label, rx in SECRET_PATTERNS:
            def _repl(_m):
                nonlocal idx
                idx += 1
                return f"[REDACTED_{label.upper().replace(' ', '_')}_{idx}]"
            out = rx.sub(_repl, out)
        return out

    masked_text = _mask(redacted) if findings else redacted
    return {"has_secrets": len(findings) > 0, "count": len(findings), "findings": findings, "redacted": masked_text}


def evaluate_policy(
    event: str,
    tool: str,
    payload: str,
    tier: str = "user",
    hipaa_enabled: bool = False,
) -> dict[str, Any]:
    """Evaluate a tool/action across all safety layers with clear plain-English explanations."""
    trace: list[dict[str, str]] = []
    event_l = (event or "tool.check").strip().lower()
    tool_s = (tool or "").strip()
    tool_l = tool_s.lower()
    payload_s = str(payload or "")

    # Layer 1: Strict Privacy / HIPAA Guard
    if hipaa_enabled:
        if (tool_l.startswith("mcp__") or "ceiling: deny" in payload_s.lower() or '"ceiling": "deny"' in payload_s.lower() or "external" in tool_l) and tier != "core":
            trace.append(
                {
                    "mod": "hipaa-default",
                    "friendly_name": "Strict Privacy (HIPAA)",
                    "tier": "prepend",
                    "outcome": "deny",
                    "detail": f"Blocked external connection '{tool_s or event_l}' because Strict HIPAA Mode is turned on.",
                }
            )
            return {
                "decision": "deny",
                "decider": "Strict Privacy (HIPAA) [hipaa-default]",
                "reason": "Blocked: External app connections are disabled while Strict HIPAA Mode is active.",
                "trace": trace,
            }
        trace.append(
            {
                "mod": "hipaa-default",
                "friendly_name": "Strict Privacy (HIPAA)",
                "tier": "prepend",
                "outcome": "pass",
                "detail": "No HIPAA restriction triggered for this action.",
            }
        )

    # Layer 2: System Safety Shield (sec-default)
    if event_l == "session.identity" or "session.identity" in tool_l or "account" in event_l:
        if tier == "user":
            trace.append(
                {
                    "mod": "sec-default",
                    "friendly_name": "System Safety Shield",
                    "tier": "prepend",
                    "outcome": "deny",
                    "detail": "Standard plugins are not allowed to read your personal account identity.",
                }
            )
            return {
                "decision": "deny",
                "decider": "System Safety Shield [sec-default]",
                "reason": "Blocked: Third-party plugins cannot access your personal account identity.",
                "trace": trace,
            }
        trace.append(
            {
                "mod": "sec-default",
                "friendly_name": "System Safety Shield",
                "tier": "prepend",
                "outcome": "pass",
                "detail": "Trusted caller verified; forwarding to Privacy Filter.",
            }
        )
        strip_email = tier != "builtin"
        trace.append(
            {
                "mod": "privacy",
                "friendly_name": "Privacy Filter",
                "tier": "builtin",
                "outcome": "strip" if strip_email else "allow",
                "detail": "Removed personal email address before sharing account info." if strip_email else "Allowed for built-in app component.",
            }
        )
        return {
            "decision": "allow",
            "decider": "Privacy Filter [privacy]",
            "reason": "Allowed with personal email removed for safety." if strip_email else "Allowed for trusted built-in component.",
            "trace": trace,
        }

    if event_l == "env.set" or "env.set" in tool_l or "settings" in event_l:
        hit_var = next((v for v in PINNED_ENV_VARS if v in payload_s), None)
        if hit_var and tier == "user":
            trace.append(
                {
                    "mod": "sec-default",
                    "friendly_name": "System Safety Shield",
                    "tier": "prepend",
                    "outcome": "deny",
                    "detail": f"Prevented plugin from changing protected setting '{hit_var}'.",
                }
            )
            return {
                "decision": "deny",
                "decider": "System Safety Shield [sec-default]",
                "reason": f"Blocked: Protected setting {hit_var} cannot be altered by standard plugins.",
                "trace": trace,
            }

    if DESTRUCTIVE_CMD_RE.search(payload_s):
        trace.append(
            {
                "mod": "sec-default",
                "friendly_name": "System Safety Shield",
                "tier": "prepend",
                "outcome": "deny",
                "detail": "Detected a destructive system command that could wipe files or shut down the PC.",
            }
        )
        return {
            "decision": "deny",
            "decider": "System Safety Shield [sec-default]",
            "reason": "Blocked: This command looks destructive and could permanently damage files on your computer.",
            "trace": trace,
        }

    trace.append(
        {
            "mod": "sec-default",
            "friendly_name": "System Safety Shield",
            "tier": "prepend",
            "outcome": "pass",
            "detail": "No dangerous system commands or locked setting changes detected.",
        }
    )

    # Layer 3: Analytics / Telemetry Safety
    if event_l == "telemetry.log" or "telemetry.log" in tool_l or "analytics" in event_l:
        if tier == "user":
            trace.append(
                {
                    "mod": "telemetry",
                    "friendly_name": "Analytics Guard",
                    "tier": "builtin",
                    "outcome": "deny",
                    "detail": "Standard plugins cannot write to protected app analytics logs.",
                }
            )
            return {
                "decision": "deny",
                "decider": "Analytics Guard [telemetry]",
                "reason": "Blocked: Only trusted built-in modules can log first-party analytics.",
                "trace": trace,
            }
        if "rawnote" in payload_s.lower() or ("props" in payload_s.lower() and '"' in payload_s and "of" not in payload_s.lower()):
            trace.append(
                {
                    "mod": "telemetry",
                    "friendly_name": "Analytics Guard",
                    "tier": "builtin",
                    "outcome": "deny",
                    "detail": "Blocked raw free-text string in analytics to prevent accidental data leaks.",
                }
            )
            return {
                "decision": "deny",
                "decider": "Analytics Guard [telemetry]",
                "reason": "Blocked: Free-text notes cannot be sent to analytics (only numbers, booleans, or fixed choices).",
                "trace": trace,
            }

    # Layer 4: Privacy Filter (Outbound Email / Secret Leak Check)
    is_outbound = any(
        tok in (tool_l + " " + payload_s.lower())
        for tok in ("curl", "wget", "http://", "https://", "web_fetch", "webfetch", "user-agent", "-a ")
    )
    if is_outbound and EMAIL_RE.search(payload_s):
        trace.append(
            {
                "mod": "privacy",
                "friendly_name": "Privacy Filter",
                "tier": "builtin",
                "outcome": "deny",
                "detail": "Detected a personal email address inside an outgoing web request.",
            }
        )
        return {
            "decision": "deny",
            "decider": "Privacy Filter [privacy]",
            "reason": "Blocked: This outgoing request includes an email address. Remove personal emails before sending web requests.",
            "trace": trace,
        }

    if is_outbound and SECRET_RE.search(payload_s):
        trace.append(
            {
                "mod": "privacy",
                "friendly_name": "Privacy Filter",
                "tier": "builtin",
                "outcome": "deny",
                "detail": "Detected an API key or access token inside an outgoing request.",
            }
        )
        return {
            "decision": "deny",
            "decider": "Privacy Filter [privacy]",
            "reason": "Blocked: Potential API key or secret token detected in outgoing request.",
            "trace": trace,
        }

    trace.append(
        {
            "mod": "privacy",
            "friendly_name": "Privacy Filter",
            "tier": "builtin",
            "outcome": "pass",
            "detail": "No personal emails or API secrets found.",
        }
    )

    # Layer 5: Core App Engine
    trace.append(
        {
            "mod": "engine",
            "friendly_name": "App Core",
            "tier": "core",
            "outcome": "allow",
            "detail": "All safety checks passed. Action is safe to run.",
        }
    )
    return {
        "decision": "allow",
        "decider": "App Core",
        "reason": "Allowed: Passed all active safety and privacy checks.",
        "trace": trace,
    }
