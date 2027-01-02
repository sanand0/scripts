# Linux

Here is the setup for my Linux laptops.

## Graphene, 20 Mar 2025

[Lenovo ThinkPad X11](https://pcsupport.lenovo.com/sg/en/products/laptops-and-netbooks/thinkpad-p-series-laptops/thinkpad-p15s-gen-2-type-20w6-20w7/20w7/20w7s0gd00/pf2t55qf) running Ubuntu 24.04 LTS.

Ubuntu Desktop 24.04 Setup:

- Select: English US (same as laptop)
- Select: Connect to a Wi-Fi network
- Select: Interactive installation (not Automated installation with autoinstall.yaml)
- Select: Default selection (not Extended selection of apps -- I'll pick what I want later)
- Enable: Install third-party software for graphics and Wi-Fi hardware
- Enable: Download and install support for additional media formats
- Select: Erase disk and install Ubuntu (data is backed up)
  - No LVM. I don't re-size partitions often.
- Create your account:
  - Your name: Anand
  - Your computer's name: graphene
  - Username: sanand
  - Password: (pick short password)
  - Require my password to log in: No
- Additional settings:
  - Skip Ubuntu Pro
  - Yes, share system data with the Ubuntu team

## Android app usage archive

With the authorized phone connected over USB, save its ADB serial locally and
enable the user timer. The timer checks every three hours and syncs
`app_usage` and music event journals over authorized USB/ADB. If the phone
is unplugged and the trusted [Termux SSH binding](android.md#wireless-music-and-file-archive-termux)
is configured, it instead archives shared-file inventory, available app
exports, and music event journals. It never transfers full music or shared
file contents on a timer. A full `phonesync` is still run manually.
The archive's existing writer lock prevents overlapping archive runs.

```bash
install -d -m 700 ~/.config/sanand-scripts
(umask 077; printf 'ANDROID_SERIAL=%s\n' "$(adb get-serialno)" > ~/.config/sanand-scripts/phonesync.env)
systemctl --user link ~/code/scripts/services/phonesync-usage.{service,timer}
systemctl --user enable --now phonesync-usage.timer
```

For an immediate run on USB attach, create a local
`/etc/udev/rules.d/80-phonesync-usage.rules` as root. Substitute the same serial
locally and reload with `sudo udevadm control --reload`. The rule takes effect on
the next attach. [systemd device units](https://www.freedesktop.org/software/systemd/man/latest/systemd.device.html)

```udev
ACTION=="add", SUBSYSTEM=="usb", ENV{DEVTYPE}=="usb_device", ATTR{serial}=="LOCAL_SERIAL", TAG+="systemd", ENV{SYSTEMD_USER_WANTS}+="phonesync-usage.service"
```

`journalctl --user -u phonesync-usage.service` shows each attempt.
For an immediate scheduled-style sync, run
`systemctl --user start phonesync-usage.service`. Wireless runs append
before/after battery readings (including charge counter in µAh, charging
state, temperature and current) to
`~/.local/state/sanand-scripts/phone-battery.jsonl`.
Use `~/code/scripts/services/phonesync-usage.sh --battery-only LABEL`
to log a single measurement without synchronizing files and
`~/code/scripts/services/phonesync-usage.sh --battery-report` to summarize
unplugged intervals. Compare intervals with similar use; before/after drain is total phone consumption,
not a causal estimate of Termux's incremental battery cost.
`servicestatus --name usage` shows phone-event freshness from the daily usage index.
It warns at six days and shows red at eight.

## Storage

Where I store and back-up stuff.

- Videos: YouTube (Private | Unlisted | Public)
- Public
  - Small / code: ~/code/ -> GitHub (public)
  - Large / docs: ~/r2/files/ -> files.gramener.com
- Shared:
  - Websites: ~/r2/private/ -> CloudFlare
  - Straive docs: ~/Documents/straive -> Straive GDrive
- Private
  - Needed on phone: ~/Dropbox/ -> Dropbox
  - Small / code: ~/code/ -> GitHub (private)
  - Large / docs: ~/Documents/\* | ~/Pictures/ etc -> Hetzner

Notes:

- Small = Files under 500 KB, folder under ~50 MB. Rest are large.
- Code = Anything convertable to text (PDF to Markdown, OCR-able images, ...). Rest are docs.

## Install editor, browser, cloud storage

```bash
# Disable sudo password for common actions
echo "$USER ALL=(ALL) NOPASSWD: /usr/bin/apt, /usr/bin/systemctl" | sudo tee /etc/sudoers.d/$USER

# FUSE2 - Required for AppImages
sudo apt-get install -y libfuse2

# VS Code - Code editor | Install via APT repo for faster startup than snap
wget -qO- https://packages.microsoft.com/keys/microsoft.asc | gpg --dearmor | sudo tee /etc/apt/keyrings/packages.microsoft.gpg > /dev/null
sudo sh -c 'echo "deb [arch=amd64 signed-by=/etc/apt/keyrings/packages.microsoft.gpg] https://packages.microsoft.com/repos/code stable main" > /etc/apt/sources.list.d/vscode.list'
sudo apt update && sudo apt install -y code

# Microsoft Edge - Web browser with Copilot. https://www.microsoft.com/en-us/edge/business/download
wget -qO- https://packages.microsoft.com/keys/microsoft.asc | gpg --dearmor | sudo tee /etc/apt/keyrings/microsoft-edge.gpg > /dev/null
sudo sh -c 'echo "deb [arch=amd64 signed-by=/etc/apt/keyrings/microsoft-edge.gpg] https://packages.microsoft.com/repos/edge stable main" > /etc/apt/sources.list.d/microsoft-edge.list'
sudo apt update && sudo apt install -y microsoft-edge-stable

# Google Chrome - https://www.google.com/chrome/
wget -O /tmp/chrome.deb https://dl.google.com/linux/direct/google-chrome-stable_current_amd64.deb
sudo apt install -y /tmp/chrome.deb
rm /tmp/chrome.deb

# Dropbox - Cloud storage sync | Direct .deb is most reliable. https://www.dropbox.com/install-linux
wget -O /tmp/dropbox.deb "https://www.dropbox.com/download?dl=packages/ubuntu/dropbox_2025.05.20_amd64.deb"
sudo apt install -y /tmp/dropbox.deb
rm /tmp/dropbox.deb

# Opera - Alternative web browser | Install via APT repo. https://www.opera.com/download
wget -qO- https://deb.opera.com/archive.key | gpg --dearmor | sudo tee /usr/share/keyrings/opera-browser.gpg > /dev/null
sudo sh -c 'echo "deb [arch=amd64 signed-by=/usr/share/keyrings/opera-browser.gpg] https://deb.opera.com/opera-stable/ stable non-free" > /etc/apt/sources.list.d/opera-stable.list'
sudo apt update && sudo apt install -y opera-stable

# Claude Desktop. https://code.claude.com/docs/en/desktop-linux
sudo curl -fsSLo /usr/share/keyrings/claude-desktop-archive-keyring.asc https://downloads.claude.ai/claude-desktop/key.asc
echo "deb [arch=amd64,arm64 signed-by=/usr/share/keyrings/claude-desktop-archive-keyring.asc] https://downloads.claude.ai/claude-desktop/apt/stable stable main" | sudo tee /etc/apt/sources.list.d/claude-desktop.list
sudo apt update && sudo apt install -y claude-desktop
```

Upgrade via `sudo apt update && sudo apt upgrade -y`

Then sync settings.

```bash
# Or right-click in Nautilus and select "Open with ..." to set the binding
xdg-mime default code.desktop text/markdown
```

## Install tools

```bash
sudo apt install -y curl                # curl - Transfer data with URLs
sudo apt install -y fish                # fish - Friendly interactive shell
sudo apt install -y git git-lfs         # git - Version control system
sudo apt install -y moreutils           # moreutils - Collection of useful Unix utilities (sponge, vidir, ts, etc.)
sudo apt install -y python3 python3-pip # System Python - Required by some system tools despite using uv for projects
sudo apt install -y vlc                 # VLC - Multimedia player
sudo apt install -y ubuntu-restricted-extras libavcodec-extra   # Multimedia codecs and extras for VLC
sudo apt install -y poppler-utils       # PDF tools (pdftoppm, pdftotext, pdfimages, etc.)
sudo apt install -y melt                # melt - Command-line video editing
sudo apt install -y sox libsox-fmt-all  # sox - audio processing
sudo apt install -y git-restore-mtime   # git-restore-mtime - Restore file modification times from git history
sudo apt install -y gromit-mpx          # gromit-mpx - On-screen annotation tool (F9 to toggle, F8/Shift F8 to undo/redo)
sudo apt install -y unicode-data        # unicode-data - Unicode character database (for tv unicode)
sudo apt install -y toilet toilet-fonts # toilet - CLI banner with color and Unicode support (figlet alternative)
sudo apt install -y smartmontools nvme-cli  # smartmontools - Disk health monitoring tools (smartctl, smartd) | nvme-cli - NVMe device management
sudo apt install -y playerctl           # playerctl - Control media players via MPRIS (e.g., VLC, Spotify)
# Temporary: Installed to check slint compilation
sudo apt-get install -y libfontconfig1-dev libxkbcommon-dev

# Install and configure newsboat RSS reader
sudo snap install newsboat
mkdir -p ~/Documents/newsboat
touch ~/Documents/newsboat/urls
cat > ~/Documents/newsboat/config <<'EOF'
auto-reload no
reload-threads 4

# Keep local archive
max-items 0
keep-articles-days 365

# For sparse feeds, fetch linked page content as item content
download-full-page yes

# Open original article when needed
browser "xdg-open %u"
EOF

# mise - Polyglot runtime manager for Node, Python, etc. | Update: mise self-update
curl https://mise.run | sh
eval "$($HOME/.local/bin/mise env -s bash)"

# Install mise tools. Update: mise upgrade. Remove: mise unuse -g TOOL_NAME. List tools: mise list. Registry: https://mise.jdx.dev/registry.html
mise use -g 'github:direnv/direnv[bin=direnv]'  # direnv - Auto-loads env vars & mise environments when cd-ing into a project directory
mise use -g 'github:phiresky/ripgrep-all[extract_all=true]'   # rga - ripgrep that searches PDFs, Office docs, EPUBs, zip files
mise use -g age                       # age - Modern, simple encryption for files & backups (tar | age)
mise use -g ast-grep                  # ast-grep - AST-based code search and rewriting tool
mise use -g aws-cli                   # AWS CLI - Amazon Web Services command-line interface 🔴 Rarely used
mise use -g bun                       # bun - Fast all-in-one JavaScript runtime, bundler, transpiler, package manager
mise use -g bat                       # bat - cat clone with syntax highlighting 🟡 exploring moor since keyboard-based wrapping is missing
mise use -g caddy                     # caddy - Web server with automatic HTTPS
mise use -g cloudflared               # cloudflared - Cloudflare Tunnel client
mise use -g dasel                     # dasel - Query and modify JSON/YAML/TOML/XML/CSV
mise use -g deno                      # Deno - Secure JavaScript and TypeScript runtime
mise use -g difftastic                # difftastic - Syntax-aware diff tool for code and prose. Use `git ddiff`
mise use -g duckdb                    # DuckDB - In-process SQL OLAP database
mise use -g duf                       # duf - Disk usage utility with better formatting than df
mise use -g eza                       # Better ls (replaces exa)
mise use -g fd                        # fd - Fast file finder (find alternative)
mise use -g fx                        # fx - Fast JSON viewer
mise use -g gcloud                    # gcloud - Google Cloud CLI
mise use -g gdu                       # gdu - ncdu alternative for disk usage
mise use -g github:alexpasmantier/television  # tv - fast, portable fuzzy finder
mise use -g github:aristocratos/btop  # btop - Resource monitor (better htop)
mise use -g github:ayoisaiah/f2       # f2 - File renaming tool
mise use -g github:bootandy/dust      # dust - Disk usage analyzer (du alternative)
mise use -g github:boyter/cs          # cs - codespleunker - ug like CODE search engine. Just run cs
mise use -g github:cantino/mcfly      # mcfly - Intelligent shell history search (Ctrl+R replacement)
mise use -g github:casey/just         # just - Project-specific command runner for all your "demo", "deploy", and "refresh" scripts
mise use -g github:cli/cli            # GitHub CLI - Official GitHub command-line tool
mise use -g github:dandavison/delta   # delta - Syntax-highlighting git diff | Add to .gitconfig: [core] pager = delta
mise use -g github:imsnif/bandwhich   # bandwhich - Terminal network bandwidth utilization tool
mise use -g github:ip7z/7zip          # 7zip - File archiver with high compression ratio
mise use -g github:jqnatividad/qsv    # qsv - Blazing-fast CSV/TSV data-wrangling toolkit for CLI exploration and teaching
mise use -g github:junegunn/fzf       # fzf - Fuzzy finder for command-line | Ctrl+T to open, Ctrl+R for history
mise use -g github:kenn-io/agentsview # agentsview serve for UI for local agent sessions
mise use -g github:kovidgoyal/kitty   # kitty - GPU-based terminal emulator
mise use -g github:meta/zstd          # zstd - Fast compression algorithm
mise use -g github:mithrandie/csvq    # csvq - SQL-like query tool for CSV
mise use -g github:openclaw/wacli     # wacli - WhatsApp CLI client
mise use -g github:pdfcpu/pdfcpu      # pdfcpu - PDF manipulation (split, merge, encrypt)
mise use -g github:pnpm/pnpm          # pnpm - Fast, disk space efficient package manager (npm/yarn alternative)
mise use -g github:qpdf/qpdf          # qpdf - PDF manipulation (split, merge, encrypt)
mise use -g github:router-for-me/CLIProxyAPI  # cli-proxy-api - route API calls via coding agent logins.
mise use -g github:sinelaw/fresh      # fresh - Text editor
mise use -g github:walles/moor        # moor - pager with syntax highlighting
mise use -g github:pranshuparmar/witr # witr - Why is this running? Trace any process, port, container, or file to what started it. htop alternative
mise use -g github:yshavit/mdq        # mdq - Query markdown, e.g. mdq '- text | # text' < file.md
mise use -g github:yorukot/superfile  # spf - file browser - like yazi but more intuitive keyboard shortcuts
mise use -g glab                      # GitLab CLI - Official GitLab command-line tool 🔴 Rarely used
mise use -g glow                      # glow - Render markdown in the terminal 🔴 Rarely used
mise use -g gum                       # gum - Stylish command-line prompts and scripts
mise use -g hugo-extended             # Hugo - Fast static site generator
mise use -g jaq                       # jaq - jq alternative with JIT compilation
mise use -g jq                        # jq - JSON processor
mise use -g lazydocker                # lazydocker - Terminal UI for Docker
mise use -g lazygit                   # lazygit - Terminal UI for git
mise use -g lnav                      # lnav - Log file navigator and analyzer
mise use -g lsd                       # lsd - ls replacement with icons and colors
mise use -g node                      # Node.js - JavaScript runtime
mise use -g opentofu                  # OpenTofu - Terraform alternative (open-source IaC) 🔴 Rarely used
mise use -g pandoc                    # pandoc - Universal document converter (md, pdf, docx, etc.)
mise use -g prek                      # prek - pre-commit alternative
mise use -g rclone                    # rclone - Sync files to/from cloud storage
mise use -g ripgrep                   # ripgrep - Fast grep alternative
mise use -g sd                        # sd - Modern sed with simple, regex-based search/replace; safer & more intuitive for one-liners
mise use -g shfmt                     # shfmt - Shell script formatter
mise use -g starship                  # starship - Fast, customizable shell prompt
mise use -g sops                      # sops - Encrypt/decrypt YAML/JSON/TOML env configs using age; perfect for Git
mise use -g ubi:jtroo/kanata          # kanata - Keyboard remapper (doesn't work with github: prefix due to multiple binaries)
mise use -g websocat                  # websocat - WebSocket client (will be v4.0 when released)
mise use -g xh                        # xh - Friendly HTTP client (curl/httpie alternative)
mise use -g yq                        # yq - YAML processor (like jq for YAML)
mise use -g zoxide                    # zoxide - Smart cd command (remembers frequent directories) | Use: z PARTIAL_PATH

# Tools installed directly or via uv instead
# mise use -g github:astral-sh/uv              # uv - Extremely fast Python package & project manager (pip/poetry/pyenv replacement)
# mise use -g github:visidata/visidata         # visidata - Interactive spreadsheet TUI for CSV/TSV/JSON/SQLite exploration
# mise use -g github:asciinema/asciinema       # asciinema - Record & share terminal sessions as lightweight, copyable “movie” files

# Other tools to consider later
# mise use -g github:charmbracelet/vhs         # vhs - Scriptable terminal screencasts; perfect for reproducible CLI demos in talks & docs
# mise use -g github:chmln/sd                  # sd - Modern sed with simple, regex-based search/replace; safer & more intuitive for one-liners
# mise use -g github:cloudflare/workers-sdk    # wrangler - Cloudflare Workers & Pages CLI for building & deploying serverless apps
# mise use -g github:dalance/procs             # procs - Modern ps alternative with rich, searchable process info
# mise use -g github:gitleaks/gitleaks         # gitleaks - Scan repos for accidentally committed API keys/tokens
# mise use -g github:hadolint/hadolint         # hadolint - Dockerfile linter; catches layering & security mistakes
# mise use -g github:hatoo/oha                 # oha - Fast HTTP load tester; quick benchmarks for “FastAPI vs Node” style experiments
# mise use -g github:jarun/nnn                 # nnn - Ultra-minimal terminal file manager; blazing fast complement to yazi/broot
# mise use -g github:kellyjonbrazil/jc         # jc - Convert CLI output/files to JSON for jq/duckdb/csvq pipelines
# mise use -g github:koalaman/shellcheck       # shellcheck - Static analysis for shell scripts; catches subtle bash/sh bugs
# mise use -g github:mvdan/sh                  # shfmt - Auto-format shell scripts; pairs with shellcheck to keep bash/sh tidy & consistent
# mise use -g github:nektos/act                # act - Run GitHub Actions locally; test workflows before pushing
# mise use -g github:pemistahl/grex            # grex - Generate regexes from example strings; perfect for teaching & “I know what I want, not the regex”
# mise use -g github:schollz/croc              # croc - Encrypted, P2P file transfer by code phrase; great for moving big files between machines
# mise use -g github:sharkdp/hexyl             # hexyl - Friendly hex viewer; inspect binary files, protocols, PDF headers, etc. from the CLI
# mise use -g github:sharkdp/hyperfine         # hyperfine - Benchmark commands with statistical rigor (great for blog posts & experiments)
# mise use -g github:sharkdp/pastel            # pastel - CLI color manipulation & generation (useful for data viz & theming)
# mise use -g github:tealdeer-rs/tealdeer # tealdeer - Fast tldr implementation | Use: tealdeer COMMAND
# mise use -g github:watchexec/watchexec       # watchexec - Re-run commands when files change (tests, builds, wrangler dev, etc.)
# mise use -g github:zellij-org/zellij         # zellij - Modern terminal multiplexer; sane defaults vs tmux for demos & REPLs

npm install -g @googleworkspace/cli@latest     # gws - Google Workspace CLI for all Google APIs. Run `gws auth setup` then `gws auth login`.
npm install -g @openai/codex@latest            # codex - AI code assistant CLI
npm install -g @github/copilot@latest          # gopilot - GitHub Copilot CLI
npm install -g remark-cli remark-inline-links  # remark - Markdown processing. E.g. `npx remark-cli --use remark-inline-links file.md` inlines reference links
npm install -g trash-cli@latest                # trash - Move files to trash instead of deleting
npm install -g agent-browser@latest            # agent-browser - Allow AI coding agents to use the browser
npm install -g opencode-ai@latest              # opencode - agent
npm install -g cf@latest                       # Cloudflare agent
npm install -g --ignore-scripts @earendil-works/pi-coding-agent@latest  # pi - customizable AI coding agent
# claude copilot git-standup zx

# Install pi extensions
pi install npm:@ollama/pi-web-search
pi install npm:@router-for-me/pi-cliproxyapi-provider
pi install npm:pi-claude-subscription
# pi install npm:pi-llama-cpp

# Install tools that cannot be set up with mise without compilation (Dec 2025)
sudo apt install -y antigravity                   # Google agentic code editor
sudo apt install -y csvkit                        # csvkit - Command-line tools for CSV files (in2csv, csvsql, csvcut, etc.)
sudo apt install -y fdupes                        # fdupes - Find duplicate files
sudo apt install -y flameshot                     # flameshot - Screenshot tool with annotation
sudo apt install -y gnome-shell-extension-manager # gnome-shell-extension-manager - Install GNOME extensions
sudo apt install -y gnome-tweaks                  # gnome-tweaks - Advanced GNOME settings via GUI
sudo apt install -y lynx                          # lynx - Text-based web browser
sudo apt install -y mtp-tools                     # mtp-tools - Access Android devices via MTP | Just installing enables MTP in Gnome
sudo apt install -y neomutt                       # neomutt - Terminal email client (mbox, etc.)
sudo apt install -y plocate                       # plocate - Fast file locator using database
sudo apt install -y postgresql-client             # postgresql-client - Command-line client for PostgreSQL (psql)
sudo apt install -y rofi                          # rofi - Window switcher, run dialog, and dmenu replacement. Might not work on Wayland
sudo apt install -y sqlite3                       # sqlite3 - Command-line interface for SQLite
sudo apt install -y tmux                          # tmux - Terminal multiplexer
sudo apt install -y ugrep                         # ugrep - Ultra fast grep with fuzzy search
sudo apt install -y w3m                           # w3m - Text-based web browser with image support
sudo apt install -y webp                          # webp - Image format tools (cwebp, dwebp)
sudo apt install -y xclip                         # xclip - Command-line clipboard access | Use: echo "text" | xclip -selection clipboard
sudo apt install -y xdotool                       # xdotool - Automate keyboard/mouse for X11 (doesn't work on Wayland)

# Set up plocate database
sudo updatedb

# Install TouchEgg for touch gestures. https://github.com/JoseExposito/touchegg
sudo add-apt-repository ppa:touchegg/stable
sudo apt update
sudo apt install -y touchegg
sudo systemctl enable touchegg.service
sudo systemctl start touchegg.service

# Install FSearch. Alternative to Everything on Windows. https://github.com/cboxdoerfer/fsearch
sudo add-apt-repository ppa:christian-boxdoerfer/fsearch-stable
sudo apt update
sudo apt install fsearch

# uv - Extremely fast Python package installer and resolver | Update: uv self update
curl -LsSf https://astral.sh/uv/install.sh | sh

# Rust - Systems programming language | Update: rustup update
curl https://sh.rustup.rs -sSf | sh
cargo install unidown
# cargo install --locked cctop  # Real-time agent monitor

# Set up uv environments
mkdir -p ~/apps/global; cd ~/apps/global; uv venv --python 3.15; source .venv/bin/activate.fish; uv pip install --upgrade anyascii beautifulsoup4 click httpx llm lxml markdownify openai openpyxl pandas pdfplumber pillow pypdf reportlab requests rich ruff tenacity tqdm typer
playwright install --with-deps chromium firefox msedge
mkdir -p ~/apps/datasette; cd ~/apps/datasette; uv venv --python 3.14; source .venv/bin/activate.fish; uv pip install datasette
mkdir -p ~/apps/puddletag; cd ~/apps/puddletag; uv venv --python 3.12; source .venv/bin/activate.fish; uv pip install puddletag   # MP3 music metadata tag editor
mkdir -p ~/apps/gramex; cd ~/apps/gramex; uv venv --python 3.11; source .venv/bin/activate.fish; uv pip install gramex; gramex setup --all
# mkdir -p ~/apps/marimo; cd ~/apps/marimo; uv venv --python 3.11; source .venv/bin/activate.fish; uv pip install marimo

# Install other tools
cd ~/.local/bin; curl -L https://github.com/dprint/dprint/releases/latest/download/dprint-x86_64-unknown-linux-gnu.zip -o dprint.zip && unzip dprint.zip && rm dprint.zip   # dprint - Code formatter
cd ~/.local/bin; curl -L https://imagemagick.org/archive/binaries/magick -o magick && chmod +x magick   # ImageMagick - Image processing tool
cd ~/.local/bin; curl -L https://github.com/ThomasHabets/cmdg/releases/latest/download/cmdg-ubuntu -o cmdg && chmod +x cmdg   # cmdg - Gmail CLI client
cd ~/.local/bin; curl -L https://github.com/AOMediaCodec/libavif/releases/latest/download/linux-artifacts.zip -o avif.zip && unzip -jo avif.zip && rm avif.zip  # avifence - AVIF image encoder
cd ~/.local/bin; curl -L -o - https://pngquant.org/pngquant-linux.tar.bz2 | tar -xj pngquant  # pngquant - PNG image compressor
cd ~/.local/bin; curl -L https://github.com/tsl0922/ttyd/releases/latest/download/ttyd.x86_64 -o ttyd && chmod +x ttyd   # ttyd - Terminal sharing on web
cd ~/.local/bin; curl -L 'https://bitwarden.com/download/?app=cli&platform=linux' -o bw.zip && unzip -jo bw.zip && rm bw.zip  # Bitwarden - Password manager
cd ~/.local/bin; curl -L https://github.com/storytold/pdfcraft/releases/download/v0.13.0/pdfcraft-0.13.0-linux-x86_64.AppImage -o pdfcraft && chmod +x pdfcraft  # pdfcraft - Adobe Acrobat rewrite
cd ~/.local/bin; curl -L https://github.com/storytold/gridcraft/releases/download/v0.11.1/gridcraft-0.11.1-linux-x86_64.AppImage -o gridcraft && chmod +x gridcraft  # pdfcraft - Adobe Acrobat rewrite
cd ~/.local/bin; curl -L https://github.com/pingdotgg/t3code/releases/download/v0.1.11/T3-Code-x86_64.AppImage -o t3code && chmod +x t3code && t3code && desktop-file-install --dir=$HOME/.local/share/applications --vendor=local --remove-key=NoDisplay ~/.local/share/applications/com.t3tools.T3Code.desktop # T3-Code - AI agent orchestrator. Create persistent icon after running t3code
cd ~/.local/bin; curl -L https://anoma.ly/hex/download/linux-x64 -o hex && chmod +x hex  # hex - dictation
cd ~/.local/bin; curl -L https://telegram.org/dl/desktop/linux | tar -xJ; ln -s ~/.local/bin/Telegram/Telegram ~/.local/bin/telegram  # Telegram - Messaging app
cd ~/.local/share; curl -L -o - "https://sourceforge.net/projects/exiftool/files/Image-ExifTool-13.47.tar.gz/download" | tar -xz; ln -s ~/.local/share/Image-ExifTool-13.47/exiftool ~/.local/bin/exiftool  # exiftool - Image metadata tool
curl -fsSL https://github.com/Genymobile/scrcpy/releases/download/v5.0.1/scrcpy-linux-x86_64-v5.0.1.tar.gz | tar -xz -C ~/.local/opt; ln -sfn ~/.local/opt/scrcpy-linux-x86_64-v5.0.1/scrcpy ~/.local/bin/scrcpy

# Install OpenAI Tunnel Client and Cloudflared for secure tunneling. Update: rerun to update
mkdir -p ~/.local/share/tunnel-client ~/.local/bin
rm -f /tmp/tunnel-client.zip
curl -fsSL https://github.com/openai/tunnel-client/releases/latest/download/PUBLIC_URLS.txt | grep -E '/tunnel-client-v[^/]+-linux-amd64\.zip$' | head -1 | xargs curl -fsSL -o /tmp/tunnel-client.zip
unzip -jo /tmp/tunnel-client.zip tunnel-client cloudflared -d ~/.local/share/tunnel-client
chmod +x ~/.local/share/tunnel-client/tunnel-client ~/.local/share/tunnel-client/cloudflared
ln -sfn ~/.local/share/tunnel-client/tunnel-client ~/.local/bin/tunnel-client
rm /tmp/tunnel-client.zip

# I used the version at https://github.com/BtbN/FFmpeg-Builds/releases/tag/autobuild-2026-02-28-12-59 since the latest version (2026-08-08) reports: Driver does not support the required nvenc API version. Required: 13.1 Found: 13.0. The minimum required Nvidia driver for nvenc is 610.00 or newer
cd ~/.local/bin; curl -L https://github.com/BtbN/FFmpeg-Builds/releases/download/latest/ffmpeg-master-latest-linux64-gpl.tar.xz | tar -xJ --strip-components=2 --wildcards '*/bin/ffmpeg' '*/bin/ffprobe' '*/bin/ffplay'  # FFmpeg - Audio/video processing
# Set `~/.cmdg/cmdg.conf` to `{"OAuth":{"ClientID":"...","ClientSecret":"..."}}`

# Set up Agent tools
codex mcp add chrome-devtools -- npx chrome-devtools-mcp@latest
claude mcp add chrome-devtools --scope user npx chrome-devtools-mcp@latest
(umask 077; agy mcp add --header "Authorization: Bearer $(sed -n 's/^MCPSERVER_KEY=//p' ~/code/scripts/.env | tail -n 1)" Plutonium https://mcp-plutonium.s-anand.net/mcp2428)

# Install .deb tools
wget -O /tmp/zoom.deb "https://zoom.us/client/latest/zoom_amd64.deb"; sudo apt install -y /tmp/zoom.deb; rm /tmp/zoom.deb   # Zoom does not support apt/flatpak

# Prefer Flatpak for GUI apps. Update: flatpak update
sudo apt install -y flatpak gnome-software-plugin-flatpak
flatpak remote-add --if-not-exists flathub https://dl.flathub.org/repo/flathub.flatpakrepo
flatpak remote-add --if-not-exists flathub https://flathub.org/repo/flathub.flatpakrepo

flatpak install -y flathub com.github.joseexposito.touche       # Touche - GUI for TouchEgg gesture configuration
flatpak install -y flathub com.github.johnfactotum.Foliate      # Foliate - eBook reader with custom styling support
flatpak install -y flathub org.torproject.torbrowser-launcher   # Tor Browser - Privacy-focused web browser
flatpak install -y flathub org.onlyoffice.desktopeditors        # ONLYOFFICE - Office suite compatible with MS Office formats
flatpak install -y org.gnome.NetworkDisplays                    # Cast screen to Miracast devices. Run `flatpak run org.gnome.NetworkDisplays`
flatpak install -y flathub org.localsend.localsend_app          # LocalSend - P2P file sharing over LAN
flatpak install -y flathub com.bitwarden.desktop                # Bitwarden - Password manager

# Install espanso - Text expander. Alt + Space to trigger.
if test "$XDG_SESSION_TYPE" = "wayland"
    curl -LO https://github.com/espanso/espanso/releases/latest/download/espanso-debian-wayland-amd64.deb
    sudo apt install -y ./espanso-debian-wayland-amd64.deb
elif test "$XDG_SESSION_TYPE" = "x11"
    curl -LO https://github.com/espanso/espanso/releases/latest/download/espanso-debian-x11-amd64.deb
    sudo apt install -y ./espanso-debian-x11-amd64.deb
end
# espanso install actually-all-emojis
espanso service register
espanso start
# Useful commands: espanso restart; espanso path base; espanso match list

# Install Docker
curl -fsSL https://get.docker.com | sh
sudo usermod -aG docker $USER

# Install tailscale. Config: /var/lib/tailscale. Cache: /var/cache/tailscale
curl -fsSL https://tailscale.com/install.sh | sh
sudo tailscale up
sudo tailscale set --ssh
# Taildrive requires `drive:share` and `drive:access` node attributes,
# plus a `tailscale.com/cap/drive` grant in the tailnet policy.
tailscale drive share anand /home/sanand
# To uninstall tailscale
# sudo tailscale down; sudo systemctl disable --now tailscaled; sudo apt-get purge tailscale tailscale-archive-keyring

# Install Zed
# curl -f https://zed.dev/install.sh | sh

# Install Antigravity CLI (agy)
curl -fsSL https://antigravity.google/cli/install.sh | bash
# setup.fish adds ~/.local/bin before activating mise; no separate Fish PATH edit is needed.

# NVIDIA Container Toolkit - GPU support in Docker
curl -fsSL https://nvidia.github.io/libnvidia-container/gpgkey | sudo gpg --dearmor -o /usr/share/keyrings/nvidia-container-toolkit-key™️ring.gpg
curl -s -L https://nvidia.github.io/libnvidia-container/stable/deb/nvidia-container-toolkit.list | \
  sed 's#deb https://#deb [signed-by=/usr/share/keyrings/nvidia-container-toolkit-keyring.gpg] https://#g' | \
  sudo tee /etc/apt/sources.list.d/nvidia-container-toolkit.list
sudo apt-get update
sudo apt-get install -y nvidia-container-toolkit
sudo nvidia-ctk runtime configure --runtime=docker
sudo systemctl restart docker
# Test via:
docker run --rm --gpus all ubuntu nvidia-smi

# Install Ollama
curl -fsSL https://ollama.com/install.sh | sh
sudo apt install nvidia-modprobe
# Unload NVIDIA kernel modules to reset GPU driver state
sudo nvidia-modprobe -u
sudo service ollama restart
ollama pull gemma3 qwen3-vl

# llama.cpp
curl -LsSf https://llama.app/install.sh | sh

# vllm - not installed yet.

# Enable Copilot on Microsoft Edge. Then restart Edge.
# https://github.com/NixOS/nixpkgs/issues/345125#issuecomment-2440433714
curl -L https://github.com/user-attachments/files/17536771/HubApps.txt  > ~/.config/microsoft-edge/Default/HubApps

# See custom VLC installation with composer.
# https://github.com/videolan/vlc/tree/9fc51da497ffcb77f065ff4550e1a7fb0ebfeb20/extras/package/ubuntu-personal
# After that, link the run-vlc script to ~/.local/bin/vlc so that it can be run from anywhere.
ln -sfn ~/.local/bin/vlc-composer ~/.local/bin/vlc

# Claude mods
claude plugin marketplace add keshavatearth/for-your-eyes
claude plugin install for-your-eyes@keshav-mods
```

## Mic Feed

[Mic Feed](../micfeed) uses the desktop's existing PipeWire and WirePlumber setup. A sharing command starts the transient `micfeed.service` user unit and sets **Mic Feed** as the default microphone. In Meet or Teams, select **System Default** for the microphone. Choose your speaker or headphones in **GNOME Settings → Sound → Output**. Mic Feed follows that choice.

To change the microphone feeding **Mic Feed**, select the headset or other hardware mic under **GNOME Settings → Sound → Input**. The service remembers that input and switches the system default back to **Mic Feed**. In `micfeed phone on` mode, the selected microphone and laptop playback also go to phone apps using the laptop as their Bluetooth call device.

WirePlumber remembers the selected input and output in `~/.local/state/wireplumber/default-nodes`. On graphene, the saved defaults are **Mic Feed** and **AB13X USB Audio**. After rebooting, run the sharing command you need to start the service again.

## Android debugging (ADB)

```bash
# Fresh install: download Google's official Platform-Tools ZIP (adb + fastboot).
# This is how ~/code/infra/usb-debugging installed adb; no Android SDK or apt adb required.
# The ZIP contains platform-tools/adb, so extracting into ~/.local/opt creates
# ~/.local/opt/platform-tools/adb. Re-run these commands to update it.
sudo apt install -y unzip
mkdir -p ~/.local/opt ~/.local/bin
curl -fsSLo /tmp/platform-tools.zip https://dl.google.com/android/repository/platform-tools-latest-linux.zip
unzip -oq /tmp/platform-tools.zip -d ~/.local/opt
rm /tmp/platform-tools.zip
~/.local/opt/platform-tools/adb version   # Verify the binary was installed

# dev.sh already shares ~/.local/bin read-only and uses --network host.
# Copy, not symlink: ~/.local/opt is not mounted inside the container.
# Repeat this line after updating platform-tools.
install -m 755 ~/.local/opt/platform-tools/adb ~/.local/bin/adb

# Xiaomi USB permissions (vendor 2717). Already installed on Graphene, 13 Oct 2026.
# If not in plugdev: sudo usermod -aG plugdev "$USER" (then log out/in).
echo 'SUBSYSTEM=="usb", ATTR{idVendor}=="2717", MODE="0660", GROUP="plugdev", TAG+="uaccess"' | sudo tee /etc/udev/rules.d/51-android.rules
sudo udevadm control --reload-rules && sudo udevadm trigger
# Unplug/replug the phone and accept its USB debugging authorization prompt.
# Xiaomi also requires "USB debugging (Security settings)" for input, and "Install via USB" for APK installs.

# Start adb on the HOST first. Containers share its localhost:5037 server;
# they need neither USB passthrough nor ~/.android keys. No image rebuild needed.
~/.local/opt/platform-tools/adb start-server
~/.local/opt/platform-tools/adb devices -l
~/code/scripts/dev.sh -- adb devices -l
# Restart mcpserver if running; it uses dev.sh and gets the same adb access.
```

## Settings

```bash
echo 'source ~/code/scripts/setup.fish' >> ~/.config/fish/config.fish
echo 'source ~/code/scripts/setup.bash' >> ~/.bashrc

# Set up direnv
mkdir -p ~/.config/direnv
echo '[global]
load_dotenv = true' > ~/.config/direnv/direnv.toml

# Treat /c as symlink to $HOME (e.g. for bash setup that work on Windows + Linux via /c/Dropbox)
ln -s $HOME /c

# Create symlinks for versioned config files
ln -s ~/code/scripts/.gitconfig ~/.gitconfig
ln -s ~/code/scripts/.tmux.conf ~/.tmux.conf
ln -s ~/code/scripts/setup/.justfile ~/.justfile
mkdir -p ~/.config/git
ln -s ~/code/scripts/git-ignore ~/.config/git/ignore
# Local ~/.ssh keeps control sockets (cm-*), known_hosts, and per-machine config out of Dropbox
install -d -m 700 ~/.ssh
cp -p ~/Dropbox/scripts/ssh/* ~/.ssh/
printf 'Include ~/Dropbox/scripts/ssh/config\n' > ~/.ssh/config
chmod 600 ~/.ssh/* && chmod 644 ~/.ssh/*.pub
# dprint global config, used by VS Code via "dprint.useGlobalConfig": true. Never put dprint.json(c) in ~:
# the VS Code dprint extension then watches ~ recursively and pins VS Code's file watcher at 100% CPU.
mkdir -p ~/.config/dprint && ln -s ~/code/scripts/dprint.jsonc ~/.config/dprint/dprint.jsonc

ln -s ~/Dropbox/scripts/llm.keys.json ~/.config/io.datasette.llm/keys.json
ln -s ~/code/scripts/espanso-match-base.yml ~/.config/espanso/match/base.yml

# Enable internal development tools. Alt+F2 - r - Enter restarts GNOME shell to test and reload UI widgets.
gsettings set org.gnome.shell development-tools true
# Gnome Tweaks: Focus follows mouse: https://askubuntu.com/a/978404/601330
gsettings set org.gnome.desktop.wm.preferences focus-mode mouse
# Settings > Privacy and Security > Screen Lock > Automatic Screen Lock > False
gsettings set org.gnome.desktop.screensaver lock-enabled false
# Settings > Privacy and Security > Screen Lock > Screen Lock on Suspend > False
gsettings set org.gnome.desktop.screensaver ubuntu-lock-on-suspend false
# Settings > Power > Screen Blank > 3 minutes
gsettings set org.gnome.desktop.session idle-delay uint32 180
# Settings > System > Formats > United Kingdom. Set the formats (LC_TIME, LC_NUMERIC, etc.) to UK
gsettings set org.gnome.system.locale region 'en_GB.UTF-8'
# Disable Ctrl+Alt+Arrow keys to avoid conflict with VS Code multi-line selection. https://unix.stackexchange.com/a/673065
gsettings set org.gnome.desktop.wm.keybindings switch-to-workspace-up "['']"
gsettings set org.gnome.desktop.wm.keybindings switch-to-workspace-down "['']"
# Win + Arrow keys for window management
gsettings set org.gnome.desktop.wm.keybindings maximize "['<Super>Up']"
gsettings set org.gnome.desktop.wm.keybindings unmaximize "['<Super>Down']"
gsettings set org.gnome.mutter.keybindings toggle-tiled-left "['<Super>Left']"
gsettings set org.gnome.mutter.keybindings toggle-tiled-right "['<Super>Right']"
# <Super>H hides / minimizes the current window natively.
# New windows open centered, so you don’t hunt for them on ultrawide screens
# (GNOME Tweaks > Windows > Center New Windows)
gsettings set org.gnome.mutter center-new-windows true

# Tiling Assistant
# <Super>Up works directly when tiling-assistant is enabled. Not sure why. Mapping <Super><Shift>Up doesn't seem to be required nor does it work (sometimes).
gsettings set org.gnome.shell.extensions.tiling-assistant tile-top-half "[]"
# Since <Super>Down is already mapped to unmaximize, we need to use <Super><Shift>Down for tiling-assistant.
# gsettings set org.gnome.shell.extensions.tiling-assistant tile-bottom-half "['<Super><Shift>Down']"
# Don't show a popup to pick the other window after you tile (on any workspace)
gsettings set org.gnome.shell.extensions.tiling-assistant enable-tiling-popup false
gsettings set org.gnome.shell.extensions.tiling-assistant tiling-popup-all-workspace false
# <Super><Shift>Period centers window. Useful sometimes
gsettings set org.gnome.shell.extensions.tiling-assistant center-window "['<Super><Shift>Period']"
# Dynamic Keybinding Behaviour 2 = TilingState. Tiling to top / bottom will preserve the left / right tiling as well. Default (0) will not.
gsettings set org.gnome.shell.extensions.tiling-assistant dynamic-keybinding-behavior 2

# Disable PrintScreen key to avoid conflicts with Flameshot
gsettings set org.gnome.shell.keybindings screenshot "[]"
gsettings set org.gnome.shell.keybindings show-screenshot-ui "[]"
gsettings set org.gnome.shell.keybindings screenshot-window "[]"
# Ensure bottom middle of touchpad does not as a middle mouse. Accidentally clicking that when trying to left click an Edge tab can close it.
# Instead of 'fingers', use 'areas' and enable middle-click emulation.
# https://wayland.freedesktop.org/libinput/doc/latest/clickpad-softbuttons.html
gsettings set org.gnome.desktop.peripherals.touchpad click-method 'areas'         # default: fingers
gsettings set org.gnome.desktop.peripherals.touchpad middle-click-emulation true  # default: false
# Disable primary paste (middle-click paste) to avoid accidental pastes
gsettings set org.gnome.desktop.interface gtk-enable-primary-paste false
# Set dark mode and disable primary paste. Primary paste causes accidental pastes when using touchpad.
gsettings set org.gnome.desktop.interface color-scheme 'prefer-dark'
gsettings set org.gnome.desktop.interface gtk-enable-primary-paste false
# Dragging window to edge of a screen tiles it
gsettings set org.gnome.mutter edge-tiling true
# Allow workspaces on all monitors, not just primary
gsettings set org.gnome.mutter workspaces-only-on-primary false
# Nautilus settings: List view with specific columns
gsettings set org.gnome.nautilus.list-view default-column-order "['name', 'size', 'type', 'owner', 'group', 'permissions', 'date_modified', 'date_accessed', 'date_created', 'recency', 'detailed_type']"
gsettings set org.gnome.nautilus.list-view default-visible-columns "['name', 'size', 'date_modified', 'detailed_type']"
# Nautilus settings: Default to list view and sort by last modified
gsettings set org.gnome.nautilus.preferences default-folder-viewer 'list-view'
gsettings set org.gnome.nautilus.preferences search-filter-time-type 'last_modified'
# Show weekday and seconds in top bar clock (useful for scheduling and joining calls)
# Settings > Date & Time > Clock & Calendar
gsettings set org.gnome.desktop.interface clock-show-weekday true
gsettings set org.gnome.desktop.interface clock-show-date true
gsettings set org.gnome.desktop.interface clock-show-seconds true
gsettings set org.gnome.desktop.interface clock-format '12h'
# Show battery percentage in status bar (for obsessive tracking)
# Settings > Power > Show battery percentage
gsettings set org.gnome.desktop.interface show-battery-percentage true
# Faster key repeat and shorter delay for coding / terminal use
# Settings > Keyboard > Typing
gsettings set org.gnome.desktop.peripherals.keyboard repeat true
gsettings set org.gnome.desktop.peripherals.keyboard delay 250          # default 500
gsettings set org.gnome.desktop.peripherals.keyboard repeat-interval 25 # default 30
# Night Light: reduce blue light in evenings, scheduled automatically by GNOME
# Settings > Displays > Night Light
gsettings set org.gnome.settings-daemon.plugins.color night-light-enabled true
gsettings set org.gnome.settings-daemon.plugins.color night-light-schedule-automatic true
gsettings set org.gnome.settings-daemon.plugins.color night-light-temperature 3700

# Disable quiet spash for boot logs. By default, GRUB_CMDLINE_LINUX_DEFAULT="quiet splash"
sudo sed -i 's/GRUB_CMDLINE_LINUX_DEFAULT=.*/GRUB_CMDLINE_LINUX_DEFAULT=""/' /etc/default/grub
sudo update-grub
# Settings > Apps > Default Apps > Web > Microsoft Edge
xdg-settings set default-web-browser microsoft-edge.desktop

# Free Super+0 from Ubuntu Dock for Google Meet's microphone toggle.
gsettings set org.gnome.shell.extensions.dash-to-dock app-hotkey-10 "[]"
# Load/reload custom media keys (rofi, flameshot, lock screen, suspend, music, always-on-top, etc.)
# I keep them in a separate file because these are 3-line gsettings commands per key and inelegant to keep in a script.
gsettings set org.gnome.settings-daemon.plugins.media-keys custom-keybindings "[]"
dconf reset -f /org/gnome/settings-daemon/plugins/media-keys/custom-keybindings/
dconf load /org/gnome/settings-daemon/plugins/media-keys/ < ~/code/scripts/setup/media-keys.dconf
# Ctrl+Alt+J opens the command palette directly. To add it to an existing setup,
# use Settings > Keyboard > View and Customize Shortcuts > Custom Shortcuts.
# Name it Command Palette and set the command to /home/sanand/code/scripts/rofi-picker c.
# The palette needs GNOME Terminal, Fish, Rofi, xclip, notify-send, and Zenity.
# Rofi project/file terminal actions need one VS Code *user* keybinding
# in ~/.config/Code/User/keybindings.json (inside the JSON array).
# {"key":"ctrl+alt+shift+f12","command":"workbench.action.terminal.focus"}
# Rofi focuses the terminal, types the actual command, and presses Enter.
# Fish history records the command. No clipboard, temporary script, or sleeps.
# dconf dump /org/gnome/settings-daemon/plugins/media-keys/  # to show current config
systemctl --user restart org.gnome.SettingsDaemon.MediaKeys.target
# See status via systemctl --user status org.gnome.SettingsDaemon.MediaKeys.service
# See live logs via journalctl --user -f -u org.gnome.SettingsDaemon.MediaKeys.service

# Disable the TrackPoint middle button to avoid accidentally closing tabs in browsers. 14 Sep 2026.
# We change button mapping from "1 2 3" (left, middle, right) to "1 0 3" (left, none, right).
# Requires logging out and back in to take effect. https://chatgpt.com/c/6aa80ee7-a6dc-83ec-9c60-30c99f87585b
sudo mkdir -p /etc/X11/xorg.conf.d
sudo tee /etc/X11/xorg.conf.d/90-disable-trackpoint-middle.conf >/dev/null <<'EOF'
Section "InputClass"
    Identifier "Disable TrackPoint middle button"
    MatchProduct "TPPS/2 Elan TrackPoint"
    MatchIsPointer "on"
    Option "ButtonMapping" "1 0 3"
EndSection
EOF

# Customize Foliate line height
mkdir -p ~/.var/app/com.github.johnfactotum.Foliate/config/com.github.johnfactotum.Foliate/
cat > ~/.var/app/com.github.johnfactotum.Foliate/config/com.github.johnfactotum.Foliate/user-stylesheet.css << 'EOF'
body { font-size: 125% !important; }
p { line-height: 1.8 !important; }
EOF

# Configure git. When using monorepos, I'll version sub-directories, rename the .git/ to .git.bak/, then commit the parent. (22 Apr 2026)
echo '.git.bak' >> ~/.config/git/ignore

# Configure rofi
mkdir -p ~/.config/rofi; cat > ~/.config/rofi/config.rasi << 'EOF'
@theme "/usr/share/rofi/themes/Monokai.rasi"
window { height: 80%; }
EOF

# Install fonts
mkdir -p ~/.local/share/fonts
curl -sL https://github.com/ryanoasis/nerd-fonts/releases/latest/download/FiraCode.tar.xz -o ~/.local/share/fonts/FiraCode.tar.xz
tar -xf ~/.local/share/fonts/FiraCode.tar.xz -C ~/.local/share/fonts
# curl -sL https://github.com/subframe7536/maple-font/releases/download/v7.9/MapleMono-Variable.zip -o ~/.local/share/fonts/MapleMono-Variable.zip
# unzip ~/.local/share/fonts/MapleMono-Variable.zip -d ~/.local/share/fonts
curl -sL "https://github.com/githubnext/monaspace/releases/download/v1.400/monaspace-static-v1.400.zip" -o ~/.local/share/fonts/monaspace-static-v1.400.zip
unzip -j -q ~/.local/share/fonts/monaspace-static-v1.400.zip -d ~/.local/share/fonts
curl -sL https://github.com/pensnarik/consolas-font/raw/refs/heads/master/Consolas-Bold-Italic.ttf -o ~/.local/share/fonts/Consolas-Bold-Italic.ttf
curl -sL https://github.com/pensnarik/consolas-font/raw/refs/heads/master/Consolas-Bold.ttf -o ~/.local/share/fonts/Consolas-Bold.ttf
curl -sL https://github.com/pensnarik/consolas-font/raw/refs/heads/master/Consolas-Italic.ttf -o ~/.local/share/fonts/Consolas-Italic.ttf
curl -sL https://github.com/pensnarik/consolas-font/raw/refs/heads/master/Consolas-Regular.ttf -o ~/.local/share/fonts/Consolas-Regular.ttf
fc-cache -fv ~/.local/share/fonts

# Configure llm
llm install --upgrade llm-cmd llm-openrouter llm-gemini llm-anthropic llm-openai-plugin # llm-whisper-api llm-groq-whisper
llm models default gpt-6-luna
ln -s ~/Dropbox/scripts/llm.keys.json ~/.config/io.datasette.llm/keys.json

# Copy Touchegg gestures config. You may need to run Touche before AND after the command. Changing this might require re-login or re-boot. #TODO Figure out how to reload.
ln -s ~/code/scripts/touchegg.conf ~/.config/touchegg/touchegg.conf

# Set up rclone
mkdir -p ~/r2
# API Key: https://dash.cloudflare.com/2c483e1dd66869c9554c6949a2d17d96/r2/api-tokens
# R2 Account Token: Admin Read & Write
rclone config create r2 s3 \
  provider=Cloudflare \
  endpoint=https://2c483e1dd66869c9554c6949a2d17d96.r2.cloudflarestorage.com \
  acl=private \
  access_key_id=$R2_ACCESS_KEY_ID \
  secret_access_key=$R2_SECRET_ACCESS_KEY
# Test: rclone tree r2:
# Sync: rclone sync ~/r2/files r2:files --progress

mkdir -p ~/Documents/straive-demos/
# API Key: Shared by Sreekanth Reddy on Google Chat
rclone config create straive-demos s3 \
  provider=AWS \
  acl=private \
  region=us-east-1 \
  access_key_id=$STRAIVE_DEMO_AWS_ACCESS_KEY_ID \
  secret_access_key=$STRAIVE_DEMO_AWS_SECRET_ACCESS_KEY
# Test: rclone tree straive-demos:
# Sync: rclone sync ~/Documents/straive-demos straive-demos:straive-demos --progress

sudo mkdir -p /mnt/s-anand.net
sudo chown -R sanand:sanand /mnt/s-anand.net
rclone config create s-anand.net
  # type = sftp
  # host = s-anand.net
  # user = sanand
  # port = 2222
  # key_file = ~/.ssh/id_rsa
# Test: rclone mount s-anand.net:~ /mnt/s-anand.net --sftp-key-exchange "diffie-hellman-group-exchange-sha256" --vfs-cache-mode full --vfs-cache-max-age 24h --vfs-cache-max-size 10G --daemon

sudo mkdir -p /mnt/gdrive-straive
sudo chown -R sanand:sanand /mnt/gdrive-straive
rclone config create gdrive-straive
  # type = drive
  # scope = drive
  # client_id = 872568319651-9lppm3ho0b068ddq7n6333qqdu0jn960.apps.googleusercontent.com  # Desktop app: root.node@gmail.com
# Test: rclone mount gdrive-straive: /mnt/gdrive-straive --vfs-cache-mode full --vfs-cache-max-age 24h --vfs-cache-max-size 10G --daemon

# RClone with Hetzner is very slow
sudo mkdir /mnt/hetzner
sudo chown -R sanand:sanand /mnt/hetzner
rclone config create hetzner sftp host u452447.your-storagebox.de user u452447 shell_type unix
# Test: rclone mount hetzner:/ /mnt/hetzner --vfs-cache-mode full --vfs-cache-max-age 24h --vfs-cache-max-size 10G

# Enable Edge CDP (remote debugging): https://chatgpt.com/share/68528565-0d34-800c-b9ec-6dccca01c24c
# For Wayland, add --enable-features=UseOzonePlatform --ozone-platform=wayland
# You can't enable CDP on the default profile, so I created a new one at ~/.config/microsoft-edge-cdp instead of ~/.config/microsoft-edge and synced my account, workspaces, etc.: https://chatgpt.com/c/6a59ac8b-de88-83ee-a050-a38f70e9b219
mkdir -p ~/.config/microsoft-edge-cdp
# Battery: Edge on Linux decodes video on the CPU (no VA-API, even with --enable-features=AcceleratedVideoDecodeLinuxGL,VaapiVideoDecoder; tested 2026-12-17).
# Video costs 45-60% of a core (Netflix DRM included). Tabs and extensions cost ~0; sleeping idle tabs frees memory, not battery.
mkdir -p ~/.local/share/applications
desktop-file-install --dir=$HOME/.local/share/applications /usr/share/applications/microsoft-edge.desktop \
  --set-key=Exec \
  --set-value='/usr/bin/microsoft-edge-stable --user-data-dir="/home/sanand/.config/microsoft-edge-cdp" --remote-debugging-address=127.0.0.1 --remote-debugging-port=9222 %U'
update-desktop-database ~/.local/share/applications   # refresh caches

# If `journalctl --user-unit espanso | tail` reports several `get_active_window reported an error`
# this happens when pressing Win for the Gnome overview. Limit espanso logs and redirect to files:
# https://chatgpt.com/c/6925a81f-a928-8320-9aac-2c4a70daf7bf
mkdir -p ~/.config/systemd/user/espanso.service.d
cat > ~/.config/systemd/user/espanso.service.d/lograte.conf <<'EOF'
[Service]
LogRateLimitIntervalSec=30s
LogRateLimitBurst=5
StandardOutput=append:%h/.cache/espanso/stdout.log
StandardError=append:%h/.cache/espanso/stderr.log
EOF
systemctl --user daemon-reload
systemctl --user restart espanso
```

- To use Cloudflare DNS, run `sudo nano /etc/systemd/resolved.conf` to include these lines:

  ```ini
  # Use Cloudflare DNS with TLS. The #{DOMAIN}.com is required for DNSOverTLS.
  DNS=1.1.1.1#cloudflare-dns.com 1.0.0.1#cloudflare-dns.com
  DNSOverTLS=yes
  # Ensure specific interfaces don't override Cloudflare DNS.
  FallbackDNS=1.1.1.1 1.0.0.1
  Domains=~.
  ```

  Then run:

  ```bash
  sudo systemctl restart systemd-resolved
  sudo resolvectl flush-caches
  ```

  Remove if WiFi hotspots fail to connect.

- Install Gnome extensions via Extension Manager:
  - [Clipboard History](https://extensions.gnome.org/extension/4839/clipboard-history/) - Win+Shift+V
  - [Dash to Panel](https://extensions.gnome.org/extension/1160/dash-to-panel/)
  - [Emoji Copy](https://extensions.gnome.org/extension/6242/emoji-copy/) - Win+.
  - [Tiling Assistant](https://extensions.gnome.org/extension/3733/tiling-assistant/)
  - [Vitals](https://extensions.gnome.org/extension/1460/vitals/) - System monitoring
- Install [AI Usage](../ai-usage/install.sh)

Wayland enables smooth scrolling and touch gestures. (But it has problems with autokey, maybe rofi.) To enable:

```bash
# [Ref](https://askubuntu.com/a/1258280/601330) [Usage](https://help.ubuntu.com/lts/ubuntu-help/touchscreen-gestures.html)
sudo sed -i 's/#WaylandEnable=false/WaylandEnable=true/' /etc/gdm3/custpsom.conf; sudo systemctl restart gdm3
```

Log out, select the user, select the settings icon at the bottom right, select "Ubuntu on Wayland". Then log in.
Test via `echo $XDG_SESSION_TYPE` (wayland|x11)

Notes

- `xrandr --output eDP-1 --brightness 0.5 --gamma 0.9` sets the SOFTWARE brightness and gamma.
- Connecting to the Hyderabad airport wifi failed. I set the Identity > Mac Address to the default and Cloned Address to Random.
- Shortcuts:
  - Fn+L = Low power mode. Fn+M = Medium power mode. Fn+H = High power mode.
  - Fn+S = Screenshot. PrtSc = Screenshot area.
  - Fn+4 = Sleep mode.
- Nautilus shortcuts:
  - Ctrl+L = Focus address bar
  - Ctrl+H = Show hidden files
  - Ctrl+T = New tab
- To block sites (e.g. msn.com), add `127.0.0.1 msn.com` to `/etc/hosts` and flush DNS via `nmcli general reload`
- Audio setting: Pulse/ALSA is available, PipeWire is missing.

## Prison

When using Google Chrome CEP to access work accounts, I prefer to block all non Google sites to ensure I use Edge for browsing. This blocks all URLs except Google domains:

```bash
sudo mkdir -p /etc/opt/chrome/policies/managed && echo '{
  "URLAllowlist": [
    "google.com",
    "https://google.com",
    "*.google.com",
    "*.googleusercontent.com",
    "*.gstatic.com",
    "*.googleapis.com",
    "*.ggpht.com",
    "secure-web.cisco.com",
    "safe-unsubscribe.cisco.com",
    "tools.s-anand.net",
    "euangoddard.github.io",
    "javascript:*",
    "chrome://*"
  ]
}' | sudo tee /etc/opt/chrome/policies/managed/lockdown.json > /dev/null
```

## Deprecations

MISE deprecations:

```bash
mise use -g github:iffse/pay-respects  # pay-respects - thefuck alternative. I rarely used it; Fish/Cygwin integration also caused command-not-found recursion.
mise use -g clickhouse  # Prefer DuckDB
mise use -g fastfetch   # Prefer one-time use: mise x fastfetch -- fastfetch
mise use -g oxipng      # Prefer webp / squoosh
mise use -g github:Canop/broot      # broot - File browser with fuzzy search. Doesn't work: No binary in release
mise use -g github:milisp/codexia   # codexia - Codex / Claude log viewer. Desktop app. Run via `codexia.AppImage`. Feels complex and heavy. Switched to agentsview
mise use -g github:rtk-ai/rtk       # rtk - CLI tool proxy that reduces token consumption. It doesn't save enough and agents are getting better.
mise use -g yazi                    # yazi - Terminal file manager. Keybindings are non-intuitive. Switching to spf
mise use -g usql  # Prefer DuckDB
```

Other deprecations:

- Tauon Music Box: `flatpak install -y com.github.taiko2k.tauonmb; sudo flatpak override com.github.taiko2k.tauonmb --filesystem=/home/sanand/Music --filesystem=/home/sanand/code/quizzes`. It stops songs mid-way and doesn't play automatically when launched (glitchy). Switched back to VLC.
- [Atuin](https://docs.atuin.sh/guide/installation/): `curl --proto '=https' --tlsv1.2 -LsSf https://setup.atuin.sh | sh`. It interferes with VS Code's terminal sticky scroll, and not _that_ useful.
- Guake. `sudo apt install guake`. VS Code terminal was good enough and I wasn't using it.
- Peek instead of ScreenToGIF: `sudo apt install peek`. It lags and partially hangs every time. Gnome's screen recorder works fine to create videos.
- wireguard (VPN): `sudo apt install -y wireguard-tools`. Don't really use a VPN.
- ngrok: `sudo snap install ngrok`. Use `npx -y ngrok` instead.
- autokey: `sudo apt install autokey-gtk` and set up with phrases. Autohotkey alternative. But there's no [Wayland support](https://github.com/autokey/autokey/issues/87). I use espanso instead whose configuration can be git committed
- Audacity: `flatpak install -y flathub org.audacityteam.Audacity`. But I prefer ffmpeg
- Meld (visual diff & merge): `flatpak install -y flathub org.gnome.meld`. But I prefer VS Code
- micro: `cd ~/.local/bin; curl https://getmic.ro | bash`. I use [fresh](https://github.com/sinelaw/fresh) which has a menubar and mouse support
- OBS: `flatpak install -y flathub com.obsproject.Studio` - I use ffmpeg
- [Pinta](https://www.pinta-project.com/). I use online editors instead.
- [Warp](https://www.warp.dev/) by downloading and `sudo dpkg -i ...`. But I don't use it
- [Windsurf](https://windsurf.com/editor/download-linux). I use Codex, Claude Code, or GitHub Copilot instead.
- ttyd: `sudo snap install ttyd --classic` to expose terminal on the web. I switched to the standalone binary.
- supabase: [Download](https://github.com/supabase/cli/releases) and `sudo dpkg -i ...`. But I don't use it
- Beekeeper Studio instead of SQLiteStudio: Installed via app store
- Install Cursor: https://dev.to/mhbaando/how-to-install-cursor-the-ai-editor-on-linux-41dm (also https://gist.github.com/evgenyneu/5c5c37ca68886bf1bea38026f60603b6)
  - [Copy VS Code profile](https://github.com/getcursor/cursor/issues/876#issuecomment-2099147066)
  - In Preferences > Open Keyboard Shortcuts, change "Add Cursor Above" to Ctrl+Alt+UpArrow and "Add Cursor Below" to Ctrl+Alt+DownArrow
  - To update cursor, [download](https://www.cursor.com/downloads), shut down cursor, replace image at `/opt/cursor.appimage`, and restart cursor
- Migrated to `mise`:
  - aws: `sudo snap install --classic aws-cli`
  - caddy: `sudo apt install caddy`
  - [cloudflared](https://developers.cloudflare.com/cloudflare-one/connections/connect-networks/do-more-with-tunnels/local-management/create-local-tunnel/):
    ```bash
    sudo mkdir -p --mode=0755 /usr/share/keyrings
    curl -fsSL https://pkg.cloudflare.com/cloudflare-main.gpg | sudo tee /usr/share/keyrings/cloudflare-main.gpg >/dev/null
    echo "deb [signed-by=/usr/share/keyrings/cloudflare-main.gpg] https://pkg.cloudflare.com/cloudflared any main" | sudo tee /etc/apt/sources.list.d/cloudflared.list
    sudo apt-get update && sudo apt-get install cloudflared
    ```
  - csvq: `curl -L https://github.com/mithrandie/csvq/releases/download/v1.18.1/csvq-v1.18.1-linux-amd64.tar.gz | tar xzO csvq-v1.18.1-linux-amd64/csvq > ~/.local/bin/csvq && chmod +x ~/.local/bin/csvq`
  - duckdb: `curl https://install.duckdb.org | sh` (re-run to upgrade)
  - f2: [Download](https://github.com/ayoisaiah/f2/releases) and `sudo dpkg -i ...`
  - fd: `sudo apt install fd-find && sudo ln -s /usr/bin/fdfind /usr/local/bin/fd`
  - fnm: `curl -fsSL https://fnm.vercel.app/install | bash; fnm install 24`
  - fzf: `mkdir -p ~/.local/bin && curl -L https://github.com/junegunn/fzf/releases/download/v0.60.3/fzf-0.60.3-linux_amd64.tar.gz | tar xz  -C ~/.local/bin/`.
  - gcloud: `curl https://sdk.cloud.google.com | bash`
  - gh cli:
    - `curl -fsSL https://cli.github.com/packages/githubcli-archive-keyring.gpg | sudo dd of=/usr/share/keyrings/githubcli-archive-keyring.gpg`
    - `echo "deb [arch=$(dpkg --print-architecture) signed-by=/usr/share/keyrings/githubcli-archive-keyring.gpg] https://cli.github.com/packages stable main" | sudo tee /etc/apt/sources.list.d/github-cli.list > /dev/null`
    - `sudo apt install gh`
  - glab cli: `curl -LO https://gitlab.com/gitlab-org/cli/-/releases/v1.55.0/downloads/glab_1.55.0_linux_amd64.deb; sudo apt install ./glab_1.55.0_linux_amd64.deb`
  - jq: `sudo apt install jq`
  - lazygit: Download from [releases](https://github.com/jesseduffield/lazygit/releases) and unzip into `~/.local/bin/lazygit`.
  - opentofu: `sudo snap install --classic opentofu` - Terraform alternative
  - pandoc: [Download](https://github.com/jgm/pandoc/releases) and `sudo dpkg -i ...`
  - rclone: `curl https://rclone.org/install.sh | sudo bash`
  - ripgrep: [Download](https://github.com/BurntSushi/ripgrep/releases) and `sudo dpkg -i ...`
  - starship: `curl -sS https://starship.rs/install.sh | sh`. [Fast prompts](https://starship.rs/)
  - xh (curl alternative):
    - `curl -LO https://github.com/ducaale/xh/releases/download/v0.24.1/xh_0.24.1_amd64.deb`
    - `sudo apt install ./xh_0.24.1_amd64.deb`
  - [zoxide](https://github.com/ajeetdsouza/zoxide) smart cd (`z`): `curl -sSfL https://raw.githubusercontent.com/ajeetdsouza/zoxide/main/install.sh | sh`
    - More modern than autojump, fasd, etc.

Notes:

- Use `fish_trace=1 fish` to debug fish startup or fish scripts.
- If SSH reports missing mise, mcfly or direnv, ensure setup.fish adds ~/.local/bin to PATH before mise activation. Do not reinstall the tools if already installed. Test with `env PATH=/usr/bin:/bin fish -lic "command -v mise mcfly direnv"`.

## Keyboard shortcuts

Desktop

- Ctrl + Alt + Left/Right Arrow: Switch desktops
- Ctrl + Alt + Shift + Left/Right Arrow: Move app across desktops

## Configuration

24 Oct 2025: via [`mise x fastfetch -- fastfetch -c all.jsonc`](https://github.com/fastfetch-cli/fastfetch/)

- OS: Ubuntu 24.04.2 LTS (Noble Numbat) x86_64
- Host: 21KWS69E00 (ThinkPad P1 Gen 7)
- BIOS (UEFI): N48ET28W (1.15 ) (1.15)
- Bootmgr: Ubuntu - shimx64.efi
- Board: 21KWS69E00
- Chassis: Notebook
- Kernel: Linux 6.14.0-33-generic
- Init System: systemd 255.4-1ubuntu8.10
- Uptime: 2 days, 14 hours, 8 mins
- Loadavg: 0.72, 0.83, 0.76
- Processes: 503
- Packages: 2061 (dpkg), 15 (flatpak), 25 (snap)
- Shell: fish 3.7.0
- Editor: micro 2.0.14
- Display (CSW163F): 1920x1200 in 16", 60 Hz [Built-in]
- Brightness (CSW163F): 21% [Built-in]
- Monitor (CSW163F): 1920x1200 px @ 60.001 Hz - 344x215 mm (15.97 inches, 141.77 ppi)
- LM: gdm-autologin 46.2 (X11)
- DE: GNOME 46.0
- WM: Mutter (X11)
- WM Theme: Yaru-red-dark
- Theme: Yaru-red-dark [GTK2/3/4]
- Icons: Yaru-red [GTK2/3/4]
- Font: Ubuntu Sans (11pt) [GTK2/3/4]
- Cursor: Adwaita (24px)
- Wallpaper: adwaita-timed.xml
- Terminal: code 1.105.1
- Terminal Size: 182 columns x 23 rows
- CPU: Intel(R) Core(TM) Ultra 9 185H (12+8+2) @ 5.10 GHz - 47.0°C
- CPU Cache (L1): 10x32.00 KiB (D), 16x64.00 KiB (I), 6x48.00 KiB (D)
- CPU Cache (L2): 9x2.00 MiB (U)
- CPU Cache (L3): 24.00 MiB (U)
- CPU Usage: 27%
- GPU 1: NVIDIA RTX 2000 Ada Generation Laptop GPU (3072) @ 3.10 GHz - 39.0°C (10.06 MiB / 7.75 GiB, 0%) [Discrete]
- GPU 2: Intel Arc Graphics (128) @ 2.35 GHz [Integrated]
- Memory: 10.78 GiB / 62.24 GiB (17%)
- Swap (/swap.img): 0 B / 8.00 GiB (0%)
- Disk (/): 399.95 GiB / 936.79 GiB (43%) - ext4
- Battery (5B11M37552): 82% [Discharging]
- Public IP: 58.182.162.67 (Singapore, SG)
- Local IP (wlp9s0f0): 192.168.0.251/24 (5c:b4:7e:ad:ae:94) [1500] <UP,BROADCAST,RUNNING,MULTICAST,LOWER_UP>
- DNS: 192.168.0.1
- Wifi: Basalt - 5 GHz - WPA2 (60%)
- Date & Time: 2025-10-24 23:13:59
- Locale: en_US.UTF-8
- Vulkan: 1.3.289 - Intel open-source Mesa driver [Mesa 24.2.8-1ubuntu1~24.04.1]
- OpenGL: 4.6.0 NVIDIA 550.163.01
- Users: sanand@login screen - login time 2025-10-22 09:06:06
- Bluetooth Radio (graphene): Bluetooth 5.4 (Intel)
- Sound: Meteor Lake-P HD Audio Controller Speaker + Headphones (75%)
- Camera 1: Integrated Camera: Integrated C - sRGB (1920x1080 px)
- Camera 2: Integrated Camera: Integrated I - sRGB (640x360 px)
- Mouse 1: TPPS/2 Elan TrackPoint
- Mouse 2: SNSL002D:00 2C2F:002D Mouse
- Mouse 3: SNSL002D:00 2C2F:002D Touchpad
- Keyboard: AT Translated Set 2 keyboard
- Network IO (wlp9s0f0): 828 B/s (IN) - 270 B/s (OUT)
- Disk IO (KBG6AZNV1T02 LA KIOXIA): 7.34 MiB/s (R) - 8.00 KiB/s (W)
- Physical Disk (KBG6AZNV1T02 LA KIOXIA): 953.87 GiB [SSD, Fixed] - 33.9°C
- TPM: 2.0
- Version: fastfetch 2.54.0 (x86_64)

## Notes

### 28 Aug 2026

<!-- https://chatgpt.com/c/6a9098a0-a878-83ec-87c2-9b0d884110ca -->

My disk is failing. Perhaps because of repeated crashes (NVIDIA bugs and other issues.)
Regularly run `sudo nvme smart-log /dev/nvme0 | ug -E 'media_errors|num_err_log_entries'`.
Right now, it's 85. If it increases, the failure is progressing!

- 28 Aug 2026. 85. Baseline.
- 06 Sep 2026. 86. After a crash on 04 Sep 2026.
- 09 Sep 2026. 87. After a crash on 09 Sep 2026 when I removed the monitor HDMI + mouse.

### 29 May 2026

Undo change made on 13 Feb 2026 and set `GRUB_DEFAULT=0` based on advice from [`/home/sanand/code/infra/docker-nvidia-issue`](https://github.com/sanand0/infra/tree/main/docker-nvidia-issue)

- Using `GRUB_DEFAULT="Advanced options for Ubuntu>Ubuntu, with Linux 6.14.0-37-generic"` caused Ubuntu to boot Linux `6.14.0-37-generic`.
- But a recent package upgrade installed NVIDIA kernel module only for `6.17.0-29-generic`.
- I forgot why I set the `GRUB_DEFAULT` to a specific kernel version. Some NVIDIA driver issue, I think. Now, it seems fine, so I'm reverting to the default `GRUB_DEFAULT=0` which boots the latest kernel.

**Lesson**: Wait a bit before upgrades.

### 13 Feb 2026

```bash
sudo nano /etc/default/grub

# GRUB_DEFAULT=0
GRUB_DEFAULT="Advanced options for Ubuntu>Ubuntu, with Linux 6.14.0-37-generic"
```
