"""OAuth sign-in for custom connectors (Claude and other MCP clients).

Drives the whole flow against the real app from server.build_app():
401 + discovery, dynamic registration (with the redirect allowlist),
/authorize -> consent page -> pairing code -> code, PKCE token exchange,
an authenticated MCP initialize, refresh rotation, /revoke and /logout.
Legacy /pair tokens must keep working beside OAuth.
"""
import base64
import hashlib
import json
import secrets
from urllib.parse import parse_qs, urlparse

import pytest

server = pytest.importorskip(
    "server", reason="MCP SDK not installed in this environment")
from starlette.testclient import TestClient  # noqa: E402

import oauth  # noqa: E402

PUBLIC = "https://test-pc.tail1234.ts.net"
CALLBACK = "https://claude.ai/api/mcp/auth_callback"
MCP_HEADERS = {"accept": "application/json, text/event-stream",
               "content-type": "application/json"}
INIT = {"jsonrpc": "2.0", "id": 1, "method": "initialize",
        "params": {"protocolVersion": "2025-06-18", "capabilities": {},
                   "clientInfo": {"name": "t", "version": "0"}}}


@pytest.fixture()
def client(monkeypatch):
    monkeypatch.setenv("PC_BRIDGE_PUBLIC_URL", PUBLIC)
    server._pairing.new_code()
    with TestClient(server.build_app(), base_url=PUBLIC) as c:
        yield c


def _pkce():
    verifier = secrets.token_urlsafe(48)
    challenge = base64.urlsafe_b64encode(
        hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    return verifier, challenge


def _register(c, uris=(CALLBACK,)):
    return c.post("/register", json={
        "client_name": "Claude", "redirect_uris": list(uris),
        "token_endpoint_auth_method": "none",
        "grant_types": ["authorization_code", "refresh_token"],
        "response_types": ["code"]})


def _sign_in(c):
    reg = _register(c)
    assert reg.status_code == 201, reg.text
    cid = reg.json()["client_id"]
    verifier, challenge = _pkce()
    r = c.get("/authorize", params={
        "response_type": "code", "client_id": cid, "redirect_uri": CALLBACK,
        "code_challenge": challenge, "code_challenge_method": "S256",
        "state": "st8", "scope": "pc",
        "resource": PUBLIC + "/mcp"}, follow_redirects=False)
    assert r.status_code == 302, r.text
    consent = urlparse(r.headers["location"])
    assert consent.path == "/oauth/consent"
    req = parse_qs(consent.query)["req"][0]
    page = c.get("/oauth/consent", params={"req": req})
    assert page.status_code == 200 and "pairing code" in page.text
    r = c.post("/oauth/consent", data={
        "req": req, "action": "allow", "code": server._pairing._code},
        follow_redirects=False)
    assert r.status_code == 302, r.text
    back = urlparse(r.headers["location"])
    assert f"{back.scheme}://{back.netloc}{back.path}" == CALLBACK
    q = parse_qs(back.query)
    assert q["state"] == ["st8"]
    tok = c.post("/token", data={
        "grant_type": "authorization_code", "code": q["code"][0],
        "redirect_uri": CALLBACK, "client_id": cid,
        "code_verifier": verifier, "resource": PUBLIC + "/mcp"})
    assert tok.status_code == 200, tok.text
    return cid, tok.json()


def test_unauthenticated_mcp_gets_401_with_resource_metadata(client):
    r = client.post("/mcp", json=INIT, headers=MCP_HEADERS)
    assert r.status_code == 401
    assert ('resource_metadata="%s/.well-known/oauth-protected-resource/mcp"'
            % PUBLIC) in r.headers["www-authenticate"]


def test_discovery_documents(client):
    prm = client.get("/.well-known/oauth-protected-resource/mcp").json()
    assert prm["resource"] == PUBLIC + "/mcp"
    assert prm["authorization_servers"][0].rstrip("/") == PUBLIC
    asm = client.get("/.well-known/oauth-authorization-server").json()
    assert asm["code_challenge_methods_supported"] == ["S256"]
    assert asm["registration_endpoint"] == PUBLIC + "/register"
    assert "offline_access" in asm["scopes_supported"]


def test_registration_rejects_foreign_redirects(client):
    assert _register(client, ["https://evil.example/cb"]).status_code == 400
    assert _register(client, ["http://localhost:4123/callback"]
                     ).status_code == 201


def test_wrong_pairing_code_is_refused(client):
    cid = _register(client).json()["client_id"]
    _, challenge = _pkce()
    r = client.get("/authorize", params={
        "response_type": "code", "client_id": cid, "redirect_uri": CALLBACK,
        "code_challenge": challenge, "code_challenge_method": "S256",
        "state": "x"}, follow_redirects=False)
    req = parse_qs(urlparse(r.headers["location"]).query)["req"][0]
    wrong = "000000" if server._pairing._code != "000000" else "111111"
    r = client.post("/oauth/consent", data={
        "req": req, "action": "allow", "code": wrong},
        follow_redirects=False)
    assert r.status_code == 401


def test_deny_redirects_with_access_denied(client):
    cid = _register(client).json()["client_id"]
    _, challenge = _pkce()
    r = client.get("/authorize", params={
        "response_type": "code", "client_id": cid, "redirect_uri": CALLBACK,
        "code_challenge": challenge, "code_challenge_method": "S256",
        "state": "x"}, follow_redirects=False)
    req = parse_qs(urlparse(r.headers["location"]).query)["req"][0]
    r = client.post("/oauth/consent", data={"req": req, "action": "deny"},
                    follow_redirects=False)
    assert r.status_code == 302
    assert "error=access_denied" in r.headers["location"]


def test_full_flow_then_refresh_rotation_and_revoke(client):
    cid, tok = _sign_in(client)
    auth = {"authorization": "Bearer " + tok["access_token"]}
    r = client.post("/mcp", json=INIT, headers={**MCP_HEADERS, **auth})
    assert r.status_code == 200, r.text

    # Only hashes are stored on disk.
    stored = (oauth._path()).read_text()
    assert tok["access_token"] not in stored
    assert tok["refresh_token"] not in stored

    # Refresh rotates: the old refresh token dies.
    r = client.post("/token", data={"grant_type": "refresh_token",
                                    "refresh_token": tok["refresh_token"],
                                    "client_id": cid})
    assert r.status_code == 200, r.text
    new = r.json()
    assert new["refresh_token"] != tok["refresh_token"]
    r = client.post("/token", data={"grant_type": "refresh_token",
                                    "refresh_token": tok["refresh_token"],
                                    "client_id": cid})
    assert r.status_code == 400 and r.json()["error"] == "invalid_grant"

    # /revoke with the OAuth token ends that client's grant.
    auth = {"authorization": "Bearer " + new["access_token"]}
    assert client.post("/revoke", headers=auth).json()["revoked"] is True
    r = client.post("/mcp", json=INIT, headers={**MCP_HEADERS, **auth})
    assert r.status_code == 401


def test_logout_clears_oauth_grants(client):
    _, tok = _sign_in(client)
    auth = {"authorization": "Bearer " + tok["access_token"]}
    assert client.post("/logout", headers=auth).status_code == 200
    assert client.post("/mcp", json=INIT,
                       headers={**MCP_HEADERS, **auth}).status_code == 401


def test_tool_calls_are_logged_under_the_client(client):
    cid, tok = _sign_in(client)
    lines = []
    for f in sorted((oauth.auth.app_dir() / "events").glob("*.jsonl")):
        lines += [json.loads(x) for x in f.read_text().splitlines() if x]
    types = [e.get("type") for e in lines]
    assert "OAuthClientRegistered" in types
    assert "OAuthConsentGranted" in types
    assert "OAuthTokenIssued" in types
    # Revocations are logged too (they used to fail validation).
    client.post("/revoke",
                headers={"authorization": "Bearer " + tok["access_token"]})
    lines = []
    for f in sorted((oauth.auth.app_dir() / "events").glob("*.jsonl")):
        lines += [json.loads(x) for x in f.read_text().splitlines() if x]
    assert any(e.get("type") == "SessionRevoked" for e in lines)
    # No raw token anywhere in the log.
    blob = json.dumps(lines)
    assert tok["access_token"] not in blob and tok["refresh_token"] not in blob


def test_paired_tokens_still_work_beside_oauth(client, monkeypatch):
    # server.py resolves its token path at import; point it at this
    # test's APPDATA (same file in production).
    monkeypatch.setattr(server, "SESSION_TOKEN_FILE",
                        oauth.auth.session_token_path())
    code = server._pairing._code
    r = client.post("/pair", json={"code": code})
    assert r.status_code == 200, r.text
    auth = {"authorization": "Bearer " + r.json()["token"]}
    r = client.post("/mcp", json=INIT, headers={**MCP_HEADERS, **auth})
    assert r.status_code == 200, r.text


def test_oauth_off_without_public_url(monkeypatch):
    monkeypatch.delenv("PC_BRIDGE_PUBLIC_URL", raising=False)
    with TestClient(server.build_app()) as c:
        assert c.get("/.well-known/oauth-authorization-server"
                     ).status_code in (401, 404)
        r = c.post("/mcp", json=INIT, headers=MCP_HEADERS)
        assert r.status_code == 401
        assert "www-authenticate" not in r.headers


def test_consent_page_cannot_be_framed(client):
    cid = _register(client).json()["client_id"]
    _, challenge = _pkce()
    r = client.get("/authorize", params={
        "response_type": "code", "client_id": cid, "redirect_uri": CALLBACK,
        "code_challenge": challenge, "code_challenge_method": "S256",
        "state": "x"}, follow_redirects=False)
    req = parse_qs(urlparse(r.headers["location"]).query)["req"][0]
    page = client.get("/oauth/consent", params={"req": req})
    assert page.headers["x-frame-options"] == "DENY"
    assert "If someone sent you this link" in page.text
