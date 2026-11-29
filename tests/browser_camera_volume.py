"""Use fixture devices to verify camera volume writes and device readback."""
import sys

from playwright.sync_api import expect, sync_playwright


def check_volume(base):
    with sync_playwright() as pw:
        browser = pw.chromium.launch(channel="chrome")
        page = browser.new_page(viewport={"width": 390, "height": 844})
        levels = {"first": 62, "second": 23}
        writes = []

        def device_api(route):
            path = route.request.url.split("/api/devices", 1)[1]
            if not path:
                route.fulfill(json=[{"duid": key, "name": key, "supported": True} for key in levels])
                return
            _, device, resource = path.split("/")
            if resource == "volume":
                route.fulfill(json={"volume": levels[device]})
            elif resource == "action":
                body = route.request.post_data_json
                assert body["action"] == "set_volume"
                writes.append((device, body["value"]))
                levels[device] = min(95, body["value"])
                route.fulfill(json={})
            elif resource == "camera-info":
                route.fulfill(json={"camera":True, "model":"Fixture", "status":{"ok":True, "value":{"state":"charging"}}})
            else:
                raise AssertionError(resource)

        page.route("**/api/devices**", device_api)
        page.goto(base + "/hardware")
        slider = page.get_by_role("slider", name="Robot voice volume")
        mute = page.locator("#robot-volume-mute")
        expect(slider).to_have_value("62")
        mute.click()
        expect(mute).to_have_accessible_name("Restore robot voice to 62%")
        expect(slider).to_have_value("0")
        expect(page.locator("#robot-volume-status")).to_contain_text("announcement can still sound")
        assert writes == [("first",0)]
        page.locator("#camera-fullscreen").click()
        expect(page.locator("#camera-panel #robot-volume-level")).to_be_visible()
        mute.click()
        expect(slider).to_have_value("62")
        expect(page.locator("#robot-volume-status")).to_have_text("Robot confirmed 62%.")
        slider.press("End")
        expect(slider).to_have_value("95")
        expect(page.locator("#robot-volume-status")).to_have_text("The robot reports 95%.")
        page.evaluate("document.exitFullscreen()")
        page.select_option("#device", "second")
        expect(slider).to_have_value("23")
        mute.click()
        expect(mute).to_have_accessible_name("Restore robot voice to 23%")
        page.reload()
        expect(mute).to_have_accessible_name("Restore robot voice to 23%")
        levels["second"] = None
        page.locator("#refresh").click()
        expect(page.locator("#robot-volume-status")).to_contain_text("unavailable")
        expect(slider).to_be_disabled()
        expect(mute).to_be_disabled()
        assert writes == [("first",0), ("first",62), ("first",100), ("second",0)]
        browser.close()


if __name__ == "__main__":
    check_volume(sys.argv[1])
