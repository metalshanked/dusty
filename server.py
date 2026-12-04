"""Local dashboard for the owner's Roborock account."""

from __future__ import annotations

import asyncio
import os
import secrets
import time
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

import tempfile
from starlette.middleware.trustedhost import TrustedHostMiddleware
from dusty import __version__
from dusty.api_tokens import ApiTokens, account_key, register_token_settings, script_route
from dusty.assistant import CommandText, ConfirmedCommand, prepare_command
from dusty.hardware import register_hardware
from dusty.inbox import register_inbox
from dusty.workflows import register_workflows
from dusty.lan import lan_address
from dusty.remember import LIFETIME, RememberedSession
from fastapi import Body, FastAPI, HTTPException, Request, Response
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from roborock.exceptions import RoborockException

ROOT = Path(__file__).parent
STATIC = ROOT / "static"
BUNDLE = STATIC / "dist" / "main.js"  # built from web/*.ts by `npm run build`


def create_app(data_dir: Path = Path("/data")) -> FastAPI:
    from robot import RoborockService
    runtime = tempfile.TemporaryDirectory(prefix="dusty-", dir="/dev/shm" if Path("/dev/shm").is_dir() else None)
    service = RoborockService(Path(runtime.name), history_dir=data_dir / "cleaning-history")
    login_lock = asyncio.Lock()
    owner = None
    pending_until = 0.0
    expires = 0
    saved = RememberedSession(data_dir / "remembered-session.bin")
    api_tokens = ApiTokens(data_dir)
    lan_ip = os.environ.get("DUSTY_LAN_IP")
    allowed_hosts = ["127.0.0.1", "localhost", "[::1]"]
    if lan_ip:
        allowed_hosts.append(lan_address(lan_ip))

    def owns_session(request):
        token = request.cookies.get("dusty_owner", "")
        return (owner is not None and token.isascii() and secrets.compare_digest(token, owner)
                and (not expires or time.time() < expires)
                and (not pending_until or time.monotonic() < pending_until))

    def set_cookie(request, response, token, max_age=None):
        response.set_cookie("dusty_owner", token, httponly=True, samesite="strict",
                            secure=request.url.scheme == "https", max_age=max_age)

    async def expire_browser():
        nonlocal owner, expires, pending_until
        if (expires and time.time() >= expires) or (pending_until and time.monotonic() >= pending_until):
            if expires:
                saved.clear()
            await service.logout()
            owner, expires, pending_until = None, 0, 0

    async def connect_session(session):
        if service.auth_state()["logged_in"] and account_key(service.session_for_storage()) == account_key(session):
            return
        await service.restore_session(session)

    async def resume_browser(request):
        nonlocal owner, expires, pending_until
        async with login_lock:
            await expire_browser()
            if owner is not None and (service.auth_state()["logged_in"] or owns_session(request)):
                return
            token = request.cookies.get("dusty_owner", "")
            record = saved.load(token)
            if record:
                until, session = record
                await connect_session(session)
                expires = until
                owner, pending_until = token, 0

    def owner_session(request):
        if not owns_session(request) or not service.auth_state()["logged_in"]:
            raise HTTPException(403, "Sign in to Dusty to manage local API tokens.")
        return service.session_for_storage()

    async def script_request(request, call_next, authorization):
        # Keep account replacement and revocation serialized with the authenticated call.
        async with login_lock:
            grant = api_tokens.resolve(authorization)
            if grant is None:
                return JSONResponse({"detail": "Invalid, expired or revoked API token."}, status_code=401,
                                    headers={"WWW-Authenticate": "Bearer"})
            access, session = grant
            if not script_route(request.url.path) or (request.method != "GET" and access != "control"):
                return JSONResponse({"detail": "This token does not grant access to this operation."}, status_code=403)
            await expire_browser()
            if pending_until:
                return JSONResponse({"detail": "Browser sign-in is in progress. Retry shortly."}, status_code=409)
            if owner is not None and account_key(service.session_for_storage()) != account_key(session):
                return JSONResponse({"detail": "This token belongs to a different account."}, status_code=403)
            try:
                await connect_session(session)
                if service.auth_state().get("error"):
                    await service.reconnect()
                    if service.auth_state().get("error"):
                        raise ValueError("Roborock connection unavailable")
            except (RoborockException, TimeoutError, ValueError):
                return JSONResponse({"detail": "Roborock could not reconnect. Check your connection and sign-in."}, status_code=503)
            return await call_next(request)

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        await service.start()
        yield
        try:
            await service.stop()
        finally:
            runtime.cleanup()

    app = FastAPI(title="Dusty", version=__version__, lifespan=lifespan, docs_url=None, redoc_url=None)
    # Mostly for opening it from another device: the script and map data shrink to about a third.
    app.add_middleware(GZipMiddleware, minimum_size=2048, compresslevel=5)

    @app.middleware("http")
    async def revalidate_static(request: Request, call_next):
        # Always re-check UI files so a normal reload picks up changes.
        origin = request.headers.get("origin")
        if lan_ip and request.url.hostname == lan_ip and request.url.scheme != "https":
            return JSONResponse({"detail": "Use the HTTPS address on your LAN."}, status_code=403)
        if origin and origin != str(request.base_url).rstrip("/"):
            return JSONResponse({"detail": "Use the local Dusty page."}, status_code=403)
        authorization = request.headers.get("authorization")
        management = request.url.path == "/api/settings/tokens" or request.url.path.startswith("/api/settings/tokens/")
        if (management or authorization is not None) and request.url.path.startswith("/api/"):
            if request.url.hostname not in {"localhost", "127.0.0.1", "::1"} or (lan_ip and request.url.scheme == "https"):
                return JSONResponse({"detail": "Use the local Dusty address for API tokens."}, status_code=403)
            if authorization is not None:
                response = await script_request(request, call_next, authorization)
                response.headers["Cache-Control"] = "no-store"
                return response
        if request.url.path.startswith("/api/") and not owns_session(request):
            await resume_browser(request)
        if request.url.path.startswith("/api/") and not owns_session(request):
            can_pair = request.url.path == "/api/auth/code" and (owner is None or
                       (not service.auth_state()["logged_in"] and time.monotonic() > pending_until))
            if not can_pair:
                if request.url.path == "/api/auth" and owner is None and not service.auth_state()["logged_in"]:
                    return JSONResponse({**service.auth_state(), "restart_needed": False}, headers={"Cache-Control": "no-store"})
                if request.url.path == "/api/auth":
                    return JSONResponse({"logged_in": False, "demo": False, "code_sent": False}, headers={"Cache-Control": "no-store"})
                return JSONResponse({"detail": "Use the browser session that requested the sign-in code."}, status_code=403)
        if pending_until and request.url.path.startswith("/api/") and request.url.path not in {
            "/api/auth", "/api/auth/login", "/api/auth/code", "/api/auth/logout"
        }:
            return JSONResponse({"detail": "Finish signing in first."}, status_code=403)
        response = await call_next(request)
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["X-Frame-Options"] = "DENY"
        if request.url.path.startswith("/api/"):
            response.headers["Cache-Control"] = "no-store"
        if request.url.path.startswith("/static/"):
            response.headers["Cache-Control"] = "no-cache"
        return response

    @app.exception_handler(RoborockException)
    async def roborock_error(_req: Request, exc: RoborockException):
        return JSONResponse({"detail": f"Roborock could not confirm this request ({type(exc).__name__}). Refresh before retrying."}, status_code=502)

    @app.exception_handler(TimeoutError)
    async def timeout_error(_req, _exc):
        return JSONResponse({"detail": "Roborock timed out. Refresh before retrying a change."}, status_code=504)

    @app.exception_handler(ValueError)
    async def value_error(_req: Request, exc: ValueError):
        return JSONResponse({"detail": str(exc)}, status_code=400)

    async def ctrl(duid: str):
        try:
            return await service.controller(duid)
        except KeyError:
            raise HTTPException(404, "Robot not found") from None

    app.add_middleware(TrustedHostMiddleware, allowed_hosts=allowed_hosts)
    register_hardware(app, service, ctrl, lambda ws: owns_session(ws) and service.auth_state()["logged_in"], data_dir)
    register_workflows(app, service, ctrl)
    register_inbox(app, service)
    register_token_settings(app, api_tokens, owner_session, login_lock)

    @app.get("/health")
    async def health():
        return {"status": "ok"}

    @app.get("/api/auth")
    async def auth():
        return {**service.auth_state(), "remembered_until": expires or None, "restart_needed": False}

    @app.post("/api/auth/code")
    async def request_code(request: Request, response: Response, email: str = Body(..., embed=True), send: bool = Body(True, embed=True), region: str = Body("auto", embed=True)):
        nonlocal owner, pending_until
        async with login_lock:
            if owner is not None and service.auth_state()["logged_in"]:
                raise HTTPException(409, "Sign out before connecting another account.")
            if owner and time.monotonic() <= pending_until and not owns_session(request):
                raise HTTPException(409, "Another browser is signing in.")
            if owner is None and service.auth_state()["logged_in"]:
                await service.logout()
            await service.request_code(email, send, region)
            owner = secrets.token_urlsafe(32)
            pending_until = time.monotonic() + 600
            set_cookie(request, response, owner)
        return service.auth_state()

    @app.post("/api/auth/login")
    async def login(request: Request, response: Response, code: str = Body(..., embed=True),
                    remember: bool = Body(False, embed=True)):
        nonlocal owner, expires, pending_until
        async with login_lock:
            if not owns_session(request):
                raise HTTPException(403, "Request a sign-in code in this browser.")
            await service.login(code)
            api_tokens.on_account_change(keep=account_key(service.session_for_storage()))
            token = secrets.token_urlsafe(32)
            try:
                if remember:
                    expires = saved.save(token, service.session_for_storage())
                else:
                    saved.clear()
                    expires = 0
            except OSError:
                await service.logout()
                owner, expires, pending_until = None, 0, 0
                raise HTTPException(503, "Could not update the sign-in file. Check the /data volume before signing in again.") from None
            owner, pending_until = token, 0
            set_cookie(request, response, token, LIFETIME if remember else None)
        return service.auth_state()

    @app.post("/api/reconnect")
    async def reconnect():
        await service.reconnect()
        return service.auth_state()

    @app.post("/api/auth/logout")
    async def logout(request: Request, response: Response):
        nonlocal owner, expires, pending_until
        async with login_lock:
            if not owns_session(request):
                raise HTTPException(403, "Sign out in the browser that owns this session.")
            if service.auth_state()["logged_in"]:
                api_tokens.on_account_change()
                saved.clear()
            await service.logout()
            owner, expires, pending_until = None, 0, 0
            response.delete_cookie("dusty_owner")
        return service.auth_state()

    @app.get("/api/devices")
    async def devices():
        return await service.devices()

    @app.get("/api/devices/{duid}/status")
    async def status(duid: str):
        return await (await ctrl(duid)).status()

    @app.get("/api/devices/{duid}/map")
    async def map_(duid: str, since: str | None = None, img: str | None = None, refresh: bool = False):
        return await (await ctrl(duid)).map(since, img, refresh=refresh)

    @app.get("/api/devices/{duid}/settings")
    async def settings(duid: str):
        return await (await ctrl(duid)).settings()

    @app.get("/api/devices/{duid}/volume")
    async def voice_volume(duid: str):
        return {"volume": await (await ctrl(duid)).voice_volume()}

    @app.get("/api/devices/{duid}/estimates")
    async def estimates(duid: str):
        return await (await ctrl(duid)).estimates()

    @app.get("/api/devices/{duid}/freshness")
    async def freshness(duid: str):
        return await (await ctrl(duid)).freshness()

    @app.get("/api/devices/{duid}/history")
    async def cleaning_history(duid: str):
        return {"runs": (await ctrl(duid)).cleaning_runs()}

    @app.get("/api/devices/{duid}/history/{run_id}/map")
    async def cleaning_history_map(duid: str, run_id: str):
        if image := await (await ctrl(duid)).cleaning_run_map(run_id):
            return Response(content=image, media_type="image/png")
        raise HTTPException(404, "Cleaning path unavailable.")

    @app.get("/api/devices/{duid}/suspects")
    async def suspects(duid: str):
        return await (await ctrl(duid)).suspects()

    @app.post("/api/devices/{duid}/assistant/preview")
    async def command_preview(duid: str, command: CommandText):
        plan = await prepare_command(await ctrl(duid), command.text)
        return plan.preview()

    @app.post("/api/devices/{duid}/suspects/name")
    async def name_suspect(duid: str, x: int = Body(...), y: int = Body(...), name: str = Body("")):
        return await (await ctrl(duid)).name_suspect(x, y, name)

    @app.post("/api/devices/{duid}/action")
    async def action(duid: str, body: dict[str, Any] = Body(...)):
        name = body.pop("action", None)
        if not name:
            raise HTTPException(400, "Missing action")
        controller = await ctrl(duid)
        async with controller.write_lock:
            if name == "assistant":
                try:
                    command = ConfirmedCommand.model_validate(body)
                except ValueError:
                    raise HTTPException(422, "Preview and confirm the assistant command first.") from None
                plan = await prepare_command(controller, command.text, refresh_map=True)
                if not secrets.compare_digest(plan.confirmation, command.confirmation):
                    raise HTTPException(409, "The vacuum or room settings changed. Preview the command again.")
                return await controller.action(plan.action, plan.params)
            if name in {"merge_rooms", "split_room", "save_restrictions", "save_thresholds"}:
                await controller.check_edit_revision(body.get("revision"))
            return await controller.action(name, body)

    @app.get("/compatibility", include_in_schema=False)
    async def compatibility():
        return FileResponse(STATIC / "compatibility.html", headers={"Cache-Control": "no-store"})

    @app.get("/")
    async def index():
        if not BUNDLE.exists():
            return HTMLResponse(
                "<p style='font:16px system-ui;margin:40px'>Dusty's interface is missing. For a source checkout, "
                "run <code>npm ci</code> and <code>npm run build</code>.</p>",
                status_code=503,
            )
        return FileResponse(STATIC / "index.html", headers={"Cache-Control": "no-store"})

    app.mount("/static", StaticFiles(directory=STATIC), name="static")
    return app

