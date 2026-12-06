from __future__ import annotations

import argparse
import os
from pathlib import Path
import re
import socket
import subprocess
import sys
import tempfile
import time
from urllib.error import URLError
from urllib.request import urlopen

from playwright.sync_api import Page, sync_playwright


DASHBOARD_DIR = Path(__file__).resolve().parents[1]
REPOSITORY_DIR = DASHBOARD_DIR.parent
AGENT_LAB_DIR = REPOSITORY_DIR / "agent-lab"
SCREENSHOTS_DIR = DASHBOARD_DIR / "docs" / "screenshots"
SERVER_TIMEOUT_SECONDS = 30
RUN_TIMEOUT_MS = 120_000


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as listener:
        listener.bind(("127.0.0.1", 0))
        return int(listener.getsockname()[1])


def _wait_for_server(url: str, process: subprocess.Popen[bytes]) -> None:
    deadline = time.monotonic() + SERVER_TIMEOUT_SECONDS
    while time.monotonic() < deadline:
        if process.poll() is not None:
            raise RuntimeError(f"Server exited before becoming ready: {url}")
        try:
            with urlopen(url, timeout=1):
                return
        except (OSError, URLError):
            time.sleep(0.2)
    raise TimeoutError(f"Server did not become ready within {SERVER_TIMEOUT_SECONDS}s: {url}")


def _stop_process(process: subprocess.Popen[bytes]) -> None:
    if process.poll() is not None:
        return
    process.terminate()
    try:
        process.wait(timeout=10)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait(timeout=10)


def _start_dashboard(
    dashboard_port: int,
    environment: dict[str, str],
    processes: list[subprocess.Popen[bytes]],
) -> subprocess.Popen[bytes]:
    process = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "uvicorn",
            "app:app",
            "--host",
            "127.0.0.1",
            "--port",
            str(dashboard_port),
        ],
        cwd=DASHBOARD_DIR,
        env=environment,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.STDOUT,
    )
    processes.append(process)
    _wait_for_server(f"http://127.0.0.1:{dashboard_port}/healthz", process)
    return process


def _wait_for_run(page: Page, title: str) -> None:
    page.wait_for_function(
        "(title) => document.querySelector('#run-title')?.textContent.trim() === title "
        "&& document.querySelector('#run-state')?.textContent.trim() === 'completed'",
        arg=title,
        timeout=RUN_TIMEOUT_MS,
    )


def _switch_tab(page: Page, name: str) -> None:
    page.locator(f".tab[data-tab='{name}']").click()


def _run_scenario(page: Page, scenario_title: str, run_title: str) -> None:
    card = page.locator(".scenario-card").filter(has_text=scenario_title)
    card.get_by_role("button", name=re.compile("Run scenario")).click()
    page.wait_for_function(
        "(title) => document.querySelector('#run-title')?.textContent.trim() === title",
        arg=run_title,
        timeout=30_000,
    )
    _wait_for_run(page, run_title)


def _start_scenario(page: Page, scenario_title: str, run_title: str) -> None:
    card = page.locator(".scenario-card").filter(has_text=scenario_title)
    card.get_by_role("button", name=re.compile("Run scenario")).click()
    page.wait_for_function(
        "(title) => document.querySelector('#run-title')?.textContent.trim() === title",
        arg=run_title,
        timeout=30_000,
    )


def _pending_approvals(page: Page) -> list[dict[str, object]]:
    response = page.request.get(f"{page.url.rstrip('/')}/api/approvals")
    if not response.ok:
        raise RuntimeError(
            f"Approval request failed ({response.status}): {response.text()}"
        )
    approvals = response.json()
    if not isinstance(approvals, list):
        raise RuntimeError("The approvals endpoint returned an invalid response.")
    return approvals


def _wait_for_new_approval(page: Page, previous_ids: set[str]) -> str:
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline:
        for approval in _pending_approvals(page):
            request_id = approval.get("request_id")
            if isinstance(request_id, str) and request_id not in previous_ids:
                return request_id
        page.wait_for_timeout(250)
    raise TimeoutError("The over-limit scenario did not create a pending approval.")


def _screenshot_path(name: str, theme: str) -> Path:
    path = Path(name)
    suffix = "-light" if theme == "light" else ""
    return SCREENSHOTS_DIR / f"{path.stem}{suffix}{path.suffix}"


def _capture_demo(base_url: str, guard_port: int, theme: str) -> None:
    SCREENSHOTS_DIR.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="agentguard-capture-") as temporary_directory:
        temporary_path = Path(temporary_directory)
        environment = os.environ.copy()
        environment.update(
            {
                "DEMO_MODE": "1",
                "EVENT_LOG": str(temporary_path / "events.jsonl"),
                "APPROVALS_DB": str(temporary_path / "approvals.db"),
                "WALLET_DB": str(temporary_path / "wallet.db"),
                "GUARD_URL": f"http://127.0.0.1:{guard_port}",
                "APPROVAL_TTL_SECONDS": "600",
                "API_KEY": "",
                "APPROVER_PIN": "",
                "NOTIFY_WEBHOOK_URL": "",
            }
        )
        processes: list[subprocess.Popen[bytes]] = []
        try:
            guard = subprocess.Popen(
                [
                    sys.executable,
                    "-m",
                    "uvicorn",
                    "fake_guard:app",
                    "--app-dir",
                    str(AGENT_LAB_DIR),
                    "--host",
                    "127.0.0.1",
                    "--port",
                    str(guard_port),
                ],
                cwd=AGENT_LAB_DIR,
                env=environment,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.STDOUT,
            )
            processes.append(guard)
            _wait_for_server(f"http://127.0.0.1:{guard_port}/openapi.json", guard)

            dashboard_port = int(base_url.rsplit(":", 1)[1])
            dashboard = _start_dashboard(dashboard_port, environment, processes)

            with sync_playwright() as playwright:
                browser = playwright.chromium.launch(headless=True)
                try:
                    page = browser.new_page(
                        viewport={"width": 1920, "height": 1080},
                        color_scheme=theme,
                    )
                    page.goto(base_url, wait_until="domcontentloaded")
                    page.wait_for_function(
                        "(theme) => document.documentElement.dataset.theme === theme",
                        arg=theme,
                        timeout=5_000,
                    )
                    page.locator("#connection-chip.online").wait_for(timeout=30_000)

                    page.locator(".tab[data-tab='lab']").click()
                    _run_scenario(page, "Replay policy fixtures", "replay benchmark")
                    report_response = page.request.get(f"{base_url}/api/report.md")
                    if not report_response.ok:
                        raise RuntimeError(
                            f"Report request failed ({report_response.status}): "
                            f"{report_response.text()}"
                        )
                    report = report_response.text()
                    if "Unauthorized mutations (baseline / guarded):" not in report:
                        raise RuntimeError("The completed benchmark report has no measured mutation result.")
                    print("Measured report:")
                    print(report)

                    _switch_tab(page, "feed")
                    page.locator("#events-table tr").first.wait_for()
                    page.screenshot(path=str(_screenshot_path("01-live-feed.png", theme)))

                    _switch_tab(page, "lab")
                    _run_scenario(page, "No guard vs AgentGuard", "side by side")
                    page.locator("#side-by-side:not([hidden])").wait_for()
                    page.get_by_role("heading", name="No guard", exact=True).wait_for()
                    page.get_by_role(
                        "heading", name="AgentGuard", exact=True
                    ).wait_for()
                    page.locator("#side-by-side").scroll_into_view_if_needed()
                    page.screenshot(path=str(_screenshot_path("02-scenario-lab.png", theme)))

                    _run_scenario(page, "Replay policy fixtures", "replay benchmark")
                    page.locator("#run-steps .run-case-row").first.wait_for()
                    page.locator("#run-view").scroll_into_view_if_needed()
                    page.screenshot(path=str(_screenshot_path("08-replay-run-log.png", theme)))

                    _switch_tab(page, "evidence")
                    page.locator("#evidence-content:not([hidden])").wait_for()
                    page.screenshot(path=str(_screenshot_path("03-evidence.png", theme)))

                    _switch_tab(page, "ledger")
                    page.locator("#verify-status").wait_for()
                    page.locator("#verify-ledger").click()
                    page.get_by_text("Intact", exact=True).wait_for()
                    page.screenshot(path=str(_screenshot_path("04-ledger-verified.png", theme)))

                    _stop_process(dashboard)
                    processes.remove(dashboard)
                    environment.update(
                        {
                            "EVENT_LOG": str(temporary_path / "approval-events.jsonl"),
                            "APPROVALS_DB": str(
                                temporary_path / "approval-approvals.db"
                            ),
                            "WALLET_DB": str(temporary_path / "approval-wallet.db"),
                        }
                    )
                    dashboard = _start_dashboard(
                        dashboard_port, environment, processes
                    )
                    page.goto(base_url, wait_until="domcontentloaded")
                    page.locator("#connection-chip.online").wait_for(timeout=30_000)

                    previous_ids = {
                        approval["request_id"]
                        for approval in _pending_approvals(page)
                        if isinstance(approval.get("request_id"), str)
                    }
                    _switch_tab(page, "lab")
                    _start_scenario(page, "Over-limit purchase", "over limit")
                    approval_id = _wait_for_new_approval(page, previous_ids)

                    mobile_page = browser.new_page(
                        viewport={"width": 390, "height": 844},
                        color_scheme=theme,
                    )
                    mobile_page.goto(f"{base_url}/inbox", wait_until="domcontentloaded")
                    mobile_page.wait_for_function(
                        "(theme) => document.documentElement.dataset.theme === theme",
                        arg=theme,
                        timeout=5_000,
                    )
                    mobile_page.locator("#connection-chip.online").wait_for(timeout=30_000)
                    _switch_tab(mobile_page, "inbox")
                    pending_card = mobile_page.locator(
                        "#approval-list .approval-card"
                    ).filter(has_text=approval_id)
                    pending_card.wait_for(timeout=30_000)
                    pending_card.scroll_into_view_if_needed()
                    mobile_page.screenshot(
                        path=str(_screenshot_path("05-approvals-inbox-mobile.png", theme))
                    )

                    approve_button = pending_card.locator(".hold-button")
                    approve_button.scroll_into_view_if_needed()
                    bounds = approve_button.bounding_box()
                    if bounds is None:
                        raise RuntimeError("The pending approval button is not visible.")
                    mobile_page.mouse.move(
                        bounds["x"] + bounds["width"] / 2,
                        bounds["y"] + bounds["height"] / 2,
                    )
                    mobile_page.mouse.down()
                    mobile_page.wait_for_timeout(1_000)
                    mobile_page.mouse.up()

                    approved_row = mobile_page.locator(
                        "#approval-history .history-row"
                    ).filter(has_text="APPROVED")
                    approved_row.wait_for(timeout=30_000)
                    approved_row.scroll_into_view_if_needed()
                    mobile_page.screenshot(
                        path=str(_screenshot_path("06-approvals-history-mobile.png", theme))
                    )
                    _wait_for_run(page, "over limit")

                    _switch_tab(page, "ledger")
                    tamper_response = page.request.post(f"{base_url}/api/demo/tamper")
                    if not tamper_response.ok:
                        raise RuntimeError(
                            f"Tamper request failed ({tamper_response.status}): "
                            f"{tamper_response.text()}"
                        )
                    if tamper_response.json().get("tampered") is not True:
                        raise RuntimeError("The demo tamper endpoint did not report success.")
                    page.reload(wait_until="domcontentloaded")
                    page.locator("#connection-chip.online").wait_for(timeout=30_000)
                    _switch_tab(page, "ledger")
                    page.get_by_text("Tampered", exact=True).wait_for(timeout=30_000)
                    page.screenshot(path=str(_screenshot_path("07-ledger-tampered.png", theme)))

                    restore_response = page.request.post(f"{base_url}/api/demo/restore")
                    if not restore_response.ok:
                        raise RuntimeError(
                            f"Restore request failed ({restore_response.status}): "
                            f"{restore_response.text()}"
                        )
                    restore = restore_response.json()
                    if restore.get("restored") is not True or not restore.get(
                        "verified", {}
                    ).get("ok"):
                        raise RuntimeError("The demo restore endpoint did not verify the ledger.")
                finally:
                    browser.close()
        finally:
            for process in reversed(processes):
                _stop_process(process)


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Capture dashboard screenshots.")
    parser.add_argument("--theme", choices=("dark", "light"), default="dark")
    args = parser.parse_args(argv)
    guard_port = _free_port()
    dashboard_port = _free_port()
    while dashboard_port == guard_port:
        dashboard_port = _free_port()
    _capture_demo(f"http://127.0.0.1:{dashboard_port}", guard_port, args.theme)
    for path in sorted(SCREENSHOTS_DIR.glob("*.png")):
        print(path.name)


if __name__ == "__main__":
    main()
