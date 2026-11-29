// Standalone launch check. Uses the macOS runner's Node and Dusty's embedded Chromium.
import assert from "node:assert/strict";
import { spawn } from "node:child_process";
import { mkdtemp, readFile, rm } from "node:fs/promises";
import os from "node:os";
import { existsSync } from "node:fs";
import path from "node:path";
import { setTimeout as delay } from "node:timers/promises";

const app = process.argv[2];
const scratch = await mkdtemp(path.join(os.tmpdir(), "dusty-cdp-"));
const portFile = path.join(scratch, "DevToolsActivePort");
const child = spawn(app, [`--user-data-dir=${scratch}`, "--remote-debugging-port=0"], {
  stdio: ["ignore", "inherit", "inherit"],
});
const stopped = new Promise((resolve, reject) => {
  child.once("error", reject);
  child.once("exit", (status, signal) => resolve({ status, signal }));
});
let websocket;
try {
  const deadline = Date.now() + 35_000;
  async function waitFor(fn, message) {
    while (Date.now() < deadline) {
      if (child.exitCode !== null || child.signalCode !== null) throw Error(`Electron exited: ${JSON.stringify(await stopped)}`);
      const result = await fn();
      if (result) return result;
      await delay(150);
    }
    throw Error(message);
  }
  await waitFor(() => existsSync(portFile), "Bundled Electron did not start its test listener.");
  const port = (await readFile(portFile, "utf8")).split("\n")[0];
  const target = await waitFor(async () => {
    const response = await fetch(`http://127.0.0.1:${port}/json/list`, { signal: AbortSignal.timeout(3000) });
    return (await response.json()).find(item => item.type === "page" && /^http:\/\/127\.0\.0\.1:[0-9]+\/$/.test(item.url));
  }, "Dusty's packaged window did not navigate to its local service.");
  websocket = new WebSocket(target.webSocketDebuggerUrl);
  await new Promise((resolve, reject) => {
    websocket.addEventListener("open", resolve, { once: true });
    websocket.addEventListener("error", reject, { once: true });
  });
  let id = 0;
  function call(method, params = {}) {
    return new Promise((resolve, reject) => {
      const request = ++id;
      const timer = setTimeout(() => reject(Error(`Chromium test call timed out: ${method}`)), 4000);
      const onReply = event => {
        const response = JSON.parse(String(event.data));
        if (response.id !== request) return;
        clearTimeout(timer);
        websocket.removeEventListener("message", onReply);
        if (response.error) reject(Error(response.error.message));
        else resolve(response.result);
      };
      websocket.addEventListener("message", onReply);
      websocket.send(JSON.stringify({ id: request, method, params }));
    });
  }
  await waitFor(async () => {
    const { result } = await call("Runtime.evaluate", {
      expression: "document.title === 'Dusty' && !!document.querySelector('#login-view:not([hidden]) #email-form')",
      returnByValue: true,
    });
    return result.value;
  }, "The signed-out Dusty screen did not render.");
  const { result } = await call("Runtime.evaluate", {
    expression: "Promise.all([fetch('/health').then(r => r.json()),fetch('/api/auth').then(r => r.json())])",
    awaitPromise: true, returnByValue: true,
  });
  assert.deepEqual(result.value[0], { status: "ok" });
  assert.equal(result.value[1].logged_in, false);
  assert.equal((await fetch(new URL("/health", target.url))).status, 403);
  console.log("Electron rendered Dusty's sign-in screen, used its bundled backend, and rejected another local client.");
  await call("Page.close");
  const resultAfterClose = await Promise.race([stopped, delay(14_000).then(() => null)]);
  assert.equal(resultAfterClose?.status, 0, "The app did not shut down cleanly after closing its window.");
  await assert.rejects(fetch(new URL("/health", target.url)));
  console.log("The application and local service shut down cleanly.");
} finally {
  websocket?.close();
  if (child.exitCode === null && child.signalCode === null) {
    child.kill();
    await Promise.race([stopped, delay(4000)]);
  }
  await rm(scratch, { recursive: true, force: true });
}
