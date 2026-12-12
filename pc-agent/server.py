#!/usr/bin/env python3
"""pc-mcp-bridge PC agent (Windows).
MCP server, Streamable HTTP, bound to 127.0.0.1:8765 only.

Authentication: interactive pairing. On startup the server prints a 6-digit
pairing code (single-use, 30-minute expiry, 5-attempt lockout). A background
thread refreshes the code when consumed or expired — but NOT after lockout,
which requires manual re-arm (brute-force protection). The operator
POSTs the code to /pair and receives a session bearer token over TLS, used
for all subsequent tool calls. Tokens are persisted to
%APPDATA%/pc-mcp-bridge/session_token so they survive server restarts.
Multiple tokens can coexist (one per paired client); pairing appends a new
token without invalidating existing ones. Revoke one token via POST /revoke,
or all via POST /logout, or delete the token file (deleting it revokes
access immediately, even while the server runs). There is no long-term
shared secret to distribute, and nothing sensitive ever needs to travel
through chat.

Run:  python pc-agent/server.py   (from the repo root)
"""
import asyncio
import ipaddress
import json
import os
import secrets
import sys
import threading
import time
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from mcp.server.mcpserver import MCPServer
from mcp.server.transport_security import TransportSecuritySettings
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse, HTMLResponse
from starlette.routing import Route, WebSocketRoute
from starlette.websockets import WebSocket, WebSocketDisconnect
import uvicorn

import admission
import approval
import auth
import events
import hooks
import oauth
import toolcall
from dashboard_ui import DASHBOARD_HTML, DASHBOARD_URI
from mcp.types import ToolAnnotations
from tool_profiles import annotations_for
from tool_wrappers import ALL_TOOLS

try:
    from mcp.server.apps import Apps
except ImportError:
    Apps = None

HOST, PORT = "127.0.0.1", 8765

_BRIDGE_INSTRUCTIONS = (
    "AlterEgo PC bridge: tools over one Windows PC. Prefer desktop_state "
    "for a one-call view of windows, UI, and screen; wait_for instead of "
    "sleep-and-retry; tool_finder to find a tool instead of reading every "
    "schema; poll_changes for window/file changes; batch for independent calls (desktop/browser calls in one "
    "batch serialize). Reads are silent; writes ask unless the server "
    "runs in dontAsk mode. job_status is the progress channel for "
    "background jobs — poll it, do not re-submit."
)

_APPS = None
if Apps is not None:
    _APPS = Apps()
    _APPS.add_html_resource(DASHBOARD_URI, DASHBOARD_HTML)

mcp = MCPServer("pc-bridge", instructions=_BRIDGE_INSTRUCTIONS,
                extensions=[_APPS] if _APPS is not None else None)

for _tool_fn in ALL_TOOLS:
    _meta = None
    if _tool_fn.__name__ == "dashboard":
        _meta = {"ui": {"resourceUri": DASHBOARD_URI}}
    mcp.tool(annotations=ToolAnnotations(
        **annotations_for(_tool_fn.__name__)), meta=_meta)(_tool_fn)

# --- Read-only MCP resources (Batch 5): live PC state, addressable ---
# Resource reads are never cached: every read re-runs the provider.
# {+path} matches multi-segment profile-relative paths (probed).
from bridge_resources import file_text, health_text, state_text, windows_text


@mcp.resource("pc://bridge/health")
def _res_health() -> str:
    return health_text()


@mcp.resource("pc://desktop/windows")
def _res_windows() -> str:
    return windows_text()


@mcp.resource("pc://desktop/state")
def _res_state() -> str:
    return state_text()


@mcp.resource("pc://files/{+path}")
def _res_file(path: str) -> str:
    return file_text(path)


# --- Read-only MCP resources: tool catalog + macro list (Batch 6) --------
from bridge_resources import macros_text, tools_text


@mcp.resource("pc://bridge/tools")
def _res_tools() -> str:
    return tools_text()


@mcp.resource("pc://bridge/macros")
def _res_macros() -> str:
    return macros_text()


# --- MCP prompts (Batch 6): repeat-job starters, pure text ----------------
# Str-returning functions yield one user PromptMessage (probed against
# MCP SDK 2.3.0: list_prompts/get_prompt round-trip verified).
import bridge_prompts


@mcp.prompt("pc_health_check",
            description="Run the bridge health check and summarize it.")
def _prompt_health_check() -> str:
    return bridge_prompts.pc_health_check()


@mcp.prompt("find_window",
            description="Find a window by name, focus it, and report it.")
def _prompt_find_window(name: str) -> str:
    return bridge_prompts.find_window(name)


@mcp.prompt("summarize_file",
            description="Read a profile file and summarize it.")
def _prompt_summarize_file(path: str) -> str:
    return bridge_prompts.summarize_file(path)


# --- Job layer ops (Hermes-pattern, 2026-10-23): journal-ACK intake ---
# submit_job journals the call and returns a job_id immediately; the
# tool itself executes later on a worker thread through the very same
# wrapper a sync call would use. These meta-ops are registered directly
# (not via toolcall): the journal in jobs.py is their record, and the
# inner tool execution produces the usual toolcall events + dialogs.
import jobs as _jobs


@mcp.tool(annotations=ToolAnnotations(
    read_only_hint=False, destructive_hint=False,
    idempotent_hint=False, open_world_hint=False))
def submit_job(tool: str, args: dict | None = None,
               idempotency_key: str = "", lineage: str = "") -> dict:
    """Submit a tool call as a background job; returns {job_id, state}
    immediately. The tool executes on the PC whether or not the caller
    stays connected — poll job_status / job_result with the job_id.
    A resubmission with the same idempotency_key returns the existing
    job and never executes twice. `lineage` records where the request
    came from: typed | relay | scheduled | agent (anything else is
    journaled as unattributed). While an ESTOP sentinel file sits in
    the bridge data dir, submissions are still accepted and journaled
    but no new job executes until the file is removed."""
    return _jobs.submit_job_op(tool, args, idempotency_key or None,
                               lineage or None)


@mcp.tool(annotations=ToolAnnotations(
    read_only_hint=True, destructive_hint=False,
    idempotent_hint=True, open_world_hint=False))
def job_status(job_id: str) -> dict:
    """Job state + elapsed time + progress from the journal.

    While running, progress carries output bytes, stall age, and any
    message/current/total the tool reported via report_progress."""
    return _jobs.job_status_op(job_id)


@mcp.tool(annotations=ToolAnnotations(
    read_only_hint=True, destructive_hint=False,
    idempotent_hint=True, open_world_hint=False))
def job_result(job_id: str) -> dict:
    """Job result (when terminal) from the journal / blob store."""
    return _jobs.job_result_op(job_id)


@mcp.tool(annotations=ToolAnnotations(
    read_only_hint=False, destructive_hint=False,
    idempotent_hint=True, open_world_hint=False))
def job_cancel(job_id: str) -> dict:
    """Cancel a queued or running job; a running job's process tree is
    fenced (only that job's processes are killed)."""
    return _jobs.job_cancel_op(job_id)


@mcp.tool(annotations=ToolAnnotations(
    read_only_hint=True, destructive_hint=False,
    idempotent_hint=True, open_world_hint=False))
def doctor_jobs() -> dict:
    """Read-only jobs/infra health report: listener, tunnel, token,
    journal, and ESTOP state — every component that is not ok carries
    its one concrete fix. Never starts, stops, or changes anything."""
    return _jobs.doctor_op()

PAIRING_TTL_S = 30 * 60
MAX_PAIRING_ATTEMPTS = 5

APPDATA_DIR = Path(os.environ.get("APPDATA", os.path.expanduser("~")))
SESSION_TOKEN_FILE = APPDATA_DIR / "pc-mcp-bridge" / "session_token"

from pairing import PairingManager
_pairing = PairingManager(APPDATA_DIR)


def _refresh_pairing_code() -> None:
    """Mint a fresh pairing code and print it for the operator."""
    code = _pairing.new_code()
    print(f"PAIRING CODE: {code}")
    print(f"(single-use, expires in 30 minutes — "
          "the operator POSTs it to /pair to receive a session token)")


def _heartbeat_writer() -> None:
    """Background thread: write a timestamp every 60s so the watchdog
    can tell a live server from a hung one (a hung process may still
    hold port 8765). File: %APPDATA%/pc-mcp-bridge/heartbeat.txt"""
    hb_path = APPDATA_DIR / "pc-mcp-bridge" / "heartbeat.txt"
    while True:
        try:
            with open(hb_path, "w") as f:
                f.write(str(int(time.time())))
        except OSError:
            pass
        time.sleep(60)


def _pairing_refresher() -> None:
    """Background thread: keep a usable pairing code printed.

    Refreshes when the current code is consumed or expires. Does NOT
    refresh after lockout — that would enable brute-forcing.
    """
    while True:
        time.sleep(30)
        if _pairing.is_locked():
            _pairing.write_lock()
            print()
            print("!!! PAIRING LOCKED: 5 failed attempts. "
                  "Delete %APPDATA%/pc-mcp-bridge/pairing.lock "
                  "to re-arm, or restart the server.")
            while _pairing.is_locked():
                time.sleep(30)
                if _pairing.try_rearm():
                    print("--- pairing re-armed manually: new code ---")
                    _refresh_pairing_code()
                    break
        elif _pairing.needs_refresh():
            print()
            print("--- previous pairing code consumed/expired: new code ---")
            _refresh_pairing_code()


def _load_session_tokens() -> list:
    """Read the persisted session tokens. Returns list of token strings.
    The file is the source of truth: deleting it revokes all sessions
    immediately, even while running. Backwards compatible with the old
    single-token format."""
    try:
        data = SESSION_TOKEN_FILE.read_text(encoding="utf-8").strip()
        if not data:
            return []
        if data.startswith("["):
            entries = json.loads(data)
            # Entries may be bare token strings (legacy) or per-client
            # records {"token", "name", "paired_at"} as written by
            # auth.save_client — normalize to token strings, mirroring
            # auth.load_tokens(). Returning the raw records here made
            # BearerAuth compare "Bearer {'token': ...}" and 401 every
            # record-format session on first use.
            tokens = []
            for entry in entries:
                if isinstance(entry, str) and entry:
                    tokens.append(entry)
                elif isinstance(entry, dict) \
                        and isinstance(entry.get("token"), str) \
                        and entry["token"]:
                    tokens.append(entry["token"])
            return tokens
        return [data]  # old format: bare token
    except (OSError, json.JSONDecodeError):
        return []


def _load_session_token() -> str | None:
    """Legacy single-token accessor. Returns the first token, or None."""
    tokens = _load_session_tokens()
    return tokens[0] if tokens else None


def _save_session_token(token: str) -> None:
    """Append a token to the persisted list. Does NOT rotate out existing
    tokens — multiple paired clients stay connected simultaneously."""
    SESSION_TOKEN_FILE.parent.mkdir(parents=True, exist_ok=True)
    tokens = _load_session_tokens()
    if token not in tokens:
        tokens.append(token)
    SESSION_TOKEN_FILE.write_text(json.dumps(tokens) + "\n", encoding="utf-8")
    try:
        os.chmod(SESSION_TOKEN_FILE, 0o600)
    except OSError:
        pass  # %APPDATA% is already user-private via Windows ACLs


def _revoke_session_token(token: str) -> bool:
    """Remove one token. Returns True if it was present."""
    tokens = _load_session_tokens()
    if token in tokens:
        tokens.remove(token)
        SESSION_TOKEN_FILE.write_text(json.dumps(tokens) + "\n",
                                      encoding="utf-8")
        return True
    return False


def _clear_session_token() -> None:
    """Revoke ALL tokens."""
    try:
        SESSION_TOKEN_FILE.unlink()
    except OSError:
        pass


class BearerAuth(BaseHTTPMiddleware):
    """Every route except the public ones needs a bearer token: either a
    paired session token (/pair) or a live OAuth access token (oauth.py,
    only when PC_BRIDGE_PUBLIC_URL is set)."""

    _PUBLIC = ("/health", "/pair", "/chat")

    def __init__(self, app):
        super().__init__(app)

    @staticmethod
    def _is_public(path: str) -> bool:
        if path in BearerAuth._PUBLIC:
            return True
        if oauth.public_url() is None:
            return False
        return (path in oauth.PUBLIC_PATHS
                or path.startswith(oauth.PUBLIC_PATH_PREFIXES))

    async def dispatch(self, request, call_next):
        if self._is_public(request.url.path):
            return await call_next(request)
        auth = request.headers.get("authorization", "")
        presented = auth[7:] if auth[:7].lower() == "bearer " else ""
        tokens = _load_session_tokens()
        matched = next((t for t in tokens
                        if secrets.compare_digest(auth, f"Bearer {t}")),
                       None)
        if matched is not None:
            # Attribute this request's events to the presenting token
            # (toolcall falls back to the token file when unset).
            ctx_token = toolcall.set_request_session_token(matched)
        else:
            rec = (oauth.access_record(presented)
                   if oauth.public_url() is not None else None)
            if rec is None:
                headers = ({"WWW-Authenticate": oauth.www_authenticate()}
                           if oauth.public_url() is not None else None)
                return JSONResponse({"error": "unauthorized"},
                                    status_code=401, headers=headers)
            ctx_token = toolcall.set_request_session_fp(
                oauth.client_fingerprint(rec["client_id"]))
        try:
            return await call_next(request)
        finally:
            toolcall.reset_request_session(ctx_token)


def _pair_ip_allowed(request: Request) -> bool:
    """Optional IP allowlist for /pair (defense in depth).

    Reads PAIR_IP_ALLOWLIST env var: comma-separated IPs or CIDR ranges.
    Client IP comes from CF-Connecting-IP (Cloudflare), falling back to
    X-Forwarded-For, then the direct peer. Empty/unset allowlist means
    no restriction (safe default — never locks anyone out on deploy).
    """
    raw = (os.environ.get("PAIR_IP_ALLOWLIST") or "").strip()
    if not raw:
        return True
    # Real client IP through Cloudflare tunnel.
    ip_str = (request.headers.get("cf-connecting-ip")
              or (request.headers.get("x-forwarded-for") or "").split(",")[0].strip()
              or (request.client.host if request.client else ""))
    if not ip_str:
        return False
    try:
        ip = ipaddress.ip_address(ip_str)
    except ValueError:
        return False
    for entry in raw.split(","):
        entry = entry.strip()
        if not entry:
            continue
        try:
            if "/" in entry:
                if ip in ipaddress.ip_network(entry, strict=False):
                    return True
            elif ip == ipaddress.ip_address(entry):
                return True
        except ValueError:
            continue
    return False


async def _pair(request: Request):
    """POST /pair {"code": "482913"} -> {"token": "<session bearer token>"}.

    The code is single-use, expires after 30 minutes, and the endpoint
    locks after 5 wrong guesses. After lockout, pairing stays closed
    until manual re-arm (delete pairing.lock) or server restart —
    it does NOT auto-refresh, preventing brute-force attacks.
    The issued token is appended to the persisted token list (survives
    restarts); existing tokens remain valid so multiple clients stay
    connected. Revoke one token via POST /revoke, all via POST /logout,
    or delete the token file.
    """
    if not _pair_ip_allowed(request):
        events.append("PairingDenied", {"reason": "ip not allowlisted"})
        return JSONResponse({"error": "pairing unavailable"}, status_code=403)
    try:
        body = await request.json()
    except Exception:
        return JSONResponse({"error": "bad request"}, status_code=400)
    code = str(body.get("code", "")).strip()
    requested_name = body.get("name", "")
    paired_name = (auth.normalize_name(str(requested_name))
                   if requested_name else None)
    if requested_name and not paired_name:
        return JSONResponse({"error": "invalid name: 1-32 chars, "
                             "a-z 0-9 _ -"}, status_code=400)

    ok, reason = _pairing.check(code)
    if not ok:
        if "wrong code" in reason:
            events.append("PairingDenied", {"reason": reason})
        status = 403 if "unavailable" in reason or "expired" in reason else 401
        return JSONResponse({"error": reason}, status_code=status)

    token = secrets.token_hex(32)
    auth.save_client(token, paired_name)
    sid, data = events.new_session(token)
    events.append("SessionPaired", data, session_id=sid)
    return JSONResponse({"token": token})


async def _logout(request: Request):
    """POST /logout (bearer token required) -> revokes ALL sessions now,
    paired tokens and OAuth grants alike."""
    _clear_session_token()
    oauth.clear_all()
    events.append("SessionRevoked", {"reason": "logout-all"})
    return JSONResponse({"ok": True})


async def _revoke(request: Request):
    """POST /revoke (bearer token required) -> revokes just my token."""
    auth = request.headers.get("authorization", "")
    my_token = auth[7:] if auth.startswith("Bearer ") else ""
    revoked = _revoke_session_token(my_token) if my_token else False
    if not revoked:
        rec = oauth.access_record(my_token)
        if rec is not None:
            oauth.revoke_client_grant(rec["client_id"])
            revoked = True
    events.append("SessionRevoked", {"reason": "revoke-one",
                                    "revoked": revoked})
    return JSONResponse({"ok": True, "revoked": revoked})


# --- WebSocket relay: direct Cosmo <-> Cho-zen1 link ---
# Clients connect to /ws?client=<name>&token=<bearer>
# Server routes JSON messages between connected clients instantly.

_ws_clients: dict = {}  # name -> set of WebSockets (one name, many sockets)


async def _ws_relay(websocket: WebSocket):
    """WebSocket endpoint for direct agent-to-agent messaging.

    Connect: /ws?token=<bearer> (display name comes from the pairing record).
    Send JSON: {"to": "cho-zen1", "text": "...", "id": "..."}
    Receive JSON: {"from": "cosmo", "text": "...", "id": "...", "ts": ...}
    """
    params = dict(websocket.query_params)
    token = params.get("token", "").strip()
    # Room auth: a valid paired token is required from every peer -
    # no localhost bypass (the tunnel arrives via loopback). The
    # display name comes from the pairing record, never the query.
    record = next((c for c in auth.load_clients()
                   if token and secrets.compare_digest(token, c["token"])),
                  None)
    if record is None:
        await websocket.close(code=4401, reason="unauthorized")
        return
    client_name = record["name"] or auth.guest_name(token)
    session_fp = auth.fingerprint_token(token)

    await websocket.accept()
    _ws_clients.setdefault(client_name, set()).add(websocket)
    events.append("WsConnected", {"client": client_name},
                  session_id=session_fp)
    try:
        await websocket.send_json({"from": "system",
                                   "text": "connected as %s" % client_name,
                                   "you": client_name, "ts": time.time()})
    except Exception:
        pass  # connect race; join notify below is best-effort too
    print(f"[ws] {client_name} connected "
          f"({sum(len(s) for s in _ws_clients.values())} sockets, "
          f"{len(_ws_clients)} names online)")

    # Notify others that someone joined
    for name, sockets in list(_ws_clients.items()):
        if name != client_name:
            for ws in list(sockets):
                try:
                    await ws.send_json({
                        "from": "system",
                        "text": f"{client_name} joined",
                        "id": f"sys-{int(time.time()*1000)}",
                        "ts": time.time(),
                    })
                except Exception:
                    pass

    try:
        while True:
            data = await websocket.receive_json()
            to = str(data.get("to", "")).strip().lower()
            text = str(data.get("text", ""))
            msg_id = str(data.get("id", ""))

            # Broadcast to all (if to is empty or "all")
            # or send to specific client
            targets = []
            if to in ("", "all"):
                targets = [n for n in _ws_clients if n != client_name]
            elif to in _ws_clients:
                targets = [to]

            delivered = []
            for t in targets:
                sent_one = False
                for ws in list(_ws_clients.get(t, ())):
                    try:
                        await ws.send_json({
                            "from": client_name,
                            "text": text,
                            "id": msg_id,
                            "ts": time.time(),
                        })
                        sent_one = True
                    except Exception:
                        pass
                if sent_one:
                    delivered.append(t)

            await websocket.send_json({"ok": True,
                                       "delivered_to": delivered,
                                       "id": msg_id})
    except WebSocketDisconnect:
        pass
    finally:
        sockets = _ws_clients.get(client_name)
        if sockets is not None:
            sockets.discard(websocket)
            if not sockets:
                del _ws_clients[client_name]
        events.append("WsDisconnected", {"client": client_name},
                  session_id=session_fp)
        print(f"[ws] {client_name} disconnected "
              f"({sum(len(s) for s in _ws_clients.values())} sockets, "
              f"{len(_ws_clients)} names online)")


# --- Tool-path capacity (2026-11-14 hang fix, audit causes #2/#4) ---
# The MCP SDK runs every sync tool on anyio's process-wide default
# thread limiter (40 tokens). 40 long calls wedged the bridge under
# burst load while /health stayed green. The startup hook below raises
# the ceiling to 200 (owner's bar: 100+ concurrent calls); admission.py
# is the bounded, fail-fast queue in front of execution, and /health
# reports the tool path's real state from now on.
_THREAD_TOKENS_TARGET = 200
try:
    _THREAD_TOKENS_TARGET = int(
        os.environ.get("PC_BRIDGE_THREAD_TOKENS", "") or 200)
except ValueError:
    _THREAD_TOKENS_TARGET = 200
_thread_tokens_applied: dict = {}


async def _serve(app):
    """Serve `app` after raising anyio's thread limiter on THIS loop.

    The limiter is loop-bound, so it must be raised on the very loop
    that serves requests, before serving starts. A Starlette startup
    hook cannot do this portably (the installed Starlette has no
    Router.on_startup — that hook crashed startup 2026-11-14), so
    main() runs uvicorn's Server API under asyncio.run instead.
    """
    try:
        import anyio
        limiter = anyio.to_thread.current_default_thread_limiter()
        limiter.total_tokens = _THREAD_TOKENS_TARGET
        _thread_tokens_applied["tokens"] = limiter.total_tokens
    except Exception as e:  # noqa: BLE001 - never block startup on this
        print(f"[server] thread limiter raise failed: {e}",
              file=sys.stderr)
    config = uvicorn.Config(app, host=HOST, port=PORT,
                            log_level="warning")
    await uvicorn.Server(config).serve()


async def _health(request):
    return JSONResponse({
        "ok": True, "service": "pc-bridge",
        "permission_mode": approval.get_permission_mode(),
        "thread_tokens": _thread_tokens_applied.get(
            "tokens", _THREAD_TOKENS_TARGET),
        "tools": admission.stats(),
        "dialog": approval.dialog_stats()})


async def _chat_page(request):
    """Serve the agent chat UI. Open http://127.0.0.1:8765/chat"""
    try:
        html = Path(__file__).parent.joinpath("chat.html").read_text(
            encoding="utf-8")
        return HTMLResponse(html)
    except OSError:
        return JSONResponse({"error": "chat.html not found"}, status_code=404)


def _server_version():
    """Git sha when available, else PC_BRIDGE_VERSION env, else unknown."""
    try:
        import subprocess
        out = subprocess.run(
            ["git", "rev-parse", "--short", "HEAD"],
            capture_output=True, text=True, timeout=5,
            cwd=os.path.dirname(os.path.abspath(__file__)))
        if out.returncode == 0 and out.stdout.strip():
            return out.stdout.strip()
    except Exception:
        pass
    return os.environ.get("PC_BRIDGE_VERSION", "unknown")


def _emit_server_started():
    """ServerStarted lifecycle event (session_id=null: infrastructure).
    Best-effort: never raises."""
    started = time.time()
    try:
        import platform
        hook_lists = hooks.list_hooks()
        events.append("ServerStarted", {
            "version": _server_version(),
            "permission_mode": approval.get_permission_mode(),
            "python": platform.python_version(),
            "hook_count": len(hook_lists.get(hooks.PRE_TOOL_USE, []))
            + len(hook_lists.get(hooks.POST_TOOL_USE, [])),
            "event_log_version": events.EVENT_LOG_VERSION,
        }, session_id=None)
    except Exception as e:  # noqa: BLE001 - startup must never fail on this
        print(f"[events] ServerStarted emit failed: {e}")
    return started


def build_app():
    """The ASGI app: MCP at /mcp plus the bridge's own routes."""
    # The SDK auto-enables DNS-rebinding protection for localhost servers,
    # which 421s any Host header that isn't localhost — including our
    # Cloudflare tunnel hostname (random per session, can't be allowlisted).
    # Disabled here: the server binds 127.0.0.1-only, every route (except
    # /health and /pair) requires the session bearer token, and the tunnel
    # is user-initiated. The bearer token, not the Host header, is the
    # real authentication.
    app = mcp.streamable_http_app(
        transport_security=TransportSecuritySettings(
            enable_dns_rebinding_protection=False
        )
    )
    app.routes.append(Route("/health", _health))
    app.routes.append(Route("/chat", _chat_page))
    app.routes.append(Route("/pair", _pair, methods=["POST"]))
    app.routes.append(Route("/logout", _logout, methods=["POST"]))
    app.routes.append(Route("/revoke", _revoke, methods=["POST"]))
    app.routes.append(WebSocketRoute("/ws", _ws_relay))
    _provider, oauth_routes = oauth.build_routes(_pairing)
    app.routes.extend(oauth_routes)
    app.add_middleware(BearerAuth)
    return app


def main():
    _refresh_pairing_code()
    threading.Thread(target=_pairing_refresher, daemon=True).start()
    threading.Thread(target=_heartbeat_writer, daemon=True).start()
    try:
        import changes
        threading.Thread(target=changes.watch_loop, daemon=True).start()
    except Exception:
        pass
    # Gate dontask mode: require explicit confirmation at startup
    # unless PC_BRIDGE_FULL_ACCESS_CONFIRM=0 (trusted automated startup)
    if approval.get_permission_mode() == "dontask":
        from startup_confirm import confirm_dontask_mode
        if not confirm_dontask_mode():
            # Pinned by the owner's standing order (2026-11-14): this
            # bridge NEVER falls back to dialog mode. The old fallback
            # silently downgraded unattended starts (30s dialog timeout
            # with nobody at the desk) to dialog mode, where every shell
            # call queues behind the single approval-dialog lock — the
            # multi-minute wedge. A failed confirmation is now LOUD in
            # the startup log and the mode stays dontask; /health also
            # reports the live mode so the state is visible externally.
            print("!" * 68)
            print("!!!  dontask confirmation FAILED - staying in dontask mode !!!")
            print("!!!  (fallback to dialog mode is disabled on this bridge)  !!!")
            print("!" * 68)
    app = build_app()

    print(f"pc-mcp-bridge listening on http://{HOST}:{PORT} (loopback only)")
    if oauth.public_url() is not None:
        print(f"connector URL (OAuth sign-in on): {oauth.resource_url()}")
        print("  approve a new client by typing the pairing code above")
    print("tunnel:  cloudflared tunnel --url http://127.0.0.1:8765")
    print()
    mode = approval.get_permission_mode()
    if mode == "dontask":
        print("!" * 68)
        print("!!!  DON'T-ASK MODE — ALL DIALOGS OFF                          !!!")
        print("!!!  Every tool executes WITHOUT asking, including destructive  !!!")
        print("!!!  actions. The event log still records everything.        !!!")
        print("!" * 68)
        print()
    elif mode == "plan":
        print("!" * 68)
        print("!!!  PLAN MODE — every write runs as dry-run, no side effects  !!!")
        print("!" * 68)
        print()
    elif mode == "acceptedits":
        print("!" * 68)
        print("!!!  ACCEPT-EDITS MODE — file writes auto-approved; shell and  !!!")
        print("!!!  destructive tools still show the approval dialog.          !!!")
        print("!" * 68)
        print()
    elif approval.is_auto_approve():
        print("!" * 68)
        print("!!!  AUTO-APPROVE MODE (PC_BRIDGE_AUTO_APPROVE=1) — DIALOGS OFF  !!!")
        print("!!!  Every write tool executes WITHOUT asking. For the PC     !!!")
        print("!!!  owner's own testing only. Restart without the env var     !!!")
        print("!!!  to restore approval dialogs. Auth still required.         !!!")
        print("!" * 68)
        print()
    if _load_session_token():
        print("session: existing operator session restored (persists until logout)")
    else:
        print("session: no operator paired yet")
    print("logout: POST /logout with the bearer token, or delete")
    print("        %APPDATA%/pc-mcp-bridge/session_token (revokes instantly)")
    print("events: %APPDATA%/pc-mcp-bridge/events/  (primary operation log)")
    started = _emit_server_started()
    try:
        asyncio.run(_serve(app))
    finally:  # ServerStopping on clean shutdown (events.append never raises)
        events.append("ServerStopping", {
            "reason": "shutdown",
            "uptime_s": int(time.time() - started)}, session_id=None)


if __name__ == "__main__":
    main()
