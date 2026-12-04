#!/usr/bin/env bash
# Hourly Graphene -> Plutonium sync; update changed files, never delete.
set -Eeuo pipefail
umask 077
export LC_ALL=C

# Archive Graphene's agent data under C:\graphene\, separate from live agent state.
GRAPHENE_DIRS=(
  .codex/sessions
  .codex/archived_sessions
  .codex/memories
  .claude/projects
  .claude/todos
  .copilot/session-state
)
GRAPHENE_FILES=(
  .codex/history.jsonl
  .codex/config.toml
  .claude/history.jsonl
  .claude/settings.json
  .claude/CLAUDE.md
)
# The Copilot session-store.db gets a consistent SQLite snapshot.

# Mirror these home-relative paths as-is into C:\ on Plutonium.
SYNC_DIRS=(
  r2
  Music
  code/tds-network-games/.private
  code/exam/dumps
)
# Explicitly web-browsable paths: Cygwin rsync otherwise creates 0600 files
# with ACLs that deny Tailscale's LocalSystem service read access.
WEB_SYNC_DIRS=(
  code/exam/.private
)
SYNC_FILES=(
  code/exam/.env
  code/exam/.dev.vars
  code/tds-network-games/.dev.vars
  code/scripts/.env
)

# Re-creatable Linux dependencies and tool caches. Match directory names at
# any depth in both the preflight validator and every rsync transfer.
SKIP_DIRS=(
  '.venv*'
  venv
  node_modules
  __pycache__
  .pytest_cache
  .ruff_cache
  .mypy_cache
  .wrangler
  .cloudflare
  .rsync-partial
)

# Consider pushes since 04265a4, the last sync-script commit before repo sync.
REPO_PUSH_SINCE=1796028847

cache="$HOME/.cache/sanand-scripts/sync-plutonium"
mkdir -p "$cache"
exec 9>"$cache/run.lock"
if ! flock -n 9; then
  printf '🟠 %s SKIP reason=already-running\n' "$(date -Is)" | tee -a "$cache/run.log"
  exit 0
fi

mode=apply
dry_run=()
case "${1:-}" in
  "") ;;
  --dry-run) mode=dry-run; dry_run=(--dry-run) ;;
  *) printf 'Usage: %s [--dry-run]\n' "$0" >&2; exit 2 ;;
esac

started=$(date +%s)
status=ok
error=
source_files=0
transferred_files=0
transferred_bytes=0
sent_bytes=0
received_bytes=0

log() {
  local marker=$1 message=$2
  message=${message//$'\r'/ }
  message=${message//$'\n'/ }
  printf '%s%s %s\n' "${marker:+$marker }" "$(date -Is)" "$message" | tee -a "$cache/run.log"
}

fail() {
  error=$2
  exit "$1"
}

human() {
  numfmt --to=iec --suffix=B "$1"
}

work=$(mktemp -d "${XDG_RUNTIME_DIR:-/tmp}/sync-plutonium.XXXXXXXX")
finish() {
  local rc=$1 marker='🟢' label=transferred
  trap - EXIT
  if (( rc != 0 )); then
    log '🔴' "ERROR ${error:-exit=$rc}"
    marker=
    status=failed
  elif [[ "$status" == skipped ]]; then
    marker='🟠'
  fi
  [[ "$mode" == dry-run ]] && label=would_transfer
  log "$marker" "END status=$status mode=$mode elapsed=$(($(date +%s)-started))s source_files=$source_files ${label}_files=$transferred_files ${label}_data=$(human "$transferred_bytes") sent=$(human "$sent_bytes") received=$(human "$received_bytes")"
  rm -rf -- "$work"
}
trap 'finish $?' EXIT
trap 'error="line=$LINENO exit=$? command=$BASH_COMMAND"' ERR

log '🟢' "START mode=$mode targets=C:/Documents/,C:/graphene/,C:/code/,C:/r2/ policy=update-no-delete"

network_metering() {
  local dev kind connection metered state=unknown
  while IFS=: read -r dev kind connection; do
    [[ "$connection" == connected* && ( "$kind" == wifi || "$kind" == ethernet ) ]] || continue
    metered="$(nmcli -g GENERAL.METERED device show "$dev" 2>/dev/null)" || continue
    case "$metered" in
      yes*) state=metered; break ;;
      no*) state=unmetered ;;
    esac
  done < <(nmcli -t -f DEVICE,TYPE,STATE device status)
  printf '%s\n' "$state"
}

# The hourly timer can fire as Graphene wakes, before Wi-Fi reconnects.
if [[ "${SYNC_DOCUMENTS_ALLOW_METERED:-0}" != 1 ]]; then
  if ! command -v nmcli >/dev/null; then
    log '🟠' "SKIP reason=nmcli-unavailable (override: SYNC_DOCUMENTS_ALLOW_METERED=1)"
    status=skipped; exit 0
  fi
  metering="$(network_metering)"
  if [[ "$metering" == unknown ]]; then
    log '🟠' "WAIT reason=network-metering-unknown timeout=30s"
    for (( attempt=0; attempt<6; attempt++ )); do
      sleep 5
      metering="$(network_metering)"
      [[ "$metering" != unknown ]] && break
    done
  fi
  if [[ "$metering" != unmetered ]]; then
    log '🟠' "SKIP reason=${metering}-network (override: SYNC_DOCUMENTS_ALLOW_METERED=1)"
    status=skipped; exit 0
  fi
fi

# All listed sources must exist; avoid silently incomplete backups.
validate_sources=("$HOME/Documents")
for relative in "${GRAPHENE_DIRS[@]}" "${SYNC_DIRS[@]}" "${WEB_SYNC_DIRS[@]}"; do
  if [[ ! -d "$HOME/$relative" ]]; then
    fail 2 "missing-directory=~/$relative"
  fi
  validate_sources+=("$HOME/$relative")
done
for relative in "${GRAPHENE_FILES[@]}" "${SYNC_FILES[@]}"; do
  if [[ ! -f "$HOME/$relative" ]]; then
    fail 2 "missing-file=~/$relative"
  fi
  validate_sources+=("$HOME/$relative")
done
if [[ ! -f "$HOME/.copilot/session-store.db" ]]; then
  fail 2 'missing-file=~/.copilot/session-store.db'
fi

# Preserve Documents filenames containing ':' with Windows-safe '%3A' names.
# Other invalid names, case collisions and unsafe symlinks still fail the sync.
if ! python3 - "$work" "${SKIP_DIRS[@]}" -- "${validate_sources[@]}" >"$work/check.log" 2>&1 <<'PY_VALIDATE'
import fnmatch, os, re, sys
from collections import Counter
from pathlib import Path

work = Path(sys.argv[1])
split = sys.argv.index("--")
skip_dirs = sys.argv[2:split]
roots = [Path(arg).resolve() for arg in sys.argv[split + 1:]]
documents = roots[0]
renames = []
for root in roots:
    if root.is_file():
        if any(c in root.name for c in '<>:"\\|?*'):
            sys.exit(f"Unsafe Windows filename: {root}")
        continue
    for base, dirs, files in os.walk(root, followlinks=False):
        dirs[:] = [d for d in dirs
                   if not any(fnmatch.fnmatchcase(d, pattern) for pattern in skip_dirs)]
        names = dirs + files
        folded = Counter(n.casefold() for n in names)
        for name in names:
            path = Path(base, name)
            stem = name.rstrip(" .").split(".")[0].upper()
            reserved = stem in {"CON", "PRN", "AUX", "NUL"} or bool(re.fullmatch(r"(COM|LPT)[1-9]", stem))
            forbidden = any(c in name for c in '<>:"\\|?*')
            trailing = name.endswith((" ", "."))
            collision = folded[name.casefold()] > 1
            if (forbidden or trailing or reserved or collision):
                # Only rename ordinary Documents files with colons, not directories.
                safe = name.replace(":", "%3A")
                if (root == documents and name in files and ":" in name
                    and not any(c in name for c in '<>"\\|?*')
                    and not trailing and not reserved and not collision
                    and "\n" not in name and "\r" not in name
                    and safe.casefold() not in folded):
                    rel = path.relative_to(documents)
                    renames.append((rel, rel.with_name(safe), path))
                else:
                    sys.exit(f"Unsafe Windows name or case collision: {path}")
            if path.is_symlink():
                target = path.resolve(strict=True)
                if not target.is_relative_to(root) or not target.is_file():
                    sys.exit(f"Unsafe symlink target: {path} -> {target}")

exclude = work / "documents-excludes"
rename_log = work / "documents-renames.tsv"
with exclude.open("w") as exclusions, rename_log.open("w") as log:
    for rel, safe_rel, source in renames:
        # rsync exclude-from patterns are rooted at the Documents transfer root.
        pattern = "/" + str(rel).replace("[", r"\[").replace("]", r"\]")
        exclusions.write(pattern + "\n")
        target = work / "windows-renamed" / "Documents" / safe_rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.symlink_to(source)
        log.write(f"{rel}\t{safe_rel}\n")
PY_VALIDATE
then
  fail 2 "NTFS-compatibility $(head -c 500 "$work/check.log")"
fi
while IFS=$'\t' read -r src dst; do
  log '🟠' "NTFS-safe-name from=~/Documents/$src to=C:/Documents/$dst"
done <"$work/documents-renames.tsv"

if ! ssh-keyscan -4 -T 8 -t ed25519 plutonium >"$work/known_hosts" 2>"$work/ssh.err"; then
  fail 3 "SSH host=plutonium reason=key-scan-failed detail=$(head -c 250 "$work/ssh.err")"
fi
fingerprint="$(ssh-keygen -lf "$work/known_hosts" | awk 'NR==1 {print $2}')"
if [[ "$fingerprint" != 'SHA256:cgUJptFBdGsAIuWotxjZk8Y1bZtD+ZjfLdvGqQIrv3Q' ]]; then
  fail 3 "SSH host=plutonium reason=host-key-mismatch got=$fingerprint"
fi
ssh_cmd="ssh -F /dev/null -i $HOME/Dropbox/scripts/.ssh/id_rsa -o IdentitiesOnly=yes -o BatchMode=yes -o StrictHostKeyChecking=yes -o UserKnownHostsFile=$work/known_hosts -o ConnectTimeout=15 -o ServerAliveInterval=30 -o ServerAliveCountMax=3"

stat_value() {
  awk -F ': ' -v label="$1" '$1 == label {
    split($2, fields, /[[:space:]]+/)
    gsub(/,/, "", fields[1])
    print fields[1]
    seen=1
    exit
  } END {if (!seen) print 0}' "$2"
}
details() {
  local text
  text="$(grep -im 4 -E 'rsync:|ssh:|permission denied|failed|error|no such file|connection|invalid|vanished' "$work/rsync.log" || true)"
  [[ -n "$text" ]] || text="$(tail -n 4 "$work/rsync.log")"
  printf '%.500s' "$text"
}

# Apply the same directory exclusions in rsync and the preflight scanner.
exclude_args=()
for dir in "${SKIP_DIRS[@]}"; do
  exclude_args+=(--exclude="$dir/")
done

# Run one group at a time, preserving existing no-delete and logging behavior.
run_sync() {
  local label="$1" code
  shift
  if rsync -rlt --copy-links --partial-dir=.rsync-partial \
       --no-perms --no-owner --no-group --omit-dir-times \
       "${exclude_args[@]}" --timeout=300 --stats \
       --rsync-path='C:/cygwin/bin/rsync.exe' -e "$ssh_cmd" \
       "${dry_run[@]}" "$@" >"$work/rsync.log" 2>&1; then
    :
  else
    code=$?
    fail "$code" "group=$label rsync_exit=$code detail=$(details)"
  fi
  source_files=$((source_files + $(stat_value 'Number of files' "$work/rsync.log")))
  transferred_files=$((transferred_files + $(stat_value 'Number of regular files transferred' "$work/rsync.log")))
  transferred_bytes=$((transferred_bytes + $(stat_value 'Total transferred file size' "$work/rsync.log")))
  sent_bytes=$((sent_bytes + $(stat_value 'Total bytes sent' "$work/rsync.log")))
  received_bytes=$((received_bytes + $(stat_value 'Total bytes received' "$work/rsync.log")))
  log '🟢' "SYNC group=$label status=ok"
}

# Keep the original Documents mirror unchanged.
run_sync documents --exclude-from="$work/documents-excludes" \
  "$HOME/Documents/" "Anand@plutonium:/cygdrive/c/Documents/"
if [[ -s "$work/documents-renames.tsv" ]]; then
  run_sync documents-renamed --relative \
    "$work/windows-renamed/./Documents/" "Anand@plutonium:/cygdrive/c/"
fi

# Stage only links under a temporary 'graphene/' directory so rsync --relative
# creates C:\graphene\ on its own. Do not touch Plutonium's live agent directories.
mkdir -p "$work/graphene"
for relative in "${GRAPHENE_DIRS[@]}" "${GRAPHENE_FILES[@]}"; do
  mkdir -p "$work/graphene/$(dirname "$relative")"
  ln -s "$HOME/$relative" "$work/graphene/$relative"
done

# Copy the Copilot SQLite database through its backup API, not as a live DB/WAL.
mkdir -p "$work/graphene/.copilot"
if ! python3 - "$HOME/.copilot/session-store.db" "$work/graphene/.copilot/session-store.db" \
  >"$work/sqlite.log" 2>&1 <<'PY_SQLITE'
import sqlite3, sys
from pathlib import Path

source, destination = map(Path, sys.argv[1:])
with sqlite3.connect(source.as_uri() + "?mode=ro", uri=True, timeout=30) as src:
    with sqlite3.connect(destination) as dst:
        src.backup(dst)
PY_SQLITE
then
  fail 2 "Copilot SQLite snapshot failed: $(head -c 500 "$work/sqlite.log")"
fi

# The staged path includes 'graphene/' and all source subpaths.
run_sync graphene --relative \
  "$work/./graphene/" "Anand@plutonium:/cygdrive/c/"

# Preserve home-relative destination paths for both dirs and individual files.
sync_paths=()
for relative in "${SYNC_DIRS[@]}"; do
  sync_paths+=("$HOME/./$relative/")
done
for relative in "${SYNC_FILES[@]}"; do
  sync_paths+=("$HOME/./$relative")
done
run_sync paths --relative "${sync_paths[@]}" "Anand@plutonium:/cygdrive/c/"

# Grant only group read/traversal on new web-browsable copies, not secrets.
web_paths=()
for relative in "${WEB_SYNC_DIRS[@]}"; do
  web_paths+=("$HOME/./$relative/")
done
run_sync web-paths --relative --chmod=g+rX "${web_paths[@]}" "Anand@plutonium:/cygdrive/c/"

# Reflogs distinguish successful local pushes from commits and fetches.
repo_pulls() {
  local dotgit repo ref commit remote url push upstream create
  local -a pushes
  : >"$work/pulls"
  while IFS= read -r -d '' dotgit; do
    repo=${dotgit%/.git}
    git rev-parse --resolve-git-dir "$dotgit" >/dev/null 2>&1 || continue
    git -C "$repo" reflog show --remotes --since="@$REPO_PUSH_SINCE" \
      --date=unix --format='%gD %H %gs' >"$work/reflog" 2>"$work/git.err" ||
      fail "$?" "group=git repo=${repo#"$HOME/code/"} reflog detail=$(head -c 500 "$work/git.err")"
    mapfile -t pushes < <(awk '/ update by push$/ {
      sub(/@\{[0-9]+\}$/, "", $1)
      if ($1 !~ /\/HEAD$/ && !seen[$1]++) print $1, $2
    }' "$work/reflog")
    (( ${#pushes[@]} )) || continue
    upstream=$(git -C "$repo" rev-parse --symbolic-full-name '@{upstream}' 2>/dev/null) || upstream=
    for push in "${pushes[@]}"; do
      read -r ref commit <<<"$push"
      remote=${ref#refs/remotes/}
      remote=${remote%%/*}
      url=$(git -C "$repo" remote get-url --push "$remote" 2>"$work/git.err") ||
        fail "$?" "group=git repo=${repo#"$HOME/code/"} remote=$remote detail=$(head -c 500 "$work/git.err")"
      create=no
      if [[ "$ref" == "$upstream" ]] || (( ${#pushes[@]} == 1 )); then
        create=yes
      fi
      printf 'pull_repo %q %q %q %q %q %q\n' "${repo#"$HOME/code/"}" "$ref" "$commit" "$url" "$mode" "$create" >>"$work/pulls"
    done
  done <"$work/repos"
}

find_excludes=()
for dir in "${SKIP_DIRS[@]}"; do
  find_excludes+=(-name "$dir" -prune -o)
done
find "$HOME/code" "${find_excludes[@]}" \
  \( -name .git -prune -print0 \) -o \
  \( -type d \( -name '.*' -o ! -readable -o ! -executable \) -prune \) >"$work/repos" 2>"$work/git.err" ||
  fail "$?" "group=git discovery detail=$(head -c 500 "$work/git.err")"

cat >"$work/pull.sh" <<'PULL_REPOS'
set -Eeuo pipefail
export LC_ALL=C GIT_TERMINAL_PROMPT=0 GIT_OPTIONAL_LOCKS=0
export GIT_SSH_COMMAND='ssh -o BatchMode=yes -o ConnectTimeout=15'

repo_url() {
  case "$1" in
    git@github.com:*|ssh://git@github.com/*|https://github.com/*)
      local path=${1#git@github.com:}
      path=${path#ssh://git@github.com/}
      path=${path#https://github.com/}
      path=${path%/}
      printf 'github.com/%s' "${path%.git}"
      ;;
    *) printf '%s' "$1" ;;
  esac
}

# Build a complete checkout beside its final path, then install it without
# replacing any directory that appeared while Git was running.
create_checkout() (
  local repo=$1 ref=$2 commit=$3 url=$4 mode=$5
  local remote=${ref#refs/remotes/} name parent stage output adopt=no
  name=${remote#*/}
  remote=${remote%%/*}
  if [[ -d "$repo" ]]; then
    adopt=yes
  fi
  if [[ "$mode" == dry-run ]]; then
    if [[ "$adopt" == yes ]]; then
      printf 'WOULD_CHECK_EXISTING repo=%s upstream=%s commit=%.12s\n' "$repo" "${ref#refs/remotes/}" "$commit"
    else
      printf 'WOULD_CLONE repo=%s upstream=%s commit=%.12s\n' "$repo" "${ref#refs/remotes/}" "$commit"
    fi
    return 0
  fi
  parent=$(dirname -- "$repo")
  mkdir -p -- "$parent"
  stage=$(mktemp -d -- "$parent/.sync-plutonium.XXXXXXXX")
  trap 'rm -rf -- "$stage"' EXIT
  if ! output=$(cd -- "$stage" && git clone --quiet --no-checkout --single-branch --no-tags \
      --origin "$remote" --branch "$name" -- "$url" . 2>&1); then
    printf 'repo=%s clone failed: %s\n' "$repo" "$output" >&2
    exit 1
  fi
  if ! (cd -- "$stage" && git merge-base --is-ancestor "$commit" "$ref") 2>/dev/null; then
    printf 'repo=%s pushed commit %.12s is no longer on the upstream branch\n' "$repo" "$commit" >&2
    exit 1
  fi
  if ! output=$(cd -- "$stage" && git switch --quiet --force-create "$name" "$commit" 2>&1 &&
      git branch --set-upstream-to="$ref" -- "$name" 2>&1); then
    printf 'repo=%s checkout failed: %s\n' "$repo" "$output" >&2
    exit 1
  fi
  if [[ "$adopt" == yes ]]; then
    # Clear the index stat cache so Git compares against the existing files.
    (cd -- "$stage" && git read-tree --empty && git read-tree "$commit")
    output=$(cd -- "$repo" && git --git-dir="../${stage##*/}/.git" --work-tree=. \
      status --porcelain --untracked-files=normal --ignore-submodules=none)
    if [[ -n "$output" ]]; then
      printf 'REPO repo=%s status=skipped reason=existing-files-differ\n' "$repo"
      return 0
    fi
    mv --no-clobber --no-target-directory -- "$stage/.git" "$repo/.git"
    if [[ -e "$stage/.git" ]]; then
      printf 'repo=%s Git metadata appeared during checkout setup\n' "$repo" >&2
      exit 1
    fi
    printf 'ADOPTED repo=%s upstream=%s commit=%.12s\n' "$repo" "${ref#refs/remotes/}" "$commit"
    return 0
  fi
  mv --no-clobber --no-target-directory -- "$stage" "$repo"
  if [[ -e "$stage" ]]; then
    printf 'repo=%s destination appeared during clone\n' "$repo" >&2
    exit 1
  fi
  printf 'CLONED repo=%s upstream=%s commit=%.12s\n' "$repo" "${ref#refs/remotes/}" "$commit"
)

pull_repo() (
  local repo=$1 ref=$2 commit=$3 source_url=$4 mode=$5 create=$6
  local branch head remote upstream url dirty state output prefix
  local pushed_remote=${ref#refs/remotes/} name tracking=no add_remote=no
  trap 'printf "repo=%s failed at line %s\n" "$repo" "$LINENO" >&2' ERR
  name=${pushed_remote#*/}
  pushed_remote=${pushed_remote%%/*}
  url=$(repo_url "$source_url")
  if [[ "$url" == github.com/* ]]; then
    source_url="git@github.com:${url#github.com/}.git"
  fi
  local expected="$PWD/$repo"
  if [[ "$(realpath -m -- "$repo")" != "$expected" ]]; then
    printf 'repo=%s path does not match its checkout root\n' "$repo" >&2
    exit 1
  fi
  if [[ ! -e "$repo/.git" ]]; then
    if [[ -e "$repo" && ! -d "$repo" ]]; then
      printf 'REPO repo=%s status=skipped reason=occupied-path\n' "$repo"
    elif [[ "$create" == yes ]]; then
      create_checkout "$repo" "$ref" "$commit" "$source_url" "$mode"
    fi
    return 0
  fi
  cd -P -- "$repo"
  prefix=$(git rev-parse --show-prefix)
  if [[ "$PWD" != "$expected" || -n "$prefix" ]]; then
    printf 'repo=%s path does not match its checkout root\n' "$repo" >&2
    exit 1
  fi
  if ! branch=$(git symbolic-ref --quiet HEAD); then
    printf 'REPO repo=%s status=skipped reason=detached-checkout\n' "$repo"
    return 0
  fi
  remote=$(git config --get "branch.${branch#refs/heads/}.remote") || remote=
  upstream=$(git config --get-all "branch.${branch#refs/heads/}.merge") || upstream=
  if [[ -z "$remote" || -z "$upstream" ]]; then
    if [[ "$branch" != "refs/heads/$name" || "${remote:-$pushed_remote}" != "$pushed_remote" ||
          "${upstream:-refs/heads/$name}" != "refs/heads/$name" ]]; then
      printf 'REPO repo=%s status=skipped reason=different-branch\n' "$repo"
      return 0
    fi
    tracking=yes
    remote=$pushed_remote
    upstream=refs/heads/$name
  elif [[ "$remote" != "$pushed_remote" || "$upstream" != "refs/heads/$name" ]]; then
    printf 'REPO repo=%s status=skipped reason=different-upstream\n' "$repo"
    return 0
  fi
  if ! url=$(git remote get-url "$remote" 2>/dev/null); then
    add_remote=yes
    tracking=yes
  elif [[ "$(repo_url "$url")" != "$(repo_url "$source_url")" ]]; then
    printf 'REPO repo=%s status=skipped reason=different-remote\n' "$repo"
    return 0
  fi
  local current=no
  if git cat-file -e "$commit^{commit}" && git merge-base --is-ancestor "$commit" HEAD; then
    current=yes
  fi 2>/dev/null
  if [[ "$current" == yes && "$tracking" == no ]]; then
    return 0
  fi
  head=$(git rev-parse HEAD)
  for state in MERGE_HEAD CHERRY_PICK_HEAD REVERT_HEAD rebase-merge rebase-apply sequencer BISECT_START; do
    if [[ -e "$(git rev-parse --git-path "$state")" ]]; then
      printf 'REPO repo=%s status=skipped reason=git-operation-in-progress\n' "$repo"
      return 0
    fi
  done
  dirty=$(git status --porcelain --untracked-files=normal --ignore-submodules=none)
  if [[ -n "$dirty" ]]; then
    printf 'REPO repo=%s status=skipped reason=dirty-checkout\n' "$repo"
    return 0
  fi
  if [[ "$mode" == dry-run ]]; then
    if [[ "$tracking" == yes ]]; then
      printf 'WOULD_TRACK repo=%s upstream=%s\n' "$repo" "${ref#refs/remotes/}"
    fi
    if [[ "$current" == no ]]; then
      printf 'WOULD_PULL repo=%s commit=%.12s\n' "$repo" "$commit"
    fi
    return 0
  fi
  if [[ "$add_remote" == yes ]]; then
    git remote add -- "$remote" "$source_url"
  fi
  # Split pull into fetch and merge so Git can protect ignored files too.
  if ! output=$(git fetch --quiet --no-tags --no-prune --no-recurse-submodules "$remote" "$upstream" 2>&1); then
    printf 'repo=%s fetch failed: %s\n' "$repo" "$output" >&2
    exit 1
  fi
  if ! git merge-base --is-ancestor "$commit" FETCH_HEAD 2>/dev/null; then
    printf 'repo=%s pushed commit %.12s is no longer on the upstream branch\n' "$repo" "$commit" >&2
    exit 1
  fi
  if [[ "$(git symbolic-ref --quiet HEAD)" != "$branch" || "$(git rev-parse HEAD)" != "$head" ]]; then
    printf 'repo=%s checkout changed while fetching\n' "$repo" >&2
    exit 1
  fi
  if [[ "$current" == no ]]; then
    if ! output=$(git merge --quiet --ff-only --no-autostash --no-overwrite-ignore "$commit" 2>&1); then
      printf 'repo=%s fast-forward failed: %s\n' "$repo" "$output" >&2
      exit 1
    fi
    printf 'PULLED repo=%s commit=%.12s\n' "$repo" "$commit"
  fi
  if [[ "$tracking" == yes ]]; then
    if ! output=$(git branch --set-upstream-to="$ref" -- "${branch#refs/heads/}" 2>&1); then
      printf 'repo=%s upstream setup failed: %s\n' "$repo" "$output" >&2
      exit 1
    fi
    printf 'TRACKING repo=%s upstream=%s\n' "$repo" "${ref#refs/remotes/}"
  fi
)
PULL_REPOS
repo_pulls
if [[ -s "$work/pulls" ]]; then
  cat "$work/pulls" >>"$work/pull.sh"
  code=0
  $ssh_cmd Anand@plutonium 'C:/cygwin/bin/bash.exe -lc "cd /cygdrive/c/code && exec bash -s"' \
    <"$work/pull.sh" >"$work/git.log" 2>"$work/git.err" || code=$?
  while IFS= read -r line; do
    marker='🟢'
    [[ "$line" != REPO\ * ]] || marker='🟠'
    log "$marker" "$line"
  done <"$work/git.log"
  if (( code != 0 )); then
    fail "$code" "group=git detail=$(head -c 500 "$work/git.err")"
  fi
fi

# Plutonium's Twitter CLI can't decrypt its own browser cookies (Windows DPAPI),
# so export Graphene's auth_token + ct0 and install them as ~/.twitter-auth.
# Non-fatal: a logged-out browser should not fail the backup.
if [[ "$mode" == apply ]]; then
  if uv run --quiet --no-project --with twitter-cli python - "$work/twitter-auth" \
    >"$work/twitter.log" 2>&1 <<'PY_TWITTER'
import shlex, sys
from twitter_cli.auth import get_cookies

cookies = get_cookies()
with open(sys.argv[1], "x") as f:
    for key in ("auth_token", "ct0"):
        f.write(f"export TWITTER_{key.upper()}={shlex.quote(cookies[key])}\n")
PY_TWITTER
  then
    $ssh_cmd Anand@plutonium 'C:/cygwin/bin/bash.exe -lc "umask 077 && cat >~/.twitter-auth.new && chmod 600 ~/.twitter-auth.new && mv -f ~/.twitter-auth.new ~/.twitter-auth"' \
      <"$work/twitter-auth" >"$work/twitter-ssh.log" 2>&1 ||
      fail "$?" "group=twitter-auth detail=$(head -c 500 "$work/twitter-ssh.log")"
    log '🟢' "SYNC group=twitter-auth status=ok"
  else
    log '🟠' "WARN group=twitter-auth reason=cookie-export-failed detail=$(tail -n 3 "$work/twitter.log" | tr '\n' ' ' | head -c 250)"
  fi
fi
