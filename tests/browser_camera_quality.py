"""Check quality feedback and downloads in Chrome using an isolated canvas stream."""
import sys
from pathlib import Path

from playwright.sync_api import expect, sync_playwright


def check_viewer(base):
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(channel="chrome")
        page = browser.new_page(accept_downloads=True)
        page.clock.install()
        page.route("**/api/**", lambda route: route.fulfill(json=[]))
        page.goto(base + "/hardware")
        page.evaluate("""async () => {
          const {desktopControls} = await import('/static/desktop-camera.js');
          const canvas = document.createElement('canvas');
          canvas.width = 320; canvas.height = 240;
          const ctx = canvas.getContext('2d');
          setInterval(() => {
            ctx.fillStyle = 'hsl(' + Math.floor(performance.now() / 10) % 360 + ' 90% 50%)';
            ctx.fillRect(0, 0, canvas.width, canvas.height);
          }, 40);
          const stream = canvas.captureStream(24), video = document.querySelector('#video');
          video.srcObject = stream;
          await video.play(); video.hidden = false;
          window.viewer = desktopControls(msg => {
            if (msg.type === 'control') {
              window.lastPreset = msg.value;
              const error = window.refuse ? 'The vacuum did not confirm the requested quality.' : null;
              queueMicrotask(() => viewer.ack({ack:msg.id, controlError:error}));
            }
          }, async () => ({available:false}));
          viewer.ready(stream); viewer.frame(video.videoWidth, video.videoHeight);
        }""")
        quality = page.locator("#camera-quality")
        feedback = page.locator("#quality-status")
        expect(page.locator("#camera-resolution")).to_have_text("Receiving 320 × 240")
        page.evaluate("window.refuse = true")
        quality.select_option("FHD")
        expect(quality).to_have_value("FHD")
        expect(feedback).to_contain_text("Last accepted preset: HD")
        assert page.evaluate("window.lastPreset") == "FHD"
        page.evaluate("window.refuse = false")
        quality.select_option("SD")
        expect(feedback).to_contain_text("SD preset accepted")
        page.clock.fast_forward(8500)
        page.evaluate("viewer.frame(320, 240)")
        expect(feedback).to_contain_text("Frame size is still 320 × 240")
        quality.select_option("FHD")
        page.evaluate("viewer.frame(1920, 1080)")
        expect(feedback).to_contain_text("Frame size changed to 1920 × 1080")
        expect(page.locator("#camera-resolution")).to_have_text("Receiving 1920 × 1080")

        record = page.locator("#camera-record")
        expect(page.get_by_role("button", name="Save photo", exact=True)).to_be_enabled()
        expect(page.get_by_role("button", name="Full screen", exact=True)).to_have_attribute("title", "Full screen")
        icon_paths = page.locator("button.camera-action use").evaluate_all(
            "icons => icons.map(icon => icon.getAttribute('href'))")
        sprite = page.request.get(base + "/static/camera-icons.svg")
        assert sprite.ok
        assert all(f'id="{path.split("#")[1]}"' in sprite.text() for path in icon_paths)
        record.click()
        expect(record).to_have_text("Stop & save clip")
        expect(record.locator("use")).to_have_attribute("href", "/static/camera-icons.svg#i-stop")
        expect(page.locator("#record-clock")).to_be_visible()
        with page.expect_download() as photo:
            page.locator("#camera-photo").click()
        assert Path(photo.value.path()).read_bytes().startswith(b"\xff\xd8")
        expect(page.locator("#photo-status")).to_contain_text("Photo download started")
        page.wait_for_timeout(1300)
        with page.expect_download() as clip:
            record.click()
        data = Path(clip.value.path()).read_bytes()
        assert len(data) > 256
        expect(page.locator("#clip-status")).to_contain_text("Clip download started")
        expect(page.locator("#record-clock")).to_be_hidden()
        with page.expect_download() as repeated:
            page.locator("#clip-download").click()
        assert Path(repeated.value.path()).read_bytes() == data

        record.click()
        page.wait_for_timeout(1200)
        with page.expect_download() as automatic:
            page.clock.fast_forward(300000)
        assert Path(automatic.value.path()).stat().st_size > 256
        expect(record).to_have_text("Record clip")
        expect(record.locator("use")).to_have_attribute("href", "/static/camera-icons.svg#i-record")
        record.click()
        page.wait_for_timeout(1200)
        with page.expect_download() as final:
            page.evaluate("viewer.close()")
        assert Path(final.value.path()).stat().st_size > 256
        expect(page.locator("#clip-download")).to_be_visible()
        expect(page.locator("#clip-status")).to_contain_text("Clip download started")
        expect(page.locator("#camera-resolution")).to_be_empty()
        browser.close()


if __name__ == "__main__":
    check_viewer(sys.argv[1])
