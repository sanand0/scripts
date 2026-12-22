<#
Turn @Plutonium on or off: mcpserver.py running directly on Windows, for ChatGPT, Claude and Gemini.

  mcpserver on       Start it now and at every boot. Run again to load new code
  mcpserver off      Stop it, and keep it off after a reboot
  mcpserver status   Is it on, and can the apps reach it?

From another machine: ssh plutonium powershell -nop mcpserver on
On Plutonium itself, use Admin PowerShell. Setup and access: setup/localmcp.md
#>
param([ValidateSet('on', 'off', 'status', 'run')][string]$Action = 'status')

$task = 'Mcpserver'
$url = 'https://mcp-plutonium.s-anand.net'
$logs = "$HOME\.local\share\sanand-scripts\mcpserver"
[Console]::OutputEncoding = [Text.Encoding]::UTF8
$green, $yellow = 0x1F7E2, 0x1F7E1 | ForEach-Object { [char]::ConvertFromUtf32($_) }

# 401 proves that the server is reachable AND that it demands a login
function Test-Url($base) { (curl.exe -s -o NUL -m 8 -w '%{http_code}' -X POST "$base/mcp2428") -eq '401' }
function Stop-Server {
    Get-CimInstance Win32_Process -Filter "Name='python.exe'" | Where-Object CommandLine -like '*\scripts\mcpserver.py' |
        ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
}
function Show-Status {
    if (-not (Test-Url 'http://127.0.0.1:2428')) {
        if (Get-ScheduledTask $task -ErrorAction SilentlyContinue) { "$yellow @Plutonium is on, but not responding. See: Get-Content $logs\console.log -Tail 20" }
        else { "@Plutonium is off. Turn it on: mcpserver on" }
    }
    elseif (Test-Url $url) { "$green @Plutonium is on: $url/mcp2428" }
    else { "$yellow @Plutonium is on, but the apps cannot reach it. Run: Restart-Service Cloudflared" }
}

switch ($Action) {
    'on' {
        $ErrorActionPreference = 'Stop'
        $settings = @{
            Action    = New-ScheduledTaskAction -Execute 'powershell.exe' -Argument "-NoProfile -NonInteractive -ExecutionPolicy Bypass -File $PSCommandPath run"
            Trigger   = New-ScheduledTaskTrigger -AtStartup
            Settings  = New-ScheduledTaskSettingsSet -StartWhenAvailable -ExecutionTimeLimit ([TimeSpan]::Zero) -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries
            # S4U runs without a login. Here it gets administrator rights even with -RunLevel Limited, so be explicit
            Principal = New-ScheduledTaskPrincipal -UserId "$env:COMPUTERNAME\$env:USERNAME" -LogonType S4U -RunLevel Highest
        }
        Stop-ScheduledTask $task -ErrorAction SilentlyContinue
        Stop-Server
        Register-ScheduledTask $task @settings -Force | Out-Null
        Start-ScheduledTask $task
        foreach ($i in 1..30) { if (Test-Url 'http://127.0.0.1:2428') { break }; Start-Sleep 1 }
        Show-Status
    }
    'off' {
        $ErrorActionPreference = 'Stop'
        if (Get-ScheduledTask $task -ErrorAction SilentlyContinue) {
            Stop-ScheduledTask $task
            Unregister-ScheduledTask $task -Confirm:$false
        }
        Stop-Server   # Stopping the task leaves its server running
        "$green @Plutonium is off, and stays off after a reboot. Turn it on: mcpserver on"
    }
    'status' { Show-Status }
    'run' {   # The scheduled task runs this
        $env:MCPSERVER_NAME = 'Plutonium'
        $env:MCPSERVER_PUBLIC_URL = $url
        $env:PYTHONUTF8 = '1'   # Python tools print UTF-8, not the Windows code page
        New-Item -ItemType Directory -Force $logs | Out-Null
        Set-Location "$HOME\Downloads"
        while ($true) {
            # Load only this key: commands run by the apps inherit this environment
            $line = Select-String -Path "$PSScriptRoot\.env" -Pattern '^MCPSERVER_KEY=(.+)$' | Select-Object -Last 1
            $env:MCPSERVER_KEY = if ($line) { $line.Matches[0].Groups[1].Value.Trim() } else { '' }
            if (Test-Path "$logs\console.log") { Move-Item -Force "$logs\console.log" "$logs\console.old.log" }
            # cmd redirects plain bytes. PowerShell 5 would write UTF-16 and wrap stderr in errors
            cmd /c "uv run --script `"$PSScriptRoot\mcpserver.py`" > `"$logs\console.log`" 2>&1"
            Start-Sleep 10
        }
    }
}
