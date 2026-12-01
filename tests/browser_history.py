"""Exercise the packaged cleaning history with synthetic records."""

import base64
import sys

from playwright.sync_api import expect, sync_playwright

PNG = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+a4McAAAAASUVORK5CYII=")


def check(base):
    missing = {
        "id": "unmapped", "begin": 1796106476, "end": 1796109102, "complete": True,
        "duration": 2451, "area": 17.1, "mapped": False, "mopped": False, "has_layout": False,
        "rooms": [], "error": None, "finish_reason": None, "mode": None,
    }
    mapped = dict(missing, id="mapped", begin=1796109482, end=1796112120, area=23.9,
                  mapped=True, mopped=True, has_layout=True, rooms=["Test room"])
    with sync_playwright() as pw:
        browser = pw.chromium.launch(channel="chrome")
        for width in (1440, 390):
            page = browser.new_page(viewport={"width": width, "height": 850}, timezone_id="America/New_York")
            errors, commands = [], []
            page.on("pageerror", lambda error: errors.append(str(error)))
            page.on("request", lambda request: commands.append(request.url) if request.method == "POST" else None)
            page.route("**/api/**", lambda route: route.fulfill(status=503, json={"detail": "Fixture"}))
            page.route("**/api/auth", lambda route: route.fulfill(json={"logged_in": True}))
            page.route("**/api/devices", lambda route: route.fulfill(json=[
                {"duid": "fixture", "name": "Test vacuum", "supported": True, "connected": True},
            ]))
            page.route("**/api/devices/fixture/status", lambda route: route.fulfill(json={
                "name": "Test vacuum", "state": "charging", "phase": "docked", "connected": True,
                "battery": 96, "mode": {"cleaning_options": ["vacuum"]},
            }))
            page.route("**/api/devices/fixture/map*", lambda route: route.fulfill(json={"available": False}))
            page.route("**/api/devices/fixture/history", lambda route: route.fulfill(json={"runs": [mapped, missing]}))
            page.route("**/api/devices/fixture/history/mapped/map",
                       lambda route: route.fulfill(body=PNG, content_type="image/png"))
            page.goto(base)
            page.get_by_role("button", name="Cleaning history", exact=True).click()
            dialog = page.get_by_role("dialog", name="Cleaning history")
            expect(dialog.get_by_text("Completed", exact=True)).to_have_count(2)
            expect(dialog.get_by_text("17.1 m²")).to_be_visible()
            expect(dialog.get_by_text("Path unavailable · room coverage unverified")).to_be_visible()
            dialog.get_by_text("View cleaning map").click()
            image = dialog.get_by_role("img", name="Cleaning coverage for this run")
            expect(image).to_be_visible()
            assert image.evaluate("(image) => image.decode().then(() => image.naturalWidth)") == 1
            dialog.get_by_role("button", name="Refresh list").click()
            expect(dialog.get_by_text("2 runs · times shown in your browser’s time zone")).to_be_visible()
            expect(image).to_be_visible()
            page.keyboard.press("Escape")
            expect(dialog).not_to_be_visible()
            assert not errors, errors
            assert not commands, commands
            page.close()
        browser.close()


if __name__ == "__main__":
    check(sys.argv[1])
