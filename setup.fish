# Main fish configuration file

# https://mise.jdx.dev/getting-started.html
# Install mise via `curl https://mise.run | sh`
# SSH may start without ~/.local/bin on PATH.
fish_add_path --path ~/.local/bin
mise activate fish --shims | source

# Skip fish greeting
set -g fish_greeting ""

# Migrate setup from ~/.config/fish/config.fish
set -gx PATH $PATH $HOME/.lmstudio/bin

# Add scripts to PATH
set -gx PATH $PATH $HOME/code/scripts
# Some of my scripts are still on Dropbox. TODO: Migrate them
set -gx PATH $PATH $HOME/Dropbox/scripts

# For each .venv/bin in $HOME/apps/*, add to PATH
set -gx PATH $PATH "$HOME/apps/global/.venv/bin"
set -gx PATH $PATH "$HOME/apps/marimo/.venv/bin"
set -gx PATH $PATH "$HOME/apps/puddletag/.venv/bin"
set -gx PATH $PATH "$HOME/apps/gramex/.venv/bin"
set -gx PATH $PATH "$HOME/apps/datasette/.venv/bin"
set -gx PATH $PATH "$HOME/apps/offpunk/.venv/bin"

# Source global uv environment
test -f $HOME/apps/global/.venv/bin/activate.fish; and source $HOME/apps/global/.venv/bin/activate.fish

# unset for fish
abbr unset 'set --erase'

# Secrets configuration with sops and age
export SOPS_EDITOR='code --wait'
export SOPS_CONFIG="$HOME/Dropbox/scripts/.sops.yaml"
# Cygwin: sops is a native Windows exe, so it needs C:\Dropbox\... rather than /home/Anand/Dropbox/...
string match -q 'CYGWIN*' (uname); and export SOPS_CONFIG=(cygpath -w (realpath $SOPS_CONFIG))

# uv configuration to allow Codex, etc. to use uv
# Not on Cygwin: native Windows tools (mise, uv) read /home/Anand as C:\home\Anand, creating stray copies there
if not string match -q 'CYGWIN*' (uname)
    export UV_TOOL_DIR="$HOME/.local/share/uv/tools"
    export UV_CACHE_DIR="$HOME/.cache/uv"
    export XDG_DATA_HOME="$HOME/.local/share"
end

# Allow Claude Code to generate large HTML files. https://code.claude.com/docs/en/settings
export CLAUDE_CODE_MAX_OUTPUT_TOKENS=64000

# fx environment variables. https://fx.wtf/configuration
export FX_LINE_NUMBERS=true
export FX_SHOW_SIZE=true

# Via Google Cloud SDK.
if [ -f "$HOME/google-cloud-sdk/path.fish.inc" ]; . "$HOME/google-cloud-sdk/path.fish.inc"; end

# less should color files
export LESS='-R'
# export LESSOPEN='|pygmentize -g -O style=github-dark %s'

# grep should color files
export GREP_OPTIONS='--color=auto'

# Set up fzf
export FZF_DEFAULT_COMMAND='fd --type f --follow --exclude node_modules --strip-cwd-prefix'
export FZF_CTRL_T_COMMAND="$FZF_DEFAULT_COMMAND"
export FZF_DEFAULT_OPTS='--layout=reverse'

# Basic commands and aliases
# -----------------------------------------------

# git mis-spellings
abbr --add gt   git
abbr --add gi   git
abbr --add it   git
abbr --add gitt git
abbr --add giit git

# Faster, better grep
abbr --add grep ug
abbr --add search ug --smart-case --bool -Q --sort=rtime

# Record interactive command outcomes for usage analysis. Keep this in Fish so
# logging avoids starting a process for every command.
set -g __sanand_fish_session $fish_pid:(date +%s)
set -g __sanand_fish_host (hostname 2>/dev/null; or uname -n)
begin
    set -l old_umask (umask)
    umask 077
    mkdir -p "$HOME/.local/share/sanand-scripts/shell" 2>/dev/null
    umask $old_umask
end
function __sanand_json_string --argument-names value
    set -l marker
    if string match -rq '[\x5c\x22\x01-\x1f]' -- "$value"
        if string match -rq '[\x01-\x1f]' -- "$value"
            set marker (string join '_' __FISH_JSON "$fish_pid" (random) __)
            while string match -F -q -- "$marker" "$value"
                set marker (string join '_' __FISH_JSON "$fish_pid" (random) __)
            end
            set -l newline_marker (string join '_' "$marker" 10 "$marker")
            set value (string replace -ar '\n' "$newline_marker" -- "$value")
            for code in 1 2 3 4 5 6 7 8 9 11 12 13 14 15 16 17 18 19 20 21 22 23 24 25 26 27 28 29 30 31
                set -l control (printf '%b' "\\x"(printf '%02x' $code))
                set -l control_marker (string join '_' "$marker" "$code" "$marker")
                set value (string replace -a "$control" "$control_marker" -- "$value")
            end
        end
        set value (string replace -a '\\' '\\\\' -- "$value")
        set value (string replace -a '"' '\\"' -- "$value")
        if test -n "$marker"
            for code in 1 2 3 4 5 6 7 8 9 10 11 12 13 14 15 16 17 18 19 20 21 22 23 24 25 26 27 28 29 30 31
                set -l escaped (printf "\\\\u%04x" $code)
                set -l control_marker (string join '_' "$marker" "$code" "$marker")
                set value (string replace -a "$control_marker" "$escaped" -- "$value")
            end
        end
    end
    printf '"%s"' "$value"
end

function __sanand_capture_cwd --on-event fish_preexec
    set -g __sanand_fish_cwd "$PWD"
end

function __sanand_log_command --on-event fish_postexec
    set -l status_code $status
    set -l pipeline_status $pipestatus
    set -l command "$argv"
    string match -q ' *' -- "$command"; and return
    string match -rq '(^|[;&|]+[[:space:]]*)(?:[[:alnum:]_]+=(?:"(?:\x5c.|[^"\x5c])*"|\x27(?:\x5c.|[^\x27\x5c])*\x27|[^[:space:]]+)[[:space:]]+)*(?:command[[:space:]]+|builtin[[:space:]]+|exec[[:space:]]+|sudo[[:space:]]+)?secret([[:space:]]|$)' -- "$command"; and return

    set command (string replace -air '([[:alnum:]_]*(KEY|TOKEN|SECRET|PASS)[[:alnum:]_]*=)("(?:\x5c.|[^"\x5c])*"|\x27(?:\x5c.|[^\x27\x5c])*\x27|[^[:space:];|&]+)' '$1[redacted]' -- "$command")
    set -l time (date '+%Y-%m-%dT%H:%M:%S%z' 2>/dev/null)
    set -l month (string sub -l 7 -- "$time")
    set -l directory "$HOME/.local/share/sanand-scripts/shell"
    set -l file "$directory/fish-$month.jsonl"
    set -l pipeline_json (string join ',' -- $pipeline_status)
    set -l terminal plain
    if set -q TMUX
        set terminal tmux
    else if set -q VSCODE_PID; or test "$TERM_PROGRAM" = vscode
        set terminal vscode
    end
    set -l duration_ms 0
    if set -q CMD_DURATION
        set duration_ms $CMD_DURATION
    end
    set -l json_cwd (__sanand_json_string "$__sanand_fish_cwd")
    set -l json_cwd_after (__sanand_json_string "$PWD")
    set -l json_command (__sanand_json_string "$command")
    test -d "$directory"; or return
    test -w "$directory"; or return
    if not test -e "$file"
        set -l old_umask (umask)
        umask 077
        begin
            printf '' >> "$file"
        end >/dev/null 2>&1
        umask $old_umask
    end
    begin
        printf '{"time":"%s","duration_ms":%s,"status":%s,"pipestatus":[%s],"cwd":%s,"cwd_after":%s,"command":%s,"host":"%s","session":"%s","terminal":"%s"}\n' \
            "$time" "$duration_ms" "$status_code" "$pipeline_json" "$json_cwd" "$json_cwd_after" "$json_command" \
            "$__sanand_fish_host" "$__sanand_fish_session" "$terminal" >> "$file"
    end >/dev/null 2>&1
end

# Faster, better less (bat doesn't have keyboard shortcuts for wrapping, moor does)
abbr --add less moor

# Better curl
abbr --add http 'uvx httpie'

# spf is yazi with better keybindings
abbr --add y spf
abbr --add yazi spf

# Better ncdu
abbr --add ncdu gdu

# Print CPU temperature
abbr --add temperature 'awk \'{printf "%.1f°C\n", $1/1000}\' /sys/class/thermal/thermal_zone0/temp' # ' <-- extra quote in comment for VS Code syntax highlighting.
# Print GPU temperature
abbr --add temperature-gpu 'nvidia-smi --query-gpu=temperature.gpu --format=csv,noheader,nounits -l'

# Adjust mic volume. mic-volume 2.0 increases volume by 2.0x, mic-volume 1.0 is default.
abbr --add mic-volume 'wpctl set-volume @DEFAULT_AUDIO_SOURCE@'

# Show phone screen via tailscale. After phone reboot, connect on USB, run `adb -d tcpip 5555`, unplug.
abbr --add phonescreen 'scrcpy --tcpip=redmi-note-14-pro-5g --keep-active --no-audio'

# Hidden files include Android's .trashed-* files. --backup keeps any same-named file in ~/Downloads as FILE~
# The phonerecordings script names and transcribes one recording, and keeps it on the phone. This moves the original files.
function phonerecordings-move --description "Move screen & audio recordings from phone to ~/Downloads"
    rsync -rtvh --progress --omit-dir-times --exclude='.*' --backup --remove-source-files \
        termux-phone:storage/dcim/ScreenRecorder/ \
        :storage/shared/Recordings/ \
        ~/Downloads/
end

# 7zz is a faster, better 7z (installed via mise use -g github:ip7z/7zip)
# abbr --add 7z 7zz
# But prefer .tar.zstd for speed and compression
abbr --add 7z 'tar -I "zstd -19 -T4" -cvaf'
abbr --add zstd 'zstd -19 -T4'

# gridcraft is a clean-room implementation of Excel
abbr --add excel gridcraft

# Use xz with all CPU cores for compression
abbr --add xz 'xz -T0'

# Use BitWarden CLI with the session. Typical use: bw list items --url https://google.com --search username | bwjq
abbr --add bw 'bw --session (secret BW_SESSION)'
abbr --add bwjq 'jaq -r \'.[] | [ (.login.uris[0].uri // ""), (.login.username // ""), (.login.password // ""), (.notes // "") ] | @tsv\''

# Bandwhich requires sudo and is behind mise, so use full path
abbr --add bandwhich 'sudo $(which bandwhich)'

# Command line Excel. For more formats, see https://www.visidata.org/docs/formats/
abbr --add vd 'uvx --from visidata --with openpyxl vd'
abbr --add visidata 'uvx --from visidata --with openpyxl vd'

# ePub Reader
abbr --add epr 'uvx --from epr-reader epr'

# Local tunnel - ngrok alternative
abbr --add tunnelmole 'npx -y tunnelmole'
abbr --add localtunnel 'npx -y localtunnel'

# Kill process by name, port and/or number (e.g. fkill :8000)
abbr --add fkill 'npx -y fkill-cli fkill'

# Google Search on CLI (not used much)
abbr --add google 'mise x github:zquestz/s -- s -p google'

# GMail command line
export PAGER='moor'     # Required for cmdg
export EDITOR='fresh'   # Required for cmdg. Alternative to micro
abbr --add mail cmdg

# Allow delta to override the default PAGER (e.g. bat, but moor is OK) which interferes with its output
# export DELTA_PAGER='less -R'

# Google Calendar command line
abbr --add gcalcli 'uvx gcalcli'
abbr --add agenda 'uvx gcalcli agenda --calendar $EMAIL --nodeclined $(date -Ihours) (date -I --date "+2 days")'

# Size of all `git add` files
abbr --add gitaddsize 'git ls-files -s | awk "{print \$4}" | xargs ls -la | sort -k 5n'

# GitHub activity
abbr --add githubactivity 'GITHUB_TOKEN=(secret GITHUB_PERSONAL_ACCESS_TOKEN) gh search commits --author "@me" --sort committer-date --order desc --limit 30'

# Color diffs
abbr --add icdiff 'uvx --offline icdiff'

# Display text in big letters. For example, watch 'ug question | wc -l | big'
abbr --add big 'toilet -f mono12'

# Jupyter Lab
abbr --add jupyter-lab 'uvx --offline --from jupyterlab jupyter-lab'

# Files to prompt
abbr --add cxml 'uvx files-to-prompt --cxml'

# Convert PDF to text
abbr --add pdftotext 'npx -y @firecrawl/anydoc'

# MP3tag alternative
abbr --add mp3tag puddletag

# Run Python debugger on error
abbr --add uvd 'PYTHONPATH=~/code/scripts/pdbhook uv'

# Recent blog posts
abbr --add recentblogs 'rg -l "^[[:space:]]*- llms" -g ~/code/blog/posts/**/*.md | xargs rg "^date:" | sort -k2 -r | head -n 30 | cut -d: -f1 | xargs uvx files-to-prompt --cxml'

# Summarize descriptions & keywords for blogs, transcripts, etc.
abbr --add descriptions "ug --ignore-files '^(summary|description|keywords):' > description.md"

# Replace the archived LinkedIn backup command.
abbr --add backuplinkedin.py 'linkedin backup me'
abbr --add backupwhatsapp.py 'wabackup --sync'

# Show LinkedIn feed for people I follow
abbr --add linkedinfeed "begin
  linkedin activity \\
    # AI
    ramar randomwalker simonwillison rkris ksayash benedictevans sethlazar \\
    # FOSS
    siddharta rahulporuri kailashnadh danielstenberg dlemire eatonphil \\
    # Edu
    gvwilson bonnistachowiak dan-meyer-02922a109 roberttalbert marc-watkins-7a760356 justin-reich-6a52a318 \\
    # Data Viz
    currankelleher rasagy nbremer dansaffer albertocairo abmakulec moebio georgios-karamanis-a54926153 jburnmurdoch
end"

# Replace previously used commands with a single agentlog.py
abbr --add claudelog 'agentlog.py claude'
abbr --add codexlog 'agentlog.py codex'
abbr --add codexsession 'agentlog.py codex ls | head -20'
abbr --add copilotlog 'agentlog.py copilot'

# Run CLI Proxy API with the default config file
abbr --add cliproxyapi 'cli-proxy-api --config ~/Dropbox/scripts/cli-proxy-api/config.yaml'

# Count number of open tabs on Edge
abbr --add counttabs "edge tabs --json | jaq -c '.timestamp as \$t | .windows[] | .id as \$w | .tabs[] | {timestamp:\$t, window:\$w, title, url}' | wc -l"

# tau is like pi, but for learning. I don't use it much.
abbr --add tau 'uvx --from tau-ai tau'

# List all skills and descriptions across my scripts and blog.
abbr --add skilllist "ug ^description ~/code/skills/*/SKILL.md | sed -E 's|.*/([^/]+)/SKILL.md:description: (.*)|\1: \2|' | sort"

# llama (not ollama) serves Qwen3.6 quantized
abbr --add qwen3.6 'llama serve -hf ggml-org/Qwen3.6-35B-A3B-GGUF:Q4_K_M --ctx-size 65536 --n-gpu-layers all --n-cpu-moe 35 --flash-attn on --cache-type-k q8_0 --cache-type-v q8_0 --parallel 1'

# When the last song VLC played is truncated, I copy it into my list of songs to download later.
abbr --add lastsong 'ug -v / ~/Music/music-history.tsv | tail -2 | head -1 | cut -f2 | xclip -selection clipboard'

# Take a screenshot after 3 seconds
abbr --add screenshot-delay 'flameshot gui --delay 3000'

# File sync utilities
# -----------------------------------------------

# Create new bucket at https://dash.cloudflare.com/2c483e1dd66869c9554c6949a2d17d96/r2/overview
# View all files via `rclone tree r2:`

# Common rclone bisync (two-way sync) options - optimized for speed
# Add --resync for the first time to MERGE
export _RCLONE_BISYNC_OPTIONS='--create-empty-src-dirs --slow-hash-sync-only --fast-list --size-only --checkers 16 --transfers 8 --resilient --metadata --fix-case --exclude "**/node_modules/**" --exclude "**/__pycache__/**" --exclude "**/localdata/**" --verbose --progress'

# Apply the same trusted options when invoked outside the interactive abbreviation.
function palette-bisync --description "Run the existing bisync options in the command palette"
    if not set -q DAILY_ACTIVITIES_ALLOW_METERED[1]; or test "$DAILY_ACTIVITIES_ALLOW_METERED" != 1
        set -l network_state (nmcli -t -f DEVICE,TYPE,STATE device status)
        or return $status
        set -l device (string match -r '^([^:]+):(?:wifi|ethernet):connected.*' $network_state)[2]
        if test -z "$device"; or not string match -q 'no*' (nmcli -g GENERAL.METERED device show "$device")
            echo 'Connect to an unmetered network before syncing.' >&2
            return 1
        end
    end
    # This is trusted configuration shared with the abbreviations. The paths below are argv.
    set -l options
    printf '%s\n' "$_RCLONE_BISYNC_OPTIONS" | read --tokenize --array options
    rclone bisync $argv $options
end

# Sync work files to Google drive
abbr --add straivesync 'drivegit -C ~/Documents/straive status'
abbr --add meetsync    'rclone bisync ~/Documents/Meet\ Recordings gdrive-straive:Meet\ Recordings' $_RCLONE_BISYNC_OPTIONS
abbr --add demosync    rclone bisync ~/Documents/straive-demos straive-demos:straive-demos $_RCLONE_BISYNC_OPTIONS

# private bucket is deployed at https://private.s-anand.net/ and is shared with colleagues
abbr --add privatesync   rclone bisync ~/r2/private r2:private $_RCLONE_BISYNC_OPTIONS
# files bucket is deployed at https://files.s-anand.net/ and is public - typically assets linked from my blog
abbr --add filessync     rclone bisync ~/r2/files r2:files $_RCLONE_BISYNC_OPTIONS
abbr --add mediasync     rclone bisync ~/r2/media r2:media $_RCLONE_BISYNC_OPTIONS
abbr --add redirectsync  rclone bisync ~/r2/redirect r2:redirect $_RCLONE_BISYNC_OPTIONS

# Connect to plutonium via rsync, tmux, VS Code, etc.
abbr --add plutonium 'ssh -t plutonium tmux new -As main'
abbr --add codepl 'code --folder-uri "vscode-remote://ssh-remote+plutonium/C:/code/scripts"'
abbr --add syncplutonium '~/code/scripts/services/sync-plutonium.sh'

function pullplutonium --description 'Reconcile the current default branch across Graphene, Plutonium and GitHub'
  set -l repo (git rev-parse --show-toplevel 2>/dev/null)
  or return 1
  "$HOME/code/scripts/git-sync" --apply "$repo"
end

# Back up files to Hetzner Storage Box. See ~/.ssh/config for hetzner host config.
# Set up SSH key via https://docs.hetzner.com/storage/storage-box/backup-space-ssh-keys
# Keep in sync with ~/code/scripts/daily-activities
abbr --add hetznerbackup rsync -avzP \
  ~/Documents/audio \
  ~/Documents/bcg \
  ~/Documents/books \
  ~/Documents/calls \
  ~/Documents/comics \
  ~/Documents/data \
  ~/Documents/forms \
  ~/Documents/gitlab \
  ~/Documents/infy \
  ~/Documents/linkedin \
  ~/Documents/screenplays \
  ~/Documents/talks \
  ~/Pictures \
  hetzner:/home/

# Clipboard Utilities
# -----------------------------------------------

# Copy to clipboard. Typical usage: command | clip
abbr --add clip 'xclip -selection clipboard'
# Copy the current directory to the clipboard
abbr --add pwdclip 'pwd | sd \'/home/sanand/\' \'~/\' | xclip -selection clipboard'
# ' # - add quote (') in a comment because VS Codes syntax highlighting messes up the previous line.

# LLM Utilities
# -----------------------------------------------

# abbr --add copilot 'npx -y @github/copilot'
abbr --add opencode 'npx -y opencode-ai'

function secret --description "Extract secret from .env"
    set -l env_file "$HOME/Dropbox/scripts/.env"
    string match -q 'CYGWIN*' (uname); and set env_file (cygpath -w (realpath $env_file))   # native sops needs C:\Dropbox\...
    sops --decrypt "$env_file" | awk -F= -v k="$argv[1]" '$1==k{print substr($0,index($0,"=")+1);exit}' | string trim -c '"'
end

function claudeuse --description "Toggle Claude settings between Anthropic and MiniMax"
    set -l settings $HOME/.claude/settings.json

    mkdir -p (dirname $settings)
    if not test -f $settings
        printf '{}\n' >$settings
    end

    switch "$argv[1]"
        case minimax
            set -l tmp (mktemp)
            jq --arg token (secret MINIMAX_API_KEY) '
                .env = (.env // {}) | .env += {
                    "ANTHROPIC_BASE_URL": "https://api.minimax.io/anthropic",
                    "ANTHROPIC_AUTH_TOKEN": $token,
                    "API_TIMEOUT_MS": "3000000",
                    "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": 1,
                    "ANTHROPIC_MODEL": "MiniMax-M2.7",
                    "ANTHROPIC_SMALL_FAST_MODEL": "MiniMax-M2.7",
                    "ANTHROPIC_DEFAULT_SONNET_MODEL": "MiniMax-M2.7",
                    "ANTHROPIC_DEFAULT_OPUS_MODEL": "MiniMax-M2.7",
                    "ANTHROPIC_DEFAULT_HAIKU_MODEL": "MiniMax-M2.7"
                }
            ' $settings >$tmp
            and mv $tmp $settings
            or rm -f $tmp
        case anthropic
            set -l tmp (mktemp)
            jq '
                del(
                    .env.ANTHROPIC_BASE_URL,
                    .env.ANTHROPIC_AUTH_TOKEN,
                    .env.API_TIMEOUT_MS,
                    .env.CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC,
                    .env.ANTHROPIC_MODEL,
                    .env.ANTHROPIC_SMALL_FAST_MODEL,
                    .env.ANTHROPIC_DEFAULT_SONNET_MODEL,
                    .env.ANTHROPIC_DEFAULT_OPUS_MODEL,
                    .env.ANTHROPIC_DEFAULT_HAIKU_MODEL
                )
            ' $settings >$tmp
            and mv $tmp $settings
            or rm -f $tmp
        case ''
    end

    jq -r '.env.ANTHROPIC_BASE_URL // "", .env.ANTHROPIC_MODEL // ""' $settings
end

# File Utilities
# -----------------------------------------------

# rm moves to trash
abbr --add rm trash

# List files, sorted by time, with git status and relative time
function l
    eza -l -snew --git --time-style relative --no-user --no-permissions --color-scale=size --icons=auto $argv
end

# Life Lessons from the top 200 lines of 5 / 20 recent random notes
abbr --add lesson 'find ~/Dropbox/notes -type f -printf "%T@ %p\n" \
    | sort -nr \
    | head -n 20 \
    | cut -d" " -f2- \
    | shuf \
    | head -n 5 \
    | xargs -I {} head -n 200 "{}" \
    | llm -s "Pick 3 non-obvious life lessons. Cite filenames"
'

# Make and change directory
function mcd --description "mkdir DIR && cd DIR"
    mkdir -p -- $argv[1]
    and cd -- $argv[1]
end

# newsboat RSS reader
function rss --description "Run newsboat with custom config and cache"
    newsboat \
        -u $HOME/Documents/newsboat/urls \
        -c $HOME/Documents/newsboat/cache.db \
        -C $HOME/Documents/newsboat/config \
        $argv[1..]
end

# Notes utilities
# -----------------------------------------------
abbr --query actions; and abbr --erase actions
function actions --description "Show recent transcript actions, optionally matching a substring"
    if test (count $argv) -gt 1
        echo "Usage: actions [FILTER]" >&2
        return 2
    end

    for file in (string match -r '.*/202.*\.md$' $HOME/Dropbox/notes/transcripts/* | sort -r | head -n 30)
        if test (count $argv) -eq 0
            echo (basename $file)
            yq --front-matter=extract '.actions' $file; or return $status
        else
            set -l matches (env ACTIONS_FILTER="$argv[1]" yq --front-matter=extract \
                '.actions | map(select(contains(strenv(ACTIONS_FILTER)))) | select(length > 0)' $file)
            or return $status
            if test (count $matches) -gt 0
                echo (basename $file)
                printf '%s\n' $matches
            end
        end
    end
end
abbr ideas 'for file in (string match -r \'.*/202.*\.md$\' $HOME/Dropbox/notes/transcripts/* | sort -r | head -n 30); echo (basename $file); yq --front-matter=extract \'.ideas\' $file; end'
# ' # - add quote (') in a comment because VS Codes syntax highlighting messes up the previous line.

# Concatenate media files without re-encoding.
function ffconcat --description "Usage: ffconcat a.opus b.opus output.opus"
    set -l output $argv[-1]
    set -l inputs

    for f in $argv[1..-2]
        set -a inputs (realpath -- $f)
    end

    ffmpeg -f concat -safe 0 \
        -i (printf "file '%s'\n" $inputs | psub) \
        -c copy $output
end

# Audio/video
# ----------------------------------------------

# Audio record only
# Stats
#   -hide_banner                 # Removes long build/config header
#   -stats                       # Show size=... time=... bitrate=... speed=...
#   -v warning                   # Only warnings and above. use -v error for quieter
# Channels (-f pulse -i)
#   default                                                 # PulseAudio's "default" source-your microphone input via the default sink-source loopback
#   alsa_output.pci-0000_00_1f.3.analog-stereo.monitor      # The monitor of your stereo output ("what-you-hear") created by PulseAudio for speaker capture
# Mixing & per-source processing (-filter_complex)
#   [0:a]highpass=f=100,lowpass=f=12000,afftdn=nf=-30,volume=4[m]
#     highpass=f=100             # Cuts frequencies below 100 Hz to remove rumble and handling noise
#     lowpass=f=12000            # Attenuates above 12 kHz to reduce hiss and harshness
#     afftdn=nf=-30              # FFT denoiser with noise floor at -30 dB (-20 dB = stronger NR; -40 dB = gentler)
#     volume=2                   # dB boost on the mic path before mixing (+3 dB per volume level)
#     [m]                        # Labels this processed mic stream as "[m]"
#   [1:a]pan=mono|c0=FR[s]       # Collapses speaker stream to mono, maps it to the Front Right channel, labels "[s]" (pan filter)
#   [m][s]amerge, loudnorm=I=-16:LRA=7:tp=-1[a]
#     amerge                     # Merges the two mono inputs ("m"=L, "s"=R) into a single stereo stream
#     loudnorm=I=-16:LRA=7:tp=-1 # EBU R128 loudness normalization (Integrated -16 LUFS; Loudness Range 7; True-Peak ceiling -1 dBTP)
#     [a]                        # Labels the final processed stream as "[a]"
# Output mapping & encoding
#   -map "[a]"                   # Selects the filtered audio "[a]" for output
#   -ar 48000                    # Resamples to 48 kHz (Opus native rate) for optimal quality
#   -ac 2                        # Forces 2 output channels (L/R stereo)
#   -c:a libopus                 # Uses FFmpeg's libopus encoder for Opus audio
#   -b:a 24k                     # Sets bitrate to 24 kb/s for voice quality recording
#   -page_duration 2000000       # Periodically (microseconds)
#   -flush_packets 1             # flush the output
# Keep meeting stages in the private job journal. If logging is unavailable, the
# recording and conversion still run normally.
function __meetjobs_start --argument-names job stage input output
    set -l started (date '+%Y-%m-%dT%H:%M:%S%:z')
    set -l options --start "$started"
    test -n "$input"; and set -a options --input "$input"
    test -n "$output"; and set -a options --output "$output"
    set -l attempt (meetjobs event "$job" "$stage" running $options 2>/dev/null)
    printf '%s\n%s\n' "$started" "$attempt"
end

function __meetjobs_finish --argument-names job stage outcome started attempt output error
    test -n "$attempt"; or return 0
    set -l options --attempt "$attempt" --start "$started"
    test -n "$output"; and set -a options --output "$output"
    test -n "$error"; and set -a options --error "$error"
    meetjobs event "$job" "$stage" "$outcome" $options >/dev/null 2>&1
end

function record --description "record audio from mic + speakers into ~/Documents/calls"
  # Optional output filename; default to timestamped path
  if test (count $argv) -gt 0
    set out "$argv[1..]"
  else
    set out record-$(date "+%Y-%m-%d-%H-%M-%S")
  end
  set -l job "$argv[1..]"
  if test -z "$job"
    set job "$out"
  end
  if not string match -rq '^\d{4}-\d{2}-\d{2} ' -- "$job"
    set job "$(date -Idate) $job"
  end
  set -l output "$HOME/Documents/calls/$out.opus"
  set -l trace (__meetjobs_start "$job" record "" "$output")
  set -l started $trace[1]
  set -l attempt $trace[2]
  read -l -P "Use HEADSET to avoid echo. ENTER starts, Ctrl+C cancels: "
  or begin
    set -l result $status
    set -l outcome cancelled
    test $result -eq 130; or set outcome failed
    __meetjobs_finish "$job" record "$outcome" "$started" "$attempt" "$output" "cancelled before recording"
    return $result
  end
  ffmpeg -hide_banner -stats -v error \
  -f pulse -i default \
  -f pulse -i alsa_output.pci-0000_00_1f.3.analog-stereo.monitor \
  -filter_complex "\
    [0:a]highpass=f=100,lowpass=f=12000,afftdn=nf=-30,volume=2[m]; \
    [1:a]pan=mono|c0=FR[s]; \
    [m][s]amerge, loudnorm=I=-16:LRA=7:tp=-1[a]" \
  -map "[a]" \
  -ar 48000 \
  -ac 2 \
  -c:a libopus \
  -b:a 24k \
  -page_duration 5000000 \
  -flush_packets 1 \
  "$output"
  set -l result $status
  set -l outcome complete
  set -l error ""
  if test $result -ne 0
    set outcome failed
    test $result -eq 130; and set outcome cancelled
    set error "ffmpeg exited $result"
  end
  __meetjobs_finish "$job" record "$outcome" "$started" "$attempt" "$output" "$error"
  return $result
end

# Screen record only
# Channels & source (-f x11grab -i)
#   -f x11grab                         # Captures your X11 screen
#   -video_size 1920x1080              # Sets recording resolution
#   -framerate 5                       # Low frame rate to minimize CPU
#   -i $DISPLAY+0,0                    # Uses current DISPLAY at offset 0,0
# Hardware-accelerated processing (-vf, -c:v)
#   format=nv12                        # Converts to NV12 pixel format for VAAPI
#   hwupload                           # Uploads frames to GPU memory
#   -c:v h264_vaapi                    # Encodes via VAAPI (Intel/AMD GPU)
#   -qp 20                             # Quality parameter (20→visually lossless)
# Output
#   ~/Downloads/screenrecord-<timestamp>.mp4
abbr --add screenrecord 'ffmpeg -hide_banner -stats -v warning \
    -vaapi_device /dev/dri/renderD128 \
    -f x11grab \
    -video_size 1920x1080 \
    -framerate 5 \
    -i $DISPLAY+0,0 \
    -vf 'format=nv12,hwupload' \
    -c:v h264_vaapi \
    -qp 20 \
    ~/Downloads/screenrecord-$(date "+%Y-%m-%d-%H-%M-%S").mp4'

# Screen + audio recording.
# Includes options from record and screenrecord above, plus a `-map 2:v`
abbr --add videorecord '
  read -l message -P "Use a headset to avoid echo. Press ENTER."; \
  ffmpeg -hide_banner -stats -v warning \
    -vaapi_device /dev/dri/renderD128 \
    -f pulse -i default \
    -f pulse -i alsa_output.pci-0000_00_1f.3.analog-stereo.monitor \
    -f x11grab \
    -video_size 1920x1200 \
    -framerate 5 \
    -i $DISPLAY+0,0 \
    -filter_complex "\
      [0:a]highpass=f=100,lowpass=f=12000,afftdn=nf=-30,volume=7[m]; \
      [1:a]pan=mono|c0=FR[s]; \
      [m][s]amerge,loudnorm=I=-16:LRA=7:tp=-1[a]" \
    -map 2:v \
    -map "[a]" \
    -vf "format=nv12,hwupload" \
    -c:v h264_vaapi \
    -qp 20 \
    -ar 48000 \
    -ac 2 \
    -c:a libopus \
    -b:a 24k \
    ~/Downloads/videorecord-(date "+%Y-%m-%d-%H-%M-%S").mkv'

abbr --add youtube-dl 'uvx --with mutagen yt-dlp --remote-components ejs:github'
abbr --add youtube-opus 'uvx --with mutagen yt-dlp --remote-components ejs:github --extract-audio --audio-format opus --embed-thumbnail --postprocessor-args "FFmpegAudioConvertor:-c:a libopus -b:a 12k -ac 1 -application voip -vbr off -ar 8000 -cutoff 4000 -frame_duration 60 -compression_level 10"'
abbr --add youtube-audio 'uvx --with mutagen yt-dlp --remote-components ejs:github --extract-audio --audio-format opus --embed-thumbnail'
abbr --add youtube-mp3 'uvx --with mutagen yt-dlp --remote-components ejs:github --extract-audio --audio-format mp3 --audio-quality 5'
abbr --add yt-dlp 'uvx --with mutagen yt-dlp --remote-components ejs:github'

abbr --add unbrace 'npx -y jscodeshift -t $HOME/code/scripts/unbrace.js'

function webp-lossy --description "webp-lossy file1.jpg file2.png ... converts into file1.webp file2.webp with lossy compression"
    for file in $argv
        cwebp -q 10 -m 6 $file -o (string replace -r '\.[^.]+$' '.webp' $file)
    end
end

function avif --description "Usage: avif --width 1920 --quality 50 --speed 4 [--strip] *.png"
    argparse 'q/quality=!_validate_int' 's/speed=!_validate_int' 'w/width=!_validate_int' 'h/height=!_validate_int' 'strip' 'H/help' -- $argv
    or return

    if set -q _flag_help
        echo "Usage: avif [-q|--quality N] [-s|--speed N] [-w|--width N] [-h|--height N] [--strip] file1 [file2 ...]"
        return 0
    end

    set -l quality 50
    set -l speed 4

    if set -q _flag_quality
        set quality $_flag_quality
    end

    if set -q _flag_speed
        set speed $_flag_speed
    end

    set -l resize 0
    set -l width -1
    set -l height -1

    if set -q _flag_width
        set width $_flag_width
        set resize 1
    end

    if set -q _flag_height
        set height $_flag_height
        set resize 1
    end

    set -l meta_flags
    if set -q _flag_strip
        set meta_flags --ignore-exif --ignore-xmp --ignore-icc
    end

    for file in $argv
        set -l output (string replace -r '\.[^.]+$' '.avif' -- "$file")

        if test -e "$output"
            echo "Skipping $file -> $output (already exists)"
            continue
        end

        if test $resize -eq 1
            # Y4M cannot carry RGB or metadata; convert before piping to avifenc.
            ffmpeg -hide_banner -stats -v warning -i "$file" \
                -vf "scale=w=$width:h=$height:force_original_aspect_ratio=decrease" \
                -pix_fmt yuv420p -f yuv4mpegpipe - \
            | avifenc -q $quality --speed $speed --jobs (nproc) --tilecolslog2 0 -a tune=ssim --stdin "$output" >/dev/null
            if test $status -eq 0; and not set -q _flag_strip
                # ffmpeg auto-rotates pixels, so omit Orientation to avoid double-rotation.
                exiftool -q -q -overwrite_original -TagsFromFile "$file" -exif:all -xmp:all -icc_profile -Orientation= "$output"
            end
        else
            avifenc -q $quality --speed $speed --jobs (nproc) -y 420 --tilecolslog2 0 -a tune=ssim $meta_flags "$file" "$output" >/dev/null
        end
    end
end

# Compress screen casts. https://chatgpt.com/c/69a236ec-b8bc-839e-a58a-d4c78ccf9518
# Increase quality with lower crf= (55 is poor, 45 is good) and higher fps= (3 is small, 6 is good).
#   screencastcompress demo.webm
#   screencastcompress --crf 45 --fps 6 demo.webm talk.webm
function screencastcompress --description "Compress screen casts. Usage: screencastcompress [--crf N] [--fps N] input1.webm [input2.webm ...]"
    argparse 'c/crf=!_validate_int' 'f/fps=!_validate_int' 'h/help' -- $argv
    or return

    if set -q _flag_help
        echo "Usage: screencastcompress [--crf N] [--fps N] input1.webm [input2.webm ...]"
        return 0
    end

    if test (count $argv) -lt 1
        echo "Usage: screencastcompress [--crf N] [--fps N] input1.webm [input2.webm ...]"
        return 1
    end

    set -l crf 55
    set -l fps 5

    if set -q _flag_crf
        set crf $_flag_crf
    end

    if set -q _flag_fps
        set fps $_flag_fps
    end

    for input in $argv
        set -l output (string replace -r -- '\.[^.]+$' "-crf"$crf"-fps"$fps".webm" "$input")
        if test -e "$output"
            echo "Skipping $input -> $output (already exists)"
            continue
        end
        ffmpeg -hide_banner -stats -v warning -i "$input" -vf "crop=iw-mod(iw\,2):ih-mod(ih\,2),fps=$fps" -c:v libsvtav1 -crf $crf -preset 6 -pix_fmt yuv420p -an "$output"
    end
end

# Usage: pdf_decrypt file.pdf password. Also: pdfcpu decrypt -upw password input.pdf output.pdf
abbr --add pdf_decrypt "uv run --with pikepdf python -c 'import pikepdf, sys; pdf = pikepdf.open(sys.argv[1], password=sys.argv[2], allow_overwriting_input=True); pdf.save()'"

function asciirec --description "Record terminal session with asciinema"
    set -l ts (date "+%Y-%m-%d-%H-%M-%S")
    uvx --offline asciinema rec -c bash ~/Videos/$ts.rec
end

function mcd --description "mkdir DIR && cd DIR"
    mkdir -p -- $argv[1]
    and cd -- $argv[1]
end

# mdq is an alternative
function mdgrep -d "Grep markdown by top-level bullet blocks"
    awk -v pat="$argv[1]" '
        /^[-*] [^ ]/ { if(b && m) print b; b=$0; m=0; next }
        { b=b ORS $0 }
        $0 ~ pat { m=1 }
        END { if(b && m) print b }
    ' $argv[2..-1]
end


function meeting --description "Create a new meeting transcript file"
    set date $(date -Idate)
    set title "$date $argv[1..]"
    set -l trace (__meetjobs_start "$title" meeting "" "")
    set -l started $trace[1]
    set -l attempt $trace[2]
    set file "$HOME/Dropbox/notes/transcripts/$title.md"
    code $file
    if not test -e $file
        echo "---
---

# $title

- 🟣 Speak less, learn actively.
- 🟣 Diagnose before solutioning.
- 🟣 Scan emotions, politics. Test hypotheses.
- 🟣 Close with owner, date, proof

## Transcript
" > $file
    end
    # Also start an audio recording named after the meeting
    record "$title"
    set -l result $status
    set -l outcome complete
    set -l error ""
    if test $result -ne 0
        set outcome failed
        test $result -eq 130; and set outcome cancelled
        set error "record exited $result"
    end
    __meetjobs_finish "$title" meeting "$outcome" "$started" "$attempt" "$file" "$error"
    return $result
end

function blog --description "Create a new blog post"
    set date $(date -Iseconds)
    set title "$argv[1..]"
    set year (string sub -s 1 -l 4 $date)
    set slug (string replace -a ' ' '-' (string lower $title))
    set file "$HOME/code/blog/posts/$year/$slug.md"
    code $file
    if not test -e $file
        echo "---
title: $title
date: $date
categories:
- links
---
" > $file
    end
end

function trimdiff --description 'git diff | trimdiff 100 2000 100000 shows first/last 100 lines, max 2000 chars per line, 100K chars total'
    set -l N $argv[1]; test -z "$N"; and set N 100
    set -l C $argv[2]; test -z "$C"; and set C 2000
    set -l M $argv[3]; test -z "$M"; and set M 100000

    awk -v N="$N" -v MAXC="$C" '
      BEGIN { H = N+0 ? N : 100; T = H }
      function pr(s){ if(length(s)>MAXC) s=substr(s,1,MAXC-3)"..."; print s }
      function flush( trimmed,i ){
        if(!infile) return
        trimmed = total - head - tailn
        if(trimmed>0) pr("... (" trimmed " lines trimmed)")
        for(i = tailpos - tailn; i < tailpos; i++) pr(buf[i % T])
        infile = 0
      }
      /^diff --/ { flush(); infile=1; head=0; total=0; tailpos=0; tailn=0; pr($0); next }
      {
        if(!infile){ pr($0); next }
        total++
        if(head < H){ pr($0); head++ }
        else if(T>0){ buf[tailpos % T]=$0; tailpos++; if(tailn<T) tailn++ }
      }
      END { flush() }
    ' | head -c "$M"
end

function livesync --description "Merge live branch into main (or specified) branch. Create new live branch."
    set -l branch $argv[1]
    test -z "$branch"; and set branch main

    git checkout $branch
    git merge --squash live
    # Use llm to generate message based on diffs. Max 300 lines of diff per file
    git diff --cached | trimdiff | llm --system (prompt git-commit | string collect) | git commit -F -
    git push
    git push origin --delete live
    git branch -D live
    git checkout -b live
    git push -u origin live
end

# This is a very useful function. Ask for a command on the CLI and you get it. Paste and run.
function with --description "Example: with gh,jq 'Find last 3 repos I committed to'"
    llm --system "Write JUST a fish command using $argv[1]" "$argv[2..]" -o reasoning_effort none \
    | tee /dev/tty \
    | awk '
        { all = all $0 ORS }                    # keep full text for fallback
        /```/ {                                 # fence line? Only emit first block
            if (!got) { f = !f; if (!f) got = 1 }
            next
        }
        f && !got { buf = buf $0 ORS }          # collect lines inside first block
        END { printf "%s", (got ? buf : all) }  # print first block if found, else full text
        ' \
    | xclip -selection clipboard
end

function aimode --description "Example: aimode 'What is AI?' opens Google AI Mode search"
    set -l query (string join " " $argv)
    set -l encoded (string escape --style=url $query)
    open "https://www.google.com/search?udm=50&q=$encoded"
end

# Usage: youtube-subtitles URL > video.vtt
function youtube-subtitles --description "Print English VTT, preferring edited captions over automatic captions"
    if test (count $argv) -ne 1
        echo "Usage: youtube-subtitles URL > video.vtt" >&2
        return 2
    end
    set -l metadata (uvx yt-dlp --ignore-config -q --skip-download --no-playlist --remote-components ejs:github --print '%(.{subtitles,automatic_captions})j' "$argv[1]")
    or return
    # Check all English manual tracks before falling back to automatic ones.
    # Exclude auto-translation variants such as en-fr; retain regional English.
    set -l url (printf '%s\n' "$metadata" | jaq -er '
        [.subtitles // {}, .automatic_captions // {}]
        | map(to_entries | map(select(.key | test("^en(-[A-Z]{2}|-orig)?$")))
            | sort_by(if .key == "en-orig" then 0 elif .key == "en" then 1 else 2 end)
            | map(.value[] | select(.ext == "vtt")))
        | flatten | .[0].url // error("No English VTT subtitles available")')
    or return
    curl --fail --silent --show-error --location "$url"
end

# Extract the first embedded subtitle track, retaining speaker names in the text.
# Usage: subtitles-srt video.webm -> video.srt
function subtitles-srt --description "Extract embedded subtitles (with speaker names) to .srt"
    if test (count $argv) -ne 1
        echo "Usage: subtitles-srt input-video" >&2
        return 2
    end
    set -l output (path change-extension .srt -- "$argv[1]")
    if test -e "$output"
        echo "Skipping $argv[1] -> $output (already exists)"
        return
    end
    ffmpeg -hide_banner -stats -v warning -i "$argv[1]" -map 0:s:0 -c:s srt "$output"
end

# Usage: subtitles-vtt video.webm -> video.vtt
function subtitles-vtt --description "Extract embedded subtitles (with speaker names) to .vtt"
    if test (count $argv) -ne 1
        echo "Usage: subtitles-vtt input-video" >&2
        return 2
    end
    set -l output (path change-extension .vtt -- "$argv[1]")
    if test -e "$output"
        echo "Skipping $argv[1] -> $output (already exists)"
        return
    end
    ffmpeg -hide_banner -stats -v warning -i "$argv[1]" -map 0:s:0 -c:s webvtt "$output"
end

# Convert file to Opus. (libopus has no GPU encoder.)
function opus --description "opus *.mp4 converts it to *.opus (voice quality)"
    for file in $argv
        set -l output (string replace -r '\.[^.]+$' '.opus' $file)
        set -l job (path change-extension '' -- (path basename -- "$file"))
        if not string match -rq '^\d{4}-\d{2}-\d{2} ' -- "$job"
            set job "$(date -Idate) $job"
        end
        set -l trace (__meetjobs_start "$job" opus "$file" "$output")
        set -l started $trace[1]
        set -l attempt $trace[2]
        ffmpeg -hide_banner -stats -v warning -i "$file" -c:a libopus -b:a 12k -ac 1 -application voip -vbr on -compression_level 10 "$output"
        set -l result $status
        set -l outcome complete
        set -l error ""
        if test $result -ne 0
            set outcome failed
            test $result -eq 130; and set outcome cancelled
            set error "ffmpeg exited $result"
        end
        __meetjobs_finish "$job" opus "$outcome" "$started" "$attempt" "$output" "$error"
        test $result -eq 0; or return $result
    end
end

function ffsplit --description "ffsplit 00:12:00 00:34:00 input.mp4"
    set in $argv[-1]
    set timestamps $argv[1..-2]
    set prev 0
    set i 1

    for ts in $timestamps
        # Use -ss before -i for fast/clean seeking
        # We calculate duration (-t) because -to behaves differently before -i
        ffmpeg -hide_banner -stats -v warning \
            -ss $prev -to $ts -i "$in" \
            -map 0 -c copy -avoid_negative_ts make_zero \
            (string replace -r -- '(\.[^.]+)$' "-$i\$1" "$in")

        set prev $ts
        set i (math $i + 1)
    end

    # Last segment
    ffmpeg -hide_banner -stats -v warning \
        -ss $prev -i "$in" \
        -map 0 -c copy -avoid_negative_ts make_zero \
        (string replace -r -- '(\.[^.]+)$' "-$i\$1" "$in")
end

# webm-compress $input $width $frame_samples $output
function webm-compress --description "webm-compress input.webm 500 (width) 8 (sampling) output.webm"
    set in $argv[1]
    set --default width $argv[2] 500
    set --default sampling $argv[4] 1
    set --default out $argv[4] (string replace '.webm' '.compressed.webm' $in)
    ffmpeg -hide_banner -stats -v warning -i $in \
        -filter_complex "select='not(mod(n\,$sampling))',scale=$width:-1" \
        -c:v libsvtav1 -crf 45 -preset 6 -pix_fmt yuv420p \
        $out
end

# https://chatgpt.com/c/6ad6a7f9-15d8-83ec-b648-3656df59bc14
# Background AV1 NVENC compression: pause at 79°C, resume below 70°C.
# Default CQ 55 (lower = better quality); encode at full speed, monitor GPU temperature.
# Require 4:2:0 for Ada NVENC; retain 8-bit inputs and allow 10-bit camera inputs.
# Usage: videocompress [-q|--quality 45] "/path/to/File Name.mp4" -> file-name.webm
function videocompress --description "Background AV1 compression with GPU thermal protection"
    argparse 'q/quality=!_validate_int' 'h/help' -- $argv; or return 2
    if set -q _flag_help
        echo 'Usage: videocompress [-q|--quality 1..63] input-video'
        return
    end
    if test (count $argv) -ne 1; or not test -f "$argv[1]"
        echo 'videocompress: supply one existing input video' >&2
        return 2
    end
    set -l cq 55
    set -q _flag_quality; and set cq $_flag_quality
    if test $cq -lt 1 -o $cq -gt 63
        echo 'videocompress: quality must be 1..63' >&2
        return 2
    end
    if not command -sq ffmpeg; or not command -sq nvidia-smi
        echo 'videocompress: ffmpeg and nvidia-smi are required' >&2
        return 1
    end
    set -l temp (nvidia-smi --query-gpu=temperature.gpu --format=csv,noheader,nounits 2>/dev/null | head -n 1 | string trim)
    if not string match -qr '^[0-9]+$' -- "$temp"
        echo 'videocompress: cannot read GPU temperature' >&2
        return 1
    end

    set -l input (realpath -- "$argv[1]")
    set -l slug (path basename -- "$input" | string replace -r '\.[^.]+$' '' | string lower | string replace -ra '[^\p{L}\p{N}]+' '-' | string trim -c '-')
    set -l output (path dirname -- "$input")/$slug.webm
    if test -z "$slug" -o -e "$output"
        echo "videocompress: invalid filename or output already exists: $output" >&2
        return 1
    end
    mkdir -p "$HOME/.cache/videocompress"; or return 1
    set -l log (mktemp "$HOME/.cache/videocompress/videocompress.XXXXXXXX.log"); or return 1

    # One detached supervisor monitors its own FFmpeg child and cleans up on exit.
    nohup bash -c '
        input=$1 output=$2 cq=$3
        tmp="$output.partial-$$.webm"
        ffmpeg -nostdin -n -hide_banner -loglevel error -stats -i "$input" \
            -vf "format=pix_fmts=yuv420p|p010le" -c:v av1_nvenc -preset p6 -tune uhq -rc vbr -cq "$cq" -b:v 0 -spatial-aq 1 \
            -c:a libopus -b:a 24k -vbr on -compression_level 10 "$tmp" &
        pid=$!
        trap '\''kill -CONT "$pid" 2>/dev/null; kill -TERM "$pid" 2>/dev/null; rm -f "$tmp"'\'' EXIT
        paused=0
        while kill -0 "$pid" 2>/dev/null; do
            temp=$(nvidia-smi --query-gpu=temperature.gpu --format=csv,noheader,nounits 2>/dev/null | head -n 1 | tr -d "[:space:]")
            if [[ $temp =~ ^[0-9]+$ ]]; then
                if (( temp >= 79 && !paused )); then
                    kill -STOP "$pid" && paused=1 && echo "Paused at $temp°C"
                elif (( temp < 70 && paused )); then
                    kill -CONT "$pid" && paused=0 && echo "Resumed at $temp°C"
                fi
            elif (( !paused )); then
                kill -STOP "$pid" && paused=1 && echo "Paused: temperature unavailable"
            fi
            sleep 1
        done
        wait "$pid" || { echo "FFmpeg failed" >&2; exit 1; }
        ln -- "$tmp" "$output" && echo "Complete: $output"
    ' videocompress "$input" "$output" "$cq" >"$log" 2>&1 </dev/null &
    set -l pid $last_pid
    disown $pid
    echo "Started videocompress (PID $pid): $output"
    echo "Stop encoding: kill -TERM $pid"
    echo "Ctrl+C stops viewing progress, not encoding. Log: $log"
    tail --pid=$pid -n +1 -f -- "$log"
end

# Completions
# -----------------------------------------------

# https://github.com/openai/codex/blob/main/docs/getting-started.md#shell-completions
# codex completion fish | source

# Prefer fzf to tv for completion - it shows more commands
type -q fzf; and fzf --fish | source
# type -q tv; and tv init fish | source

type -q zoxide; and zoxide init fish | source

if string match -q 'CYGWIN*' (uname -s)
    function fish_prompt
        set_color cyan
        echo -n (prompt_pwd)
        set_color normal
        echo -n ' ❯ '
    end
else
    type -q starship; and starship init fish | source
end

# McFly on Linux; fzf keeps Ctrl-R on Cygwin
if not string match -q 'CYGWIN*' (uname -s)
    mcfly init fish | source
end

# Show unread service alerts saved by servicestatus.timer. Manual: `servicestatus --days 4`.
if status is-interactive; and not string match -q 'CYGWIN*' (uname -s)
    function __servicestatus_prompt --on-event fish_prompt
        set -l cache ~/.cache/sanand-scripts/servicestatus
        # Also pick up any unread report from the previous Fish-based refresh.
        for report in $cache/pending $cache/alerts/*.txt
            set -l claimed $report.$fish_pid
            if test -s $report; and command mv -T -- $report $claimed 2>/dev/null
                command cat -- $claimed
                command rm -- $claimed
            end
        end
    end
end

# Show Plutonium's Taildrive share in GNOME Files. Unmount: `gio mount -u <url>`
if status is-interactive; and test "$hostname" = graphene
    set -l url dav://100.100.100.100:8080/root.node@gmail.com/plutonium/anand
    set -l bookmarks ~/.config/gtk-3.0/bookmarks
    grep -qF $url $bookmarks; or echo "$url Plutonium" >>$bookmarks
    gio mount $url </dev/null &>/dev/null & disown
end

# I store secrets in a .env file. But it's unsafe to source them in every shell. So use direnv
# source "/c/Dropbox/scripts/.env"
string match -q 'CYGWIN*' (uname -s); or direnv hook fish | source

# Archive
# -----------------------------------------------
# Things moved elsewhere but mentioned here if I come searching.

# striplinks: Press Ctrl+Alt+M (see rofi-clip.sh)
# stripdetails: Press Ctrl+Alt+M (see rofi-clip.sh)

# -----------------------------------------------
