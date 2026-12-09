#!/bin/bash
# rofi-clip.sh — Clipboard transformation menu via rofi
# Dependencies: rofi, xclip (X11) or wl-clipboard (Wayland), pandoc, uv, curl, jq
# Usage: rofi-clip.sh [--html-to-markdown] (direct conversion without the menu)

set -Eeuo pipefail

DEBUG_LOG="${ROFI_CLIP_DEBUG_LOG:-${XDG_STATE_HOME:-$HOME/.local/state}/sanand-scripts/rofi-clip.log}"
ACTIVATION_LOG="${XDG_DATA_HOME:-$HOME/.local/share}/sanand-scripts/rofi-clip-log.tsv"
RUN_ID="$(date '+%Y%m%dT%H%M%S%z')-$$"
SCRIPT_DIR=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
LOG_ENABLED=0

prepend_path_if_dir() {
    local dir="$1"
    [[ -d "$dir" ]] || return 0
    case ":$PATH:" in
        *":$dir:"*) ;;
        *) PATH="$dir:$PATH" ;;
    esac
}

bootstrap_tool_paths() {
    prepend_path_if_dir "$HOME/.local/bin"
    prepend_path_if_dir "$HOME/bin"
    prepend_path_if_dir "$HOME/.local/share/mise/shims"
    prepend_path_if_dir "$HOME/.local/share/mise/bin"
    prepend_path_if_dir "$HOME/.cargo/sharebin"
}

with_input_file() {
    local tmp_file status
    tmp_file=$(mktemp)
    printf '%s' "$INPUT" > "$tmp_file"
    "$@" "$tmp_file"
    status=$?
    rm -f "$tmp_file"
    return $status
}

uri_encode_stdin() {
    jq -sRr @uri
}

cmd_status() {
    local cmd="$1"
    if command -v "$cmd" >/dev/null 2>&1; then
        printf '%s=yes %s_path=%s' "$cmd" "$cmd" "$(command -v "$cmd")"
    else
        printf '%s=no %s_path=missing' "$cmd" "$cmd"
    fi
}

log_runtime_deps() {
    [[ "$LOG_ENABLED" -eq 1 ]] || return 0
    log_debug "deps $(cmd_status rofi) $(cmd_status pandoc) $(cmd_status dprint) $(cmd_status uv) $(cmd_status notify-send) $(cmd_status xclip) $(cmd_status wl-copy)"
}

log_debug() {
    [[ "$LOG_ENABLED" -eq 1 ]] || return 0
    (umask 077; mkdir -p "$(dirname "$DEBUG_LOG")" &&
        printf '[%s] [run:%s] %s\n' "$(date '+%Y-%m-%d %H:%M:%S%z')" "$RUN_ID" "$1" >> "$DEBUG_LOG") || true
}

log_data() {
    [[ "$LOG_ENABLED" -eq 1 ]] || return 0
    local label="$1"
    local value="${2:-}"
    local bytes
    bytes=$(printf '%s' "$value" | wc -c | tr -d ' ')
    log_debug "$label bytes=$bytes"
}

log_stack_trace() {
    [[ "$LOG_ENABLED" -eq 1 ]] || return 0
    local i
    log_debug "stack_trace_begin"
    for ((i = 1; i < ${#FUNCNAME[@]}; i++)); do
        log_debug "stack[$i] func=${FUNCNAME[$i]} source=${BASH_SOURCE[$i]} line=${BASH_LINENO[$((i - 1))]}"
    done
    log_debug "stack_trace_end"
}

on_error() {
    local exit_code=$?
    LOG_ENABLED=1
    log_debug "ERROR exit=$exit_code line=$1 cmd=$2"
    log_stack_trace
    exit "$exit_code"
}

trap 'on_error "$LINENO" "$BASH_COMMAND"' ERR

# ─────────────────────────────────────────────
# 0. CLIPBOARD ABSTRACTION
# ─────────────────────────────────────────────

clipboard_get() {
    local data
    if [[ -n "${WAYLAND_DISPLAY:-}" ]]; then
        log_debug "clipboard_get backend=wayland"
        data=$(wl-paste --no-newline 2>/dev/null || wl-paste 2>/dev/null || true)
    elif [[ -n "${DISPLAY:-}" ]]; then
        log_debug "clipboard_get backend=x11"
        data=$(xclip -selection clipboard -o 2>/dev/null || true)
    elif [[ "$(uname)" == "Darwin" ]]; then
        log_debug "clipboard_get backend=darwin"
        data=$(pbpaste)
    else
        log_debug "clipboard_get backend=none"
        echo "ERROR: No clipboard tool found" >&2; exit 1
    fi
    printf '%s' "$data"
}

clipboard_set() {
    # $1 = mime type (optional, default text/plain)
    local mime="${1:-text/plain}"
    local selection="${2:-clipboard}"
    local selection_args=()
    [[ "$selection" != primary ]] || selection_args+=(--primary)
    local payload
    payload=$(cat)
    log_debug "clipboard_set mime=$mime"
    log_data "clipboard_set_payload" "$payload"
    if [[ -n "${WAYLAND_DISPLAY:-}" ]]; then
        printf '%s' "$payload" | wl-copy "${selection_args[@]}" --type "$mime"
    elif [[ -n "${DISPLAY:-}" ]]; then
        printf '%s' "$payload" | xclip -selection "$selection" -t "$mime" -i
    elif [[ "$(uname)" == "Darwin" ]]; then
        printf '%s' "$payload" | pbcopy
    else
        echo "ERROR: No clipboard tool found" >&2; exit 1
    fi
}

die() {
    LOG_ENABLED=1
    local action="${CHOICE:-Transform clipboard}"
    action=${action%%"   "*}
    log_debug "failure action=$action reason=$1"
    printf '%s: %s\n' "$action" "$1" >&2
    notify-send -t 7000 -i error "$action" "$1" 2>/dev/null || true
    exit 1
}

# ─────────────────────────────────────────────
# 1. TRANSFORMATION MENU (ordered display list)
# ─────────────────────────────────────────────
# Format: "Display label" → function name
# Add new entries here; implement the function below.

declare -a MENU_LABELS=(
    "Unicode → ASCII                (curly quotes, em-dash, …)"
    "Shorthand to Emoji             (:smile: → 😄)"
    "Text to Slug                  (lowercase, ascii, hyphens)"
    "Markdown → Unicode             (bold/italic for LinkedIn)"
    "Markdown → Rich text           (paste into Docs, Notion)"
    "Markdown → HTML                (paste into WordPress)"
    "Markdown → Plain text          (strip all formatting)"
    "VTT to text                   (subtitles or file path)"
    "Markdown: Strip links          ([text](url) → text)"
    "Markdown: Strip <details>      (keep summary only)"
    "Markdown: Clean & reformat     (dprint)"
    "HTML → Markdown                (from clipboard HTML)"
    "Rich text → Markdown           (from clipboard HTML)"
    "Rich text → HTML               (from clipboard HTML)"
    "Rich text → Strip link paras"
    "URL: Decode                    (%20 → space, etc.)"
    "URL: Encode                    (space → %20, etc.)"
    "URL: Strip tracking params     (utm_, gclid, ref, …)"
    "URL: Open in ChatGPT           (ask AI)"
    "URL: Open in Claude            (ask AI)"
    "URL: Open in Google AI Mode    (ask AI)"
    "URL: Fetch page title          (url → [Title](url))"
    "Date → ISO 8601                (2026-02-28)"
    "Date → Long                    (Sat 28 Feb 2026)"
    "Date → Short US                (02/28/2026)"
)

declare -A MENU_FNS=(
    ["Unicode → ASCII                (curly quotes, em-dash, …)"]="transform_unicode_to_ascii"
    ["Shorthand to Emoji             (:smile: → 😄)"]="transform_shorthand_to_emoji"
    ["Text to Slug                  (lowercase, ascii, hyphens)"]="transform_text_to_slug"
    ["Markdown → Unicode             (bold/italic for LinkedIn)"]="transform_md_to_unicode"
    ["Markdown → Rich text           (paste into Docs, Notion)"]="transform_md_to_richtext"
    ["Markdown → HTML                (paste into WordPress)"]="transform_md_to_html"
    ["Markdown → Plain text          (strip all formatting)"]="transform_md_to_text"
    ["VTT to text                   (subtitles or file path)"]="transform_vtt_to_text"
    ["Markdown: Strip links          ([text](url) → text)"]="transform_strip_links"
    ["Markdown: Strip <details>      (keep summary only)"]="transform_strip_details"
    ["Markdown: Clean & reformat     (dprint)"]="transform_md_clean"
    ["HTML → Markdown                (from clipboard HTML)"]="transform_html_to_md"
    ["Rich text → Markdown           (from clipboard HTML)"]="transform_richtext_to_md"
    ["Rich text → HTML               (from clipboard HTML)"]="transform_richtext_to_html"
    ["Rich text → Strip link paras"]="transform_strip_link_paras"
    ["URL: Decode                    (%20 → space, etc.)"]="transform_url_decode"
    ["URL: Encode                    (space → %20, etc.)"]="transform_url_encode"
    ["URL: Strip tracking params     (utm_, gclid, ref, …)"]="transform_strip_tracking"
    ["URL: Open in ChatGPT           (ask AI)"]="transform_ask_chatgpt"
    ["URL: Open in Claude            (ask AI)"]="transform_ask_claude"
    ["URL: Open in Google AI Mode    (ask AI)"]="transform_ask_google_ai"
    ["URL: Fetch page title          (url → [Title](url))"]="transform_fetch_title"
    ["Date → ISO 8601                (2026-02-28)"]="transform_date_iso"
    ["Date → Long                    (Sat 28 Feb 2026)"]="transform_date_long"
    ["Date → Short US                (02/28/2026)"]="transform_date_us"
)

# ─────────────────────────────────────────────
# 2. PANDOC MARKDOWN FLAVOR
# Shared flags for all pandoc calls reading Markdown
# ─────────────────────────────────────────────
PANDOC_FROM="gfm-gfm_auto_identifiers+bracketed_spans+fenced_divs+subscript+superscript+hard_line_breaks"
PANDOC_HTML_FLAGS="--syntax-highlighting=none --wrap=none"

# ─────────────────────────────────────────────
# 3. TRANSFORMATIONS
# Each function reads INPUT (set globally below) and prints result to stdout.
# Special cases (rich-text clipboard target, browser open) are handled internally.
# ─────────────────────────────────────────────

normalize_text_to_ascii() {
    # anyascii handles a huge range: Cyrillic, CJK, emoji, typographic chars, etc.
    # Falls back to manual map for the most common typographic substitutions first
    # so we preserve intent (em-dash → hyphen with spaces, bullet -> hyphen, not asterisk).
    with_input_file uvx --offline --quiet --with anyascii python - <<'PYEOF'
import anyascii, re, sys
from pathlib import Path

BOTH_SPACED = '—―'      # Ensure 1 space on both sides of these hyphens
RIGHT_SPACED = '•⁃‣'    # Ensure 1 space to the right of these bullets
chars = BOTH_SPACED + RIGHT_SPACED

text = Path(sys.argv[1]).read_text(encoding='utf-8')
text = re.sub(
    rf'(?<=\S)(?=[{re.escape(BOTH_SPACED)}])'
    rf'|(?<=[{re.escape(chars)}])(?=\S)',
    ' ',
    text,
)
text = text.translate(str.maketrans(chars, '-' * len(chars)))

# anyascii for everything else
sys.stdout.write(anyascii.anyascii(text))
PYEOF
}

transform_unicode_to_ascii() {
    normalize_text_to_ascii
}

transform_shorthand_to_emoji() {
    with_input_file uvx --offline --quiet --with emoji python - <<'PYEOF'
import sys
from pathlib import Path

import emoji

text = Path(sys.argv[1]).read_text(encoding='utf-8')
sys.stdout.write(emoji.emojize(text, language='alias'))
PYEOF
}

transform_text_to_slug() {
    normalize_text_to_ascii \
        | tr '\r\n' '  ' \
        | LC_ALL=C tr '[:upper:]' '[:lower:]' \
        | LC_ALL=C sed -E 's/[^[:alnum:]]+/-/g; s/^-+//; s/-+$//'
}

transform_md_to_richtext() {
    # Converts **bold** etc into rich text in the text/html clipboard slot.
    # Google Docs, Notion, etc. will accept this as rich text on paste.
    # NOTE: This transform writes directly to clipboard (different MIME type).
    echo "$INPUT" | pandoc -f "$PANDOC_FROM" -t html $PANDOC_HTML_FLAGS | clipboard_set "text/html"
    SKIP_WRITE=1  # signal to main loop: clipboard already set
}

transform_md_to_html() {
    # Converts **bold** etc into <strong>bold</strong> HTML
    echo "$INPUT" | pandoc -f "$PANDOC_FROM" -t html $PANDOC_HTML_FLAGS
}

transform_md_to_text() {
    # pandoc's plain output is close but keeps some punctuation; pipe through
    # a quick sed to clean up remaining artifacts.
    echo "$INPUT" \
        | pandoc -f "$PANDOC_FROM" -t plain --wrap=none \
        | sed 's/\[\([^]]*\)\]([^)]*)/\1/g'  # catch any residual links
}

transform_vtt_to_text() {
    with_input_file uv run --no-project python - <<'PYEOF'
import html
import re
import sys
from pathlib import Path

text = Path(sys.argv[1]).read_text(encoding='utf-8-sig')
# Accept either copied VTT contents or a path copied from a file manager.
if '\n' not in text and not text.startswith('WEBVTT'):
    text = Path(text.strip()).expanduser().read_text(encoding='utf-8-sig')
if not re.match(r'WEBVTT(?:\s|$)', text):
    raise ValueError('Expected WEBVTT contents or a VTT file path')

stamp = r'(?:\d+:)?\d{2}:\d{2}\.\d{3}'
timing = re.compile(rf'^({stamp})\s+-->\s+({stamp})(?:\s|$)')
rolling = bool(re.search(rf'<{stamp}>', text))

def seconds(value):
    total = 0.0
    for part in value.split(':'):
        total = total * 60 + float(part)
    return total

cues = []
body = []
times = None
skip = False
lines = text.splitlines()
for i, line in enumerate(lines):
    line = line.strip()
    if re.match(r'^(NOTE|STYLE|REGION)(?:\s|$)', line):
        skip = True
    if not line:
        skip = False
        continue
    if skip:
        continue
    match = timing.match(line)
    if match:
        if times is not None:
            cues.append((*times, ' '.join(body)))
        times = tuple(seconds(value) for value in match.groups())
        body = []
    elif times is not None:
        # Cue identifiers precede timing lines; YouTube also leaves blank lines
        # between timings and payloads, so blank-line splitting loses speech.
        if i + 1 < len(lines) and timing.match(lines[i + 1].strip()):
            continue
        body.append(line)
if times is not None:
    cues.append((*times, ' '.join(body)))
if not cues:
    raise ValueError('No VTT cues found')

paragraphs = []
words = []
previous = []
previous_end = -1.0
previous_speaker = None
for start, end, payload in cues:
    # Keep source speaker labels, without inventing speakers or punctuation.
    payload = re.sub(r'<v(?:\.[^\s>]+)*\s+([^>]+)>', r'\1: ', payload)
    speaker = re.match(r'^([^<>:]+): ', payload)
    speaker = speaker[1] if speaker else None
    if speaker:
        payload = payload[len(speaker) + 2:]
    current = html.unescape(re.sub(r'<[^>]*>', '', payload)).split()
    if not current:
        continue
    fresh = current
    # Only collapse adjacent rolling/overlapping cues, never global repeats.
    if speaker == previous_speaker and (start < previous_end or (rolling and start <= previous_end + 0.05)):
        for size in range(min(len(previous), len(current)), 0, -1):
            if previous[-size:] == current[:size]:
                fresh = current[size:]
                break
    if fresh:
        if words and (start - previous_end >= 2 or speaker != previous_speaker
                      or (len(words) >= 100 and re.search(r'[.!?][\"\u201d\u2019)]*$', words[-1]))):
            paragraphs.append(' '.join(words))
            words = []
        if not words and speaker:
            words.append(html.unescape(speaker) + ':')
        words.extend(fresh)
    previous, previous_end, previous_speaker = current, end, speaker
if words:
    paragraphs.append(' '.join(words))
print('\n\n'.join(paragraphs))
PYEOF
}

transform_strip_tracking() {
    with_input_file uvx python - <<'PYEOF'
import re
import sys
from pathlib import Path
from urllib.parse import parse_qsl, urlencode, urlparse

STRIP_PREFIXES = ('utm_', 'gclid', 'fbclid', 'mc_', 'igshid', 'msclkid')
STRIP_EXACT    = {'ref', 'source', 'yclid', 's_kwcid', 'dclid', 'rcm'}
URL_PATTERN = re.compile(r'''https?://[^\s<>\[\]"'`]+''')

def clean_url(match):
    url = match.group()
    suffix = ''
    while url[-1] in '.,;:!?':
        url, suffix = url[:-1], url[-1] + suffix
    for opening, closing in (('(', ')'), ('{', '}')):
        while url.endswith(closing) and url.count(closing) > url.count(opening):
            url, suffix = url[:-1], closing + suffix

    parsed = urlparse(url)
    params = parse_qsl(parsed.query)
    kept = [
        (key, value) for key, value in params
        if not any(key.startswith(prefix) for prefix in STRIP_PREFIXES)
        and key not in STRIP_EXACT
    ]
    if kept == params:
        return url + suffix
    return parsed._replace(query=urlencode(kept)).geturl() + suffix


text = Path(sys.argv[1]).read_text(encoding='utf-8')
sys.stdout.write(URL_PATTERN.sub(clean_url, text))
PYEOF
}

transform_url_decode() {
    echo "$INPUT" | uvx python -c "
import sys
from urllib.parse import unquote_plus
sys.stdout.write(unquote_plus(sys.stdin.read().strip()))
"
}

transform_url_encode() {
    printf '%s' "$INPUT" | uri_encode_stdin
}

transform_fetch_title() {
    local encoded title
    encoded=$(printf '%s' "$INPUT" | uri_encode_stdin)
    title=$(curl -s "https://api.microlink.io/?url=${encoded}" | jq -r '.data.title')
    echo "[$title]($INPUT)"
    notify-send -t 4000 -i dialog-information "Fetched title" "$title" 2>/dev/null || true
}

transform_date_iso() {
    date -d "$INPUT" +"%Y-%m-%dT%H:%M:%S%z"
}

transform_date_long() {
    date -d "$INPUT" +"%a %d %b %Y"
}

transform_date_us() {
    date -d "$INPUT" +"%m/%d/%Y"
}

# ── STUBS — replace body with real implementation ─────────────────

transform_md_to_unicode() {
    # LinkedIn bold: map ASCII letters/digits to Mathematical Sans-Serif Bold block.
    # Italic: Mathematical Sans-Serif Italic block.
    echo "$INPUT" | unidown -i - | uv run --no-project python -c '
import sys
ranges = ((0x1D400, 0x1D5D4, 26), (0x1D41A, 0x1D5EE, 26), (0x1D7CE, 0x1D7EC, 10))
print(sys.stdin.read().translate({src + i: dst + i for src, dst, size in ranges for i in range(size)}), end="")
'
}

transform_strip_links() {
    # Inline striplinks.py behavior: strip Markdown/HTML links and images.
    with_input_file uvx --offline --quiet --with beautifulsoup4 python - <<'PYEOF'
import re
import sys
from pathlib import Path
from bs4 import BeautifulSoup

content = Path(sys.argv[1]).read_text(encoding='utf-8')

# 1. Strip Markdown Images: ![alt](url) -> alt. Allow empty alt text with * instead of +
content = re.sub(r"!\[([^\]]*)\]\([^\)]+\)", r"\1", content)

# 2. Strip Markdown Links: [text](url) -> text
content = re.sub(r"\[([^\]]*)\]\([^\)]+\)", r"\1", content)

# 3. Parse HTML
soup = BeautifulSoup(content, "html.parser")

# 4. Strip HTML Images: <img src="..." alt="text"> -> text. Replace the tag with 'alt' attribute
for img in soup.find_all("img"):
    alt_text = img.get("alt", "")
    alt_text = "" if alt_text is None or not isinstance(alt_text, str) else alt_text
    img.replace_with(alt_text)

# 5. Strip HTML Links: <a href="...">text</a> -> text. unwrap() removes tag, keeps inner text/formatting
for anchor in soup.find_all("a"):
    anchor.unwrap()

print(soup.decode(formatter=None), end="")
PYEOF
}

transform_strip_details() {
    # Remove full <details> blocks.
    with_input_file uvx python - <<'PYEOF'
import re
import sys
from pathlib import Path

content = Path(sys.argv[1]).read_text(encoding='utf-8')
tag = 'details'
escaped_tag = re.escape(tag)
open_tag = rf"<{escaped_tag}\b(?:\"[^\"]*\"|'[^']*'|[^'\">])*?>"
close_tag = rf"</{escaped_tag}\s*>"
pair_pattern = re.compile(rf"{open_tag}.*?{close_tag}", re.IGNORECASE | re.DOTALL)
self_closing_pattern = re.compile(
    rf"<{escaped_tag}\b(?:\"[^\"]*\"|'[^']*'|[^'\">])*?/>", re.IGNORECASE
)

content = pair_pattern.sub("", content)
content = self_closing_pattern.sub("", content)

print(content, end="")
PYEOF
}

transform_md_clean() {
    # Clean Markdown only (no dprint, no temp files).
    printf '%s' "$INPUT" | uv run "$SCRIPT_DIR/../clean_markdown.py" /dev/stdin
}

clipboard_get_html() {
    local html_content="" targets
    if [[ -n "${WAYLAND_DISPLAY:-}" ]]; then
        html_content=$(wl-paste --type text/html --no-newline 2>/dev/null || wl-paste --type text/html 2>/dev/null || true)
    elif [[ -n "${DISPLAY:-}" ]]; then
        # Some X11 owners return text for a target they never advertised.
        targets=$(xclip -selection clipboard -t TARGETS -o 2>/dev/null || true)
        if grep -Fxq 'text/html' <<< "$targets"; then
            html_content=$(xclip -selection clipboard -t text/html -o 2>/dev/null || true)
        fi
    fi
    printf '%s' "$html_content"
}

html_to_markdown() {
    mise x -- deno eval '
import { NodeHtmlMarkdown } from "npm:node-html-markdown";
const html = await new Response(Deno.stdin.readable).text();
const options = { bulletMarker: "-", useLinkReferenceDefinitions: false };
await Deno.stdout.write(new TextEncoder().encode(NodeHtmlMarkdown.translate(html, options)));
'
}

transform_html_to_md() {
    # Prefer clipboard HTML when present, but fall back to plain text input so
    # copied raw HTML still works when the clipboard only exposes text/plain.
    local html_content
    html_content=$(clipboard_get_html)
    if [[ -z "$html_content" ]]; then
        html_content="$INPUT"
    fi
    [[ -z "$html_content" ]] && die "No HTML content in clipboard."
    printf '%s' "$html_content" | html_to_markdown
}

transform_richtext_to_md() {
    transform_html_to_md
}

transform_richtext_to_html() {
    # Read HTML through the shared clipboard abstraction.
    local html_content
    html_content=$(clipboard_get_html)
    [[ -z "$html_content" ]] && die "No HTML content in clipboard. Copy rich text first."
    printf '%s' "$html_content"
}

transform_strip_link_paras() {
    local html_content transformed
    html_content=$(clipboard_get_html)
    [[ -z "$html_content" ]] && die "No HTML content in clipboard. Copy rich text first."
    INPUT="$html_content"
    transformed=$(with_input_file uv run --isolated --no-project --python 3.14 python - <<'PYEOF'
import re
import sys
from pathlib import Path

html = Path(sys.argv[1]).read_text(encoding='utf-8')
li_pattern = re.compile(r'(<li\b[^>]*>)(.*?)(</li\s*>)', re.IGNORECASE | re.DOTALL)
p_pattern = re.compile(r'^(\s*)<p\b[^>]*>((?:(?!</p\s*>).)*)</p>(\s*)$', re.IGNORECASE | re.DOTALL)
span_pattern = re.compile(r'^(\s*)<span\b[^>]*>((?:(?!</span\s*>).)*)</span>(\s*)$', re.IGNORECASE | re.DOTALL)

def unwrap_list_paragraph(match):
    content = match.group(2)
    paragraph = p_pattern.fullmatch(content)
    if not paragraph:
        return match.group(0)

    body = paragraph.group(2)
    span = span_pattern.fullmatch(body)
    if span:
        body = span.group(2)
    return match.group(1) + paragraph.group(1) + body + paragraph.group(3) + match.group(3)

sys.stdout.write(li_pattern.sub(unwrap_list_paragraph, html))
PYEOF
)
    printf '%s' "$transformed" | clipboard_set "text/html"
    SKIP_WRITE=1
}

transform_ask_chatgpt() {
    local encoded url
    encoded=$(printf '%s' "$INPUT" | uri_encode_stdin)
    url="https://chatgpt.com/?q=${encoded}"
    echo "$url"
    xdg-open "$url" 2>/dev/null || open "$url" 2>/dev/null
}

transform_ask_claude() {
    local encoded url
    encoded=$(printf '%s' "$INPUT" | uri_encode_stdin)
    url="https://claude.ai/new?q=${encoded}"
    echo "$url"
    xdg-open "$url" 2>/dev/null || open "$url" 2>/dev/null
}

transform_ask_google_ai() {
    local encoded url
    encoded=$(printf '%s' "$INPUT" | uri_encode_stdin)
    url="https://www.google.com/search?udm=50&q=${encoded}"
    echo "$url"
    xdg-open "$url" 2>/dev/null || open "$url" 2>/dev/null
}

# ─────────────────────────────────────────────
# 4. MAIN
# ─────────────────────────────────────────────

main() {
    local direct_html=0
    local menu_status=0
    if [[ "${1:-}" == --help || "${1:-}" == -h ]]; then
        printf 'Usage: rofi-clip.sh [--html-to-markdown]\nWithout arguments, opens the transform menu.\n--html-to-markdown converts clipboard HTML directly and updates both selections.\n'
        return
    fi
    [[ $# -eq 0 || ( $# -eq 1 && "$1" == --html-to-markdown ) ]] || die "Usage: rofi-clip.sh [--html-to-markdown]"
    bootstrap_tool_paths
    log_debug "run_start cwd=$(pwd) user=${USER:-unknown} shell=${SHELL:-unknown} display=${DISPLAY:-} wayland=${WAYLAND_DISPLAY:-}"
    log_runtime_deps

    if [[ $# -eq 1 ]]; then
        direct_html=1
        CHOICE="HTML → Markdown                (from clipboard HTML)"
        INPUT=$(clipboard_get_html)
        if [[ -z "$INPUT" ]]; then
            INPUT=$(clipboard_get)
            [[ "$INPUT" =~ \<[[:alpha:]][^\>]*\> ]] ||
                die "Copy rich text from a browser or editor, or copy raw HTML markup, then retry."
        fi
    else
        INPUT=$(clipboard_get)
        [[ -n "$INPUT" ]] || die "Copy text to the clipboard, then retry."
    fi
    log_data "clipboard_input" "$INPUT"

    if [[ "$direct_html" -eq 0 ]]; then
        # Present menu
        CHOICE=$(printf '%s\n' "${MENU_LABELS[@]}" \
            | rofi -dmenu \
                   -p "Transform clipboard" \
                   -i -no-custom \
                   -theme-str 'window {width: 60%;} listview {lines: 20;}' \
            ) || menu_status=$?
        [[ "$menu_status" -ne 1 ]] || return 0  # Rofi's cancellation status.
        [[ "$menu_status" -eq 0 ]] || die "Could not open the clipboard menu (exit $menu_status)."
    fi
    if [[ -z "$CHOICE" ]]; then
        log_debug "menu_dismissed"
        exit 0
    fi
    log_debug "choice=$CHOICE"

    FN="${MENU_FNS[$CHOICE]:-}"
    [[ -z "$FN" ]] && die "No handler for: $CHOICE"
    log_debug "handler=$FN"

    SKIP_WRITE=0

    # Run transform in current shell; capture output while preserving side effects
    # (e.g., SKIP_WRITE=1 inside handlers like transform_md_to_richtext).
    RESULT_FILE=$(mktemp)
    STDERR_FILE=$(mktemp)
    if "$FN" > "$RESULT_FILE" 2> "$STDERR_FILE"; then
        TRANSFORM_STATUS=0
    else
        TRANSFORM_STATUS=$?
    fi
    RESULT=$(<"$RESULT_FILE")
    TRANSFORM_STDERR=$(<"$STDERR_FILE")
    log_debug "transform_status=$TRANSFORM_STATUS skip_write=$SKIP_WRITE"
    log_data "transform_stdout" "$RESULT"
    if [[ -n "$TRANSFORM_STDERR" ]]; then
        log_data "transform_stderr" "$TRANSFORM_STDERR"
    fi
    rm -f "$RESULT_FILE"
    rm -f "$STDERR_FILE"

    if [[ "$TRANSFORM_STATUS" -ne 0 ]]; then
        LOG_ENABLED=1
        log_debug "transform_error choice=$CHOICE handler=$FN status=$TRANSFORM_STATUS"
        log_data "transform_stdout" "$RESULT"
        log_data "transform_stderr" "$TRANSFORM_STDERR"
        log_stack_trace
        die "The transform exited with status $TRANSFORM_STATUS. See $DEBUG_LOG"
    fi

    # Write result back to clipboard (unless transform did it directly)
    if [[ "$SKIP_WRITE" -eq 0 ]]; then
        log_debug "clipboard_write mode=text/plain"
        echo -n "$RESULT" | clipboard_set "text/plain"
        if [[ "$direct_html" -eq 1 ]]; then
            printf '%s' "$RESULT" | clipboard_set "text/plain" primary
        fi
    else
        log_debug "clipboard_write skipped_by_handler=1"
    fi

    mkdir -p "$(dirname "$ACTIVATION_LOG")"
    printf '%s\t%s\n' "$(date --iso-8601=seconds)" "$CHOICE" >> "$ACTIVATION_LOG"
    log_debug "run_end success=1"
}

if [[ "${BASH_SOURCE[0]}" == "$0" ]]; then
    main "$@"
fi
