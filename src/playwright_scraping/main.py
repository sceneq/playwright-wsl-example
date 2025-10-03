import asyncio
import json
import subprocess
from pathlib import Path
import typing
from typing import Final

import httpx
from playwright.async_api import Browser, Playwright, Page, async_playwright

WINDOWS_CHROME: Final = Path(r"/mnt/c/Program Files/Google/Chrome/Application/chrome.exe")
WINDOWS_TEMP_ROOT: Final = Path(r"/mnt/c/Users/Public/playwright-tmp")
WINDOWS_TEMP_ROOT.mkdir(parents=True, exist_ok=True)
CHROME_START_TIMEOUT: Final = 4.0
PLAYWRIGHT_CONNECT_TIMEOUT_MS: Final = 3_000
RUN_TIMEOUT: Final = 10.0


def get_host_name() -> str:
    result = subprocess.run(
        ["tailscale.exe", "status", "--json"],
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode != 0:
        raise RuntimeError("tailscale status --json failed")

    try:
        payload = json.loads(result.stdout)
    except json.JSONDecodeError as exc:
        raise RuntimeError("tailscale status output was not valid JSON") from exc

    dns_name = payload.get("Self", {}).get("DNSName", "")
    host = dns_name.rstrip(".")
    if not host:
        raise RuntimeError("tailscale status did not provide DNSName")
    return host


def ensure_tailscale_serve(port: int) -> None:
    result = subprocess.run(
        [
            "tailscale.exe",
            "serve",
            "--bg",
            f"--tcp={port}",
            f"localhost:{port}",
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode != 0:
        raise RuntimeError("tailscale.exe serve failed")


def _to_windows_path(path: Path) -> str:
    resolved = path.resolve()
    parts = resolved.parts
    if len(parts) >= 3 and parts[0] == "/" and parts[1] == "mnt":
        drive = parts[2].upper()
        tail = "\\".join(parts[3:])
        return f"{drive}:\\{tail}" if tail else f"{drive}:\\"
    return str(resolved)


def _new_user_data_dir() -> Path:
    directory = WINDOWS_TEMP_ROOT / f"pw-chrome"
    directory.mkdir(parents=True, exist_ok=True)
    return directory


async def _terminate_process(process: asyncio.subprocess.Process) -> None:
    if process.returncode is not None:
        return
    process.terminate()
    try:
        await asyncio.wait_for(process.wait(), timeout=5.0)
    except asyncio.TimeoutError:
        process.kill()
        await process.wait()


async def _devtools_ws_endpoint(
    host: str,
    port: int,
    timeout: float = CHROME_START_TIMEOUT,
) -> str:
    loop = asyncio.get_running_loop()
    deadline: Final = loop.time() + timeout
    url: Final = f"http://{host}:{port}/json/version"

    timeout_config = httpx.Timeout(2.0, connect=1.0)
    async with httpx.AsyncClient(timeout=timeout_config) as client:
        while loop.time() < deadline:
            try:
                response = await client.get(url, headers={"Host": "localhost"})
            except httpx.HTTPError:
                await asyncio.sleep(0.2)
                continue

            if response.status_code != 200:
                await asyncio.sleep(0.2)
                continue

            try:
                info = response.json()
            except ValueError:
                await asyncio.sleep(0.2)
                continue

            ws_url = info.get("webSocketDebuggerUrl")
            if ws_url:
                for candidate in ("127.0.0.1", "localhost"):
                    if candidate in ws_url:
                        ws_url = ws_url.replace(candidate, f"{host}:{port}", 1)
                        break
                return ws_url

            await asyncio.sleep(0.2)

    raise RuntimeError(f"Timed out waiting for Chrome DevTools endpoint on port {port}")


async def launch_chrome(playwright: Playwright) -> tuple[Browser, typing.Callable[[], typing.Awaitable[None]]]:
    if not WINDOWS_CHROME.exists():
        raise FileNotFoundError(f"chrome.exe not found at {WINDOWS_CHROME}")
    profile_dir = _new_user_data_dir()
    user_data_dir = _to_windows_path(profile_dir)
    args = [
        str(WINDOWS_CHROME),
        f"--user-data-dir={user_data_dir}",
        f"--remote-debugging-port=0",
        "--remote-debugging-address=127.0.0.1",
        "--no-first-run",
        "--no-default-browser-check",
    ]
    process = await asyncio.create_subprocess_exec(
        *args,
        stdout=asyncio.subprocess.DEVNULL,
        stderr=asyncio.subprocess.PIPE,
    )
    try:
        port = await _read_devtools_port(profile_dir)
        host = get_host_name()
        ensure_tailscale_serve(port)
        endpoint = await _devtools_ws_endpoint(host, port, timeout=CHROME_START_TIMEOUT)
        browser = await playwright.chromium.connect_over_cdp(
            endpoint_url=endpoint,
            headers={"Host": "localhost"},
            timeout=PLAYWRIGHT_CONNECT_TIMEOUT_MS,
        )
    except Exception as exc:
        await _terminate_process(process)
        raise RuntimeError from exc

    async def cleanup() -> None:
        session = None
        try:
            session = await browser.new_browser_cdp_session()
        except Exception:
            session = None
        if session:
            try:
                await session.send("Browser.close")
            except Exception:
                pass
        try:
            await browser.close()
        except Exception:
            pass
        await _terminate_process(process)

    return browser, cleanup


async def _read_devtools_port(profile_dir: Path, timeout: float = CHROME_START_TIMEOUT) -> int:
    loop = asyncio.get_running_loop()
    deadline: Final = loop.time() + timeout
    path = Path(profile_dir) / "DevToolsActivePort"
    while loop.time() < deadline:
        try:
            first_line = path.read_text().split("\n", 1)[0]
            return int(first_line)
        except (FileNotFoundError, ValueError):
            await asyncio.sleep(0.1)
    raise RuntimeError("Timed out reading DevToolsActivePort")


async def test_example(page: Page) -> None:
    await page.goto("https://example.com", wait_until="domcontentloaded")
    h1_text = await page.text_content("h1")
    if h1_text is None:
        raise AssertionError("No <h1> element found on example.com")
    h1 = h1_text.strip()
    print(h1)
    assert h1 == "Example Domain"


async def run(playwright: Playwright) -> None:
    browser, cleanup = await launch_chrome(playwright)
    try:
        page = await browser.new_page()
        await test_example(page)
    finally:
        await cleanup()


async def main() -> None:
    async with async_playwright() as playwright:
        try:
            await run(playwright)
            # await asyncio.wait_for(run(playwright), timeout=RUN_TIMEOUT)
        except asyncio.TimeoutError as exc:
            raise RuntimeError(f"Playwright run exceeded {RUN_TIMEOUT} seconds; Chrome was terminated.") from exc


if __name__ == "__main__":
    asyncio.run(main())
