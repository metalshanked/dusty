"""Check navigation, theme and model lookup in the packaged frontend."""
import sys

from playwright.sync_api import expect, sync_playwright


def check(base):
    with sync_playwright() as pw:
        browser = pw.chromium.launch(channel="chrome")
        page = browser.new_page(viewport={"width": 1280, "height": 850})
        errors = []
        page.on("pageerror", lambda error: errors.append(str(error)))
        signed_in = False
        page.route("**/api/auth", lambda route: route.fulfill(json={"logged_in": signed_in}))
        page.route("**/api/devices", lambda route: route.fulfill(json=[
            {"duid": "sample", "name": "Saros 20", "model": "roborock.vacuum.a288", "supported": True},
        ]))
        page.route("**/api/devices/sample/**", lambda route: route.fulfill(status=503, json={"detail": "Offline"}))
        page.route("**/api/settings/tokens", lambda route: route.fulfill(json=[]))
        page.goto(base)
        page.get_by_role("link", name="Check model compatibility").click()
        expect(page.get_by_role("link", name="Back to sign-in")).to_have_attribute("href", "/")
        page.get_by_role("button", name="Theme:", exact=False).click()
        expect(page.locator("html")).to_have_attribute("data-theme", "dark")

        signed_in = True
        for width in (1280, 390):
            page.set_viewport_size({"width": width, "height": 850})
            page.goto(base + "/?section=settings")
            link = page.get_by_role("link", name="Model compatibility", exact=False)
            link.focus()
            expect(link).to_be_focused()
            link.press("Enter")
            expect(page.get_by_role("heading", name="Model compatibility")).to_be_visible()
            expect(page.locator("html")).to_have_attribute("data-theme", "dark")
            expect(page.locator('.app-nav a[aria-current="page"]')).to_contain_text("Settings")
            expect(page.get_by_role("heading", name="Your Roborock account")).to_be_visible()
            search = page.get_by_role("searchbox", name="Find your model")
            search.fill("Costco QX Revo Ultra 2")
            expect(page.get_by_role("status").filter(has_text="1 model")).to_be_visible()
            page.get_by_text("Roborock app features", exact=True).click()
            expect(page.get_by_text("Live view", exact=True)).to_be_visible()
            expect(page.get_by_role("list", name="Sources for QX Revo Ultra 2")).to_be_visible()
            assert page.evaluate("document.documentElement.scrollWidth <= innerWidth"), width
            page.get_by_role("link", name="Back to Settings").click()
            page.get_by_text("Local API tokens", exact=True).click()
            expect(page.get_by_text("No active tokens.")).to_be_visible()
        assert not errors, errors
        browser.close()


if __name__ == "__main__":
    check(sys.argv[1])
