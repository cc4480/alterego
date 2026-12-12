"""OAuth 2.1 sign-in for MCP clients that cannot use /pair (Claude custom
connectors, Claude Code, any spec-compliant MCP client).

Off unless PC_BRIDGE_PUBLIC_URL is set (the public HTTPS origin of the
tunnel, e.g. https://my-pc.tail1234.ts.net). When on, the server is its
own authorization server:

  GET  /.well-known/oauth-protected-resource[/mcp]  RFC 9728
  GET  /.well-known/oauth-authorization-server      RFC 8414
  POST /register   Dynamic Client Registration (RFC 7591)
  GET  /authorize  -> redirects to /oauth/consent
  GET/POST /oauth/consent  the PC owner types the 6-digit pairing code
  POST /token      authorization_code (PKCE S256) + refresh_token
  POST /revoke     (the bridge's own: revokes the presenting token's grant)

The consent step reuses the existing pairing code: the code is printed
on the PC's own console, so only someone who can see that console can
approve a new client. It shares the pairing manager, so it is also
single-use, expires in 30 minutes and locks after 5 wrong guesses.

Tokens: opaque random strings. Only their SHA-256 is stored, in
%APPDATA%/pc-mcp-bridge/oauth.json. Access tokens live 1 hour, refresh
tokens 30 days and rotate on every use (a used refresh token is dead).
Deleting oauth.json, or POST /logout, revokes every OAuth grant at once,
even while the server runs: the file is re-read on every check.

Redirect URIs are allowlisted at registration: Claude's hosted callback
and loopback addresses (Claude Code). PC_BRIDGE_OAUTH_REDIRECTS adds
more (comma-separated exact URIs).
"""
from __future__ import annotations

import hashlib
import html
import json
import os
import secrets
import threading
import time
from urllib.parse import urlencode, urlparse

from pydantic import AnyUrl
from starlette.requests import Request
from starlette.responses import HTMLResponse, JSONResponse, RedirectResponse

import auth
import events

from mcp.server.auth.provider import (
    AccessToken,
    AuthorizationCode,
    AuthorizationParams,
    AuthorizeError,
    RefreshToken,
    RegistrationError,
    TokenError,
    construct_redirect_uri,
)
from mcp.shared.auth import OAuthClientInformationFull, OAuthToken

ACCESS_TTL_S = 60 * 60
REFRESH_TTL_S = 30 * 24 * 60 * 60
CODE_TTL_S = 5 * 60
CONSENT_TTL_S = 10 * 60
MAX_CLIENTS = 50
SCOPES = ["pc"]
VALID_SCOPES = ["pc", "offline_access"]

CLAUDE_CALLBACKS = (
    "https://claude.ai/api/mcp/auth_callback",
    "https://claude.com/api/mcp/auth_callback",
)

OAUTH_FILE = "oauth.json"
_LOCK = threading.Lock()


# ---------------------------------------------------------------- config
def public_url() -> str | None:
    """Public origin (no trailing slash), or None when OAuth is off."""
    raw = (os.environ.get("PC_BRIDGE_PUBLIC_URL") or "").strip().rstrip("/")
    if not raw:
        return None
    p = urlparse(raw)
    if p.scheme != "https" and p.hostname not in ("localhost", "127.0.0.1"):
        raise ValueError("PC_BRIDGE_PUBLIC_URL must be https:// "
                         "(got %r)" % raw)
    return raw


def resource_url() -> str:
    return public_url() + "/mcp"


def resource_metadata_url() -> str:
    return public_url() + "/.well-known/oauth-protected-resource/mcp"


def www_authenticate() -> str:
    return ('Bearer resource_metadata="%s", scope="%s"'
            % (resource_metadata_url(), " ".join(SCOPES)))


def redirect_allowed(uri: str) -> bool:
    """Claude's hosted callback, any loopback http URI (Claude Code uses
    an ephemeral port), or an exact URI from PC_BRIDGE_OAUTH_REDIRECTS."""
    uri = str(uri)
    if uri in CLAUDE_CALLBACKS:
        return True
    extra = [u.strip() for u in
             (os.environ.get("PC_BRIDGE_OAUTH_REDIRECTS") or "").split(",")
             if u.strip()]
    if uri in extra:
        return True
    p = urlparse(uri)
    return (p.scheme == "http" and p.hostname in ("localhost", "127.0.0.1")
            and not p.username and not p.password)


# ---------------------------------------------------------------- store
def _hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def _path():
    return auth.app_dir() / OAUTH_FILE


def _empty():
    return {"clients": {}, "access": {}, "refresh": {}}


def _load() -> dict:
    """Never raises: missing or corrupt file = no grants (fail closed)."""
    try:
        data = json.loads(_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return _empty()
    if not isinstance(data, dict):
        return _empty()
    for k in ("clients", "access", "refresh"):
        if not isinstance(data.get(k), dict):
            data[k] = {}
    return data


def _save(data: dict) -> None:
    now = time.time()
    data["access"] = {h: r for h, r in data["access"].items()
                      if r.get("expires_at", 0) > now}
    data["refresh"] = {h: r for h, r in data["refresh"].items()
                       if r.get("expires_at", 0) > now}
    p = _path()
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=1) + "\n", encoding="utf-8")
    try:
        os.chmod(tmp, 0o600)
    except OSError:
        pass
    os.replace(tmp, p)


def clear_all() -> None:
    """Revoke every client and token (POST /logout)."""
    with _LOCK:
        try:
            _path().unlink()
        except OSError:
            pass


def client_fingerprint(client_id: str) -> str:
    return "oauth_" + hashlib.sha256(client_id.encode()).hexdigest()[:12]


# ---------------------------------------------------------------- provider
class BridgeOAuthProvider:
    """OAuthAuthorizationServerProvider for the MCP SDK's auth routes."""

    def __init__(self, pairing):
        self._pairing = pairing
        # Consent requests waiting for the pairing code, in memory only.
        self._pending: dict[str, dict] = {}
        self._codes: dict[str, AuthorizationCode] = {}
        self._mem_lock = threading.Lock()

    # -- clients
    async def get_client(self, client_id: str):
        rec = _load()["clients"].get(client_id)
        if rec is None:
            return None
        return OAuthClientInformationFull.model_validate(rec)

    async def register_client(self, client_info: OAuthClientInformationFull):
        uris = [str(u) for u in (client_info.redirect_uris or [])]
        if not uris or not all(redirect_allowed(u) for u in uris):
            events.append("OAuthClientRejected",
                          {"reason": "redirect uri not allowed",
                           "redirect_uris": uris[:5]})
            raise RegistrationError(
                error="invalid_redirect_uri",
                error_description="redirect_uri not allowed by this bridge")
        with _LOCK:
            data = _load()
            if len(data["clients"]) >= MAX_CLIENTS:
                raise RegistrationError(
                    error="invalid_client_metadata",
                    error_description="too many registered clients; "
                    "POST /logout or delete oauth.json on the PC")
            data["clients"][client_info.client_id] = client_info.model_dump(
                mode="json", exclude_none=True)
            _save(data)
        events.append("OAuthClientRegistered", {
            "client": client_fingerprint(client_info.client_id),
            "client_name": (client_info.client_name or "")[:64],
            "redirect_hosts": sorted({urlparse(u).hostname or ""
                                      for u in uris})})

    # -- authorize: hand off to the consent page
    async def authorize(self, client: OAuthClientInformationFull,
                        params: AuthorizationParams) -> str:
        if not redirect_allowed(str(params.redirect_uri)):
            raise AuthorizeError(error="invalid_request",
                                 error_description="redirect_uri not allowed")
        req_id = secrets.token_urlsafe(24)
        with self._mem_lock:
            now = time.time()
            self._pending = {k: v for k, v in self._pending.items()
                             if v["expires_at"] > now}
            self._pending[req_id] = {
                "client_id": client.client_id,
                "client_name": client.client_name or "",
                "params": params,
                "expires_at": now + CONSENT_TTL_S,
            }
        return public_url() + "/oauth/consent?" + urlencode({"req": req_id})

    def _take_pending(self, req_id: str, peek=False):
        with self._mem_lock:
            rec = self._pending.get(req_id)
            if rec is None or rec["expires_at"] <= time.time():
                self._pending.pop(req_id, None)
                return None
            if not peek:
                del self._pending[req_id]
            return rec

    # -- consent page (GET shows form, POST checks the pairing code)
    async def consent(self, request: Request):
        if request.method == "GET":
            req_id = request.query_params.get("req", "")
            rec = self._take_pending(req_id, peek=True)
            if rec is None:
                return HTMLResponse(_page("This sign-in link has expired. "
                                          "Start connecting again from "
                                          "your MCP client."), 400)
            return HTMLResponse(_consent_form(req_id, rec),
                                headers=_NO_FRAME)

        form = await request.form()
        req_id = str(form.get("req", ""))
        action = str(form.get("action", ""))
        rec = self._take_pending(req_id, peek=True)
        if rec is None:
            return HTMLResponse(_page("This sign-in link has expired. "
                                      "Start connecting again from your "
                                      "MCP client."), 400)
        params: AuthorizationParams = rec["params"]
        fp = client_fingerprint(rec["client_id"])
        if action == "deny":
            self._take_pending(req_id)
            events.append("OAuthConsentDenied", {"client": fp})
            return RedirectResponse(construct_redirect_uri(
                str(params.redirect_uri), error="access_denied",
                error_description="denied by the PC owner",
                state=params.state), 302)

        ok, reason = self._pairing.check(str(form.get("code", "")).strip())
        if not ok:
            events.append("PairingDenied", {"reason": reason, "via": "oauth",
                                            "client": fp})
            return HTMLResponse(_consent_form(req_id, rec, error=reason), 401,
                                headers=_NO_FRAME)

        self._take_pending(req_id)
        code = secrets.token_urlsafe(32)
        with self._mem_lock:
            self._codes[code] = AuthorizationCode(
                code=code,
                scopes=params.scopes or SCOPES,
                expires_at=time.time() + CODE_TTL_S,
                client_id=rec["client_id"],
                code_challenge=params.code_challenge,
                redirect_uri=params.redirect_uri,
                redirect_uri_provided_explicitly=(
                    params.redirect_uri_provided_explicitly),
                resource=params.resource,
            )
        events.append("OAuthConsentGranted", {"client": fp})
        return RedirectResponse(construct_redirect_uri(
            str(params.redirect_uri), code=code, state=params.state), 302)

    # -- codes
    async def load_authorization_code(self, client, authorization_code):
        with self._mem_lock:
            c = self._codes.get(authorization_code)
        if c is None or c.client_id != client.client_id:
            return None
        if c.expires_at <= time.time():
            with self._mem_lock:
                self._codes.pop(authorization_code, None)
            return None
        return c

    async def exchange_authorization_code(self, client, authorization_code):
        with self._mem_lock:
            if self._codes.pop(authorization_code.code, None) is None:
                raise TokenError("invalid_grant", "code already used")
        tok = self._issue(client.client_id, authorization_code.scopes,
                          authorization_code.resource)
        events.append("OAuthTokenIssued", {
            "client": client_fingerprint(client.client_id),
            "grant": "authorization_code"},
            session_id=client_fingerprint(client.client_id))
        return tok

    # -- refresh
    async def load_refresh_token(self, client, refresh_token):
        rec = _load()["refresh"].get(_hash(refresh_token))
        if (rec is None or rec["client_id"] != client.client_id
                or rec["expires_at"] <= time.time()):
            return None
        return RefreshToken(token=refresh_token, client_id=rec["client_id"],
                            scopes=rec["scopes"],
                            expires_at=int(rec["expires_at"]),
                            resource=rec.get("resource"))

    async def exchange_refresh_token(self, client, refresh_token, scopes):
        with _LOCK:
            data = _load()
            if data["refresh"].pop(_hash(refresh_token.token), None) is None:
                raise TokenError("invalid_grant", "refresh token not valid")
            _save(data)  # rotate: the presented refresh token is now dead
        tok = self._issue(client.client_id, scopes or refresh_token.scopes,
                          refresh_token.resource)
        events.append("OAuthTokenIssued", {
            "client": client_fingerprint(client.client_id),
            "grant": "refresh_token"},
            session_id=client_fingerprint(client.client_id))
        return tok

    def _issue(self, client_id, scopes, resource) -> OAuthToken:
        access = secrets.token_urlsafe(32)
        refresh = secrets.token_urlsafe(32)
        now = time.time()
        with _LOCK:
            data = _load()
            if client_id not in data["clients"]:
                raise TokenError("invalid_client", "client revoked")
            data["access"][_hash(access)] = {
                "client_id": client_id, "scopes": list(scopes),
                "expires_at": now + ACCESS_TTL_S, "resource": resource}
            data["refresh"][_hash(refresh)] = {
                "client_id": client_id, "scopes": list(scopes),
                "expires_at": now + REFRESH_TTL_S, "resource": resource}
            _save(data)
        return OAuthToken(access_token=access, token_type="Bearer",
                          expires_in=ACCESS_TTL_S,
                          scope=" ".join(scopes), refresh_token=refresh)

    # -- access
    async def load_access_token(self, token: str):
        rec = access_record(token)
        if rec is None:
            return None
        return AccessToken(token=token, client_id=rec["client_id"],
                           scopes=rec["scopes"],
                           expires_at=int(rec["expires_at"]),
                           resource=rec.get("resource"))

    async def revoke_token(self, token):
        revoke_client_grant(token.client_id)


def revoke_client_grant(cid: str) -> None:
    """End every token of one client (keeps its registration)."""
    with _LOCK:
        data = _load()
        data["access"] = {k: v for k, v in data["access"].items()
                          if v["client_id"] != cid}
        data["refresh"] = {k: v for k, v in data["refresh"].items()
                           if v["client_id"] != cid}
        _save(data)
    events.append("SessionRevoked", {"reason": "oauth-revoke",
                                    "client": client_fingerprint(cid)})


def access_record(token: str) -> dict | None:
    """The stored record of a live OAuth access token, else None."""
    if not token:
        return None
    rec = _load()["access"].get(_hash(token))
    if not rec or rec.get("expires_at", 0) <= time.time():
        return None
    return rec


# ---------------------------------------------------------------- html
# The consent page must never load inside someone else's frame.
_NO_FRAME = {"X-Frame-Options": "DENY",
             "Content-Security-Policy": "frame-ancestors 'none'",
             "Cache-Control": "no-store"}
_STYLE = ("body{font-family:system-ui,sans-serif;max-width:30rem;"
          "margin:3rem auto;padding:0 1rem;line-height:1.5}"
          "input{font-size:1.5rem;letter-spacing:.3rem;width:9rem}"
          "button{font-size:1rem;padding:.5rem 1rem;margin-right:.5rem}"
          ".warn{background:#fff4e5;padding:.75rem;border-radius:6px}"
          ".err{color:#b00020}")


def _page(body: str) -> str:
    return ("<!doctype html><meta charset=utf-8><meta name=viewport "
            "content='width=device-width'><title>AlterEgo sign-in</title>"
            "<style>%s</style><h1>AlterEgo</h1><p>%s</p>"
            % (_STYLE, html.escape(body)))


def _consent_form(req_id: str, rec: dict, error: str | None = None) -> str:
    params: AuthorizationParams = rec["params"]
    host = urlparse(str(params.redirect_uri)).hostname or "?"
    name = rec["client_name"] or "An MCP client"
    loopback = host in ("localhost", "127.0.0.1")
    err = ("<p class=err>%s</p>" % html.escape(error)) if error else ""
    # Whoever started this sign-in gets the PC, so the owner must have
    # started it: a link someone sent them is the classic trap.
    warn = ("<p class=warn>Only approve if you started this sign-in "
            "yourself just now. If someone sent you this link, click Deny. "
            "%s</p>" % (
                "This client sends you back to <b>%s</b> on the computer "
                "you are signing in from." % html.escape(host)
                if loopback else
                "After you approve, you go back to <b>%s</b>."
                % html.escape(host)))
    return (
        "<!doctype html><meta charset=utf-8><meta name=viewport "
        "content='width=device-width'><title>AlterEgo sign-in</title>"
        "<style>%s</style><h1>Allow %s to control this PC?</h1>"
        "<p><b>%s</b> is asking for every AlterEgo tool on this PC: screen, "
        "keyboard and mouse, files, shell and browser.</p>%s%s"
        "<form method=post action='/oauth/consent'>"
        "<input type=hidden name=req value='%s'>"
        "<p>Type the 6-digit pairing code shown in the AlterEgo window on "
        "the PC:</p><p><input name=code inputmode=numeric "
        "autocomplete=one-time-code pattern='[0-9]{6}' maxlength=6></p>"
        "<p><button name=action value=allow>Allow</button>"
        "<button name=action value=deny formnovalidate>Deny</button></p>"
        "</form>"
        % (_STYLE, html.escape(name), html.escape(name), warn, err,
           html.escape(req_id, quote=True)))


# ---------------------------------------------------------------- wiring
def build_routes(pairing):
    """(provider, routes) for server.py, or (None, []) when OAuth is off."""
    if public_url() is None:
        return None, []
    from pydantic import AnyHttpUrl
    from starlette.routing import Route
    from mcp.server.auth.routes import (create_auth_routes,
                                        create_protected_resource_routes)
    from mcp.server.auth.settings import (ClientRegistrationOptions,
                                          RevocationOptions)

    provider = BridgeOAuthProvider(pairing)
    issuer = AnyHttpUrl(public_url())
    routes = create_auth_routes(
        provider, issuer,
        client_registration_options=ClientRegistrationOptions(
            enabled=True, valid_scopes=VALID_SCOPES, default_scopes=SCOPES),
        # Off on purpose: the SDK's /revoke would shadow the bridge's own
        # POST /revoke, which already ends the presenting token's grant.
        revocation_options=RevocationOptions(enabled=False),
    )
    prm = create_protected_resource_routes(
        AnyHttpUrl(resource_url()), [issuer], scopes_supported=SCOPES,
        resource_name="AlterEgo PC bridge")
    routes += prm
    # Root-level alias too: some clients probe /.well-known/... without
    # the /mcp suffix.
    for r in prm:
        routes.append(Route("/.well-known/oauth-protected-resource",
                            endpoint=r.endpoint, methods=["GET", "OPTIONS"]))
        break
    routes.append(Route("/oauth/consent", provider.consent,
                        methods=["GET", "POST"]))
    return provider, routes


PUBLIC_PATH_PREFIXES = ("/.well-known/",)
PUBLIC_PATHS = ("/authorize", "/token", "/register", "/oauth/consent")
