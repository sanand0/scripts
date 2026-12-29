# Windows

Here is the setup for my Windows laptops.

# Configuration, 15 Oct 2026

This supersedes the older setup notes below.

## End state

`~` paths should resolve the same way on Linux and Windows for both these homes:

- `C:\Users\Anand`, used by PowerShell, Python's `Path.home()` and Desktop Commander.
- `C:\cygwin\home\Anand`, used by Cygwin bash.

Each home contains:

- `code/` → `C:\code`: GitHub repos, including `scripts/` (this repo: shared `.gitconfig`, setup docs) and `skills/`
- `Documents/` → `C:\Documents`: personal data copied from graphene
  - `data/`: mail, chat and calendar snapshots per account, WhatsApp, browsing history, the `context/` index
  - `Mail/`: older mail as mbox files plus a search index. Lives only here, not on graphene
  - `chatgpt/`, `claude/`: AI conversation exports
  - `activities/`: daily activity logs
- `r2/` → `C:\r2`: large files and media (`files/`, `media/`, `private/`)
- `Dropbox/` → `C:\Dropbox`: live-synced `notes/` and `scripts/`
- `Downloads/`, `Music/`, `Pictures/`, `Videos/` → `C:\<name>`
- `.ssh/` → `C:\Dropbox\scripts\.ssh`
- `.gitconfig` → `C:\code\scripts\.gitconfig`

The Windows home also contains one Google Workspace CLI config per account under `.config/gws*/`.

## Folders

Real folders live at `C:\<name>`, outside both homes. That way each exists once, and Windows' known folders (Documents, Music, ...) already point there.

Junctions link them into both homes. Junctions need no admin rights and work for Windows and Cygwin programs alike.

```powershell
$folders = [ordered]@{
  code      = 'C:\code'        # graphene keeps repos in ~/code; Windows tools need a real path outside Cygwin
  Documents = 'C:\Documents'   # Windows' Documents known folder already points here
  r2        = 'C:\r2'          # copied from graphene; linked once it exists
  Dropbox   = 'C:\Dropbox'     # Dropbox syncs here
  Downloads = 'C:\Downloads'
  Music     = 'C:\Music'
  Pictures  = 'C:\Pictures'
  Videos    = 'C:\Videos'
}
foreach ($root in @($env:USERPROFILE, 'C:\cygwin\home\Anand')) {   # Windows home: PowerShell, Python, Desktop Commander. Cygwin home: bash
  foreach ($name in $folders.Keys) {
    $link = Join-Path $root $name
    if (-not (Test-Path $folders[$name])) { continue }
    if (-not (Test-Path $link)) { New-Item -ItemType Junction -Path $link -Target $folders[$name] }
    elseif ((Get-Item -Force $link).Attributes -notmatch 'ReparsePoint') { Write-Warning "$link is a real folder, not a link" }   # a script wrote to it before it was linked. LinkType misses links made by Cygwin's ln -s
  }
}
C:\cygwin\bin\bash.exe -lc '[ -e /c ] || ln -s /cygdrive/c /c'   # lets Cygwin scripts write /c/... for C:\...
```

If it warns about a real folder, check that `C:\<name>` already has everything in it, rename it (e.g. `Rename-Item $HOME\r2 r2.old`), and rerun. Both homes need the link, because Cygwin bash can inherit `HOME=C:\Users\Anand` from the program that starts it. On 25 Dec 2026, `C:\Users\Anand\r2` was a real folder from 3 Dec, so `~/r2` missed `C:\r2`.

## Personal data

Copy these from graphene, then rerun the folder links so `~/r2` appears:

- `~/Documents/data/` → `C:\Documents\data\`
- `~/Documents/chatgpt/` → `C:\Documents\chatgpt\`
- `~/Documents/claude/` → `C:\Documents\claude\`
- `~/Documents/activities/` → `C:\Documents\activities\`
- `~/r2/` → `C:\r2\` (~7 GB)

Copy `Mail/` (~55 GB) from the Hetzner Storage Box instead. Graphene doesn't have it:

- `hetzner:/home/Mail/` → `C:\Documents\Mail\`

Check with `uv run $HOME\code\scripts\context.py status`.

For [Graphene's hourly sync](../services/sync-plutonium.sh), add this entry to `C:/cygwin/etc/fstab` on Plutonium so synced Documents inherit Windows permissions and Tailscale can read them. Run `C:/cygwin/bin/mount.exe -a` to load it now.

```text
C:/Documents /sync-documents ntfs binary,posix=0,noacl 0 0
```

## PATH

Install mise first, then keep User PATH small. mise provides `node`, `npm`, `npx` and every npm-installed CLI through its shims. Don't install a separate Node.js; an old portable one in `C:\Apps\nodejs` was removed on 25 Nov 2026.

Pin mise's data directory. Some processes, e.g. Remote Desktop Commander's, inherit `XDG_DATA_HOME=/home/Anand/.local/share`, which native mise reads as `C:\home\Anand\.local\share` and so silently builds a second, separate mise there. `MISE_DATA_DIR` overrides it:

```powershell
[Environment]::SetEnvironmentVariable('MISE_DATA_DIR', "$env:LOCALAPPDATA\mise", 'User')
```

```powershell
$user = @(
  "$env:LOCALAPPDATA\Microsoft\WindowsApps"
  "$env:LOCALAPPDATA\Microsoft\WinGet\Links"              # winget CLIs, e.g. mise, duckdb
  "$env:LOCALAPPDATA\agy\bin"                              # Antigravity CLI
  "$env:LOCALAPPDATA\mise\shims"                          # mise CLIs
  "$env:USERPROFILE\.local\bin"                           # uv tools, e.g. llm
  'C:\code\scripts'
  'C:\Dropbox\scripts'
  'C:\Apps\utils'                                         # portable CLIs, e.g. uv, sqlite3
  'C:\Apps\llama.cpp'                                     # llama-server
  'C:\Program Files\Git\usr\bin'
  "$env:LOCALAPPDATA\Programs\cursor\resources\app\bin"
)
[Environment]::SetEnvironmentVariable('Path', ($user -join ';'), 'User')
```

Run this once in **Admin PowerShell**. It de-duplicates Machine PATH, removes dead entries, and keeps Cygwin and the broken built-in Windows OpenSSH out of native command resolution:

```powershell
$drop = @(
  'C:\cygwin\bin'                                         # Cygwin tools would shadow native ones
  'C:\Windows\System32\OpenSSH'                           # broken; ssh comes from Git for Windows
  'C:\Dropbox\scripts'                                    # in User PATH
  'C:\Apps\utils'                                         # in User PATH
  'C:\Program Files\C'
  "$env:LOCALAPPDATA\Programs\cursor\resources\app\bin"   # in User PATH
)
$remove = [Collections.Generic.HashSet[string]]::new([StringComparer]::OrdinalIgnoreCase)
$drop | ForEach-Object { [void]$remove.Add($_.TrimEnd('\')) }
$seen = [Collections.Generic.HashSet[string]]::new([StringComparer]::OrdinalIgnoreCase)
$clean = foreach ($entry in ([Environment]::GetEnvironmentVariable('Path','Machine') -split ';')) {
  $entry = $entry.Trim(); $key = $entry.TrimEnd('\')
  if ($entry -and -not $remove.Contains($key) -and $seen.Add($key) -and (Test-Path $entry)) { $entry }
}
[Environment]::SetEnvironmentVariable('Path', ($clean -join ';'), 'Machine')
```

Restart terminals after changing PATH.

## Git and SSH

Both homes' `.gitconfig` point to the shared one in this repo:

```powershell
$gitconfig = 'C:\code\scripts\.gitconfig'
foreach ($path in @("$env:USERPROFILE\.gitconfig", 'C:\cygwin\home\Anand\.gitconfig')) {
  if (Test-Path $path) { Copy-Item $path "$path.backup-$(Get-Date -Format yyyyMMddHHmmss)" }
  Remove-Item $path -Force -ErrorAction SilentlyContinue
  cmd /c "mklink `"$path`" `"$gitconfig`""   # file symlink: needs Admin PowerShell or Developer Mode
}
```

SSH config and keys live in Dropbox, and both homes link to them. Dropbox reinstalls may broaden ACLs, so tighten them afterward:

```powershell
$ssh = 'C:\Dropbox\scripts\.ssh'
foreach ($path in @("$env:USERPROFILE\.ssh", 'C:\cygwin\home\Anand\.ssh')) {
  if (Test-Path $path) { Rename-Item $path "$path.backup-$(Get-Date -Format yyyyMMddHHmmss)" }
  cmd /c "mklink /J `"$path`" `"$ssh`""
}
C:\cygwin\bin\bash.exe -lc "find /c/Dropbox/scripts/.ssh -type d -exec chmod 700 '{}' +; find /c/Dropbox/scripts/.ssh -type f ! -path /c/Dropbox/scripts/.ssh/config -exec chmod 600 '{}' +"
$config = Join-Path $ssh 'config'
$acl = Get-Acl -LiteralPath $config
$owner = $acl.GetOwner([System.Security.Principal.SecurityIdentifier]).Value
$acl.SetSecurityDescriptorSddlForm("D:P(A;;FA;;;$owner)", 'Access')
Set-Acl -LiteralPath $config -AclObject $acl
C:\cygwin\bin\ssh.exe -T git@github.com
gh auth login
```

Set up Plutonium as an SSH server via Tailscale. After logging into Tailscale as `root.node@gmail.com`, run as Admin PowerShell:

```powershell
winget install--id Tailscale.Tailscale

# Private HTTPS: direct files on 443 and the Tailrun command API on 10000
tailscale set --unattended=true
tailscale serve --bg --https=443 --set-path=/~/ "$env:USERPROFILE"
tailscale serve --bg --https=10000 --set-path=/tailrun http://127.0.0.1:8767
tailscale drive share anand "C:\Users\Anand"  # needs the TailDrive boot task below to work before login

# This can be slow. Download from https://github.com/PowerShell/Win32-OpenSSH/releases into C:\Program Files\OpenSSH. Run install-sshd.ps1 as Admin PowerShell.
Add-WindowsCapability -Online -Name OpenSSH.Server~~~~0.0.1.0

Set-Service -Name sshd -StartupType Automatic

$pub = (Get-Content 'C:\Dropbox\scripts\.ssh\id_rsa.pub' -Raw).Trim()
$auth = "$env:ProgramData\ssh\administrators_authorized_keys"

if (!(Test-Path $auth)) {
    Set-Content $auth $pub -Encoding ascii
} elseif (!((Get-Content $auth) -contains $pub)) {
    Add-Content $auth $pub -Encoding ascii
}

# Restrict permissions to SYSTEM and Administrators
icacls.exe $auth /inheritance:r `
  /grant:r '*S-1-5-32-544:F' 'SYSTEM:F'

icacls.exe $auth

# Permit Graphene
New-NetFirewallRule `
  -Name 'SSH-Graphene' `
  -DisplayName 'SSH from Graphene' `
  -Direction Inbound `
  -Protocol TCP `
  -LocalPort 22 `
  -RemoteAddress '100.120.62.1' `
  -Action Allow

# Permit Redmi Note 14 Pro 5G
New-NetFirewallRule `
  -Name 'SSH-redmi-note-14-pro-5g' `
  -DisplayName 'SSH from redmi-note-14-pro-5g' `
  -Direction Inbound `
  -Protocol TCP `
  -LocalPort 22 `
  -RemoteAddress '100.120.219.30' `
  -Action Allow

# Allow SSH multiplexing for multiple VS Code windows
$cfg = "$env:ProgramData\ssh\sshd_config"
(Get-Content $cfg -Raw) -replace '(?m)^#?MaxSessions \d+', 'MaxSessions 50' | Set-Content $cfg -Encoding ascii
& 'C:\Program Files\OpenSSH\sshd.exe' -t

# Start SSH
Start-Service sshd

# Verify
Get-Service sshd
Get-NetTCPConnection -LocalPort 22 -State Listen

# Display server identity for verification on Graphene
ssh-keygen -lf "$env:ProgramData\ssh\ssh_host_ed25519_key.pub"
```

## CLI tools

```powershell
winget install --id Microsoft.PowerShell  # Latest powershell
winget install --id marlocarlo.psmux      # tmux for Windows
winget install --id Wilfred.difftastic    # mise 2026.9.5 picks the wrong Windows asset for difftastic
winget install --id jdx.mise              # Use mise for most other tools
$mise = "$env:LOCALAPPDATA\Microsoft\WinGet\Links\mise.exe"
$tools = @(
  'age'
  'bun'
  'deno'
  'eza'
  'fd'
  'jaq'
  'jq'
  'node'
  'ripgrep'
  'sops'
  'starship'
  'yq'
  'zoxide'
  'github:cantino/mcfly'
  'github:casey/just'
  'github:dandavison/delta'
  'github:direnv/direnv[bin=direnv]'
  'github:junegunn/fzf'
  'github:pnpm/pnpm'
  'github:walles/moor'
  'github:Genivia/ugrep'                 # ug; not in mise's registry
  'github:phiresky/ripgrep-all@0.10.9'   # rga; 0.10.10 has no Windows build
)
foreach ($tool in $tools) { & $mise use --global $tool }

$npm = @(
  '@anthropic-ai/claude-code@latest'     # claude
  '@openai/codex@latest'
  '@github/copilot@latest'               # GitHub Copilot CLI
  '@googleworkspace/cli@latest'          # gws
  'cf'                                   # Cloudflare CLI
  'opencode-ai'
  'agent-browser@latest'
)
# npm blocks install scripts by default. Claude Code's installs its native binary; workerd's is needed by cf
& $mise exec -- npm install -g --allow-scripts=@anthropic-ai/claude-code,workerd $npm
& $mise exec -- npm install -g --ignore-scripts @earendil-works/pi-coding-agent
& $mise reshim   # expose npm-installed CLIs via mise shims

$llmPlugins = @(
  'llm-cmd'
  'llm-openrouter'
  'llm-gemini'
  'llm-anthropic'
  'llm-openai-plugin'
  'llm-whisper-api'
  'llm-groq-whisper'
)
# uv from Astral's installer into ~\.local\bin, like graphene. An old portable uv (0.4.29) in C:\Apps\utils didn't know Python 3.14, so every `just test-*` failed; it's renamed to uv.exe.old-0.4.29 (26 Nov 2026). Update with `uv self update`.
$env:UV_NO_MODIFY_PATH = '1'; powershell -ExecutionPolicy ByPass -NoProfile -c 'irm https://astral.sh/uv/install.ps1 | iex'
[Environment]::SetEnvironmentVariable('PYTHONUTF8', '1', 'User')   # UTF-8 stdio/files like Linux; avoids 'charmap' UnicodeEncodeError in tests
[Environment]::SetEnvironmentVariable('PLAYWRIGHT_BROWSERS_PATH', "$env:USERPROFILE\.cache\ms-playwright", 'User')   # same ~/.cache/ms-playwright as graphene; tests/test_linkedin.mjs looks there

uv tool install llm ($llmPlugins | ForEach-Object { '--with'; $_ })

irm https://antigravity.google/cli/install.ps1 | iex  # antigravity CLI
irm https://ollama.com/install.ps1 | iex  # Ollama

# Apply the Windows shell after the shared tmux config
@('source-file C:/code/scripts/.tmux.conf', 'set -g default-shell C:/cygwin/bin/fish.exe') |
  Set-Content ~/.psmux.conf -Encoding ascii
```

In Cygwin fish, install the uv path shim (native Windows uv cannot interpret Cygwin shebang paths): `ln -s ~/code/scripts/uv-cygwin /usr/local/bin/uv; and fish_add_path /usr/local/bin`.

Each agent CLI should exist exactly once, under mise's Node. Check with `Get-Command claude,codex,copilot,pi,agy -All`: each should resolve only to `%LOCALAPPDATA%\mise\shims` (or `%LOCALAPPDATA%\agy\bin` for agy). Other copies are fine and not on PATH: the Codex desktop app's under `~\.codex` and `%LOCALAPPDATA%\OpenAI\Codex`, and VS Code's bundled Copilot CLI. VS Code's `copilot` wrapper under `globalStorage\github.copilot-chat\copilotCli` is on PATH, but the mise shim comes earlier.

If a tool works in one shell but not another, check `mise doctor` shows `~\AppData\Local\mise\shims`. If `C:\home\Anand\.local\share\mise` reappears, the shell lacks `MISE_DATA_DIR`. Delete that folder and restart the shell.

Secrets in `C:\Dropbox\scripts\.env` are sops-encrypted with age. Cygwin bash and fish decrypt it at startup with the native Windows `sops`, which looks for the age key at `%APPDATA%\sops\age\keys.txt`. graphene keeps it at `~/.config/sops/age/keys.txt`. Copy it once, over SSH, rather than via Dropbox:

```powershell
New-Item -ItemType Directory -Force "$env:APPDATA\sops\age" | Out-Null
scp graphene:.config/sops/age/keys.txt "$env:APPDATA\sops\age\keys.txt"
sops --decrypt C:\Dropbox\scripts\.env > $null; if ($?) { 'sops OK' }
```

`setup.bash` and `setup.fish` convert the `.env` and `SOPS_CONFIG` paths with `cygpath -w` under Cygwin only, since native `sops` reads `/c/...` as `C:\c\...` and `/home/Anand/...` as `C:\home\Anand\...`.

## Remote Desktop Commander

To keep Plutonium remotely accessible after reboot, first pair it with `npx @wonderwhy-er/desktop-commander@latest remote`. Then run in **Admin PowerShell**:

```powershell
$action = New-ScheduledTaskAction -Execute 'powershell.exe' `
  -Argument '-NoProfile -NonInteractive -WindowStyle Hidden -Command "$env:MISE_DATA_DIR = ''C:\Users\Anand\AppData\Local\mise''; & ''C:\Users\Anand\AppData\Local\Microsoft\WinGet\Links\mise.exe'' exec -- npx -y ''@wonderwhy-er/desktop-commander@latest'' remote"' `
  -WorkingDirectory 'C:\Users\Anand'
$trigger = New-ScheduledTaskTrigger -AtStartup
$trigger.Delay = 'PT1M'
$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -RestartCount 3 `
  -RestartInterval (New-TimeSpan -Minutes 1) -ExecutionTimeLimit ([TimeSpan]::Zero) -MultipleInstances IgnoreNew
$principal = New-ScheduledTaskPrincipal -UserId 'PLUTONIUM\Anand' -LogonType S4U -RunLevel Highest
Register-ScheduledTask -TaskName 'DesktopCommanderRemote' -Action $action `
  -Trigger $trigger -Settings $settings -Principal $principal
```

This runs `npx` through WinGet's stable `mise.exe` link, so Node upgrades don't break the task. Earlier versions used a separate portable `C:\Apps\nodejs`, which was removed on 25 Nov 2026. If the task already exists, update it with `Set-ScheduledTask -TaskName DesktopCommanderRemote -Action $action` instead of registering it again. S4U avoids the local account password (password-based registration failed). The task starts one minute after boot, runs elevated, and retries failures. Registration succeeded; connectivity **after a reboot is not yet verified**, and S4U's network restrictions may prevent the remote connection.

After reboot, check `Get-ScheduledTaskInfo -TaskName DesktopCommanderRemote` and verify Plutonium is online at [Desktop Commander](https://mcp.desktopcommander.app/).

## MCP server

`@Plutonium` lets ChatGPT, Claude and Gemini run commands here. In **Admin PowerShell**, run `mcpserver on`, `mcpserver off` or `mcpserver status`. See [setup](localmcp.md#plutonium-windows).

## Tailrun

Tailrun is a separate repo at `C:\code\tailrun`. One Python HTTP server handles static pages, `/run`, and `/upload`; Tailscale proxies `/tailrun/` to it and persists the route across reboots. In **Admin PowerShell**:

```powershell
git clone https://github.com/sanand0/tailrun.git C:\code\tailrun  # first install only
[Environment]::SetEnvironmentVariable('TAILRUN_USERS', 'root.node@gmail.com', 'User')
$python = "$env:APPDATA\uv\python\cpython-3.13.0-windows-x86_64-none\python.exe"
$action = New-ScheduledTaskAction -Execute $python -Argument '-u "C:\code\tailrun\runner.py" --port 8767' -WorkingDirectory 'C:\code\tailrun'
$trigger = New-ScheduledTaskTrigger -AtStartup
$trigger.Delay = 'PT45S'
$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -RestartCount 3 -RestartInterval (New-TimeSpan -Minutes 1) -ExecutionTimeLimit ([TimeSpan]::Zero) -MultipleInstances IgnoreNew -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries
$principal = New-ScheduledTaskPrincipal -UserId 'PLUTONIUM\Anand' -LogonType S4U -RunLevel Limited
if (Get-ScheduledTask -TaskName Tailrun -ErrorAction SilentlyContinue) {
    Set-ScheduledTask -TaskName Tailrun -Action $action
} else {
    Register-ScheduledTask -TaskName Tailrun -Action $action -Trigger $trigger -Settings $settings -Principal $principal
}
```

No restart is required when updating tasks - they are run as sub-processes. Only restart if runner.py changes.
Stop any manually launched runner, then run `Start-ScheduledTask -TaskName Tailrun`.
Check `Get-ScheduledTaskInfo -TaskName Tailrun`, `tailscale serve status`, and <https://plutonium.tail87dc61.ts.net:10000/tailrun/> from another tailnet device.
S4U runs without a password or admin privileges. Point direct Tailrun clients at `https://plutonium.tail87dc61.ts.net:10000/tailrun/run`. Keep port 443 for the launcher and the direct `/~/` file mount.

## TailDrive

Plutonium's home folder is available over WebDAV from any device allowed by the tailnet policy (e.g. Twig on my phone), starting at boot, without a login.

`tailscale drive share` alone isn't enough. On Windows, the Tailscale service relies on its tray app to read files, and the tray app starts only at login. After a reboot, the share is listed but opening it returns HTTP 500 (found 24 Dec 2026). The `TailDrive` task runs the same file server at boot. In **Admin PowerShell**:

```powershell
tailscale drive share anand "C:\Users\Anand"
New-Item -ItemType Directory -Force C:\Apps\taildrive | Out-Null
@'
# Serve TailDrive before anyone logs in to Windows.
# Why: on Windows, tailscaled relies on the tray app (tailscale-ipn.exe) to read files as the user.
# The tray app only starts at login, so after a reboot every share returns HTTP 500 until then.
# This runs the same file server as a boot task and tells tailscaled where it is.
$bin = 'C:\Program Files\Tailscale'
$log = "$env:LOCALAPPDATA\taildrive.log"
# Keep in step with `tailscale drive list`
$shares = 'anand "C:\Users\Anand"'

function Log($text) { Add-Content -LiteralPath $log "$(Get-Date -Format s) $text" }

while ($true) {
  $info = New-Object Diagnostics.ProcessStartInfo "$bin\tailscaled.exe", "serve-taildrive $shares"
  $info.UseShellExecute = $false
  $info.CreateNoWindow = $true
  $info.RedirectStandardOutput = $true
  $server = [Diagnostics.Process]::Start($info)
  $address = $server.StandardOutput.ReadLine()  # Includes an access token. Never log it.
  Log "file server started, pid $($server.Id)"

  $registered = ''
  while ($address -and -not $server.HasExited) {
    # Register again if tailscaled restarts (forgets us) or the tray app starts/stops (replaces us, then leaves a dead address)
    $state = (Get-Process tailscaled, tailscale-ipn -ErrorAction SilentlyContinue |
      Where-Object Id -ne $server.Id | Sort-Object Id | ForEach-Object Id) -join ','
    if ($state -ne $registered) {
      & "$bin\tailscale.exe" debug localapi PUT /localapi/v0/drive/fileserver-address $address 2>&1 | Out-Null
      if ($LASTEXITCODE -eq 0) { $registered = $state; Log 'registered with tailscaled' }
      else { Log "registration failed, exit $LASTEXITCODE; retrying" }
    }
    Start-Sleep -Seconds 15
  }
  if (-not $server.HasExited) { $server.Kill() }
  Log 'file server stopped; restarting'
  Start-Sleep -Seconds 15
}
'@ | Set-Content C:\Apps\taildrive\taildrive.ps1 -Encoding ascii

$action = New-ScheduledTaskAction -Execute 'powershell.exe' -Argument '-NoProfile -NonInteractive -ExecutionPolicy Bypass -File "C:\Apps\taildrive\taildrive.ps1"' -WorkingDirectory 'C:\Apps\taildrive'
$trigger = New-ScheduledTaskTrigger -AtStartup
$trigger.Delay = 'PT45S'
$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -RestartCount 3 -RestartInterval (New-TimeSpan -Minutes 1) -ExecutionTimeLimit ([TimeSpan]::Zero) -MultipleInstances IgnoreNew -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries
$principal = New-ScheduledTaskPrincipal -UserId 'PLUTONIUM\Anand' -LogonType S4U -RunLevel Limited   # S4U: runs without a login or password
Register-ScheduledTask -TaskName TailDrive -Action $action -Trigger $trigger -Settings $settings -Principal $principal -Force
Start-ScheduledTask -TaskName TailDrive
```

- Check: `Get-Content $env:LOCALAPPDATA\taildrive.log -Tail 5` should end with `registered with tailscaled`.
- Add or rename a share: run `tailscale drive share`, update `$shares` in `taildrive.ps1`, then reboot.
- Remove: `Unregister-ScheduledTask -TaskName TailDrive`, then reboot. Stopping the task leaves its file server running.

## Local models

llama.cpp's `llama-server` starts at boot, without a login, and serves three models:

- `qwen`: Qwen3.6-35B-A3B, the default
- `ornith`: Ornith-1.5-9B, a fast agent that fits on the GPU
- `gemma`: Gemma 4 26B A4B, for chat

Open it at:

- <https://plutonium.tail87dc61.ts.net/ai>: chat from any tailnet device. The launcher links to it and redirects to port 9931
- <http://127.0.0.1:9931>: chat and OpenAI-compatible API (`/v1`) on Plutonium. In Pi, run `/login llama.cpp` and accept this default

Install or update llama.cpp in **Admin PowerShell**. It needs NVIDIA driver 551.61 or newer (check with `nvidia-smi`):

```powershell
Stop-ScheduledTask -TaskName LlamaServer -ErrorAction SilentlyContinue   # unlock the files when updating
# Not `winget install ggml.llamacpp`: that's the Vulkan build. This is the CUDA build, with its own CUDA DLLs
$rel = (irm 'https://api.github.com/repos/ggml-org/llama.cpp/releases?per_page=10') | ? { $_.assets.name -like 'llama-b*-bin-win-cuda-12.4-x64.zip' } | select -First 1
$rel.assets | ? name -like '*-bin-win-cuda-12.4-x64.zip' | % {
  curl.exe -L --fail -o "$env:TEMP\$($_.name)" $_.browser_download_url
  & 'C:\Program Files\7-Zip\7z.exe' x "$env:TEMP\$($_.name)" '-oC:\Apps\llama.cpp' -y
}
C:\Apps\llama.cpp\llama-server.exe --list-devices   # should list CUDA0
Start-ScheduledTask -TaskName LlamaServer -ErrorAction SilentlyContinue
```

Download the models (37 GB) and write their settings:

```powershell
uvx --from huggingface_hub hf download unsloth/Qwen3.6-35B-A3B-GGUF Qwen3.6-35B-A3B-UD-IQ4_XS.gguf --local-dir C:\models
uvx --from huggingface_hub hf download ornith-ai/Ornith-1.5-9B-GGUF Ornith-1.5-9B-Q4_K_M.gguf --local-dir C:\models
uvx --from huggingface_hub hf download unsloth/gemma-4-26B-A4B-it-GGUF gemma-4-26B-A4B-it-UD-IQ4_XS.gguf --local-dir C:\models

# No GPU layer counts: llama.cpp fits each model to free GPU memory and keeps the rest in RAM
@'
version = 1
[*]
ctx-size = 65536
parallel = 1
cache-type-k = q8_0
cache-type-v = q8_0
[qwen]
model = C:\models\Qwen3.6-35B-A3B-UD-IQ4_XS.gguf
[ornith]
model = C:\models\Ornith-1.5-9B-Q4_K_M.gguf
[gemma]
model = C:\models\gemma-4-26B-A4B-it-UD-IQ4_XS.gguf
'@ | Set-Content C:\models\models.ini -Encoding ascii
```

Run it at boot and share it on the tailnet. In **Admin PowerShell**:

```powershell
$options = @(
  '--models-preset C:\models\models.ini'
  '--models-max 1'               # one model in memory at a time
  '--sleep-idle-seconds 900'     # free the GPU and RAM after 15 idle minutes; the next message reloads the model
  '--host 127.0.0.1 --port 9931' # only Tailscale can share it
  '--cors-origins https://plutonium.tail87dc61.ts.net:9931'   # stop other websites using it through my browser
)
$action = New-ScheduledTaskAction -Execute 'C:\Apps\llama.cpp\llama-server.exe' -Argument ($options -join ' ') -WorkingDirectory 'C:\models'
$trigger = New-ScheduledTaskTrigger -AtStartup
$trigger.Delay = 'PT45S'
$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -RestartCount 3 -RestartInterval (New-TimeSpan -Minutes 1) -ExecutionTimeLimit ([TimeSpan]::Zero) -MultipleInstances IgnoreNew -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries
$principal = New-ScheduledTaskPrincipal -UserId 'PLUTONIUM\Anand' -LogonType S4U -RunLevel Limited   # S4U: runs without a login or password
Register-ScheduledTask -TaskName LlamaServer -Action $action -Trigger $trigger -Settings $settings -Principal $principal -Force
Start-ScheduledTask -TaskName LlamaServer

# Its own port, like the other apps: on 443, a page could read the /~/ files. Persists across reboots
tailscale serve --bg --https=9931 http://127.0.0.1:9931
```

Stop any manually launched `llama-server` first. After editing `models.ini`, run `Stop-ScheduledTask -TaskName LlamaServer; Start-ScheduledTask -TaskName LlamaServer`.

Anyone on the tailnet can use the models. Don't add `--tools` or `--agent`: they let the chat page run commands and edit files on Plutonium.

## Personal Apps

The working checkout is `C:\code\personal-apps`. From Graphene, run `just test` and `just plutonium` in `~/code/personal-apps`. This stages and probes a temporary loopback service, backs up the current configuration, SQLite state and task definitions, then swaps the separate `C:\code\personal-apps.live` copy. Scheduled task `AIChatViewer` retains its existing S4U account and runs the new release at `127.0.0.1:8768`.

Tailscale Serve uses port 8443 for Chats and Swipe and port 443 for the launcher and direct files. The one-time `just routes` migration adds the launcher root, moves Tailrun to 10000, and removes its old 443 proxy. It verifies the isolated Tailrun route before removing the old proxy. Run it after verifying the new app at 8443. Never enable Funnel. See the [Personal Apps repository](https://github.com/sanand0/personal-apps) for smoke checks and rollback.

The launcher shortcuts are in `%USERPROFILE%\.config\personal-apps\home\index.html`. Edit its JSON in place. Swipe data lives in `%USERPROFILE%\Dropbox\Apps\swipe`; Chats continues to use its existing state database.


## Google Workspace

On Plutonium, all three directories already exist under `C:\Users\Anand\.config\` (`$env:USERPROFILE/.config`), each with `client_secret.json` (checked 11 Nov 2026):

- `~/.config/gws/` (default account)
- `~/.config/gws-root.node@gmail.com/`
- `~/.config/gws-anand@study.iitm.ac.in/`

Use file-based credential encryption on Windows: the OS keyring can fail in tmux, SSH or scheduled tasks (`ERROR_NO_SUCH_LOGON_SESSION`), and GWS may delete undecryptable credentials. Before logging in, run in PowerShell:

```powershell
[Environment]::SetEnvironmentVariable('GOOGLE_WORKSPACE_CLI_KEYRING_BACKEND', 'file', 'User')
$env:GOOGLE_WORKSPACE_CLI_KEYRING_BACKEND = 'file'
```

Restart existing terminals, tmux servers and background processes before using GWS again (reboot if necessary). When migrating from the OS keyring, back up the account directories and move aside old credentials and token caches, retaining `client_secret.json`. Keep `.encryption_key` and `credentials.enc` private and outside synced folders.

Run `gws auth login` locally for each account from PowerShell. Open each fresh URL, select the corresponding account, and keep the command running until it succeeds:

```powershell
$env:GOOGLE_WORKSPACE_CLI_CONFIG_DIR = "$env:USERPROFILE/.config/gws"; & "$env:LOCALAPPDATA/mise/shims/gws.exe" auth login --scopes 'https://www.googleapis.com/auth/drive,https://www.googleapis.com/auth/gmail.modify,https://www.googleapis.com/auth/calendar,https://www.googleapis.com/auth/chat.spaces.readonly,https://www.googleapis.com/auth/chat.messages.readonly,https://www.googleapis.com/auth/userinfo.email'
$env:GOOGLE_WORKSPACE_CLI_CONFIG_DIR = "$env:USERPROFILE/.config/gws-anand@study.iitm.ac.in"; & "$env:LOCALAPPDATA/mise/shims/gws.exe" auth login --scopes 'https://www.googleapis.com/auth/drive,https://www.googleapis.com/auth/gmail.modify,https://www.googleapis.com/auth/calendar,https://www.googleapis.com/auth/chat.spaces.readonly,https://www.googleapis.com/auth/chat.messages.readonly,https://www.googleapis.com/auth/userinfo.email'
$env:GOOGLE_WORKSPACE_CLI_CONFIG_DIR = "$env:USERPROFILE/.config/gws-root.node@gmail.com"; & "$env:LOCALAPPDATA/mise/shims/gws.exe" auth login --scopes 'https://www.googleapis.com/auth/drive,https://www.googleapis.com/auth/gmail.modify,https://www.googleapis.com/auth/calendar,https://www.googleapis.com/auth/chat.spaces.readonly,https://www.googleapis.com/auth/chat.messages.readonly,https://www.googleapis.com/auth/userinfo.email'
Remove-Item Env:GOOGLE_WORKSPACE_CLI_CONFIG_DIR -ErrorAction SilentlyContinue
```

Verify each account with `gws auth status` under its respective configuration directory: check `keyring_backend: file`, `encryption_valid: true` and the correct user.

Remote Desktop Commander: use the same config and full `gws.cmd` path; its PATH may be stale. Straive Gmail, Calendar, Drive and Chat verified on 11 Nov 2026.

## Agent instructions

Run in native PowerShell as Anand. Use Developer Mode or an elevated PowerShell for file symlinks. This is the Windows setup for the shared [skills checkout](https://github.com/sanand0/skills/blob/main/INSTALLATION.md).

Claude Code, Codex, GitHub Copilot CLI and Pi are installed with npm under mise's Node in [CLI tools](#cli-tools). Don't also install Claude Code with WinGet; two copies on PATH run different versions. Install Antigravity with Google's [Windows CLI installer](https://antigravity.google/docs/getting-started?tab=cli). Reopen PowerShell after installing the CLIs so it picks up PATH changes.

The skills checkout supplies the global instructions and skills for every project. If a destination already contains a different file or directory, inspect it and move it aside before retrying. Keep any third-party skills you use.

```powershell
$ErrorActionPreference = 'Stop'
$skills = 'C:\code\skills'
if (-not (Test-Path $skills)) {
  gh repo clone sanand0/skills $skills
  if ($LASTEXITCODE -ne 0) { throw 'Could not clone the skills repository.' }
}
$rules = Join-Path $skills 'AGENTS.md'
if (-not (Test-Path $rules -PathType Leaf)) { throw "Missing $rules" }

$links = [ordered]@{
  '.agents\skills'           = $skills  # Codex and Pi
  '.claude\skills'           = $skills  # Claude Code
  '.gemini\config\skills'    = $skills  # Antigravity
  '.codex\AGENTS.md'         = $rules
  '.gemini\config\AGENTS.md' = $rules
  '.pi\agent\AGENTS.md'      = $rules
}
foreach ($entry in $links.GetEnumerator()) {
  $path = Join-Path $env:USERPROFILE $entry.Key
  $type = if ($entry.Value -eq $skills) { 'Junction' } else { 'SymbolicLink' }
  $existing = Get-Item -LiteralPath $path -Force -ErrorAction SilentlyContinue
  if ($existing) {
    if ($existing.LinkType -ne $type -or $existing.Target -notcontains $entry.Value) {
      throw "Inspect and move aside $path before retrying."
    }
    continue
  }
  New-Item -ItemType Directory -Path (Split-Path $path) -Force | Out-Null
  New-Item -ItemType $type -Path $path -Target $entry.Value | Out-Null
}

$claude = Join-Path $env:USERPROFILE '.claude\CLAUDE.md'
$imports = "@$($rules.Replace('\', '/'))", '@AGENTS.md'
foreach ($line in $imports) {
  if (!(Test-Path $claude) -or (Get-Content -LiteralPath $claude -Encoding UTF8) -cnotcontains $line) {
    Add-Content -LiteralPath $claude -Value "`n$line" -Encoding UTF8
  }
}
```

Check each CLI from a folder outside a repository to isolate the global configuration. Run the sign-in checks in Anand's interactive Windows session. On Plutonium, `agy models` and `claude auth status` can report that you're signed out over SSH even when both work from the Windows desktop.

- **Codex.** Run `codex login status`. In the output of `codex debug prompt-input`, look for `anand-laptops` (skill) and check AGENTS.md.
- **Antigravity.** Run `agy models` to check sign-in, then check `/skills` for `anand-laptops`. Launch `agy` to sign in if needed.
- **Claude Code.** Run `claude auth status`, then use `/memory` to check the global import and `/skills` to find `anand-laptops`. Sign in with `claude auth login` if needed.
- **Pi.** Run `pi auth check --provider openai-codex`, then check that `/skill:anand-laptops` appears in Pi's command suggestions. Sign in with `pi auth login openai-codex` if needed.

## GitHub repos

Clone repos pushed in the last 90 days. Existing repos are fetched, then fast-forwarded only if clean; nothing is reset.

```powershell
if (-not (Test-Path C:\code)) { New-Item -ItemType Directory C:\code | Out-Null }
$cutoff = (Get-Date).AddDays(-90)
(gh repo list sanand0 --limit 1000 --json name,pushedAt,sshUrl | ConvertFrom-Json) |   # parentheses: PowerShell 5.1 otherwise passes the whole array as one object
  Where-Object { [datetime]$_.pushedAt -ge $cutoff } |
  ForEach-Object {
    $dest = "C:\code\$($_.name)"
    if (-not (Test-Path "$dest\.git")) { git clone $_.sshUrl $dest; return }
    git -C $dest fetch --prune
    if (-not (git -C $dest status --porcelain)) { git -C $dest merge --ff-only '@{u}' }   # fast-forward only; never discards local work
  }
```

# Plutonium, 18 Jul 2023

Sager NP7881E laptop - Windows 11.

- GeForce RTX 4070 8GB GDDR6
- 144Hz 17.3 inches Thin Bezel Full HD (1920 x 1080)
- 13th Gen Intel Core i9-13900HX 24-Core Processor, 36MB Cache, up to 5.4GHz Turbo Boost
- Ram: 64GB DDR5 4800MHz
- Storage: 1TB PCIe Gen4 NVMe SSD

Setup:

- Start with Local Account with name "Anand", not a remote account
- Uninstall useless apps like Solitaire, Instagram, LinkedIn, WhatsApp, Messenger, etc.
- [Change folder locations](https://answers.microsoft.com/en-us/windows/forum/all/configuring-folder-locations-in-windows-10/7974a938-9b84-4bd0-a6ab-e50d1fcd0822) to `C:\` instead of `C:\Users\Anand\`
- Uninstall Teams (personal). [Install Teams for work or school](https://www.microsoft.com/en-in/microsoft-teams/download-app#for-desktop)
- Install non-portable software:
  - MS Office
  - [VSCode](https://code.visualstudio.com/) + Sync settings
  - [Dropbox](https://dropbox.com/) + Sync folders
  - [Cygwin](https://www.cygwin.com/) with ssh, nano, make
  - [Mamba](https://mamba.readthedocs.io/en/latest/)
  - [Everything Lite](https://www.voidtools.com/)
  - FortiClient VPN
  - Minecraft from Windows Store
  - [OBS](https://obsproject.com/)
  - [VLC](https://www.videolan.org/vlc/)
- Install via WinGet: `winget install --id AutoHotkey.AutoHotkey 7zip.7zip Cisco.ClamAV dotPDNLLC.paintdotnet NickeManarin.ScreenToGif calibre.calibre Microsoft.PowerToys SQLiteStudio Zoom.Zoom`
- Install portable apps under `C:\Apps\` for folder access:
  - [Git](https://git-scm.com/downloads/win) + [LFS](https://git-lfs.com/)
  - [NodeJS](https://nodejs.org/en/download)
- Install [WSL](https://learn.microsoft.com/en-us/windows/wsl/install)
- In Admin PowerShell, run `wsl --install -d Ubuntu` to install WSL 2 + Ubuntu
  - Use "sudo passwd -d `whoami`" to remove password
- Install [Docker in Ubuntu](https://docs.docker.com/engine/install/ubuntu/). See [docker-wsl.md](docker-wsl.md#install-docker-on-wsl-2)
- Install [NVIDIA Container Toolkit in WSL](https://docs.nvidia.com/datacenter/cloud-native/container-toolkit/latest/install-guide.html). See [docker-wsl.md](docker-wsl.md#install-docker-on-wsl-2-with-gpu)
- [Disable lock screen on display timeout](https://www.groovypost.com/howto/disable-the-lock-screen-on-windows-11/)
- [X-Mouse](https://winaero.com/enable-xmouse-window-tracking-windows-10/). Use [ActiveWndTrkTimeout](https://stackoverflow.com/a/35172720/100904)
- Configure Everything
  - Exclude filter `*.pyc;*.pyo;*.pyc;*.dll;*.pyi;*.c;*.h;*.hpp;*.manifest;*.map;*.cat;*.mum;*.mui;*.ts;*.sip;*.fzp;*.po;*.tcl;*.so;*.mum;*.cat;*.mui;*.cdf-ms`
  - Exclude folders filter: `__pycache__`
  - node_modules, .git, .vscode
  - Enable Search > Match Path
- Configure VS Code
  - VS Code needs Git for Windows. It can't handle Cygwin paths. In VS Code settings.json, add `"git.path": "C:\\Apps\\git\\bin\\git.exe"`
- Add shortcut to C:\Anand\Main\autohotkey.ahk to [shell:startup](http://support.microsoft.com/kb/2806079)

Skip installing:

- MongoDB, ElasticSearch: I rarely use them any more
- Redis, QGIS: install when required
- InkScape: It's quite bad
- XAMPP: Use Caddy instead

# Titanium, 11 Jul 2022

[Lenovo ThinkPad X11](https://pcsupport.lenovo.com/sg/en/products/laptops-and-netbooks/thinkpad-p-series-laptops/thinkpad-p15s-gen-2-type-20w6-20w7/20w7/20w7s0gd00/pf2t55qf) running Windows 11.

- Swap Fn and Ctrl on ThinkPad keyboard
- Uninstall Lenovo Quick Clean to disable Fn + Right Shift shortcut
- Download latest Audio driver for Windows 11 from Lenovo website
- [Change folder locations](https://answers.microsoft.com/en-us/windows/forum/all/configuring-folder-locations-in-windows-10/7974a938-9b84-4bd0-a6ab-e50d1fcd0822)
- [Remove OneDrive personal](https://answers.microsoft.com/en-us/msoffice/forum/all/how-to-remove-onedrive-personal/22de5a90-7651-43c3-b14b-6bc222602796)
- Disable personal Teams by preventing launch at startup from Add/Remove programs
- [Disable lock screen on display timeout](https://www.groovypost.com/howto/disable-the-lock-screen-on-windows-11/)
- [X-Mouse](https://winaero.com/enable-xmouse-window-tracking-windows-10/). Use [ActiveWndTrkTimeout](https://stackoverflow.com/a/35172720/100904)
- Chrome + Sync settings
- VSCode + Sync settings
- Dropbox + Sync folders
- Set up [Windows Phone Link](https://www.microsoft.com/en-us/windows/sync-across-your-devices)
- [Cygwin](https://www.cygwin.com/) with ssh, nano, make
- Install Anaconda
- Install MS Office
- Install non-portable software: Everything Lite, Glassbrick, MechVibes, Office, Minecraft, Paint.NET, Power BI, PowerToys
- Install software, portable/otherwise: Audacity, AutoHotkey, 7-Zip, OBS, QGIS, InkScape, VLC
- Install/Copy Portable Apps: Git, Git LFS, XAMPP, NodeJS, ElasticSearch, MongoDB, Redis, PostgreSQL, blender, libreoffice, krita
- Add shortcut to C:\Anand\Main\autohotkey.ahk to [shell:startup](http://support.microsoft.com/kb/2806079)
- In Admin PowerShell, run `wsl --install -d Ubuntu` to install WSL 2 + Ubuntu
  - Use "sudo passwd -d `whoami`" to remove password
- Everything: Exclude filter `*.pyc;*.pyo;*.pyc;*.dll;*.pyi;*.c;*.h;*.hpp;*.manifest;*.map;*.cat;*.mum;*.mui;*.ts;*.sip;*.fzp;*.po;*.tcl;*.so;*.mum;*.cat;*.mui;*.cdf-ms`
- Skip: SyncIOS

# Windows 8.1 setup

- [Optional Microsoft accounts](http://blogs.technet.com/b/pauljones/archive/2013/10/07/windows-8-1-mail-app-without-microsoft-account.aspx)
- Disk cleanup: [delete EVERYTHING](http://windows.microsoft.com/en-IN/windows-8/how-remove-windows-old-folder)
- [X-Mouse](http://winaero.com/blog/turn-on-xmouse-active-window-tracking-focus-follows-mouse-pointer-feature-in-windows-8-1-windows-8-and-windows-7/)
- Redirect [default folder](http://windows.microsoft.com/en-in/windows/redirect-folder-new-location) locations
- Remove [lock screen image](http://www.guidingtech.com/25160/change-windows-8-1-lock-screen-remove/)
- Install [Inconsolata](http://levien.com/type/myfonts/inconsolata.html)
- Chrome should not look [blurred](http://www.howtogeek.com/175664/how-to-make-the-windows-desktop-work-well-on-high-dpi-displays-and-fix-blurry-fonts/)
  nor have [touch optimised UI](https://productforums.google.com/forum/#!searchin/chrome/omnibox$20suggestions$20blank/chrome/Fdt2SLpuZxE/HkJBBOUNbRMJ)
- [Speed up Windows Explorer](http://superuser.com/a/667014)
- Add [AutoHotkey](http://ahkscript.org/download/) to [shell:startup](http://support.microsoft.com/kb/2806079)
- [Show libraries](http://windows.microsoft.com/en-in/windows/libraries-faq)
- [Dell drivers](http://en.community.dell.com/support-forums/laptop/w/laptop/4195.xps-l502x-windows-8-64-bit.aspx)
  - [Touchpad](http://downloads-us.dell.com/FOLDER00800134M/2/): requires .Net 3.5
  - [BIOS drivers](http://ftp1.dell.com/folder00950861m/1/)
  - [Audio](http://ftp1.dell.com/folder00952236m/13/)
  - [NVidia](http://ftp1.dell.com/folder00793600m/7/)
- Run Windows Update and get optional video drivers to speed up Office menus.

# Folder shortcuts

Map D: to C: if you're using only 1 drive. Run `SUBST D: C:\` [on startup](https://superuser.com/a/1266753/446702)

Create hard links for shortcuts:

```shell
CD C:\
MKLINK /J C:\site\gramener.com\viz C:\viz
```

```shell
cd /
ln -s /cygdrive/c
ln -s /cygdrive/d
ln -s /cygdrive/d/site/gramener.com/viz
```

# X-Mouse settings

- [How to make mouse in Windows 7 act the same as Windows XP](https://superuser.com/q/76315/446702)
- [X-Mouse Controls](https://joelpurra.com/projects/X-Mouse_Controls/)
- [X-Mouse on Windows 10](https://winaero.com/enable-xmouse-window-tracking-windows-10/)

# Windows Utilities

Essentials

- 7zip.7zip
- [Everything](http://www.voidtools.com/)
- [PowerToys](https://docs.microsoft.com/en-us/windows/powertoys/)
- [Paint.NET](http://www.getpaint.net/) image editor
- [Screen to GIF](http://www.screentogif.com/) for animated GIF screen capture
- [AutoHotKey](https://www.autohotkey.com/)
- [Calibre](http://calibre-ebook.com/) ebook reader
- [SQLiteStudio](https://sqlitestudio.pl/) to view SQLite databases
- [qbittorrent](https://www.qbittorrent.org/) to download torrents
- [gitleaks](https://gitleaks.io/) to detect password leaks in git repos
- [caddy](https://caddyserver.com/) HTTP server
- [ngrok](https://ngrok.com/) HTTP tunnel
- [rclone](https://rclone.org/) to sync with Google Drive, OneDrive, etc.

Useful

- [Equalizer APO](https://equalizerapo.com/) increases audio 7 (In Configurator > Troubleshooting Options > Install as SFX/EFX - Experimental)
- [Audacity](http://audacity.sourceforge.net/) audio editor
- [VLC](http://www.videolan.org/vlc/index.html) media player
- [mp3tag](https://www.mp3tag.de/en/) Portable to edit MP3 tags
- [pandoc](https://pandoc.org/) to convert between document formats (Word, markdown, etc.)
- [Open Broadcast Studio](https://obsproject.com/) for video recording
- [WizTree](https://www.diskanalyzer.com/) for disk monitoring usage
- [ffmpeg](https://www.ffmpeg.org/) to convert audio/video formats
- [Putty](https://www.putty.org) for SFTP
- [yt-dlp](https://github.com/yt-dlp/yt-dlp) to download from YouTube instead of youtube-dl

Unused but fine

- [keyviz](https://github.com/mulaRahul/keyviz) to display keystrokes
- [Carnac](https://github.com/Code52/carnac/) to display keystrokes
- [MechVibes](https://github.com/hainguyents13/mechvibes/) to produce mechanical keyboard sounds
- [RainMeter](https://www.rainmeter.net/) for desktop widgets
- [Iriun](https://iriun.com) portable for mobile camera
- [Mermaid](https://mermaid.js.org/) to create diagrams from text. See [Text to diagram tools](https://xosh.org/text-to-diagram/)
- QGIS
- XAMPP

Avoid / deprecated

- [Postman](https://postman.com/) - use Edge/Chrome Devtools Network Console instead
- [gInk](https://github.com/geovens/gInk): Windows Ink Screen Drawing. I don't need it
- [EarTrumpet](https://eartrumpet.app/) for volume adjustment per app. I don't need it
- [Krisp](https://krisp.ai/) for noise cancellation. It's paid
- [GlassBrick](https://www.glassbrickmagnifier.org/) screen magnifier. Use Windows Magnifier instead
- Ditto. Windows Clipboard has history
- ElasticSearch, MongoDB, Redis. Use Docker
- InkScape. It's terrible. Try Figma or something instead
- [Lively Wallpaper](https://rocksdanister.github.io/lively/) for animated wallpapers. Beautiful but too much GPU usage
- [FreeTube](https://freetubeapp.io/) YouTube client. YouTube changes too often for it to keep pace. Prefer piped.video
