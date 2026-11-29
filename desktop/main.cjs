"use strict";
const { app, BrowserWindow, dialog, session, shell, systemPreferences } = require("electron");
const { readFileSync } = require("node:fs");
const { spawn } = require("node:child_process");
const { randomBytes } = require("node:crypto");
const path = require("node:path");
const readline = require("node:readline");

app.setName("Dusty");
if (process.platform === "win32") app.setAppUserModelId("org.dustyapp.desktop");
let window, backend, origin;
let quitting = false;

async function startBackend() {
  const root = app.isPackaged ? path.join(process.resourcesPath, "backend") : path.join(__dirname, "build", "backend");
  const python = path.join(root, "python", process.platform === "win32" ? "python.exe" : "bin/python3");
  const secret = randomBytes(32).toString("hex");
  const child = spawn(python, ["-I", "-B", "-u", path.join(root, "service.py")], {
    cwd: root, windowsHide: true, stdio: ["pipe", "pipe", "inherit"],
  });
  backend = child;
  const port = await new Promise((resolve, reject) => {
    const lines = readline.createInterface({ input: child.stdout });
    const timer = setTimeout(() => reject(new Error("The local service took too long to start.")), 45000);
    const finish = (callback, value) => { clearTimeout(timer); callback(value); };
    lines.on("line", line => {
      if (/^\d{1,5}$/.test(line) && Number(line) <= 65535) finish(resolve, line);
    });
    child.on("error", error => finish(reject, error));
    child.stdin.on("error", error => finish(reject, error));
    child.once("exit", () => {
      backend = null;
      finish(reject, new Error("The local service closed during startup."));
      if (window && !quitting) {
        dialog.showErrorBox("Dusty disconnected", "The local service closed. Reopen Dusty to connect again.");
        app.quit();
      }
    });
    child.stdin.write(JSON.stringify({ secret, data: path.join(app.getPath("userData"), "data") }) + "\n");
  });
  origin = "http://127.0.0.1:" + port;
  await session.defaultSession.cookies.set({ url: origin, name: "dusty_window", value: secret,
    httpOnly: true, sameSite: "strict", path: "/" });
}

function configurePermissions() {
  const ownPage = url => { try { return new URL(url).origin === origin; } catch { return false; } };
  const browser = session.defaultSession;
  browser.setPermissionCheckHandler((contents, permission, requestingOrigin, details) =>
    Boolean(window && contents === window.webContents && ownPage(requestingOrigin) &&
      (permission === "fullscreen" || (permission === "media" && details.mediaType === "audio"))));
  browser.setPermissionRequestHandler(async (contents, permission, respond, details) => {
    if (!window || contents !== window.webContents || !ownPage(details.requestingUrl)) return respond(false);
    if (permission === "fullscreen") return respond(true);
    if (permission !== "media" || !details.mediaTypes?.length || details.mediaTypes.some(t => t !== "audio")) return respond(false);
    try { respond(process.platform !== "darwin" || await systemPreferences.askForMediaAccess("microphone")); }
    catch { respond(false); }
  });
  window.webContents.on("will-navigate", (event, url) => { if (!ownPage(url)) event.preventDefault(); });
  const catalogPath = app.isPackaged ? path.join(process.resourcesPath, "backend/static/models.json") :
    path.join(__dirname, "build/backend/static/models.json");
  const models = JSON.parse(readFileSync(catalogPath, "utf8"));
  const sources = new Set(models.flatMap(model => Object.values(model.sources || {})));
  window.webContents.setWindowOpenHandler(({ url }) => {
    const page = new URL(window.webContents.getURL());
    if (page.origin === origin && page.pathname === "/compatibility" && sources.has(url) && url.startsWith("https://")) {
      shell.openExternal(url).catch(() => dialog.showErrorBox("Could not open source", "Check your default browser and try again."));
    }
    return { action: "deny" };
  });
}

async function openWindow() {
  await startBackend();
  if (quitting) return;
  window = new BrowserWindow({ title: "Dusty", width: 1360, height: 900, minWidth: 600, minHeight: 460,
    backgroundColor: "#f4f6f9", autoHideMenuBar: true, show: false,
    webPreferences: { sandbox: true, contextIsolation: true, nodeIntegration: false } });
  configurePermissions();
  window.once("ready-to-show", () => window?.show());
  window.on("closed", () => { window = null; });
  await window.loadURL(origin);
}

if (!app.requestSingleInstanceLock()) app.quit();
else {
  app.on("second-instance", () => {
    if (window?.isMinimized()) window.restore();
    window?.show(); window?.focus();
  });
  app.on("window-all-closed", () => app.quit());
  app.on("before-quit", event => {
    if (quitting || !backend || backend.exitCode !== null) return;
    event.preventDefault();
    quitting = true;
    const child = backend;
    const timer = setTimeout(() => child.kill(), 9500);
    child.once("close", () => { clearTimeout(timer); app.quit(); });
    child.stdin.end();
  });
  app.whenReady().then(openWindow).catch(error => {
    if (!quitting) dialog.showErrorBox("Dusty could not open", error.message);
    app.quit();
  });
}
