"""Exercise an installed desktop binary with a temporary, signed-out profile."""

import argparse
import asyncio
from pathlib import Path
import subprocess
import tempfile
import time
import urllib.error
import urllib.request

from playwright.async_api import async_playwright


async def smoke(executable):
    with tempfile.TemporaryDirectory(prefix="dusty-smoke-") as temporary:
        profile = Path(temporary) / "profile"
        proc = subprocess.Popen([str(executable), f"--user-data-dir={profile}", "--remote-debugging-port=0"])
        try:
            ready = profile / "DevToolsActivePort"
            deadline = time.monotonic() + 45
            while not ready.exists():
                if proc.poll() is not None or time.monotonic() >= deadline:
                    raise RuntimeError("The desktop window did not start")
                await asyncio.sleep(0.15)
            port = int(ready.read_text().splitlines()[0])
            async with async_playwright() as pw:
                browser = await pw.chromium.connect_over_cdp(f"http://127.0.0.1:{port}")
                ctx = browser.contexts[0]
                while not ctx.pages:
                    if time.monotonic() >= deadline:
                        raise RuntimeError("No application window opened")
                    await asyncio.sleep(0.15)
                page = ctx.pages[0]
                errors = []
                page.on("pageerror", lambda exc: errors.append(str(exc)))
                await page.get_by_role("button", name="Send code").wait_for()
                assert await page.title() == "Dusty"
                origin = await page.evaluate("location.origin")
                assert origin.startswith("http://127.0.0.1:")
                try:
                    urllib.request.urlopen(origin + "/health", timeout=3)
                    raise AssertionError("A second client could open the private backend")
                except urllib.error.HTTPError as exc:
                    assert exc.code == 403
                assert (await (await ctx.request.get(origin + "/health")).json()) == {"status": "ok"}
                auth = await (await ctx.request.get(origin + "/api/auth")).json()
                assert auth["logged_in"] is False
                await page.get_by_role("link", name="Check model compatibility").click()
                lookup = page.get_by_role("searchbox", name="Find your model")
                await lookup.fill("Costco Q Revo")
                await page.wait_for_function("document.querySelectorAll('#model-rows tr').length === 6")
                assert await page.get_by_role("row").filter(has_text="QX Revo Ultra 2").count() == 1
                await lookup.fill("Costco Q Revo Plus")
                plus = page.locator("#model-rows tr")
                await plus.get_by_text("Roborock app features").click()
                assert await plus.count() == 1
                assert await plus.get_by_text("Room cleaning", exact=True).is_visible()
                assert await plus.get_by_text("No documented Remote Viewing", exact=False).is_visible()
                assert await plus.get_by_role("link", name="Costco specifications").get_attribute("href") == "https://www.costco.com/p/-/4000431693"
                await lookup.fill("a288")
                await page.get_by_role("row").filter(has_text="Tested with Dusty").wait_for()
                await lookup.fill("Q7 M5")
                await page.get_by_role("row").filter(has_text="Unsupported B01 controls").first.wait_for()
                await lookup.fill("unknown-example-model")
                await page.get_by_text("No catalog match.", exact=False).wait_for()
                await page.route("**/api/auth", lambda route: route.fulfill(json={"logged_in": True}))
                await page.route("**/api/devices", lambda route: route.fulfill(json=[
                    {"name":"Test vacuum", "model":"example.vacuum", "supported":True},
                    {"name":"Other vacuum", "model":"example.b01", "supported":False}]))
                await page.reload()
                devices = page.locator("#account-models")
                supported_device = devices.get_by_role("listitem").filter(has_text="Test vacuum")
                await supported_device.get_by_text("example.vacuum · Dusty recognizes the vacuum controls").wait_for()
                unsupported_device = devices.get_by_role("listitem").filter(has_text="Other vacuum")
                assert await unsupported_device.get_by_text("example.b01 · No supported vacuum controls detected").is_visible()
                await page.unroute("**/api/auth")
                await page.unroute("**/api/devices")
                for route, title in [("/routines","Routines & schedules"), ("/device-tools","Device tools"), ("/hardware","Camera")]:
                    await page.goto(origin + route)
                    assert await page.title() == title + " · Dusty"
                supported = await page.evaluate("""() => ({
                    secure: isSecureContext, fullscreen: document.fullscreenEnabled,
                    mic: !!navigator.mediaDevices?.getUserMedia, capture: !!window.MediaRecorder,
                    h264: RTCRtpReceiver.getCapabilities('video').codecs.some(c => c.mimeType.toLowerCase() === 'video/h264')
                })""")
                assert all(supported.values()), supported
                await page.get_by_role("button", name="Full screen", exact=True).click()
                await page.wait_for_function("document.fullscreenElement !== null")
                await page.evaluate("document.exitFullscreen()")
                assert not errors, errors
                await page.close(run_before_unload=True)
            proc.wait(timeout=18)
            try:
                urllib.request.urlopen(origin + "/health", timeout=2)
                raise AssertionError("The backend was still listening after quit")
            except urllib.error.HTTPError:
                raise
            except urllib.error.URLError:
                pass
            print("Passed sign-in, model lookup, Costco variants, account compatibility, routines, tools, camera, H.264, fullscreen and shutdown.")
        finally:
            if proc.poll() is None:
                proc.terminate()
                proc.wait(timeout=15)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("executable", type=Path)
    asyncio.run(smoke(parser.parse_args().executable.resolve()))
