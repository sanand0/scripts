# LocalMCP2: ChatGPT, Claude and Gemini to local MCP

`mcpserver.py` lets ChatGPT, Claude and Gemini read files and run commands on my laptops:
`@LocalMCP2` is graphene, `@Plutonium` is Plutonium. Prefer `@LocalMCP2`.

## Turn on and off

**graphene**: run this in a terminal and leave it open. Ctrl-C turns it off.

```bash
cd ~/Downloads
mcpserver -p ~/Downloads,~/code,~/r2,~/Dropbox,~/Documents,~/Music
```

**Plutonium**: run these from any machine with SSH over Tailscale.

```bash
ssh plutonium powershell -nop mcpserver on      # Now and at every boot. Run again to load new code
ssh plutonium powershell -nop mcpserver off     # Stays off after a reboot
ssh plutonium powershell -nop mcpserver status
```

**Access**:

- `@LocalMCP2`: runs as me in a Docker container. It sees the folders after `-p` (`:ro` is read-only), the current
  folder, and tool logins and caches that `dev.sh` adds. This is [not a firm boundary](#mounts-and-permissions).
- `@Plutonium`: runs directly on Windows **as administrator**. It can read, change or delete anything, and
  sees all secrets, including API keys in my Windows environment.

## How it connects

Every request needs auth, because the server runs shell commands. This is graphene's setup.
Plutonium uses only [Cloudflare and OAuth](#plutonium-windows), for all three apps.

| App | Route | Auth |
| --- | --- | --- |
| ChatGPT | OpenAI tunnel | `tunnel-client` adds `Authorization: Bearer $MCPSERVER_KEY` |
| Claude, Gemini | `https://mcp.s-anand.net/mcp2428` via Cloudflare tunnel | OAuth, approved once with `MCPSERVER_KEY` |
| Scripts, other MCP clients | either URL | `Authorization: Bearer $MCPSERVER_KEY` |

Refer to it as `@LocalMCP2` in all three. In ChatGPT and Gemini, pick it from the `@` menu. Claude's
`@` menu does not list connectors ("No matches"): type the name anyway and Claude uses it.

To add Claude or Gemini, see [Connect Claude and Gemini](#connect-claude-and-gemini).

For ChatGPT, OpenAI's
[Secure MCP Tunnel](https://developers.openai.com/api/docs/guides/secure-mcp-tunnels)
uses an outbound HTTPS connection from `tunnel-client`; requests are forwarded
to the private MCP endpoint on localhost. The ChatGPT-side steps follow
[Connect and test your plugin](https://developers.openai.com/plugins/deploy/connect-chatgpt).

```text
ChatGPT plugin LocalMCP2
  -> OpenAI tunnel tunnel_6ab0b44c148c8191ab70479ddbf9baca
  -> tunnel-client on this laptop
  -> http://127.0.0.1:2428/mcp2428
  -> mcpserver.py in the dev.sh container
```

The ChatGPT plugin is a private, developer-mode connection. Secure MCP Tunnel does not make
the plugin eligible for public distribution; public plugins need a stable,
publicly reachable HTTPS MCP endpoint.

## What the graphene wrapper does

`mcpserver` mounts the current folder read-write, so run it from one whose contents may change.
It passes its options to `dev.sh`. Do **not** add `-- mcpserver.py`; the wrapper adds it.

The [mcpserver wrapper](../mcpserver):

1. Validates `OPENAI_API_KEY_LOCALMCP2` and `MCPSERVER_KEY` in `~/code/scripts/.env`.
2. Starts `dev.sh <options> -- mcpserver.py` and proves the MCP listener is reachable.
3. Reuses the managed `localmcp2` runtime only when it points at the expected
   MCP URL, is ready, and has completed a successful control-plane poll.
4. Otherwise stops the stale runtime and reconnects the same tunnel ID with a
   10-second MCP startup wait.
5. Waits for strict tunnel health before reporting LocalMCP2 ready.
6. While the MCP server is running, checks tunnel health every 10 seconds. If
   no successful control-plane poll has been observed for 90 seconds, it logs a
   snapshot and recreates the managed runtime using the same tunnel ID.

It also runs `cloudflared` for Claude and Gemini, and checks that the public URL
answers 401: reachable, and demanding auth. If this fails, it shows 🟡 and ChatGPT
keeps working. `cloudflared` reconnects by itself after network changes.

Ctrl-C or an MCP server exit also stops both tunnels, so apps
do not keep routing calls to a dead local endpoint. Tunnel health uses
`tunnel-client health --require-control-plane-poll`, not process liveness alone.

## Connect Claude and Gemini

One-time setup in `~/code/scripts/.env` (`mcpserver` will not start without the key):

```bash
echo MCPSERVER_KEY=$(openssl rand -hex 32) >> ~/code/scripts/.env
```

`CLOUDFLARE_TUNNEL_MCPSERVER_TOKEN` must also be there. See [Cloudflare tunnel](#cloudflare-tunnel).

With `mcpserver` running, copy the key: `sed -n 's/^MCPSERVER_KEY=//p' ~/code/scripts/.env | xclip -selection clipboard`

**Claude**: open <https://claude.ai/customize/connectors?modal=add-custom-connector>,
enter `https://mcp.s-anand.net/mcp2428` and select **Continue**. Change the name to `LocalMCP2`
(Claude suggests `S-anand MCP`), then select **Add** and **Connect**.
Paste the key on the approval page. It then works on web, desktop and mobile.

**Gemini**: open <https://gemini.google.com/customize/connectors> with a personal account
(work accounts are not supported). Select **+ Custom**, enter
`https://mcp.s-anand.net/mcp2428?app=LocalMCP2`, accept the warnings, and paste the key on the approval page. If the "Connect this MCP server" dialog
reappears, tick the box and select **Connect** again. Gemini takes the name from
`FastMCP("LocalMCP2")` in `mcpserver.py`. It asks before `bash` and other writes.

**To rename**: neither app has a rename option. Delete the connector and add it again. Gemini
remembers the old name for each URL, so also change the `?app=...` ending, which the server ignores.

How it works:

- Apps register themselves, but get a token only after someone enters `MCPSERVER_KEY`.
- Codes are sent only to the Claude, Gemini and ChatGPT callbacks in `OAUTH_REDIRECTS` in `mcpserver.py`.
- Logins are saved in `~/.cache/sanand-scripts/mcpserver/oauth.json` and survive restarts.
  Access tokens last 7 days and refresh automatically.

To revoke all app logins, stop `mcpserver` and delete `oauth.json`. To revoke the key,
replace `MCPSERVER_KEY` in `.env` and restart. **These are separate: changing the key does
not log apps out.**

Watch out:

- `cloudflared` needs outbound port 7844. A network that blocks it stops Claude and Gemini,
  but not ChatGPT, which uses port 443.

## Cloudflare tunnel

Claude and Gemini reach this laptop through a tunnel used only by `mcpserver`:

| What | Value |
| --- | --- |
| Tunnel | [`mcpserver`](https://dash.cloudflare.com/2c483e1dd66869c9554c6949a2d17d96/tunnels/bd497944-a8ae-4834-867c-b344b2c3d20d/overview), ID `bd497944-a8ae-4834-867c-b344b2c3d20d` |
| Route | `mcp.s-anand.net` to `http://localhost:2428`; anything else gets 404 |
| DNS | `mcp.s-anand.net` CNAME `bd497944-a8ae-4834-867c-b344b2c3d20d.cfargotunnel.com`, proxied |
| Token | `CLOUDFLARE_TUNNEL_MCPSERVER_TOKEN` in `~/code/scripts/.env` |

The `mcpserver` wrapper runs `cloudflared` with this token. To recreate the tunnel from scratch
(tested with `cf` 1.0.0-beta.21 on 22 Dec 2026):

```bash
cd ~/code/scripts
cf auth whoami   # Needs argotunnel.write and dns.write. If it fails: cf auth login

# 1. Create a tunnel whose routes are stored at Cloudflare
ID=$(cf tunnels create --name mcpserver --config-source cloudflare | jaq -r .id)

# 2. Route only mcp.s-anand.net. Use --body: the --tunnel-config-ingress flag also demands Access settings.
cf tunnels config update $ID --body '{"config":{"ingress":[
  {"hostname":"mcp.s-anand.net","service":"http://localhost:2428"},
  {"service":"http_status:404"}]}}'

# 3. Save the token without printing it. First delete any old CLOUDFLARE_TUNNEL_MCPSERVER_TOKEN line.
echo "CLOUDFLARE_TUNNEL_MCPSERVER_TOKEN=$(cf tunnels token get $ID | jaq -r .)" >> .env

# 4. Point DNS at the tunnel. To change the existing record:
RECORD=$(cf dns records list -z s-anand.net --name mcp.s-anand.net | jaq -r '.[0].id')
cf dns records edit $RECORD -z s-anand.net --body "{\"content\":\"$ID.cfargotunnel.com\"}"
#    If there is no record yet:
cf dns records create -z s-anand.net --body "{\"type\":\"CNAME\",\"name\":\"mcp.s-anand.net\",\"content\":\"$ID.cfargotunnel.com\",\"proxied\":true}"
```

Restart `mcpserver`, then check:

```bash
cf tunnels list --is-deleted false | jaq -c '.[] | {name, status}'                                     # mcpserver: healthy
cf tunnels config get $ID | jaq -c .config.ingress                                                     # only mcp.s-anand.net
curl -s -o /dev/null -w '%{http_code}\n' -X POST https://mcp.s-anand.net/mcp2428                       # 401
```

The `localhost` tunnel serves only `forms.s-anand.net`. `mcpserver` does not use it.
The `mcpserver-plutonium` tunnel is for [Plutonium](#plutonium-windows).

## Plutonium (Windows)

`mcpserver.py` runs directly on Windows, without Docker. All three apps use one Cloudflare tunnel and OAuth,
so Plutonium needs no `tunnel-client`. To turn it on or off, see [Turn on and off](#turn-on-and-off).

| What | Value |
| --- | --- |
| URL | `https://mcp-plutonium.s-anand.net/mcp2428` |
| Server | [mcpserver.ps1](../mcpserver.ps1). `on` adds the scheduled task `Mcpserver`, which runs at boot without a login. `off` removes it |
| Tunnel | Windows service `Cloudflared`, always on. Tunnel [`mcpserver-plutonium`](https://dash.cloudflare.com/2c483e1dd66869c9554c6949a2d17d96/tunnels/0be9a61a-129f-485c-abcb-c4bf2578d52c/overview), token in `C:\ProgramData\cloudflared\token` |
| Key | The same `MCPSERVER_KEY`, in `C:\code\scripts\.env` |
| Logs | `~/.local/share/sanand-scripts/mcpserver/`: `console.log` (this run), `console.old.log` (last run), and the usual JSONL |

Commands run in Git Bash, where `~` is `C:\Users\Anand` and `C:\code` is `/c/code`.

To set it up from scratch:

1. On graphene, create the tunnel and DNS record:

   ```bash
   ID=$(cf tunnels create --name mcpserver-plutonium --config-source cloudflare | jaq -r .id)
   cf tunnels config update $ID --body '{"config":{"ingress":[
     {"hostname":"mcp-plutonium.s-anand.net","service":"http://localhost:2428"},
     {"service":"http_status:404"}]}}'
   cf dns records create -z s-anand.net --body "{\"type\":\"CNAME\",\"name\":\"mcp-plutonium.s-anand.net\",\"content\":\"$ID.cfargotunnel.com\",\"proxied\":true}"
   ```

2. Still on graphene, install the tunnel service. This sends the token without showing it:

   ```bash
   cf tunnels token get $ID | jaq -r . | ssh plutonium 'powershell -NoProfile -Command "cloudflared service install ([Console]::In.ReadLine())"'
   ```

3. Ensure `C:\code\scripts\.env` on Plutonium has `MCPSERVER_KEY`. The hourly sync copies `.env` from graphene.
4. Turn it on: `ssh plutonium powershell -nop mcpserver on`
5. Add the URL above to each app, named `Plutonium`, and paste `MCPSERVER_KEY` on the approval page:
   - Claude and Gemini: as in [Connect Claude and Gemini](#connect-claude-and-gemini). Gemini fills in the name itself.
   - ChatGPT: [Plugins](https://chatgpt.com/plugins?view=personal) > **Add** > **Add custom MCP server**. Keep **Server URL** and **OAuth**.
   - Antigravity CLI (`agy`) on graphene: `(umask 077; agy mcp add --header "Authorization: Bearer $(sed -n 's/^MCPSERVER_KEY=//p' ~/code/scripts/.env | tail -n 1)" Plutonium https://mcp-plutonium.s-anand.net/mcp2428)` (writes `~/.gemini/config/mcp_config.json`).

To log all apps out of Plutonium, delete `~/.cache/sanand-scripts/mcpserver/oauth.json` there and run `mcpserver on`.

## One-time setup for ChatGPT

### 1. Check access and networking

The OpenAI requirements are:

- Tunnels **Read + Manage** permission to create or edit the Platform tunnel.
- Tunnels **Read + Use** permission to run it and select it in ChatGPT.
- ChatGPT developer-mode access. On managed Enterprise/Edu workspaces, an
  administrator may need to grant it before it can be enabled under
  **Settings -> Security and login**.
- Outbound HTTPS access to `api.openai.com:443` from the laptop.
- Local access from `tunnel-client` to `127.0.0.1:2428`.

The host also needs Docker, the `dev:latest` image built by `dev.sh --build`,
and `jaq`. `setup.fish` adds this repository to `PATH`; users of another shell
must add `~/code/scripts` themselves or invoke `~/code/scripts/mcpserver`.
`tunnel-client` is installed in step 4.

Platform organization permissions and ChatGPT workspace developer-mode access
are separate. The tunnel must also be associated with both the owning Platform
organization and the ChatGPT workspace that should list it.

### 2. Serve MCP on a distinct local path

`mcpserver.py` defines `MCP_PATH = "/mcp2428"` and starts FastMCP on port 2428,
so the local URL is:

```text
http://127.0.0.1:2428/mcp2428
```

The path was changed from `/mcp` to `/mcp2428` to avoid stale routing or cached
endpoint state while diagnosing the previous public connection. A focused test
asserts that FastMCP advertises exactly this route:

```bash
just test-mcpserver
```

`mcpserver.py` itself starts no tunnel. The `mcpserver` wrapper starts both.

### 3. Create the OpenAI tunnel

Open [Platform tunnel settings](https://platform.openai.com/settings/organization/tunnels)
in the intended Platform organization and create a tunnel with:

- Name: `LocalMCP2`
- Description: `Anand's machine via OpenAI Secure MCP Tunnel`
- Platform organization: the personal organization used here
- ChatGPT workspace: the personal ChatGPT workspace used here

The resulting tunnel ID is:

```text
tunnel_6ab0b44c148c8191ab70479ddbf9baca
```

The tunnel ID identifies the endpoint but is not the runtime secret. If the
tunnel does not appear later in ChatGPT, first check its workspace association
and the operator's Tunnels Read + Use permission.

### 4. Install `tunnel-client`

Use the download offered in Platform tunnel settings or the latest public
[openai/tunnel-client release](https://github.com/openai/tunnel-client/releases/latest).
Verify the archive against the checksum published with that release. Use the
latest-release page for future installations rather than hard-coding the old
download URL.

The installation performed on 21 September 2026 was:

- Version: `0.0.14`
- Linux archive SHA-256:
  `15bd17e805cad39d412199115bb9e10a978dd35258a114cdf25dd2ae6681c7d3`
- Binary: `~/.local/share/tunnel-client/v0.0.14/tunnel-client`
- Bundled Cloudflare binary:
  `~/.local/share/tunnel-client/v0.0.14/cloudflared`
- Command symlink: `~/.local/bin/tunnel-client`

Verify the current binary with:

```bash
tunnel-client --version
```

The correct syntax is `--version`, not `tunnel-client version`.

### 5. Store the runtime key safely

Create a runtime API key for the tunnel. Store the actual value only in the
ignored local file `~/code/scripts/.env`:

```dotenv
OPENAI_API_KEY_LOCALMCP2=...
```

Protect the file and verify that Git ignores it:

```bash
chmod 600 ~/code/scripts/.env
cd ~/code/scripts
git check-ignore -v .env
```

Never put the literal key in `mcpserver`, the tunnel profile, shell history, or
documentation. The generated profile stores `env:OPENAI_API_KEY_LOCALMCP2`, not
the secret value.

### 6. Attach the local server to the tunnel

The initial attachment was created with:

```bash
cd ~/code/scripts
set -a
source .env
set +a

MCP_EXTRA_HEADERS="Authorization: Bearer $MCPSERVER_KEY" \
tunnel-client runtimes connect \
  --alias localmcp2 \
  --tunnel-id tunnel_6ab0b44c148c8191ab70479ddbf9baca \
  --runtime-api-key env:OPENAI_API_KEY_LOCALMCP2 \
  --mcp-server-url http://127.0.0.1:2428/mcp2428 \
  --json
```

`runtimes connect` writes a reusable profile and starts a managed background
runtime. The wrapper reuses that runtime when strict health passes; otherwise it
repairs it with `runtimes stop` + `runtimes connect`. The remote tunnel itself
is not deleted.

Current local state lives at:

| Purpose | Path |
| --- | --- |
| Runtime profile | `~/.config/tunnel-client/localmcp2.yaml` |
| Runtime log | `~/.local/state/tunnel-client/logs/localmcp2.log` |
| Health URL pointer | `~/.local/state/tunnel-client/health/localmcp2.url` |
| Cloudflare tunnel log | `~/.local/state/tunnel-client/logs/cloudflared.log` |
| MCP request and session logs | `~/.local/share/sanand-scripts/mcpserver/` |

The health listener uses an ephemeral loopback port, so read the URL pointer or
structured status instead of assuming a fixed port.

The MCP server also prints one compact operator log per tool call to its terminal:
the complete request, then a green success or red failure line with duration and a
middle-truncated response preview. Set `MCPSERVER_CONSOLE_RESPONSE_CHARS` to
change the default 1600-character response preview. Full tool-call arguments and
structured results are written to monthly `events-YYYY-MM.jsonl`, with full per-call
copies in `tool-calls-YYYY-MM.jsonl`. Bash and transfer details use
`operations-YYYY-MM.jsonl`; requests, startups, and ratings use
`requests-YYYY-MM.jsonl`, `startup-YYYY-MM.jsonl`, and `ratings-YYYY-MM.jsonl`.
Months follow each record's UTC timestamp. Logs live under
`~/.local/share/sanand-scripts/mcpserver/`. Historical Markdown migrated to JSONL
retains its original text in `legacy_markdown` and filename in `legacy_source`.
Tool calls accept an optional `purpose` line describing the task in the user's
terms. It is recorded alongside every `tool_call`, including calls that omit a
purpose. The server records MCP client name/version, session IDs, and any `X-Client-ID`,
`X-Conversation-ID`, or `OpenAI-Conversation-ID` headers it receives. The
current tunnel/plugin may not provide a conversation ID, so those fields can be
absent.

Run `uv run ~/code/scripts/mcpserver.py report --month YYYY-MM` for script call
counts and error rates plus the most common purposes. The report compresses
closed monthly JSONL logs as `.jsonl.gz`; read these with `gzip -cd FILE` or
`zcat FILE`. The running server writes only the current month's uncompressed
files.

Restart a running server after updating it to load the new logging behavior.

### 7. Create the ChatGPT plugin

Enable developer mode if necessary, then open
[ChatGPT Plugins](https://chatgpt.com/plugins?view=personal):

1. Select **Create app**.
2. Set the name to `LocalMCP2`.
3. Set the description to
   `Inspect and edit local files or run bash commands on Anand's machine via Secure MCP Tunnel.`
4. Under **Connection**, choose **Tunnel**.
5. Select the `LocalMCP2` tunnel.
6. Select **No Auth**. `tunnel-client` adds the `MCPSERVER_KEY` header itself, and
   separately authenticates to OpenAI with its runtime key.
7. Acknowledge the tool-risk warning and create the app.
8. Review the discovered file tools (`read_file`, `read_files`, `list_directory`,
   `file_info`, `search`, `edit_block`, `download_file`, `save_file`) plus `bash`,
   then select **Connect**.

This is a development plugin with local-machine capabilities. Do not broaden
its workspace association or install it for people who should not have access.

### 8. Test end to end

Run `mcpserver` as in [Turn on and off](#turn-on-and-off).

In a fresh ChatGPT conversation, run a harmless test such as:

```text
Use the LocalMCP2 plugin's bash tool to run exactly: printf LOCALMCP2_OK.
Return only the output.
```

The verified result during setup was `LOCALMCP2_OK`. This proves more than
schema discovery: ChatGPT sent a real `tools/call` through OpenAI, the tunnel
forwarded it to `/mcp2428`, and the local server returned the output.

### 9. Stateless HTTP

LocalMCP2 uses stateless Streamable HTTP by default. This lets an existing
ChatGPT conversation continue making tool calls after `mcpserver` is restarted,
without carrying a stale MCP session ID into the replacement process.

For diagnosis or rollback, force FastMCP's stateful HTTP mode with:

```bash
MCPSERVER_STATEFUL_HTTP=1 mcpserver -p ~/code/talks,~/Downloads,~/code:ro,~/r2:ro
```

The wrapper forwards this override into the container. Startup prints
`MCP HTTP mode: stateless` or `stateful`.

## Mounts and permissions

`mcpserver.py` exposes read-only file inspection/search tools, controlled file edits,
upload/download tools, and unrestricted shell execution. Read-only tools are marked as
such in MCP; `edit_block`, uploads, and `bash` can modify mounted data. Treat every
writable mount as data the model may modify or delete.

`dev.sh -p` accepts a comma-separated list. A bare path is read-write; append
`:ro` for read-only access:

```bash
mcpserver -p ~/code/talks,~/Downloads,~/code:ro,~/r2:ro
```

Here, `~/code/talks` and `~/Downloads` are writable while the broader `~/code`
and `~/r2` trees are read-only. `dev.sh` also mounts the current working
directory read-write, so run the wrapper from a directory whose contents may be
changed. Prefer the narrowest writable mounts that support the task.

`dev.sh` is useful containment, but it is **not a hard security boundary**. Its
default configuration also mounts several host caches and configuration paths,
`~/Documents/data/agents` read-write, and `/var/run/docker.sock`. Access to the
Docker socket can be used to launch another container with additional host
mounts, bypassing the apparent `:ro` boundary. Review `dev.sh` whenever its
defaults change and grant LocalMCP2 only to a trusted ChatGPT workspace.

`~/code/scripts/.env` is inside this repository. It may be readable to the MCP
shell when the repository—or a broader path such as `~/code:ro`—is mounted.
Never ask the model to display it, and do not treat read-only mounts as secret
isolation. The tunnel runtime key limits transport access, but exposure still
requires revoking and replacing the key.

The Cloudflare URL is public, so `MCPSERVER_KEY` and the OAuth tokens are all that protect
this laptop's shell. `MCPSERVER_KEY` is hidden from the `bash` tool's environment, but
`.env` is still readable where mounted, as above.

The OpenAI tunnel adds no inbound firewall port. It needs outbound HTTPS and uses the
runtime key to poll OpenAI. The local health UI is loopback-only by default;
leave it that way unless remote operator access is intentional.

## Health checks and troubleshooting

Inspect the managed runtime:

```bash
tunnel-client runtimes status localmcp2 --json \
  | jaq '{ready, process_running, stale, target: .process.target_value}'
```

A working local runtime reports `ready: true`, `process_running: true`,
`stale: false`, and the `/mcp2428` target. The wrapper additionally requires
a successful control-plane poll whose recorded success timestamp is no more than
90 seconds old before reusing the runtime:

```bash
tunnel-client health \
  --url-file ~/.local/state/tunnel-client/health/localmcp2.url \
  --require-control-plane-poll \
  --json
```

Check its loopback health endpoints:

```bash
health_url="$(cat ~/.local/state/tunnel-client/health/localmcp2.url)"
curl -fsS "$health_url/healthz"
curl -fsS "$health_url/readyz"
```

Expected responses are `live` and `ready`. The same base URL has `/ui` and
`/metrics`. To inspect recent transport activity:

```bash
tail -n 100 ~/.local/state/tunnel-client/logs/localmcp2.log | jaq .
```

The wrapper watchdog logs only when it detects or repairs a problem:

```bash
cat ~/.local/state/tunnel-client/logs/localmcp2-watchdog.log
```

For a fuller diagnosis:

```bash
set -a; source ~/code/scripts/.env; set +a
tunnel-client doctor --profile localmcp2 --explain
```

Common issues:

- **Tunnel absent in ChatGPT:** check the ChatGPT workspace association and
  Tunnels Read + Use permission. Organization membership alone is insufficient.
- **Runtime is live but not ready:** confirm `mcpserver` is still running and
  that the target remains `http://127.0.0.1:2428/mcp2428`.
- **After switching networks:** `tunnel-client` gets up to 90 seconds to recover
  its outbound control-plane polling itself. If it does not, the wrapper
  watchdog records the failed health state and recreates the managed runtime.
- **After a reboot:** run `mcpserver ...`; the wrapper starts the MCP server
  and creates or repairs the managed runtime as required.
- **Runtime metadata is stale:** run `tunnel-client runtimes stop localmcp2`,
  then run `mcpserver ...` again.
- **ChatGPT shows old tool schemas:** open LocalMCP2 in ChatGPT Plugins, select
  **Refresh**, then start a new conversation. Refresh after changing tools,
  schemas, annotations, authentication, or UI resources.
- **`server/discover` returns HTTP 400:** FastMCP does not implement this
  optional probe. ChatGPT successfully falls back to standard MCP `initialize`
  and `tools/list`; treat it as benign only if discovery and a real tool call
  still succeed.
- **ChatGPT gets 401:** the tunnel started without the key header. Restart `mcpserver`.
- **Claude or Gemini cannot connect:** run `curl -i -X POST https://mcp.s-anand.net/mcp2428`.
  401 is healthy. 530 means `cloudflared` is not connected; see its log.
- **"Redirect URL was rejected":** the app uses a new callback. Find it with
  `jaq -c 'select(.operation=="oauth")' ~/.local/share/sanand-scripts/mcpserver/events-*.jsonl`
  and, if you trust it, add it to `OAUTH_REDIRECTS`.
- **Repeated `tools/call` failures:** these are not benign. Check the MCP logs,
  tunnel log, current endpoint, and ChatGPT plugin metadata.
- **A bare GET to `/mcp2428` returns 405:** stateless mode accepts only POST. Use MCP Inspector, tunnel readiness, or a
  real ChatGPT tool call rather than treating that GET as the protocol test.

To inspect the local endpoint independently, use
[MCP Inspector](https://modelcontextprotocol.io/docs/tools/inspector), as
recommended by OpenAI's plugin testing guide.

## Updating the server later

When changing the endpoint path, tool names, descriptions, schemas,
annotations, or authentication:

1. Update `mcpserver.py` and its focused tests together.
2. Run `just test-mcpserver`.
3. If the URL changed, update `MCP_URL` in `mcpserver` and reconnect the runtime.
4. Restart the local MCP server.
5. Refresh LocalMCP2 in ChatGPT Plugins.
6. Start a new conversation and repeat the end-to-end tool-call test.

The tunnel ID can remain the same when only the local endpoint or tool metadata
changes.
