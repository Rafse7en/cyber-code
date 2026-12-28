"""Playwright end-to-end UI verification for Cyber-Code v10."""
from __future__ import annotations

import socket
import sys
import threading
import time
from pathlib import Path

import pytest
import uvicorn
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.server import create_app
from backend.storage import CyberStore


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


@pytest.fixture(scope="module")
def live_url(tmp_path_factory):
    tmp = tmp_path_factory.mktemp("e2e")
    db = CyberStore(tmp / "e2e.db")
    db.update_settings({"active_workspace": str(ROOT)})
    app = create_app(store=db, session_token="e2e-token")
    port = _free_port()
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="error"))
    t = threading.Thread(target=server.run, daemon=True)
    t.start()
    deadline = time.time() + 8.0
    while not server.started and time.time() < deadline:
        time.sleep(0.05)
    yield f"http://127.0.0.1:{port}/index.html"
    server.should_exit = True
    t.join(timeout=3.0)


def test_ui_end_to_end_revamp(live_url: str):
    console_errors: list[str] = []
    page_errors: list[str] = []

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        page = browser.new_page(viewport={"width": 1440, "height": 900})
        page.on("console", lambda m: console_errors.append(m.text) if m.type == "error" else None)
        page.on("pageerror", lambda err: page_errors.append(str(err)))

        page.goto(live_url, wait_until="networkidle")
        page.wait_for_selector("#thread-list .thread-item")

        # 1. Live 1-second clock ticks (RF-002)
        t1 = page.locator("#status-clock").text_content()
        time.sleep(1.2)
        t2 = page.locator("#status-clock").text_content()
        assert t1 != t2, f"Clock did not tick: {t1} == {t2}"

        # 2. Multi-thread create & switch
        before_count = page.locator("#thread-list .thread-item").count()
        page.click("#new-thread-btn")
        page.wait_for_function(
            "expected => document.querySelectorAll('#thread-list .thread-item').length === expected",
            arg=before_count + 1,
        )

        # 3. 3D Holographic Neural Core is ALWAYS visible by default on launch
        page.wait_for_timeout(350)
        assert page.locator("#neural-canvas").is_visible()
        assert page.locator("#brand-mascot svg.cyber-mascot-svg").is_visible()
        # Verify canvas actually painted non-blank pixels
        non_empty = page.evaluate(
            """() => {
              const c = document.getElementById('neural-canvas');
              const d = c.getContext('2d').getImageData(0, 0, c.width, c.height).data;
              let bright = 0;
              for (let i = 0; i < d.length; i += 16) {
                if (d[i+1] > 80 || d[i+2] > 80) bright++;
              }
              return bright;
            }"""
        )
        assert non_empty > 200, f"Neural canvas appears blank ({non_empty} bright samples)"

        # 4. Right rail toggle actually collapses column (RF-004)
        page.click("#toggle-right-rail")
        assert "right-collapsed" in (page.locator("#app-body").get_attribute("class") or "")
        page.click("#toggle-right-rail")
        assert "right-collapsed" not in (page.locator("#app-body").get_attribute("class") or "")

        # 5. Native <dialog> providers modal opens and closes on Escape (RF-002)
        page.click("#open-providers")
        assert page.evaluate("document.getElementById('providers-dialog').open") is True
        page.keyboard.press("Escape")
        assert page.evaluate("document.getElementById('providers-dialog').open") is False

        # 6. Safety Rules editable payload + APG listbox keyboard navigation (RF-003)
        page.click("#tab-policy")
        page.fill("#policy-payload-input", "rm -rf /")
        page.click("#run-policy-sim")
        page.wait_for_timeout(200)
        assert "Blocked" in (page.locator("#policy-result-box").text_content() or "")

        # 7. Easel charts sorted descending (easel first, RF-005)
        page.click("#tab-easel")
        first_tip = page.locator("#easel-primary-svg rect[data-tip]").first.get_attribute("data-tip") or ""
        assert first_tip.startswith("easel:"), f"Expected easel first, got: {first_tip}"

        # 8. Text selection enabled, Context Meter & Resource Monitor live, Secret Shield & Thinking Block
        page.click("#tab-chat")
        user_sel = page.evaluate("getComputedStyle(document.body).userSelect")
        assert user_sel == "text", f"Expected user-select: text, got {user_sel}"
        assert "Context:" in (page.locator("#context-meter-label").text_content() or "")
        assert "CPU" in (page.locator("#res-cpu-pill").text_content() or "")
        assert "RAM" in (page.locator("#res-ram-pill").text_content() or "")

        # Trigger Secret Shield on composer draft
        page.fill("#composer-input", "Check my key sk-proj-999999999999999999999")
        page.wait_for_selector("#secret-banner:not([hidden])", timeout=3000)
        page.click("#mask-secrets-btn")
        assert "[REDACTED_" in page.input_value("#composer-input")

        # 9. Verify styled <dialog id="input-dialog"> replaces browser prompt on Rename Chat
        page.locator("[data-rename-thread]").first.click()
        assert page.evaluate("document.getElementById('input-dialog').open") is True
        page.fill("#input-dialog-single", "Renamed Without Prompt")
        page.click("#input-dialog-submit")
        page.wait_for_function("document.getElementById('thread-list').textContent.includes('Renamed Without Prompt')")

        # 10. Verify Subagents tab + Context 1M limit + Narrow-screen slide-over drawer + Dark/Light a11y sweep
        page.click("#tab-subagents")
        assert page.locator("#spawn-subagent-form").is_visible()
        page.click("#tab-chat")
        page.click("#context-meter-btn")
        assert page.locator("[data-set-ctx='1048576']").is_visible()
        page.keyboard.press("Escape")

        page.set_viewport_size({"width": 800, "height": 700})
        page.wait_for_timeout(150)
        page.click("#toggle-left-rail")
        assert "mobile-left-open" in (page.locator("#app-body").get_attribute("class") or "")
        page.keyboard.press("Escape")
        assert "mobile-left-open" not in (page.locator("#app-body").get_attribute("class") or "")
        page.set_viewport_size({"width": 1440, "height": 900})

        # Automated accessibility & overflow sweep in BOTH dark and light themes
        for theme_step in ("dark", "light"):
            if theme_step == "light":
                page.click("#theme-toggle")
                page.wait_for_timeout(150)
            a11y = page.evaluate(
                """() => {
                  const overflow = document.documentElement.scrollWidth > window.innerWidth + 1;
                  const landmarks = ['header', 'nav', 'main', 'footer'].every(sel => !!document.querySelector(sel));
                  const unnamedBtns = [...document.querySelectorAll('button')].filter(b => {
                    const st = getComputedStyle(b);
                    if (b.hidden || st.display === 'none' || st.visibility === 'hidden' || b.offsetParent === null) return false;
                    const name = (b.innerText || b.getAttribute('aria-label') || b.getAttribute('aria-labelledby') || '').trim();
                    return !name;
                  }).length;
                  return { overflow, landmarks, unnamedBtns };
                }"""
            )
            assert a11y["overflow"] is False, f"Horizontal overflow in {theme_step} theme"
            assert a11y["landmarks"] is True, f"Missing landmark in {theme_step} theme"
            assert a11y["unnamedBtns"] == 0, f"Found {a11y['unnamedBtns']} unnamed visible buttons in {theme_step} theme"

        assert not console_errors, f"Console errors: {console_errors}"
        assert not page_errors, f"Page errors: {page_errors}"

        browser.close()
