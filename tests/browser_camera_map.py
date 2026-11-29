"""Check floor fit and destination coordinates with a padded, simulated robot map."""
import sys
from playwright.sync_api import expect, sync_playwright


def check_map(base):
    with sync_playwright() as pw:
        browser = pw.chromium.launch(channel="chrome")
        page = browser.new_page(viewport={"width":1360,"height":900}, has_touch=True)
        page.route("**/api/**", lambda route: route.fulfill(json=[]))
        page.goto(base + "/hardware")
        page.evaluate("""async () => {
          const {cruisePicker} = await import('/static/camera-cruise.js');
          function image(mask) {
            const c=document.createElement('canvas');
            c.width=c.height=mask?150:600;
            const ctx=c.getContext('2d'); ctx.scale(mask?1:4,mask?1:4);
            ctx.fillStyle=mask?'rgb(4,0,0)':'#9bc5dc'; ctx.fillRect(53,48,36,52);
            ctx.fillRect(1,1,1,1); // isolated lidar return outside the rooms
            return c.toDataURL();
          }
          document.querySelector('#camera-navigation').hidden=false;
          document.querySelector('#camera-viewer').classList.add('is-viewing');
          const floor={width:600,height:600,scale:4,base:image(false),mask:image(true),available:true,
            edit_revision:'A',rooms:[{id:4,x:260,y:240,name:'Kitchen'}],robot:{x:252,y:312}};
          window.sent=[];
          window.picker=cruisePicker(async()=>floor, point=>window.sent.push(point),()=>{});
          await window.picker.load(); window.picker.render(false,false);
        }""")
        view = page.locator("#cruise-map")
        layer = page.locator("#cruise-image")
        box = lambda node: node.bounding_box()
        assert box(layer)["height"] * 208/600 >= box(view)["height"]*.84
        for group in [".camera-toolbar", ".cruise-actions", ".cruise-zoom", ".camera-modes", ".viewer-actions"]:
            boxes = [b.bounding_box() for b in page.locator(group+" button:visible").all()]
            assert max(b["height"] for b in boxes)-min(b["height"] for b in boxes) <= 1
            assert max(b["y"] for b in boxes)-min(b["y"] for b in boxes) <= 1
        for selector in [".camera-toolbar .icon-key", ".cruise-zoom button", ".camera-modes button"]:
            widths = [b.bounding_box()["width"] for b in page.locator(selector).all()]
            assert max(widths)-min(widths) <= 1
        expect(page.locator("#cruise-go")).to_be_disabled()
        for _ in range(2):
            page.locator("#cruise-plus").click()
        v = box(view)
        mx, my = v["x"]+v["width"]*.5, v["y"]+v["height"]*.5
        page.mouse.move(mx,my)
        page.mouse.down()
        page.mouse.move(mx+31,my+37,steps=6)
        page.mouse.up()
        expect(page.locator("#cruise-go")).to_be_disabled()
        page.locator("#cruise-expand").click()
        expect(page.locator("#cruise-dialog")).to_be_visible()
        assert box(view)["width"] > v["width"] * 1.5
        page.locator("#cruise-fit").click()
        v = box(view)
        mx, my = v["x"]+v["width"]/2, v["y"]+v["height"]/2
        original = box(layer)["width"]
        page.mouse.move(mx,my)
        page.mouse.wheel(0,-200)
        page.wait_for_function("w=>document.querySelector('#cruise-image').getBoundingClientRect().width>w",arg=original)
        r = box(layer)
        page.mouse.click(r["x"]+r["width"]*281/600,r["y"]+r["height"]*292/600)
        expect(page.locator("#cruise-status")).to_have_text("Kitchen selected.")
        page.locator("#cruise-go").click()
        point, = page.evaluate("window.sent")
        assert abs(point["x"]-281)<=1 and abs(point["y"]-292)<=1 and point["revision"]=="A", point
        page.keyboard.press("Escape")
        expect(page.locator("#cruise-expand")).to_be_focused()
        page.set_viewport_size({"width":375,"height":812})
        page.locator("#cruise-expand").click()
        page.locator("#cruise-fit").click()
        v = box(view)
        x, y = v["x"]+v["width"]/2,v["y"]+v["height"]/2
        original = box(layer)["width"]
        cdp = page.context.new_cdp_session(page)
        def touch(kind, spread):
            points = [] if not spread else [{"x":x-spread,"y":y,"id":1},{"x":x+spread,"y":y,"id":2}]
            cdp.send("Input.dispatchTouchEvent", {"type":kind,"touchPoints":points})
        touch("touchStart",25)
        touch("touchMove",50)
        touch("touchEnd",0)
        assert box(layer)["width"] > original*1.7
        assert len(page.evaluate("window.sent")) == 1
        assert page.locator("#cruise-dialog").evaluate("e=>e.scrollWidth <= e.clientWidth+1")
        page.locator("#cruise-done").click()
        expect(page.locator("#cruise-dialog")).not_to_be_visible()
        browser.close()


if __name__ == "__main__":
    check_map(sys.argv[1])
