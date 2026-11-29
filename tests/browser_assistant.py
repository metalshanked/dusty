"""Run the packaged Assistant UI against a simulated robot."""
import re
import sys

from playwright.sync_api import expect, sync_playwright


def check(base, microphone=None, typed_only=False):
    with sync_playwright() as pw:
        chrome_args = ["--use-fake-device-for-media-stream", "--use-fake-ui-for-media-stream",
                       "--use-file-for-fake-audio-capture=" + microphone] if microphone else []
        browser = pw.chromium.launch(channel="chrome", args=chrome_args)
        context = browser.new_context(viewport={"width": 390, "height": 850})
        actions, errors, outside = [], [], []
        page = context.new_page()
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.on("request", lambda request: outside.append(request.url) if request.url.startswith(("http:", "https:"))
                and not request.url.startswith(base + "/") else None)
        page.route("**/api/auth", lambda route: route.fulfill(json={"logged_in": True}))
        page.route("**/api/devices", lambda route: route.fulfill(json=[
            {"duid": "sample", "name": "Saros 20", "model": "roborock.vacuum.a288", "supported": True},
        ]))
        page.route("**/api/devices/sample/**", lambda route: route.fulfill(status=503, json={"detail": "Offline"}))

        def preview(route):
            command = route.request.post_data_json["text"]
            if command in {"return to the dock", "return to the dock."}:
                title = "Return to the dock"
            elif command == "vacuum the kitchen":
                title = "Vacuum Kitchen"
            else:
                route.fulfill(status=400, json={"detail": "Use an exact room name."})
                return
            route.fulfill(json={"title": title, "detail": "Saros 20", "confirmation": "a" * 64})

        def send(route):
            actions.append(route.request.post_data_json)
            route.fulfill(json={})

        page.route("**/api/devices/sample/assistant/preview", preview)
        page.route("**/api/devices/sample/action", send)
        if typed_only:
            page.route("**/static/voice/model.tar.gz", lambda route: route.fulfill(status=404))
        page.goto(base)
        page.get_by_role("button", name="Assistant", exact=True).click()
        dialog = page.get_by_role("dialog", name="Assistant")
        if typed_only:
            expect(dialog.get_by_role("button", name="Use mic")).to_be_hidden()
        command = dialog.get_by_role("textbox", name="Command")
        command.fill("vacuum the kitchen")
        command.press("Enter")
        expect(dialog.get_by_text("Vacuum Kitchen", exact=True)).to_be_visible()
        assert actions == []
        command.fill("vacuum the unknown room")
        expect(dialog.get_by_role("button", name="Send command")).to_be_hidden()
        command.press("Enter")
        expect(dialog.get_by_text("Use an exact room name.")).to_be_visible()
        command.fill("vacuum the kitchen")
        command.press("Enter")
        dialog.get_by_role("button", name="Send command").click()
        expect(dialog.get_by_text("Command sent. Vacuum Kitchen.")).to_be_visible()
        assert actions == [{"action": "assistant", "text": "vacuum the kitchen", "confirmation": "a" * 64}]
        if microphone:
            dialog.get_by_role("button", name="Use mic").click()
            expect(dialog.get_by_role("button", name="Stop listening")).to_be_visible(timeout=30000)
            page.wait_for_timeout(3200)  # Let the synthetic recording finish speaking.
            dialog.get_by_role("button", name="Stop listening").click()
            expect(command).to_have_value(re.compile(r"^return(?:ed)? to the dock$"), timeout=20000)
            expect(dialog.get_by_text("Check the transcript, then select Preview.")).to_be_visible()
            assert len(actions) == 1
            assert outside == [], outside
        command.fill("return to the dock")
        dialog.get_by_role("button", name="Preview").click()
        expect(dialog.get_by_text("Return to the dock", exact=True)).to_be_visible()
        assert len(actions) == 1
        dialog.get_by_role("button", name="Send command").click()
        expect(dialog.get_by_text("Command sent. Return to the dock.")).to_be_visible()
        assert len(actions) == 2 and actions[1]["text"] == "return to the dock"
        dialog.get_by_role("button", name="Close Assistant").click()
        expect(dialog).to_be_hidden()
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        assert not errors, errors
        browser.close()


if __name__ == "__main__":
    microphone = sys.argv[2] if len(sys.argv) > 2 else None
    check(sys.argv[1], microphone, typed_only=microphone is None)
