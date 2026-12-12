# Use AlterEgo as a Claude custom connector

Claude (claude.ai, the Claude apps, Claude Code) can add AlterEgo as a
custom connector. Claude calls the bridge from Anthropic's servers, so
the bridge needs a public HTTPS address, and Claude signs in with
OAuth, not with `/pair`. This page covers both.

Pairing with `/pair` keeps working exactly as before for Muse and
`op_call.py`. OAuth is added beside it and stays off until you set
`PC_BRIDGE_PUBLIC_URL`.

## How sign-in works

1. Claude registers itself with the bridge (Dynamic Client Registration).
   Only Claude's own callback and loopback addresses (Claude Code) are
   accepted as redirect addresses; anything else is refused.
2. Claude opens the bridge's sign-in page in your browser. The page asks
   for the **6-digit pairing code** shown in the AlterEgo window on the
   PC. It's the same code `/pair` uses: single-use, 30 minutes, and
   pairing locks after 5 wrong guesses.
3. The bridge gives Claude a 1-hour access token and a 30-day refresh
   token. The refresh token rotates every time it's used.

Only SHA-256 hashes of these tokens are stored, in
`%APPDATA%\pc-mcp-bridge\oauth.json`. To cut Claude off:

- `POST /logout` with any valid token: ends every paired session and
  every OAuth grant.
- `POST /revoke` with Claude's token: ends that one client's grant.
- Delete `oauth.json`: ends every OAuth grant at once, even while the
  server runs.

Every sign-in step is in the event log (`OAuthClientRegistered`,
`OAuthConsentGranted`, `OAuthTokenIssued`, `SessionRevoked`), and every
tool call Claude makes is logged with session id `oauth_<fingerprint>`,
so you can tell its calls from Muse's with `query_events`.

## Setup on the PC (AlterEgo already installed)

### 1. Give the PC a public HTTPS address

**Option A: Tailscale Funnel**

```powershell
tailscale funnel --bg 8765
tailscale funnel status
```

`status` prints the public address, like
`https://<machine>.<tailnet>.ts.net`. If Funnel isn't allowed on your
tailnet yet, the first command prints a link to turn it on (HTTPS
certificates and the Funnel attribute in your tailnet policy). Funnel
listens on 443 by default; `--https=8443` or `--https=10000` also
work. Turn it off with `tailscale funnel --bg 8765 off`.

Funnel makes the address reachable by anyone on the internet. Every
route except `/health`, `/pair`, `/chat` and the OAuth sign-in
endpoints needs a token, but keep that in mind.

**Option B: your existing Cloudflare tunnel**

`cloudflared tunnel run pc-bridge` already publishes
`https://pc.secscan.info`. That works too: use it as the public URL
below and skip Funnel.

Don't put a Cloudflare Access login in front of it: Claude's servers
can't get through an Access sign-in, so the connector would fail. The
bridge's own OAuth sign-in is the gate. For an extra layer, a
Cloudflare WAF rule can let `/mcp`, `/token` and `/register` through
only from Anthropic's range `160.79.104.0/21`; leave `/authorize`,
`/oauth/consent` and `/.well-known/*` open, because your own browser
opens the sign-in page.

### 2. Tell the bridge its public address and restart it

In the PowerShell window or script that starts the server (for example
`scripts\start_bridge.ps1`), set the variable before `server.py` runs:

```powershell
$env:PC_BRIDGE_PUBLIC_URL = "https://<machine>.<tailnet>.ts.net"
```

No trailing slash and no path. After the restart the console prints:

```
connector URL (OAuth sign-in on): https://<machine>.<tailnet>.ts.net/mcp
```

Check it from any browser:
`https://<machine>.<tailnet>.ts.net/.well-known/oauth-protected-resource/mcp`
should show JSON naming that same `/mcp` URL.

### 3. Add the connector in Claude

1. In Claude, open Settings, then Connectors (in some apps: Plugins or
   Connections), and choose to add a custom connector.
2. Name: `AlterEgo`. URL: the connector URL from step 2, ending in
   `/mcp`. Leave the OAuth client ID and secret empty.
3. Click Connect. Your browser opens the AlterEgo sign-in page. Type the
   pairing code from the PC's AlterEgo window and click Allow.

All 109 tools are then available to Claude. Your permission posture
(`PC_BRIDGE_PERMISSION_MODE`) applies to Claude's calls the same way it
applies to Muse's: in `dontAsk` no dialog appears on the PC.

## Troubleshooting

- **"Couldn't reach the MCP server"**: open the `.well-known` URL above.
  A 404 means `PC_BRIDGE_PUBLIC_URL` isn't set in the process that's
  running; a timeout means the tunnel or Funnel is down.
- **Sign-in page says the link expired**: it lives 10 minutes. Click
  Connect again.
- **"pairing unavailable" / locked**: 5 wrong codes lock pairing.
  Delete `%APPDATA%\pc-mcp-bridge\pairing.lock` or restart the server.
- **Claude stops working after a while**: a refresh token unused for 30
  days expires; reconnect the connector.
