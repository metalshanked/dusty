"""Exercise the map editor against a simulated floor and native edits."""

import base64
import struct
import sys
import zlib

from playwright.sync_api import expect, sync_playwright


def map_image(mask):
    def chunk(kind, data):
        return struct.pack('!I', len(data)) + kind + data + struct.pack('!I', zlib.crc32(kind + data))

    pixels = ((b'\x04\x00\x00\xff', b'\x05\x00\x00\xff') if mask else
              (b'\x9b\xc5\xdc\xff', b'\xe5\xca\x9d\xff'))
    row = b'\0' + pixels[0] * 45 + pixels[1] * 45
    raw = (b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', struct.pack('!IIBBBBB', 90, 65, 8, 6, 0, 0, 0)) +
           chunk(b'IDAT', zlib.compress(row * 65)) + chunk(b'IEND', b''))
    return 'data:image/png;base64,' + base64.b64encode(raw).decode()


def check(base):
    floor = {"available": True, "edit_revision": "geometry-1", "version": "names-1", "image": "image-1",
             "width": 90, "height": 65, "scale": 1, "base": map_image(False), "mask": map_image(True),
             "frame": {"height": 65, "top": 0, "left": 0, "scale": 1, "mm": 50},
             "rooms": [{"id": 4, "name": "Kitchen", "original": "Kitchen", "x": 24, "y": 30},
                       {"id": 5, "name": "Dining Room", "original": "Dining Room", "x": 67, "y": 30}],
             "current_map": 0, "maps": [{"flag": 0, "name": "Main Floor"}], "no_carpet_zones": 0,
             "restrictions": [], "robot": None, "charger": None}
    calls = []
    reject_next_save = False
    delay_confirmation = False
    pending_restrictions = None
    with sync_playwright() as pw:
        browser = pw.chromium.launch(channel="chrome")
        page = browser.new_page(viewport={"width": 1440, "height": 950})
        errors, prompts = [], []
        page.on("pageerror", lambda error: errors.append(str(error)))

        def dismiss_prompt(dialog):
            prompts.append(dialog.message)
            dialog.dismiss()

        page.on("dialog", dismiss_prompt)
        page.route("**/api/**", lambda route: route.fulfill(status=503, json={"detail": "Offline fixture"}))
        page.route("**/api/auth", lambda route: route.fulfill(json={"logged_in": True}))
        page.route("**/api/devices", lambda route: route.fulfill(json=[
            {"duid": "fixture", "name": "Test vacuum", "model": "roborock.vacuum.a288", "supported": True}]))
        def get_map(route):
            route.fulfill(json={"available": False} if pending_restrictions is not None else floor)

        page.route("**/api/devices/fixture/map*", get_map)

        def rename(route):
            if route.request.method == "GET":
                if "segment=5" in route.request.url:
                    route.fulfill(status=409, json={"detail": "Roborock has no editable room assignment for this area."})
                else:
                    assert "floor=0" in route.request.url and "segment=4" in route.request.url
                    route.fulfill(json={"room_id": "room-key"})
                return
            body = route.request.post_data_json
            assert body == {"segment": 4, "floor": 0, "room_id": "room-key", "name": "Test Kitchen", "revision": "geometry-1"}
            floor["rooms"][0].update(name=body["name"], original=body["name"])
            floor["version"] = "names-2"
            calls.append("rename")
            route.fulfill(json={"confirmed": True})

        def action(route):
            nonlocal reject_next_save, pending_restrictions
            body = route.request.post_data_json
            assert body["revision"] == floor["edit_revision"], body
            name = body["action"]
            calls.append(name)
            if name == "save_restrictions":
                if reject_next_save:
                    reject_next_save = False
                    route.fulfill(status=502, json={"detail": "The robot could not save the test zone."})
                    return
                restrictions = [dict(item, id=f"zone-{index}") for index, item in enumerate(body["items"])]
                if delay_confirmation:
                    pending_restrictions = restrictions
                    route.fulfill(json={})
                    return
                floor["restrictions"] = restrictions
            elif name == "merge_rooms":
                assert body["rooms"] == [4, 5]
                floor["rooms"].pop()
            elif name == "split_room":
                assert body["room"] == 4 and len(body["line"]) == 4
                floor["rooms"].append({"id": 5, "name": "New Room", "original": "New Room", "x": 67, "y": 30})
            else:
                raise AssertionError(body)
            floor["version"] = floor["edit_revision"] = f"geometry-{len(calls)}"
            route.fulfill(json={})

        page.route("**/api/devices/fixture/room-name*", rename)
        page.route("**/api/devices/fixture/action", action)
        page.goto(base)
        roles = page.get_by_role
        expect(roles("button", name="Kitchen", exact=True)).to_be_visible()
        roles("button", name="Edit map", exact=True).click()
        tools = roles("group", name="Map editing tools")
        expect(tools.get_by_role("button", name="Rename")).to_have_attribute("aria-pressed", "true")
        picker = roles("combobox", name="Room to rename")
        picker.select_option(label="Dining Room")
        roles("button", name="Rename room", exact=True).click()
        dialog = roles("dialog", name="Rename room")
        expect(dialog.get_by_role("status")).to_have_text("Roborock has no editable room assignment for this area.")
        expect(dialog.get_by_role("button", name="Save name")).to_be_disabled()
        dialog.get_by_role("button", name="Cancel").click()

        roles("button", name="Kitchen", exact=True).click()
        expect(picker).to_have_value("4")
        roles("button", name="Rename room", exact=True).click()
        dialog.get_by_role("textbox", name="Room name").fill("Test Kitchen")
        dialog.get_by_role("button", name="Save name").click()
        expect(roles("button", name="Test Kitchen", exact=True)).to_be_visible()
        expect(picker).to_be_enabled()

        def draw(start, end):
            image = roles("img", name="Map of your home").bounding_box()
            def point(x, y):
                return (image['x'] + image['width'] * x, image['y'] + image['height'] * y)
            page.mouse.move(*point(*start))
            page.mouse.down()
            page.mouse.move(*point(*end), steps=8)
            page.mouse.up()

        roles("button", name="Walls & zones", exact=True).click()
        for index, (start, end) in enumerate([((.24, .28), (.36, .45)), ((.55, .54), (.68, .72))], 1):
            tools.get_by_role("button", name="No-go zone").click()
            draw(start, end)
            save = roles("button", name="Save to robot", exact=True)
            save.click()
            expect(save).to_be_disabled()
            expect(page.locator("#map-foot .budget")).to_have_text(f"{index * 4}/68 points")
            expect(roles("button", name="Done editing")).to_be_visible()

        tools.get_by_role("button", name="Select", exact=True).click()
        polygon = page.locator('[data-rid="zone-0"] polygon')
        original = polygon.get_attribute("points")
        box = polygon.bounding_box()
        x, y = box["x"] + box["width"] / 2, box["y"] + box["height"] / 2
        page.mouse.move(x, y)
        page.mouse.down()
        page.mouse.move(x + 24, y + 16, steps=8)
        page.mouse.up()
        moved = polygon.get_attribute("points")
        assert moved != original

        reject_next_save = True
        done = roles("button", name="Done editing", exact=True)
        done.click()
        expect(page.get_by_text("The robot could not save the test zone.", exact=True)).to_be_visible()
        expect(done).to_be_enabled()
        expect(polygon).to_have_attribute("points", moved)
        expect(save).to_be_enabled()

        delay_confirmation = True
        with page.expect_response(lambda response: "/map?" in response.url and "refresh=true" in response.url):
            done.click()
        expect(roles("button", name="Confirming…")).to_be_disabled()
        expect(page.locator("#map-foot [role=status]")).to_have_text("Waiting for the updated map from Roborock…")
        expect(polygon).to_have_attribute("points", moved)
        assert pending_restrictions is not None
        assert pending_restrictions[0]["mm"] != floor["restrictions"][0]["mm"]
        assert pending_restrictions[1] == floor["restrictions"][1]
        floor["restrictions"], pending_restrictions = pending_restrictions, None
        floor["version"] = floor["edit_revision"] = f"geometry-{len(calls)}"
        roles("button", name="Refresh map").click()
        expect(roles("button", name="Edit map", exact=True)).to_be_visible()
        expect(polygon).to_have_attribute("points", moved)

        roles("button", name="Edit map", exact=True).click()
        roles("button", name="Rooms", exact=True).click()
        tools.get_by_role("button", name="Merge").click()
        roles("button", name="Test Kitchen", exact=True).click()
        roles("button", name="Dining Room", exact=True).click()
        roles("button", name="Merge rooms", exact=True).click()
        roles("dialog", name="Merge rooms").get_by_role("button", name="Merge rooms").click()
        expect(roles("button", name="Dining Room", exact=True)).to_have_count(0)
        tools.get_by_role("button", name="Split").click()
        draw((.16, .38), (.36, .38))
        roles("button", name="Split room", exact=True).click()
        roles("dialog", name="Split room").get_by_role("button", name="Split room").click()
        expect(roles("button", name="New Room", exact=True)).to_be_visible()

        page.set_viewport_size({"width": 375, "height": 820})
        assert tools.evaluate("e=>e.scrollWidth <= e.clientWidth + 1")
        roles("button", name="Done editing").click()
        expect(roles("button", name="Edit map", exact=True)).to_be_visible()
        expect(tools).to_be_hidden()
        assert calls == ["rename", *(["save_restrictions"] * 4), "merge_rooms", "split_room"], calls
        assert not prompts, prompts
        assert not errors, errors
        browser.close()


if __name__ == "__main__":
    check(sys.argv[1])
