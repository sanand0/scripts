#!/usr/bin/env bash
# Hourly Graphene -> Plutonium sync; update changed files, never delete.
# Hourly runs compare files with the last synced state. The first sync, --full and
# one run every 24 hours compare them with a native listing of Plutonium instead.
#
# Sync scope (edit here). Paths are relative to Graphene's home.
# The whole Documents tree except Mail/ goes to C:\Documents\, including landmark/,
# iimb/, iitm/, and data/applog/ whenever present. Add directories outside
# that tree to SYNC_DIRS and individual files outside it to SYNC_FILES.
DOCUMENTS_DIR=Documents

# Folders inside Documents where Plutonium's changes also come back: sync-twoway
# handles these, and the one-way copy leaves them alone. Otherwise it would
# restore files that were renamed or deleted on Plutonium.
TWOWAY_DIRS=(
  calls
)

# Additional paths copied under C:\ with the same relative paths.
SYNC_DIRS=(
  r2
  Music
  code/tds-network-games/.private
  code/exam/dumps
)
SYNC_FILES=(
  code/exam/.env
  code/exam/.dev.vars
  code/tds-network-games/.dev.vars
  code/scripts/.env
)
# Same mapping, with group read/traversal for Tailscale's web server.
WEB_SYNC_DIRS=(
  code/exam/.private
)

# Agent history and settings go under C:\graphene\.
GRAPHENE_ARCHIVE=graphene
GRAPHENE_DIRS=(
  .codex/sessions
  .codex/archived_sessions
  .codex/memories
  .claude/projects
  .claude/todos
  .copilot/session-state
  .gemini/antigravity-cli/brain
)
GRAPHENE_FILES=(
  .codex/history.jsonl
  .codex/config.toml
  .claude/history.jsonl
  .claude/settings.json
  .claude/CLAUDE.md
  .gemini/antigravity-cli/history.jsonl
)
# Live databases are copied as consistent SQLite snapshots.
SQLITE_DBS=(
  .copilot/session-store.db
  .gemini/antigravity-cli/conversation_summaries.db  # Session titles and folders; brain/ only has transcripts.
)

# Shared default branches reconcile both ways; new checkouts follow Graphene pushes.
REPO_PUSH_SINCE=1796028847  # Initial cutoff from commit 04265a4.
# Apply runs also refresh Plutonium's ~/.twitter-auth from Graphene's X session.

# Re-creatable Linux dependencies and tool caches. Match directory names at
# any depth in both the preflight validator and every rsync transfer.
SKIP_DIRS=(
  Mail  # ~/Documents/Mail lives only on Plutonium; a new one here must not overwrite it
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

set -Eeuo pipefail
umask 077
export LC_ALL=C
source "$(dirname "$(realpath "$0")")/network-backoff.sh"

remote_drive=Anand@plutonium:/cygdrive/c

cache="$HOME/.cache/sanand-scripts/sync-plutonium"
mkdir -p "$cache"
exec 9>"$cache/run.lock"
if ! flock -n 9; then
  printf '🟠 %s SKIP reason=already-running\n' "$(date -Is)" | tee -a "$cache/run.log"
  exit 0
fi

mode=apply
dry_run=()
force_full=0
for arg in "$@"; do
  case "$arg" in
    --dry-run) mode=dry-run; dry_run=(--dry-run) ;;
    --full) force_full=1 ;;
    *) printf 'Usage: %s [--dry-run] [--full]\n' "$0" >&2; exit 2 ;;
  esac
done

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
    [[ "$status" == partial ]] || status=failed
  elif [[ "$status" == skipped ]]; then
    marker='🟠'
  fi
  [[ "$mode" == dry-run ]] && label=would_transfer
  log "$marker" "END status=$status mode=$mode elapsed=$(($(date +%s)-started))s source_files=$source_files ${label}_files=$transferred_files ${label}_data=$(human "$transferred_bytes") sent=$(human "$sent_bytes") received=$(human "$received_bytes")"
  rm -rf -- "$work"
}
trap 'finish $?' EXIT
trap 'error="line=$LINENO exit=$? command=$BASH_COMMAND"' ERR
# Without these, a stopped run exits 0 and gets logged as status=ok.
trap 'fail 143 "stopped by SIGTERM; the next run resumes"' TERM
trap 'fail 130 "interrupted; the next run resumes"' INT
trap 'fail 129 "stopped by SIGHUP; the next run resumes"' HUP

log '🟢' "START mode=$mode targets=C:/$DOCUMENTS_DIR/,C:/$GRAPHENE_ARCHIVE/,C:/code/,C:/r2/,C:/Music/ policy=update-no-delete"

log_network_wait() { log '🟠' "$1"; }

# The hourly timer can fire as Graphene wakes, before Wi-Fi reconnects.
if [[ "${SYNC_DOCUMENTS_ALLOW_METERED:-0}" != 1 ]] && ! wait_for_network unmetered log_network_wait; then
  reason=$network_status
  [[ "$reason" == nmcli-unavailable ]] || reason="$reason-network"
  log '🟠' "SKIP reason=$reason (override: SYNC_DOCUMENTS_ALLOW_METERED=1)"
  status=skipped; exit 0
fi

# All listed sources must exist; avoid silently incomplete backups.
validate_sources=("$HOME/$DOCUMENTS_DIR")
if [[ ! -d "${validate_sources[0]}" ]]; then
  fail 2 "missing-directory=~/$DOCUMENTS_DIR"
fi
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
for relative in "${SQLITE_DBS[@]}"; do
  if [[ ! -f "$HOME/$relative" ]]; then
    fail 2 "missing-file=~/$relative"
  fi
done

# Preserve Documents filenames containing ':' with Windows-safe '%3A' names.
# Skip other invalid names, case collisions and unsafe symlinks, sync the rest,
# then exit non-zero so that they get fixed.
if ! python3 - "$work" "$cache" "$force_full" "$started" "$GRAPHENE_ARCHIVE" \
    "${SKIP_DIRS[@]}" -- "${SYNC_DIRS[@]}" "${SYNC_FILES[@]}" -- "${WEB_SYNC_DIRS[@]}" -- \
    "${validate_sources[@]}" >"$work/check.log" 2>&1 <<'PY_VALIDATE'
import fnmatch, json, os, re, stat, sys
from collections import Counter
from itertools import count
from pathlib import Path

work, cache = map(Path, sys.argv[1:3])
force_full, started = map(int, sys.argv[3:5])
graphene = Path(sys.argv[5])
args = iter(sys.argv[6:])


def section():
    result = []
    for arg in args:
        if arg == "--":
            break
        result.append(arg)
    return result


skip_dirs, paths, web_paths, roots = section(), section(), section(), section()
home = Path.home()
documents_source = Path(roots[0])
documents = documents_source.resolve()
groups = {
    documents_source: "documents",
    **{home / path: "paths" for path in paths},
    **{home / path: "web-paths" for path in web_paths},
}
files = {group: {} for group in (*dict.fromkeys(groups.values()), "documents-renamed")}


def remember(group, relative, info):
    kind = stat.S_IFMT(info.st_mode)
    files[group][str(relative)] = (
        [kind] if stat.S_ISDIR(kind)
        else [kind, info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns]
    )


invalid_char = re.compile(r'[<>:"\\|?*\x00-\x1f\udc80-\udcff]')
devices = {"CON", "PRN", "AUX", "NUL", *(
    port + digit for port in ("COM", "LPT") for digit in "123456789¹²³"
)}


def reserved(name):
    return name.partition(".")[0].rstrip(" ").upper() in devices


def windows_safe(name):
    return not (name.startswith(" ") or name.endswith((" ", ".")) or invalid_char.search(name) or reserved(name))


def suggest_name(name, occupied):
    safe = invalid_char.sub(lambda m: "-" if m[0] == ":" else "_", name).lstrip(" ").rstrip(" .") or "_"
    if reserved(safe):
        safe = "_" + safe
    stem, ext = os.path.splitext(safe)
    for number in count(1):
        suffix = "" if number == 1 else f"-{number}"
        while len(os.fsencode(stem + suffix + ext)) > 255:
            if len(stem) > 1:
                stem = stem[:-1]
            else:
                ext = ext[:-1].rstrip(" .")
        candidate = stem + suffix + ext
        if candidate.casefold() not in occupied:
            occupied.add(candidate.casefold())
            return candidate


def report_names(parent, names, occupied):
    for name in sorted(names):
        path = parent / name
        suggestion = path.with_name(suggest_name(name, occupied))
        issues.append(f"Unsafe Windows name or case collision: {str(path)!r} -> {str(suggestion)!r}")


issues = []
to_rename = set()  # Folders to pass to ntfsrename
graphene_excludes = []
renames = []
for original in map(Path, roots):
    group = groups.get(original)
    root = original.resolve()
    prefix = original.relative_to(home) if group and group != "documents" else Path()
    if root.is_file():
        if group:
            remember(group, prefix, root.stat())
        continue
    if group and group != "documents":
        remember(group, prefix, root.stat())
    for base, dirs, names_in_dir in os.walk(root, followlinks=False):
        all_dirs = dirs[:]
        dirs[:] = [d for d in dirs
                   if not any(fnmatch.fnmatchcase(d, pattern) for pattern in skip_dirs)]
        names = dirs + names_in_dir
        relative_base = prefix / Path(base).relative_to(root)
        folded = Counter(n.casefold() for n in names)
        unsafe_names, unsafe_links, mapped_names = [], [], set()
        for name in names:
            path = Path(base, name)
            try:
                info = path.lstat()
            except FileNotFoundError:
                continue
            renamed = None
            collision = folded[name.casefold()] > 1
            if collision or not windows_safe(name):
                # Only map Documents file names with colons, not directory names.
                safe = name.replace(":", "%3A")
                if (root == documents and safe != name and name in names_in_dir
                    and not collision and not reserved(name) and windows_safe(safe)
                    and len(os.fsencode(safe)) <= 255
                    and safe.casefold() not in folded and safe.casefold() not in mapped_names):
                    rel = path.relative_to(documents)
                    renamed = rel.with_name(safe)
                    mapped_names.add(safe.casefold())
                    renames.append((rel, renamed, path))
                    to_rename.add(original)
                else:
                    unsafe_names.append(name)
                    continue
            if stat.S_ISLNK(info.st_mode):
                try:
                    target = path.resolve(strict=True)
                except (OSError, RuntimeError) as exc:
                    issues.append(f"Unsafe symlink target: {str(path)!r}: {exc}")
                    unsafe_links.append(name)
                    continue
                if not target.is_relative_to(root) or not target.is_file():
                    issues.append(f"Unsafe symlink target: {str(path)!r} -> {str(target)!r}")
                    unsafe_links.append(name)
                    continue
                info = target.stat()
            if group:
                if renamed is not None:
                    remember("documents-renamed", renamed, info)
                else:
                    remember(group, relative_base / name, info)
        if unsafe_names:
            occupied = set(folded) | mapped_names | {d.casefold() for d in all_dirs}
            report_names(Path(base), unsafe_names, occupied)
            to_rename.add(original)
        skipped = {*unsafe_names, *unsafe_links}
        dirs[:] = [d for d in dirs if d not in skipped]
        if not group:
            graphene_excludes += [graphene / original.relative_to(home) / Path(base, name).relative_to(root)
                                  for name in sorted(skipped)]

if issues:
    print("\n".join(issues))

(work / "ntfsrename-args").write_text(" ".join(f"~/{p.relative_to(home)}" for p in sorted(to_rename)))


def rsync_pattern(path):
    """Anchor at the transfer root; rsync reads backslash escapes only in wildcard patterns."""
    text = str(path)
    return "/" + (re.sub(r"([\\*?\[])", r"\\\1", text) if re.search(r"[*?\[]", text) else text)


(work / "graphene-excludes").write_bytes(b"".join(os.fsencode(rsync_pattern(p)) + b"\0" for p in graphene_excludes))
rename_log = work / "documents-renames.tsv"
with rename_log.open("w") as log:
    for rel, safe_rel, source in renames:
        target = work / "windows-renamed" / documents_source.relative_to(home) / safe_rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.symlink_to(source)
        log.write(f"{rel}\t{safe_rel}\n")

# Store the source state observed before transfer. A later change will differ
# on the next run even if it happened while rsync was still working.
# Each group has its own baseline, saved as soon as that group is copied.
policy = [1, skip_dirs, roots, paths, web_paths]
due = []
for group, entries in files.items():
    previous = {}
    manifest = cache / f"files-{group}.json"
    if manifest.exists():
        try:
            previous = json.loads(manifest.read_text())
        except (UnicodeError, ValueError):
            pass
    full_at = previous.get("full_at", 0)
    if force_full or previous.get("policy") != policy or not 0 <= started - full_at < 86400:
        due.append(group)
        full_at = started
    else:
        baseline = previous["files"]
        changed = sorted(name for name, info in entries.items() if baseline.get(name) != info)
        (work / f"{group}.list").write_bytes(b"".join(os.fsencode(name) + b"\0" for name in changed))
    (work / f"files-{group}.json").write_text(json.dumps(
        {"policy": policy, "full_at": full_at, "files": entries}, separators=(",", ":")))
(work / "due").write_text("".join(f"{group}\n" for group in due))
PY_VALIDATE
then
  fail 2 "NTFS-compatibility check crashed: $(tail -n 3 "$work/check.log" | head -c 500)"
fi
skipped=0
while IFS= read -r detail; do
  log '🔴' "ERROR NTFS-compatibility $detail"
  skipped=$((skipped + 1))
done <"$work/check.log"
while IFS=$'\t' read -r src dst; do
  log '🟠' "NTFS-safe-name from=~/$DOCUMENTS_DIR/$src to=C:/$DOCUMENTS_DIR/$dst"
done <"$work/documents-renames.tsv"
# servicestatus shows every line that starts with "ERROR NTFS-compatibility Unsafe Windows".
ntfs_args=$(<"$work/ntfsrename-args")
if [[ -n "$ntfs_args" ]]; then
  ntfs_fix="fix with: ntfsrename --dry-run $ntfs_args  # preview, then run without --dry-run"
  if grep -q '^Unsafe Windows' "$work/check.log"; then
    log '🔴' "ERROR NTFS-compatibility Unsafe Windows names: $ntfs_fix"
  else
    log '🟠' "NTFS-safe-name $ntfs_fix"
  fi
fi

if ! ssh-keyscan -4 -T 8 -t ed25519 plutonium >"$work/known_hosts" 2>"$work/ssh.err"; then
  fail 3 "SSH host=plutonium reason=key-scan-failed detail=$(head -c 250 "$work/ssh.err")"
fi
fingerprint="$(ssh-keygen -lf "$work/known_hosts" | awk 'NR==1 {print $2}')"
if [[ "$fingerprint" != 'SHA256:cgUJptFBdGsAIuWotxjZk8Y1bZtD+ZjfLdvGqQIrv3Q' ]]; then
  fail 3 "SSH host=plutonium reason=host-key-mismatch got=$fingerprint"
fi
ssh_cmd="ssh -F /dev/null -i $HOME/.ssh/id_rsa -o IdentitiesOnly=yes -o BatchMode=yes -o StrictHostKeyChecking=yes -o UserKnownHostsFile=$work/known_hosts -o ConnectTimeout=15 -o ServerAliveInterval=30 -o ServerAliveCountMax=3"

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

# Copies under C:\ get read and write for every Windows account (only Anand uses
# Plutonium). With --no-perms, Cygwin's ACL mapping left some files unreadable;
# --perms also re-applies the mode to files already there. Documents skips this:
# its noacl mount already uses Windows' inherited permissions, and Cygwin can't
# set modes there, so rsync would retry the chmod on every file on every run.
open_modes=(--perms --chmod=a+rwX)

# rsync's per-file checks through Cygwin take hours for 450k files. Listing them
# natively takes about a minute, and leaves rsync only the differences.
file_mode=incremental
if [[ -s "$work/due" ]]; then
  file_mode=full
  log '🟢' "LIST Plutonium files (about a minute)"
  if ! python3 - "$work" "$DOCUMENTS_DIR" $ssh_cmd Anand@plutonium -- "${SKIP_DIRS[@]}" -- \
      "${SYNC_DIRS[@]}" "${SYNC_FILES[@]}" "${WEB_SYNC_DIRS[@]}" >"$work/plan.log" 2>&1 <<'PY_PLAN'
import base64, gzip, json, os, stat, subprocess, sys
from pathlib import Path

work, documents = Path(sys.argv[1]), sys.argv[2]
rest = sys.argv[3:]
split = rest.index("--")
ssh, rest = rest[:split], rest[split + 1:]
split = rest.index("--")
skip_dirs, roots = rest[:split], [documents, *rest[split + 1:]]
due = (work / "due").read_text().split()


def ps_list(values):
    return ",".join("'" + value.replace("'", "''").replace("/", "\\") + "'" for value in values)


# Emit "D<tab>dir", then "size<tab>filetime<tab>name" for its files. Leave out
# unreadable folders and junctions: rsync then checks those itself.
script = r"""
$ErrorActionPreference='Stop'
$z=New-Object IO.Compression.GZipStream([Console]::OpenStandardOutput(),[IO.Compression.CompressionMode]::Compress)
$w=New-Object IO.StreamWriter($z,(New-Object Text.UTF8Encoding $false),65536)
$w.NewLine="`n"
$skip=@(SKIP)
$s=New-Object Collections.Stack
foreach($r in @(ROOTS)){
 $p='\\?\C:\'+$r
 if([IO.Directory]::Exists($p)){$s.Push($r)}
 elseif([IO.File]::Exists($p)){$i=[IO.FileInfo]$p;$w.WriteLine("D`t"+[IO.Path]::GetDirectoryName($r));$w.WriteLine("$($i.Length)`t$($i.LastWriteTimeUtc.ToFileTimeUtc())`t$($i.Name)")}
}
while($s.Count){
 $d=$s.Pop()
 try{$l=([IO.DirectoryInfo]('\\?\C:\'+$d)).GetFileSystemInfos()}catch{continue}
 $w.WriteLine("D`t$d")
 foreach($i in $l){
  $a=[int]$i.Attributes
  if($a -band 16){
   if($a -band 1024){continue}
   $n=$i.Name;$ok=$true
   foreach($k in $skip){if($n -clike $k){$ok=$false;break}}
   if($ok){$s.Push("$d\$n")}
  }else{$w.WriteLine("$($i.Length)`t$($i.LastWriteTimeUtc.ToFileTimeUtc())`t$($i.Name)")}
 }
}
$w.WriteLine('END')
$w.Close()
""".replace("SKIP", ps_list(skip_dirs)).replace("ROOTS", ps_list(roots))
command = "powershell -NoProfile -NonInteractive -EncodedCommand " + base64.b64encode(script.encode("utf-16-le")).decode()
if len(command) > 8000:
    sys.exit("Plutonium listing command is too long for cmd.exe; shorten SYNC_DIRS/SYNC_FILES")
listing = work / "plutonium.gz"
with listing.open("wb") as output:
    result = subprocess.run([*ssh, command], stdin=subprocess.DEVNULL, stdout=output, stderr=subprocess.PIPE, timeout=1800)
if result.returncode:
    sys.exit(f"Listing Plutonium failed, exit={result.returncode}: {result.stderr.decode(errors='replace')[:400]}")

# Windows ignores case. lower() maps one-to-one, unlike casefold() (ß -> ss).
remote, folder, line = {}, "", ""
with gzip.open(listing, "rt", encoding="utf-8", newline="\n") as lines:
    for line in lines:
        line = line.rstrip("\n")
        first, _, tail = line.partition("\t")
        if first == "D":
            folder = tail.replace("\\", "/").lower()
            remote[folder] = None
        elif tail:
            modified, _, name = tail.partition("\t")
            # Windows counts 100ns from 1601. Like rsync, compare whole seconds.
            remote[f"{folder}/{name.lower()}"] = (int(first), int(modified) // 10**7 - 11644473600)
if line != "END":
    sys.exit("Listing Plutonium ended early")

counts = []
for group in due:
    entries = json.loads((work / f"files-{group}.json").read_text())["files"]
    prefix = f"{documents}/" if group.startswith("documents") else ""
    changed = []
    for name, info in entries.items():
        key = (prefix + name).removesuffix("/.").lower()
        want = None if stat.S_ISDIR(info[0]) else (info[3], info[4] // 10**9)
        if key not in remote or remote[key] != want:
            changed.append(name)
    (work / f"{group}.list").write_bytes(b"".join(os.fsencode(name) + b"\0" for name in sorted(changed)))
    counts.append(f"{group}={len(changed)}/{len(entries)}")
print(f"LIST plutonium={len(remote)} to-copy: {' '.join(counts)}")
PY_PLAN
  then
    fail 3 "$(tail -n 3 "$work/plan.log" | head -c 700)"
  fi
  log '🟢' "$(<"$work/plan.log")"
fi
log '🟢' "SYNC files=$file_mode"

run_incremental() {
  local group=$1
  shift
  if [[ "$group" == documents* ]]; then
    for dir in "${TWOWAY_DIRS[@]}"; do
      grep -zv "^$dir/" "$work/$group.list" >"$work/oneway.list" || true  # Exits 1 when nothing is left
      mv -- "$work/oneway.list" "$work/$group.list"
    done
  fi
  if [[ -s "$work/$group.list" ]]; then
    run_sync "$group" --no-recursive --dirs --from0 --files-from="$work/$group.list" "$@"
  fi
  if [[ "$mode" == apply ]]; then
    mv -- "$work/files-$group.json" "$cache/files-$group.json.new"
    mv -f -- "$cache/files-$group.json.new" "$cache/files-$group.json"
  fi
}

documents_destination="Anand@plutonium:/sync-documents/"
renamed_documents="$work/windows-renamed/$DOCUMENTS_DIR/"
run_incremental documents "$HOME/$DOCUMENTS_DIR/" "$documents_destination"
run_incremental documents-renamed "$renamed_documents" "$documents_destination"

twoway_args=()
[[ "$mode" != dry-run ]] || twoway_args=(--dry-run)
for dir in "${TWOWAY_DIRS[@]}"; do
  code=0
  "$(dirname "$(realpath "$0")")/sync-twoway" "$HOME/$DOCUMENTS_DIR/$dir" "C:/$DOCUMENTS_DIR/$dir" \
      --ssh-command "$ssh_cmd Anand@plutonium" "${twoway_args[@]}" >"$work/twoway.log" 2>&1 || code=$?
  while read -r marker line; do
    log "$marker" "TWOWAY folder=$dir $line"
  done <"$work/twoway.log"
  # Copy everything else first, then end non-zero so that it gets fixed.
  (( code == 0 )) || skipped=$((skipped + 1))
done

# Stage links under the archive name so rsync --relative creates that directory.
mkdir -p "$work/$GRAPHENE_ARCHIVE"
for relative in "${GRAPHENE_DIRS[@]}" "${GRAPHENE_FILES[@]}"; do
  mkdir -p "$work/$GRAPHENE_ARCHIVE/$(dirname "$relative")"
  ln -s "$HOME/$relative" "$work/$GRAPHENE_ARCHIVE/$relative"
done

# Copy SQLite databases through the backup API, not as a live DB/WAL.
for relative in "${SQLITE_DBS[@]}"; do
  mkdir -p "$work/$GRAPHENE_ARCHIVE/$(dirname "$relative")"
  if ! python3 - "$HOME/$relative" "$work/$GRAPHENE_ARCHIVE/$relative" \
    >"$work/sqlite.log" 2>&1 <<'PY_SQLITE'
import sqlite3, sys
from pathlib import Path

source, destination = map(Path, sys.argv[1:])
src = sqlite3.connect(source.as_uri() + "?mode=ro", uri=True, timeout=30)
dst = sqlite3.connect(destination)
src.backup(dst)
# A copy left in WAL mode can't be opened read-only on Plutonium without its -shm file.
dst.execute("PRAGMA journal_mode=DELETE")
dst.close()  # Also removes the copy's -wal and -shm files, so they aren't synced.
src.close()
PY_SQLITE
  then
    fail 2 "SQLite snapshot failed: ~/$relative $(head -c 500 "$work/sqlite.log")"
  fi
done

run_sync graphene "${open_modes[@]}" --from0 --exclude-from="$work/graphene-excludes" --relative "$work/./$GRAPHENE_ARCHIVE/" "$remote_drive/"

# Preserve home-relative destination paths for both dirs and individual files.
run_incremental paths "${open_modes[@]}" "$HOME/" "$remote_drive/"
run_incremental web-paths "${open_modes[@]}" "$HOME/" "$remote_drive/"

# Reconcile shared default branches in both directions, before the legacy
# push-based discovery below creates/adopts new checkouts.
git_sync_args=(--apply)
[[ "$mode" != dry-run ]] || git_sync_args=(--dry-run)
code=0
"$(dirname "$(realpath "$0")")/../git-sync" "${git_sync_args[@]}" \
    --ssh-command "$ssh_cmd Anand@plutonium" 2>&1 |
  while IFS= read -r line; do
    case "$line" in
      '🔴 ERROR '*) log '🔴' "${line#* }" ;;
      '🔴 '*) log '🟠' "${line#* }" ;;
      '🟢 '*) log '🟢' "${line#* }" ;;
      '🟡 '*) log '🟡' "${line#* }" ;;
      *) log '🟢' "$line" ;;
    esac
  done || code=$?
# Individual blocked repos are logged and retried next run; don't block backups.
if (( code >= 2 )); then
  fail "$code" "group=git bidirectional discovery failed; run git sync"
fi

# Reflogs distinguish successful local pushes from commits and fetches.
repo_pulls() {
  local dotgit since repo ref commit remote url push upstream create id
  local -a pushes
  : >"$work/pulls"
  while IFS= read -r -d '' dotgit && IFS= read -r -d '' since; do
    repo=${dotgit%/.git}
    repo_scan_count=$((repo_scan_count + 1))
    git rev-parse --resolve-git-dir "$dotgit" >/dev/null 2>&1 || continue
    git -C "$repo" reflog show --remotes --since="@$((since / 1000000000))" \
      --date=unix --format='%gD %H %gs' >"$work/reflog" 2>"$work/git.err" ||
      fail "$?" "group=git repo=${repo#"$HOME/code/"} reflog detail=$(head -c 500 "$work/git.err")"
    mapfile -t pushes < <(awk '/ update by push$/ {
      sub(/@\{[0-9]+\}$/, "", $1)
      if ($1 !~ /\/HEAD$/ && !seen[$1]++) print $1, $2
    }' "$work/reflog")
    (( ${#pushes[@]} )) || continue
    id=$pull_repo_count
    pull_repo_count=$((pull_repo_count + 1))
    pull_repos+=("$dotgit")
    pull_since+=("$since")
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
      printf 'pull_repo %q %q %q %q %q %q %d\n' "${repo#"$HOME/code/"}" "$ref" "$commit" "$url" "$mode" "$create" "$id" >>"$work/pulls"
    done
  done <"$work/updated-repos"
}

find_excludes=()
for dir in "${SKIP_DIRS[@]}"; do
  find_excludes+=(-name "$dir" -prune -o)
done
: >"$work/git-scan-start"
find "$HOME/code" "${find_excludes[@]}" \
  \( -name .git -prune -print0 \) -o \
  \( -type d \( -name '.*' -o ! -readable -o ! -executable \) -prune \) >"$work/repos" 2>"$work/git.err" ||
  fail "$?" "group=git discovery detail=$(head -c 500 "$work/git.err")"

# Ordinary Git repositories expose remote-tracking reflogs as files. Check
# their metadata cheaply, and let Git inspect linked worktrees and reftables.
# Keep the older cutoff for repos whose last remote attempt was skipped.
if ! python3 - "$work" "$cache" "$REPO_PUSH_SINCE" \
    >"$work/updated-repos" 2>"$work/git.err" <<'PY_REPOS'
import os, sys
from pathlib import Path

work, cache = map(Path, sys.argv[1:3])
initial = int(sys.argv[3]) * 10**9
started = (work / "git-scan-start").stat().st_mtime_ns
(work / "git-next").write_text(f"{started}\n")
state = cache / "git-cursor"
since, pending = initial, {}
if state.exists():
    cursor, *items = state.read_bytes().split(b"\0")[:-1]
    if initial <= int(cursor) <= started:
        since = int(cursor)
        pending = {path: int(stamp) for path, stamp in zip(items[::2], items[1::2], strict=True)}


def failed_walk(error):
    if not isinstance(error, FileNotFoundError):
        raise error


def updated(git_dir, cutoff):
    if not git_dir.is_dir() or (git_dir / "commondir").exists() or (git_dir / "reftable").exists():
        return True
    for base, _, names in os.walk(git_dir / "logs/refs/remotes", onerror=failed_walk):
        for name in names:
            try:
                if os.stat(os.path.join(base, name)).st_ctime_ns >= cutoff:
                    return True
            except FileNotFoundError:
                continue  # Git can remove a ref while we are walking its logs.
    return False


for path in (work / "repos").read_bytes().split(b"\0")[:-1]:
    cutoff = pending.get(path, since)
    git_dir = Path(os.fsdecode(path))
    if path in pending or updated(git_dir, cutoff):
        sys.stdout.buffer.write(path + b"\0" + str(cutoff).encode() + b"\0")
PY_REPOS
then
  fail 2 "group=git discovery detail=$(head -c 500 "$work/git.err")"
fi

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

skip_repo() {
  local reason=$1 detail=${2:-}
  printf 'REPO repo=%s status=skipped reason=%s%s\n' "$repo" "$reason" "${detail:+ $detail}"
  printf 'RETRY %d\n' "$repo_id"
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
      skip_repo existing-files-differ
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
  local repo=$1 ref=$2 commit=$3 source_url=$4 mode=$5 create=$6 repo_id=$7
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
      skip_repo occupied-path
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
    skip_repo detached-checkout
    return 0
  fi
  remote=$(git config --get "branch.${branch#refs/heads/}.remote") || remote=
  upstream=$(git config --get-all "branch.${branch#refs/heads/}.merge") || upstream=
  if [[ -z "$remote" || -z "$upstream" ]]; then
    if [[ "$branch" != "refs/heads/$name" || "${remote:-$pushed_remote}" != "$pushed_remote" ||
          "${upstream:-refs/heads/$name}" != "refs/heads/$name" ]]; then
      skip_repo different-branch "graphene=${pushed_remote}/${name} plutonium=${branch#refs/heads/}"
      return 0
    fi
    tracking=yes
    remote=$pushed_remote
    upstream=refs/heads/$name
  elif [[ "$remote" != "$pushed_remote" || "$upstream" != "refs/heads/$name" ]]; then
    if url=$(git remote get-url "$remote" 2>/dev/null) && [[ "$(repo_url "$url")" != "$(repo_url "$source_url")" ]]; then
      skip_repo different-remote "graphene=$(repo_url "$source_url") plutonium=$(repo_url "$url")"
      return 0
    fi
    # Pushing a feature branch while Plutonium tracks main/master is normal; don't warn or retry forever.
    if [[ "$upstream" == refs/heads/main || "$upstream" == refs/heads/master ]] &&
       [[ "$name" != main && "$name" != master ]]; then
      return 0
    fi
    skip_repo different-upstream "graphene=${pushed_remote}/${name} plutonium=${remote}/${upstream#refs/heads/}"
    return 0
  fi
  if ! url=$(git remote get-url "$remote" 2>/dev/null); then
    add_remote=yes
    tracking=yes
  elif [[ "$(repo_url "$url")" != "$(repo_url "$source_url")" ]]; then
    skip_repo different-remote "graphene=$(repo_url "$source_url") plutonium=$(repo_url "$url")"
    return 0
  fi
  # Ordinary tracked GitHub checkouts are handled by git-sync, including
  # conflicts/dirty trees. Do not bypass its safety decisions. Retain the
  # older creation/tracking path and nested checkout behavior.
  if [[ "$tracking" == no && "$repo" != */* && "$(repo_url "$source_url")" == github.com/* ]]; then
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
      skip_repo git-operation-in-progress
      return 0
    fi
  done
  dirty=$(git status --porcelain --untracked-files=normal --ignore-submodules=none)
  if [[ -n "$dirty" ]]; then
    skip_repo dirty-checkout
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
pull_repos=()
pull_since=()
retry_repos=()
pull_repo_count=0
repo_scan_count=0
repo_pulls
if [[ -s "$work/pulls" ]]; then
  cat "$work/pulls" >>"$work/pull.sh"
  code=0
  $ssh_cmd Anand@plutonium 'C:/cygwin/bin/bash.exe -lc "cd /cygdrive/c/code && exec bash -s"' \
    <"$work/pull.sh" >"$work/git.log" 2>"$work/git.err" || code=$?
  while IFS= read -r line; do
    if [[ "$line" =~ ^RETRY\ (0|[1-9][0-9]{0,8})$ ]] && (( BASH_REMATCH[1] < pull_repo_count )); then
      retry_repos[${BASH_REMATCH[1]}]=1
      continue
    fi
    marker='🟢'
    [[ "$line" != REPO\ * ]] || marker='🟠'
    log "$marker" "$line"
  done <"$work/git.log"
  if (( code != 0 )); then
    fail "$code" "group=git detail=$(head -c 500 "$work/git.err")"
  fi
fi
if [[ "$mode" == apply ]]; then
  read -r git_next <"$work/git-next"
  {
    printf '%s\0' "$git_next"
    for id in "${!retry_repos[@]}"; do
      printf '%s\0%s\0' "${pull_repos[id]}" "${pull_since[id]}"
    done
  } >"$cache/git-cursor.new"
  mv -f -- "$cache/git-cursor.new" "$cache/git-cursor"
fi
log '🟢' "SYNC group=git status=ok scanned=$repo_scan_count"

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

if (( skipped )); then
  status=partial
  fail 2 "Skipped $skipped paths or folders listed above; synced everything else"
fi
