#!/usr/bin/env python3
"""Mocked browser regression tests for the embedded protocol-2 pump interface.

This script never contacts a pump: it serves data/ locally and replaces WebSocket before
script.js runs.  The mock state contains every frozen protocol-2 snapshot field.
"""
from __future__ import annotations

import json
import os
import shutil
import threading
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

from playwright.sync_api import Browser, Page, sync_playwright

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data"
OUT = Path(os.environ.get("PUMP_UI_RESULTS", str(ROOT.parent / "ui-fix-results.json")))

MOCK = r"""
window.__PUMP_UI_TEST__ = true;
window.__mockConfig = window.__mockConfig || {};
window.__hiddenForTest = false;
Object.defineProperty(document, 'hidden', { configurable: true, get: () => window.__hiddenForTest });
(() => {
  const cfg = window.__mockConfig;
  const mock = window.__mock = {
    instances: [], commands: [], clientId: 7, bootId: 101, stateVersion: 10,
    controllerId: cfg.controllerId === undefined ? 0 : cfg.controllerId,
    lease: cfg.controllerId && cfg.controllerId !== 7 ? 0 : 9001,
    autoOpen: cfg.autoOpen !== false, replyGet: cfg.replyGet !== false,
    autoJogAck: cfg.autoJogAck !== false, replyStops: cfg.replyStops !== false,
    sameClaimVersion: Boolean(cfg.sameClaimVersion),
    send(ws, payload) { setTimeout(() => ws.onmessage && ws.onmessage({ data: JSON.stringify(payload) }), 0); },
    snapshot(overrides = {}) {
      const owner = this.controllerId === this.clientId;
      return {
        type: 'state', protocol: 2, bootId: this.bootId, stateVersion: this.stateVersion,
        clientId: this.clientId, controllerId: this.controllerId, lease: owner ? this.lease : 0,
        status: 'stopped', motorLocked: true, zeroed1: true, zeroed2: true,
        position1: 800, position2: -1600, manualJogActive1: false, manualJogActive2: false,
        jogId1: 0, jogId2: 0, stepsPerMM: 800, travelMin1: -152000, travelMax1: 152000,
        travelMin2: -152000, travelMax2: 152000, jogTimeoutMs: 500, controllerTimeoutMs: 2000,
        runDurationMs: 540000, runElapsedMs: 0,
        calibrations1: { BD_10mL: 1, Omnifix_10mL: 1.12 },
        calibrations2: { BD_10mL: 1, Omnifix_10mL: .93 },
        syringe1: 'BD_10mL', syringe2: 'BD_10mL', totalVolume: 9, flowRate: 1,
        ratio1: 8, ratio2: 1, ...overrides
      };
    },
    emit(ws, overrides = {}) { this.send(ws, this.snapshot(overrides)); },
    emitRaw(ws, payload) { this.send(ws, payload); }
  };
  class FakeWebSocket {
    static CONNECTING = 0; static OPEN = 1; static CLOSING = 2; static CLOSED = 3;
    constructor(url) {
      this.url = url; this.readyState = FakeWebSocket.CONNECTING; this.sent = [];
      mock.instances.push(this);
      if (mock.autoOpen) setTimeout(() => {
        if (this.readyState !== FakeWebSocket.CONNECTING) return;
        this.readyState = FakeWebSocket.OPEN; this.onopen && this.onopen({});
      }, 0);
    }
    send(raw) {
      this.sent.push(raw);
      const cmd = JSON.parse(raw); mock.commands.push(cmd);
      if (cmd.type === 'get_state' && mock.replyGet) mock.emit(this);
      if (cmd.type === 'claim_control' && mock.controllerId === 0) {
        mock.controllerId = mock.clientId; mock.lease = 9001;
        if (!mock.sameClaimVersion) mock.stateVersion += 1;
        mock.emit(this, { commandId: cmd.commandId });
      }
      if (cmd.type === 'manual_jog' && mock.autoJogAck) {
        mock.stateVersion += 1;
        mock.emit(this, { commandId: cmd.commandId, status: 'jogging', [`manualJogActive${cmd.pump}`]: true, [`jogId${cmd.pump}`]: cmd.commandId });
      }
      if (cmd.type === 'manual_stop' && mock.replyStops) {
        mock.stateVersion += 1;
        mock.emit(this, { commandId: cmd.commandId, status: 'stopped', [`manualJogActive${cmd.pump}`]: false, [`jogId${cmd.pump}`]: 0 });
      }
      if (cmd.type === 'stop_all') { mock.stateVersion += 1; mock.emit(this, { commandId: cmd.commandId, status: 'stopped' }); }
      if (cmd.type === 'release_control') { mock.controllerId = 0; mock.lease = 0; mock.stateVersion += 1; mock.emit(this, { commandId: cmd.commandId }); }
    }
    close() {
      if (this.readyState === FakeWebSocket.CLOSED) return;
      this.readyState = FakeWebSocket.CLOSED; setTimeout(() => this.onclose && this.onclose({}), 0);
    }
    forceClose() { this.close(); }
  }
  window.WebSocket = FakeWebSocket;
})();
"""


class QuietHandler(SimpleHTTPRequestHandler):
    def log_message(self, fmt: str, *args: Any) -> None:
        return


def start_server() -> tuple[ThreadingHTTPServer, str]:
    handler = lambda *args, **kwargs: QuietHandler(*args, directory=str(DATA), **kwargs)
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server, f"http://127.0.0.1:{server.server_port}/index.html"


def browser_path() -> str | None:
    supplied = os.environ.get("CHROMIUM_PATH")
    if supplied:
        return supplied
    if Path("/usr/bin/chromium").exists():
        return "/usr/bin/chromium"
    return None


def make_page(browser: Browser, url: str, config: dict[str, Any] | None = None, viewport: tuple[int, int] = (390, 844)) -> tuple[Any, Page]:
    context = browser.new_context(viewport={"width": viewport[0], "height": viewport[1]}, device_scale_factor=1, is_mobile=True, has_touch=True)
    page = context.new_page()
    if config:
        page.add_init_script(f"window.__mockConfig = {json.dumps(config)};")
    page.add_init_script(MOCK)
    page.goto(url, wait_until="load")
    return context, page


def commands(page: Page, name: str) -> list[dict[str, Any]]:
    return page.evaluate("name => window.__mock.commands.filter(c => c.type === name)", name)


def wait_owner(page: Page) -> None:
    page.wait_for_function("window.__pumpUiTest && window.__pumpUiTest.snapshot().fresh")
    if page.evaluate("window.__pumpUiTest.snapshot().controllerId === 0"):
        page.locator("#claim-control-btn").click()
    page.wait_for_function("window.__pumpUiTest && window.__pumpUiTest.snapshot().controllerId === 7 && window.__pumpUiTest.snapshot().lease === 9001")


def assert_command_shape(page: Page) -> None:
    all_commands = page.evaluate("window.__mock.commands")
    assert all(command.get("protocol") == 2 and isinstance(command.get("commandId"), int) for command in all_commands), all_commands


def emit_state(page: Page, overrides: dict[str, Any] | None = None) -> None:
    page.evaluate("overrides => { const m = window.__mock; m.stateVersion += 1; m.emit(m.instances.at(-1), overrides); }", overrides or {})


def release_control(page: Page, overrides: dict[str, Any] | None = None) -> None:
    page.evaluate(
        "overrides => { const m = window.__mock; m.controllerId = 0; m.lease = 0; m.stateVersion += 1; m.emit(m.instances.at(-1), {status: 'stopped', ...overrides}); }",
        overrides or {},
    )


def wait_text(page: Page, selector: str, needle: str) -> None:
    page.wait_for_function("([selector, needle]) => (document.querySelector(selector)?.textContent || '').includes(needle)", arg=[selector, needle])


def test_pointer_and_cancellation(browser: Browser, url: str) -> dict[str, Any]:
    context, page = make_page(browser, url)
    try:
        wait_owner(page)
        button = page.locator("#jog-forward-slow")
        button.dispatch_event("pointerdown", {"pointerId": 41, "button": 0, "pointerType": "touch", "isPrimary": True})
        page.wait_for_function("window.__mock.commands.some(c => c.type === 'manual_jog')")
        page.wait_for_timeout(130)
        button.dispatch_event("pointerup", {"pointerId": 41, "button": 0, "pointerType": "touch"})
        page.wait_for_function("window.__mock.commands.some(c => c.type === 'manual_stop')")
        assert commands(page, "manual_keepalive"), "acknowledged jog did not get 100ms keepalive"
        page.wait_for_function("window.__pumpUiTest.snapshot().state.status === 'stopped'")

        button.dispatch_event("pointerdown", {"pointerId": 42, "button": 0, "pointerType": "touch", "isPrimary": True})
        page.wait_for_timeout(20)
        button.dispatch_event("pointercancel", {"pointerId": 42, "pointerType": "touch"})
        stops_after_cancel = len(commands(page, "manual_stop"))
        assert stops_after_cancel >= 2
        page.wait_for_function("window.__pumpUiTest.snapshot().state.status === 'stopped'")

        button.dispatch_event("pointerdown", {"pointerId": 43, "button": 0, "pointerType": "touch", "isPrimary": True})
        page.wait_for_timeout(20)
        button.dispatch_event("lostpointercapture", {"pointerId": 43, "pointerType": "touch"})
        assert len(commands(page, "manual_stop")) >= stops_after_cancel + 1
        assert_command_shape(page)
        return {"manual_keepalives": len(commands(page, "manual_keepalive")), "manual_stops": len(commands(page, "manual_stop"))}
    finally:
        context.close()


def test_hidden_blur_keyboard_offline(browser: Browser, url: str) -> dict[str, Any]:
    context, page = make_page(browser, url)
    try:
        wait_owner(page)
        page.keyboard.down("ArrowRight")
        page.wait_for_function("window.__mock.commands.some(c => c.type === 'manual_jog')")
        page.keyboard.up("ArrowRight")
        page.wait_for_function("window.__mock.commands.some(c => c.type === 'manual_stop')")
        keyboard_stops = len(commands(page, "manual_stop"))
        page.wait_for_function("window.__pumpUiTest.snapshot().state.status === 'stopped'")

        page.keyboard.down("ArrowLeft")
        page.wait_for_timeout(10)
        page.evaluate("window.dispatchEvent(new Event('blur'))")
        page.wait_for_function("expected => window.__mock.commands.filter(c => c.type === 'manual_stop').length > expected", arg=keyboard_stops)

        before_hidden = len(commands(page, "release_control"))
        page.evaluate("window.__hiddenForTest = true; document.dispatchEvent(new Event('visibilitychange'))")
        page.wait_for_function("expected => window.__mock.commands.filter(c => c.type === 'release_control').length > expected", arg=before_hidden)
        hidden_commands = commands(page, "heartbeat")
        page.wait_for_timeout(160)
        assert len(commands(page, "heartbeat")) == len(hidden_commands), "heartbeat continued while hidden"

        # An offline release must not throw or leave a local hold active.
        page.evaluate("window.__mock.instances.at(-1).forceClose()")
        page.wait_for_timeout(20)
        page.evaluate("window.__hiddenForTest = false; window.dispatchEvent(new PointerEvent('pointerup', {pointerId: 999}))")
        assert page.evaluate("window.__pumpUiTest.snapshot().holds[1] === null && window.__pumpUiTest.snapshot().holds[2] === null")
        return {"keyboard_stops": keyboard_stops, "hidden_heartbeats": len(hidden_commands)}
    finally:
        context.close()


def test_state_ordering_and_release_ack(browser: Browser, url: str) -> dict[str, Any]:
    # Equal-version claim reply must be accepted based on the matching commandId.
    context, page = make_page(browser, url, {"sameClaimVersion": True})
    try:
        wait_owner(page)
        assert page.evaluate("window.__pumpUiTest.snapshot().stateVersion") == 10
        original = page.evaluate("window.__mock.instances[0]")
        _ = original
        page.evaluate("window.__mock.instances[0].forceClose()")
        page.wait_for_function("window.__mock.instances.length >= 2")
        page.wait_for_timeout(550)
        wait_owner(page)
        # A message from the retired socket cannot replace current owner state.
        page.evaluate("window.__mock.instances[0].onmessage({data: JSON.stringify(window.__mock.snapshot({controllerId: 99, lease: 0, stateVersion: 999}))})")
        page.wait_for_timeout(20)
        assert page.evaluate("window.__pumpUiTest.snapshot().controllerId") == 7

        page.evaluate("window.__mock.autoJogAck = false; window.__mock.replyStops = false")
        button = page.locator("#jog-back-slow")
        button.dispatch_event("pointerdown", {"pointerId": 77, "button": 0, "pointerType": "touch"})
        page.wait_for_function("window.__mock.commands.some(c => c.type === 'manual_jog')")
        jog = commands(page, "manual_jog")[-1]
        button.dispatch_event("pointerup", {"pointerId": 77, "button": 0, "pointerType": "touch"})
        stops_before_ack = len(commands(page, "manual_stop"))
        page.evaluate("jogId => { const ws = window.__mock.instances.at(-1); window.__mock.stateVersion += 1; window.__mock.emit(ws, { status: 'jogging', manualJogActive1: true, jogId1: jogId }); }", jog["commandId"])
        page.wait_for_function("expected => window.__mock.commands.filter(c => c.type === 'manual_stop').length > expected", arg=stops_before_ack)
        assert page.evaluate("window.__pumpUiTest.snapshot().holds[1]") is None
        return {"stale_socket_rejected": True, "release_before_ack_stops": len(commands(page, "manual_stop")) - stops_before_ack}
    finally:
        context.close()


def test_fail_closed_and_authoritative_run(browser: Browser, url: str) -> dict[str, Any]:
    context, page = make_page(browser, url)
    try:
        wait_owner(page)
        page.locator("#tab-setup").click()
        page.locator("details").nth(1).locator("summary").click()
        page.locator("#calibration-factor").fill("1.15")
        page.locator("#save-calibration-btn").click()
        page.wait_for_function("window.__mock.commands.some(c => c.type === 'set_calibration')")
        calibration = commands(page, "set_calibration")[-1]
        assert calibration["pump"] == 1 and calibration["syringe"] == "BD_10mL" and calibration["factor"] == 1.15
        page.locator("#tab-run").click()
        page.evaluate("""() => { const ws = window.__mock.instances.at(-1); window.__mock.stateVersion += 1; window.__mock.emit(ws, {status: 'dual_infusing', runDurationMs: 20000, runElapsedMs: 5000}); }""")
        page.wait_for_function("document.querySelector('#run-label').textContent === 'Infusing'")
        page.evaluate("""() => { const ws = window.__mock.instances.at(-1); window.__mock.stateVersion += 1; window.__mock.emit(ws, {status: 'dual_infusing', runDurationMs: 20000, runElapsedMs: 6000, error: 'transient telemetry error'}); }""")
        page.wait_for_function("document.querySelector('#message').textContent.includes('transient telemetry error')")
        assert page.locator("#run-label").text_content() == "Infusing"
        assert page.locator("#progress-percent").text_content() == "30%"

        page.evaluate("""() => { const ws = window.__mock.instances.at(-1); window.__mock.bootId = 202; window.__mock.stateVersion = 1; window.__mock.emit(ws, {position1: 1600}); }""")
        page.wait_for_function("window.__pumpUiTest.snapshot().bootId === 202")
        assert page.locator("#position-value").text_content() == "2.00 mm"
        return {"run_preserved_after_error": True, "boot_change_position": page.locator("#position-value").text_content(), "calibration_command": calibration}
    finally:
        context.close()


def test_observer_compatibility_and_timeouts(browser: Browser, url: str) -> dict[str, Any]:
    context, page = make_page(browser, url, {"controllerId": 88})
    try:
        page.wait_for_function("document.querySelector('#connection-status').textContent.includes('Observer')")
        assert page.locator("#infusion-btn").is_disabled()
        assert not page.locator("#stop-all-btn").is_disabled()
        observer_stop = True
        assert not commands(page, "claim_control")
        page.evaluate("window.__mock.controllerId = 0; window.__mock.stateVersion += 1; window.__mock.emit(window.__mock.instances.at(-1))")
        page.wait_for_function("window.__pumpUiTest.snapshot().controllerId === 0")
        page.wait_for_timeout(120)
        assert not commands(page, "claim_control"), "observer automatically took a released lease"
        assert not page.locator("#claim-control-btn").is_disabled()
    finally:
        context.close()

    context, page = make_page(browser, url)
    try:
        page.wait_for_function("window.__mock.instances.length > 0")
        page.evaluate("window.__mock.emitRaw(window.__mock.instances.at(-1), {type:'state', protocol:1})")
        page.wait_for_function("document.querySelector('#message').textContent.includes('protocol v2')")
        assert page.locator("#infusion-btn").is_disabled()
        compatibility = True
    finally:
        context.close()

    context, page = make_page(browser, url, {"autoOpen": False})
    try:
        page.wait_for_timeout(1900)
        assert page.locator("#infusion-btn").is_disabled()
        assert page.evaluate("window.__mock.instances.length") >= 2, "connect timeout did not use one backoff retry path"
        timeout_instances = page.evaluate("window.__mock.instances.length")
    finally:
        context.close()

    context, page = make_page(browser, url, {"replyGet": False})
    try:
        page.wait_for_timeout(1800)
        assert page.locator("#infusion-btn").is_disabled()
        assert page.locator("#message").text_content().find("stale") >= 0 or page.evaluate("window.__mock.instances.length") >= 2
        state_timeout_instances = page.evaluate("window.__mock.instances.length")
    finally:
        context.close()
    return {
        "observer_stop_live": observer_stop,
        "compatibility_fail_closed": compatibility,
        "connect_timeout_instances": timeout_instances,
        "state_timeout_instances": state_timeout_instances,
    }


def test_real_hold_navigation_and_validation(browser: Browser, url: str) -> dict[str, Any]:
    context, page = make_page(browser, url)
    try:
        wait_owner(page)
        button = page.locator("#jog-forward-slow")
        box = button.bounding_box()
        assert box
        page.mouse.move(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
        page.mouse.down()
        page.wait_for_function("window.__pumpUiTest.snapshot().state.manualJogActive1 === true")
        assert button.is_enabled(), "state acknowledgement disabled the captured hold button"
        page.wait_for_timeout(350)
        assert commands(page, "manual_keepalive"), "real held pointer lost keepalive"
        before_release = len(commands(page, "manual_stop"))
        page.mouse.up()
        page.wait_for_function("expected => window.__mock.commands.filter(c => c.type === 'manual_stop').length > expected", arg=before_release)
        page.wait_for_timeout(20)

        button.dispatch_event("pointerdown", {"pointerId": 61, "button": 0, "pointerType": "touch"})
        page.wait_for_timeout(20)
        before_switch = len(commands(page, "manual_stop"))
        page.locator('.pump-select[data-pump="2"]').click()
        assert len(commands(page, "manual_stop")) > before_switch
        assert page.evaluate("window.__pumpUiTest.snapshot().holds[1]") is None
        page.wait_for_timeout(20)

        second = page.locator("#jog-back-slow")
        second.dispatch_event("pointerdown", {"pointerId": 62, "button": 0, "pointerType": "touch"})
        page.wait_for_timeout(20)
        before_tab = len(commands(page, "manual_stop"))
        page.locator("#tab-setup").click()
        assert len(commands(page, "manual_stop")) > before_tab
        assert page.evaluate("window.__pumpUiTest.snapshot().holds[2]") is None
        page.wait_for_timeout(20)
        before_keys = len(commands(page, "manual_jog"))
        for tab in ("setup", "run"):
            page.locator(f"#tab-{tab}").click()
            page.keyboard.press("ArrowRight")
        assert len(commands(page, "manual_jog")) == before_keys, "hidden jog controls responded to arrow keys"

        page.locator("#tab-position").click()
        page.evaluate("window.__mock.autoJogAck = false")
        second.dispatch_event("pointerdown", {"pointerId": 63, "button": 0, "pointerType": "touch"})
        page.wait_for_timeout(10)
        jog = commands(page, "manual_jog")[-1]
        page.evaluate("id => {window.__mock.stateVersion += 1; window.__mock.emit(window.__mock.instances.at(-1), {commandId:id, accepted:false, error:'test_rejection'});}", jog["commandId"])
        page.wait_for_function("window.__pumpUiTest.snapshot().holds[2] === null")
        assert not second.evaluate("e => e.classList.contains('is-holding')")

        page.evaluate("window.__mock.autoJogAck = true")
        second.dispatch_event("pointerdown", {"pointerId": 64, "button": 0, "pointerType": "touch"})
        page.wait_for_timeout(30)
        page.evaluate("window.__mock.stateVersion += 1; window.__mock.emit(window.__mock.instances.at(-1), {status:'stopped', manualJogActive2:false, jogId2:0, stopReason:'jog_timeout'})")
        page.wait_for_function("window.__pumpUiTest.snapshot().holds[2] === null")
        keepalives = len(commands(page, "manual_keepalive"))
        page.wait_for_timeout(150)
        assert len(commands(page, "manual_keepalive")) == keepalives

        page.evaluate("window.__mock.stateVersion += 1; window.__mock.emit(window.__mock.instances.at(-1), {zeroed1:'false'})")
        page.wait_for_function("window.__pumpUiTest.snapshot().fresh === false")
        assert page.locator("#set-zero-btn").is_disabled()
        assert page.locator("#infusion-btn").is_disabled()
        assert page.locator("#jog-back-slow").is_disabled()
        return {"real_captured_hold": True, "navigation_releases": True, "hidden_keyboard_blocked": True,
                "rejected_and_expired_holds_cleared": True, "malformed_state_locks_controls": True}
    finally:
        context.close()


def test_equal_version_liveness(browser: Browser, url: str) -> dict[str, Any]:
    context, page = make_page(browser, url)
    try:
        wait_owner(page)
        for _ in range(4):
            page.wait_for_timeout(450)
            page.evaluate("window.__mock.emit(window.__mock.instances.at(-1))")
        page.wait_for_timeout(20)
        assert page.evaluate("window.__pumpUiTest.snapshot().fresh")
        assert page.evaluate("window.__mock.instances.length") == 1
        return {"equal_version_state_keeps_connection_fresh": True}
    finally:
        context.close()


def test_mobile_layout(browser: Browser, url: str) -> dict[str, Any]:
    metrics: dict[str, Any] = {}
    for width, height in ((375, 667), (390, 844)):
        context, page = make_page(browser, url, viewport=(width, height))
        try:
            wait_owner(page)
            per_pane: dict[str, Any] = {}
            for tab in ("position", "setup", "run"):
                page.locator(f"#tab-{tab}").click()
                metric = page.evaluate("""() => ({
                  viewport: window.innerHeight,
                  scrollHeight: document.documentElement.scrollHeight,
                  bodyScrollHeight: document.body.scrollHeight,
                  minButton: Math.min(...Array.from(document.querySelectorAll('button')).map(b => b.getBoundingClientRect().height).filter(height => height > 0))
                })""")
                assert metric["scrollHeight"] <= metric["viewport"], f"{width}x{height} {tab}: {metric}"
                assert metric["minButton"] >= 44, f"undersized button at {width}x{height}: {metric}"
                per_pane[tab] = metric
            metrics[f"{width}x{height}"] = per_pane
        finally:
            context.close()
    return metrics


def test_control_strip_and_status_line(browser: Browser, url: str) -> dict[str, Any]:
    context, page = make_page(browser, url)
    try:
        page.wait_for_function("window.__pumpUiTest && window.__pumpUiTest.snapshot().fresh")
        for tab in ("position", "setup", "run"):
            page.locator(f"#tab-{tab}").click()
            assert page.locator("#claim-control-btn").is_visible(), f"Take control hidden on the {tab} tab"
            assert page.locator("#claim-control-btn").is_enabled(), f"Take control disabled on the {tab} tab"
        free_text = page.locator("#message").text_content() or ""
        assert "Connecting" not in free_text and "Take control" in free_text, free_text
        page.locator("#claim-control-btn").click()  # claimed from the Run tab
        page.wait_for_function("window.__pumpUiTest.snapshot().controllerId === 7 && window.__pumpUiTest.snapshot().lease === 9001")
        wait_text(page, "#message", "Hold a button")
        assert not page.locator("#claim-control-btn").is_visible()
        assert page.locator("#controller-label").text_content() == "You control"
        release_control(page, {"stopReason": "stop_all"})
        wait_text(page, "#start-hint", "Take control")
        released_text = page.locator("#message").text_content() or ""
        assert "released" in released_text and "Take control" in released_text, released_text
        assert page.locator("#claim-control-btn").is_visible() and page.locator("#claim-control-btn").is_enabled()
    finally:
        context.close()

    context, page = make_page(browser, url, {"controllerId": 88})
    try:
        page.wait_for_function("document.querySelector('#connection-status').textContent.includes('Observer')")
        wait_text(page, "#message", "Another device")
        wait_text(page, "#start-hint", "Another device")
        assert page.locator("#claim-control-btn").is_disabled()
        assert not page.locator("#stop-all-btn").is_disabled()
    finally:
        context.close()

    context, page = make_page(browser, url, {"autoOpen": False})
    try:
        wait_text(page, "#message", "Connecting to the pump")
        assert page.locator("#infusion-btn").is_disabled()
    finally:
        context.close()
    return {"claim_reachable_on_every_tab": True, "status_line_follows_state": True, "observer_text": True, "connecting_text": True}


def test_start_hint_matches_start_button(browser: Browser, url: str) -> dict[str, Any]:
    context, page = make_page(browser, url)
    try:
        wait_owner(page)
        page.locator("#tab-run").click()

        def consistent(label: str) -> str:
            hint = (page.locator("#start-hint").text_content() or "").strip()
            disabled = page.locator("#infusion-btn").is_disabled()
            assert (hint == "") == (not disabled), f"{label}: hint={hint!r} start_disabled={disabled}"
            return hint

        assert consistent("ready") == ""
        emit_state(page, {"zeroed1": False})
        wait_text(page, "#start-hint", "Lipid")
        assert "zero" in consistent("one pump unzeroed").lower()
        emit_state(page, {"zeroed1": False, "zeroed2": False})
        wait_text(page, "#start-hint", "both")
        consistent("both unzeroed")
        emit_state(page)
        page.wait_for_function("document.querySelector('#start-hint').textContent === ''")
        page.locator("#total-volume").fill("0")
        assert "volume" in consistent("invalid volume").lower()
        page.locator("#total-volume").fill("9")
        assert consistent("valid again") == ""
        emit_state(page, {"status": "dual_infusing", "runDurationMs": 20000, "runElapsedMs": 5000})
        wait_text(page, "#start-hint", "progress")
        consistent("running")
        return {"hint_empty_exactly_when_start_enabled": True}
    finally:
        context.close()


def test_plain_language_errors_and_notes(browser: Browser, url: str) -> dict[str, Any]:
    context, page = make_page(browser, url)
    try:
        wait_owner(page)

        def reject(code: str) -> tuple[str, str]:
            emit_state(page, {"commandId": 501, "accepted": False, "error": code})
            wait_text(page, "#message", code)
            return page.locator("#message").text_content() or "", page.locator("#message").get_attribute("class") or ""

        text, css = reject("not_controller")
        assert "Take control" in text and "(not_controller)" in text and "is-error" in css, (text, css)
        for code, words in (("pump_not_zeroed", "zero"), ("flow_rate_unachievable", "too fast"), ("software_travel_limit", "travel limit"), ("syringe_volume_exceeded", "more than")):
            text, _ = reject(code)
            assert words in text.lower() and text != code, (code, text)
        text, _ = reject("transient telemetry error")
        assert "transient telemetry error" in text, text
        page.locator("#stop-all-btn").click()
        page.wait_for_function("window.__mock.commands.some(c => c.type === 'stop_all')")
        page.wait_for_function("!document.querySelector('#message').textContent.includes('Stop requested')")
        return {"codes_translated": True, "unknown_code_shown": True, "request_note_cleared": True}
    finally:
        context.close()


def test_keep_open_note(browser: Browser, url: str) -> dict[str, Any]:
    context, page = make_page(browser, url)
    try:
        wait_owner(page)
        page.locator("#tab-run").click()
        note = page.locator("#keep-open-note")
        assert note.is_visible() and "Keep this page open" in (note.text_content() or "")
        assert not note.evaluate("e => e.classList.contains('is-active')")
        emit_state(page, {"status": "dual_infusing", "runDurationMs": 20000, "runElapsedMs": 5000})
        page.wait_for_function("document.querySelector('#keep-open-note').classList.contains('is-active')")
        wait_text(page, "#message", "Run in progress")
        return {"note_visible": True, "note_highlighted_during_run": True}
    finally:
        context.close()


def test_default_run_ratio(browser: Browser, url: str) -> dict[str, Any]:
    context, page = make_page(browser, url)
    try:
        wait_owner(page)
        page.locator("#tab-run").click()
        page.locator("#infusion-btn").click()
        page.wait_for_function("window.__mock.commands.some(c => c.type === 'dual_infuse')")
        sent = commands(page, "dual_infuse")[-1]
        assert (sent["ratio1"], sent["ratio2"]) == (1, 8), f"untouched page sent Lipid {sent['ratio1']} : mRNA {sent['ratio2']}"
        return {"untouched_page_starts_lipid_1_mrna_8": True}
    finally:
        context.close()


def main() -> None:
    server, url = start_server()
    results: dict[str, Any] = {"url": url, "tests": {}, "status": "passed"}
    try:
        with sync_playwright() as playwright:
            launch = {"headless": True}
            path = browser_path()
            if path:
                launch["executable_path"] = path
            browser = playwright.chromium.launch(**launch)
            try:
                results["tests"]["pointer_cancel_capture"] = test_pointer_and_cancellation(browser, url)
                results["tests"]["hidden_blur_keyboard_offline"] = test_hidden_blur_keyboard_offline(browser, url)
                results["tests"]["state_ordering_release_ack"] = test_state_ordering_and_release_ack(browser, url)
                results["tests"]["authoritative_run_boot"] = test_fail_closed_and_authoritative_run(browser, url)
                results["tests"]["observer_compat_timeout"] = test_observer_compatibility_and_timeouts(browser, url)
                results["tests"]["real_hold_navigation_validation"] = test_real_hold_navigation_and_validation(browser, url)
                results["tests"]["equal_version_liveness"] = test_equal_version_liveness(browser, url)
                results["tests"]["control_strip_status_line"] = test_control_strip_and_status_line(browser, url)
                results["tests"]["start_hint_matches_button"] = test_start_hint_matches_start_button(browser, url)
                results["tests"]["plain_language_errors"] = test_plain_language_errors_and_notes(browser, url)
                results["tests"]["keep_open_note"] = test_keep_open_note(browser, url)
                results["tests"]["default_run_ratio"] = test_default_run_ratio(browser, url)
                results["tests"]["mobile_layout"] = test_mobile_layout(browser, url)
            finally:
                browser.close()
    except Exception as exc:
        results["status"] = "failed"
        results["error"] = repr(exc)
        raise
    finally:
        server.shutdown()
        OUT.write_text(json.dumps(results, indent=2) + "\n")
    print(json.dumps(results, indent=2))


if __name__ == "__main__":
    main()
