# Build Dusty desktop

The desktop shell loads the same frontend and FastAPI routes as the single-container web deployment. Electron launches a bundled, isolated Python interpreter. The local service binds to loopback and accepts a random session credential from the desktop window. It exits when the window closes, including when its parent process terminates unexpectedly.

Build on Windows x64 or on a Mac with the target processor. Install Node.js 22.12 or later, Python 3.12 or 3.13, and uv. Run these commands from a fresh project checkout, substituting `windows-x64`, `mac-arm64` or `mac-x64` for TARGET.

```shell
npm ci
npm run check
python desktop/stage.py TARGET
cd desktop
npm ci
npm run dist
```

The installer or Mac app ZIP appears in `desktop/dist`. The packaging command uses the native architecture of the build host. A new stage requires an empty `desktop/build/backend` destination. To update locked Python dependencies after changing the shared requirements, run `uv pip compile --universal --python-version 3.13 --no-annotate --no-header desktop/requirements.in -o desktop/requirements.lock` from the project root.

Pass `--typed-only` to `desktop/stage.py` when packaging Dusty without the Assistant microphone. This omits the offline speech model. The camera’s existing audio controls are independent.

To test a packaged build, run `uv run --with playwright python desktop/smoke.py PATH_TO_EXECUTABLE` from the root. Use the installed Dusty.exe on Windows or Dusty.app/Contents/MacOS/Dusty on macOS. The test uses a temporary profile, checks the real packaged UI and backend, enters fullscreen, and verifies that closing the window releases the local listener. It needs a graphical session. Robot commands and Roborock sign-in require a separate hardware test.
