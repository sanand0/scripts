"""Read confirmed metadata-only renames from the browser extension's raw events."""

import json
from pathlib import Path
import re
from typing import Literal

from conversation_backup_cache import cached_file

UUID = r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}"
ROUTES = {
    "chatgpt": (re.compile(rf"/backend-api/conversation/id/(?P<id>{UUID})/rename", re.I), "POST", "title"),
    "claude": (re.compile(rf"/api/organizations/(?P<org>{UUID})/chat_conversations/(?P<id>{UUID})", re.I), "PUT", "name"),
}


def retitle_markdown(data: bytes, title: str) -> bytes:
    """Change only a recognized title line, preserving the rest of the file verbatim."""
    if data.removeprefix(b"\xef\xbb\xbf").startswith((b"---\n", b"---\r\n")):
        header = re.split(rb"\r?\n---(?:\r?\n|$)", data, maxsplit=1)[0]
        match = re.search(rb"^(title: [^\r\n]*)", header, re.M)
        line = f"title: {json.dumps(title, ensure_ascii=False)}".encode()
    else:
        match = re.match(rb"(?:\xef\xbb\xbf)?(# [^\r\n]*)", data)
        line = f"# {' '.join(title.splitlines())}".encode()
    if match:
        start, end = match.span(1)
        return data[:start] + line + data[end:]
    return data


def read_rename(directory: Path, site: str) -> dict | Literal[False] | None:
    path, method, field = ROUTES[site]
    try:
        first = json.loads((directory / "00000.json").read_bytes())
        match = path.fullmatch(first.get("path", ""))
        if not match or first.get("method") != method:
            return False
        request = first.get("request")
        if (first.get("kind") != "start" or first.get("queryKeys") or
            not isinstance(request, dict) or set(request) != {field} or
            not isinstance(request[field], str) or not (title := request[field].strip())):
            return None
        parts = [json.loads(p.read_bytes()) for p in sorted(directory.glob("[0-9]*.json"))]
        if not parts or any(
            part.get("index") != i or any(part.get(k) != first.get(k) for k in ("captureId", "path", "method", "startedAt"))
            for i, part in enumerate(parts)
        ):
            return None
        end = parts[-1]
        headers = [part.get("status") for part in parts if part.get("kind") == "headers"]
        started, finished = first.get("startedAt"), end.get("finishedAt")
        if (end.get("kind") != "end" or headers not in ([200], [202], [204]) or
            (end.get("complete") is not True and headers != [204]) or
            type(started) is not int or type(finished) is not int or not 0 < started <= finished):
            return None
        body = "".join(part["text"] for part in parts if part.get("kind") == "chunk")
        reply = json.loads(body) if body.strip() else {}
        if not isinstance(reply, dict) or reply.get("success") is False:
            return None
        ids = match.groupdict()
        if site == "claude":
            if reply.get("uuid") != ids["id"] or reply.get("name") != request[field] or reply.get("is_temporary"):
                return None
        elif (reply.get("conversation_id", reply.get("id", ids["id"])) != ids["id"] or
              reply.get("title", request[field]) != request[field] or reply.get("is_temporary_chat")):
            return None
        return dict(**ids, title=title, startedAt=started, finishedAt=finished)
    except (OSError, ValueError, TypeError, KeyError, AttributeError):
        return None


def captured_renames(events: Path, site: str, previous: dict, current: dict) -> dict:
    """Cache immutable event groups and hold concurrent renames to different titles."""
    latest = {}
    for start in events.glob("*/00000.json"):
        rename = cached_file(start.parent, previous, current, lambda directory: read_rename(directory, site))
        if rename is None:
            # A fragment can finish writing in an already-created file.
            current.pop(start.parent.name)
        elif rename:
            key = (rename.get("org"), rename["id"])
            latest.setdefault(key, []).append(rename)
    result = {}
    for key, renames in latest.items():
        newest = max(renames, key=lambda rename: (rename["startedAt"], rename["finishedAt"]))
        if not any(rename["finishedAt"] >= newest["startedAt"] and rename["title"] != newest["title"] for rename in renames):
            result[key] = newest
    return result
