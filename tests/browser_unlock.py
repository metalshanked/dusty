"""Run with Playwright against a running test instance. All device traffic is simulated."""
import json
import sys

from playwright.sync_api import expect, sync_playwright


def check_unlock(base):
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(channel="chrome")
        page = browser.new_page(viewport={"width": 390, "height": 844})
        page.route("**/api/devices", lambda route: route.fulfill(json=[
            {"duid":"fixture", "name":"Test vacuum", "supported":True}]))
        native = {key: {"ok":True, "value":[]} for key in ("floors", "rooms", "routines", "schedules")}
        native.update(camera=True, floor=1, model="Fixture", fetched="2026-01-01T00:00:00Z",
                      status={"ok":True,"value":{"state":"charging"}})
        page.route("**/api/devices/fixture/camera-info", lambda route: route.fulfill(json=native))
        sockets = []
        def connect(socket):
            sockets.append(socket)
            def receive(message):
                if "pin" in json.loads(message):
                    socket.send(json.dumps({"progress":"Checking your Remote Viewing unlock…"}))
            socket.on_message(receive)
        page.route_web_socket("**/preview", connect)
        page.goto(base + "/hardware")
        submit = page.locator("#start")
        expect(submit).to_be_disabled()
        native["camera"] = False
        page.locator("#refresh").click()
        expect(page.locator("#camera-state")).to_have_text("Remote Viewing unavailable")
        expect(page.locator("#camera-auth")).to_be_hidden()
        expect(submit).to_be_hidden()
        native["camera"] = True
        page.locator("#refresh").click()
        expect(page.locator("#camera-state")).to_have_text("Camera locked")
        page.get_by_role("button", name="Enter pattern or PIN").click()
        for width in [320,390,768,1366]:
            page.set_viewport_size({"width":width,"height":860})
            board = page.locator("#pattern-box").bounding_box()
            clear = page.locator("#clear-pattern").bounding_box()
            assert abs(clear["x"]-board["x"]) < 1 and abs(clear["width"]-board["width"]) < 1
            # The camera toolbar uses one 42px action row, including Clear pattern.
            assert abs(clear["height"] - submit.bounding_box()["height"]) <= 1
            assert 42 <= clear["height"] <= 46
            assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        page.set_viewport_size({"width":390,"height":844})
        dots = page.locator("#pattern-box button")
        expect(dots.first).to_be_focused()
        for index in range(3):
            dots.nth(index).press("Space")
        expect(submit).to_be_disabled()
        dots.nth(5).press("Space")
        expect(page.locator("#pattern-status")).to_contain_text("Ready to unlock")
        submit.click()
        feedback = page.locator("#preview-form #video-status")
        expect(feedback).to_contain_text("Checking your Remote Viewing unlock")
        expect(page.locator("#camera-auth")).to_be_hidden()
        sockets[0].send(json.dumps({"phase":"unlocked", "progress":"Unlock accepted. Opening the camera…"}))
        expect(feedback).to_contain_text("Unlock accepted")
        expect(page.locator("#camera-state")).to_have_text("Camera unlocked")
        sockets[0].send(json.dumps({"error":"Unlock accepted. The camera returned an unreadable video answer."}))
        sockets[0].close()
        expect(feedback).to_contain_text("unreadable video answer")
        expect(page.locator("#camera-auth")).to_be_enabled()
        expect(submit).to_be_disabled()
        expect(page.locator("#pattern-box [aria-pressed=true]")).to_have_count(0)
        page.locator("#use-pin").click()
        page.locator("#pin").fill("0654")
        expect(submit).to_be_enabled()
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        browser.close()


if __name__ == "__main__":
    check_unlock(sys.argv[1])
