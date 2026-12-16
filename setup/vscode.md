# VS Code

## Extensions

`code --list-extensions` lists extensions

- AI code editors
  - anthropic.claude-code
  - github.copilot
  - github.copilot-chat
  - openai.chatgpt
  - rooveterinaryinc.roo-cline
- Formatters & linters
  - charliermarsh.ruff
  - dbaeumer.vscode-eslint
  - esbenp.prettier-vscode
- File formats
  - harrydowning.yaml-embedded-languages
  - janisdd.vscode-edit-csv
  - mechatroner.rainbow-csv
  - qwtel.sqlite-viewer
  - redhat.vscode-yaml
  - foam.foam-vscode
  - marp-team.marp-vscode
- Editor formatting
  - fabiospampinato.vscode-highlight
  - stkb.rewrap
  - streetsidesoftware.code-spell-checker
  - tobermory.es6-string-html
  - yo1dog.cursor-align
- Remote coding
  - github.codespaces
  - gitpod.gitpod-desktop
  - vsls-contrib.gitdoc
- Microsoft packs
  - ms-python.debugpy
  - ms-python.python
  - ms-python.vscode-pylance
  - ms-python.vscode-python-envs
  - ms-toolsai.jupyter-keymap
  - ms-vscode-remote.remote-containers
  - ms-vscode-remote.remote-ssh
  - ms-vscode-remote.remote-ssh-edit
  - ms-vscode-remote.remote-wsl
  - ms-vscode.remote-explorer
  - ms-vscode.sublime-keybindings
  - ms-vscode.vscode-speech
  - ms-azuretools.vscode-containers
  - ms-azuretools.vscode-docker

## Battery

- If VS Code is high in `flight`'s busiest list when idle, check for a runaway file watcher: run `code --status`, then restart with `code --log trace` and look in `~/.config/Code/logs/*/window1/fileWatcher.log` for a recursive watch on `/home/sanand`. On 2026-12-17 the cause was `~/dprint.jsonc`: the dprint extension watched all of `~` (100% CPU, ~4 W). Fix: `~/.config/dprint/dprint.jsonc` plus `"dprint.useGlobalConfig": true`.
- Don't leave VS Code running with `--log trace`: it costs ~1 core.
- Copilot Chat costs ~140 extra CPU-seconds each time VS Code starts (204 vs 61 CPU-s in the first 150 s, measured 2026-12-17). It's ~0 when idle. `flight` toggles it live through `chat.disableAIFeatures`. Turning it off makes VS Code restart the extension host by itself (~1 s, 7 CPU-s; terminals keep running). Turning it on activates it in place.
- `flight` sets `git.autofetchPeriod` to 30m or back to 3m (the default), live. With 9 repos open, the default fetch every 3m wakes Wi-Fi often.
- `files.watcherExclude` (user and workspace) skips generated folders, caches, media and data dumps. Measured 2026-12-17: it doesn't reduce inotify watches, and VS Code handled 3,000 file events for ~1 ms each whether excluded or not. So it isn't a battery lever, but `search.exclude` keeps generated `blog/content` out of search results.
