#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.12"
# dependencies = ["typer>=0.12", "websockets>=15", "tzdata; sys_platform == 'win32'"]
# ///
"""Back up WhatsApp Web conversations through Chrome DevTools Protocol.

Daily run logs are in ~/.cache/sanand-scripts/backupwhatsapp/:
  monthly YYYY-MM-runs.jsonl event logs, latest.json, and diagnostic ZIPs.
History scans traverse overlapping viewports so virtualized messages render.
Incomplete scans leave that conversation unchanged when history cannot load or
the --max-scroll-rounds limit is reached.
Invalid backup JSONL stops the run with its file and line number; repair or
restore the file before retrying. Malformed records are never silently skipped.
All top-level backups are checked before connecting to CDP. Keep search results
and investigation output in /tmp/, never in conversation backup files.

Examples:
  backupwhatsapp.py --limit 5 --format jsonl > /tmp/whatsapp-run.jsonl
  backupwhatsapp.py --conversation "Family" --conversation "Notes" --format jsonl
  backupwhatsapp.py --conversation "TDS | Sept 2026" --since 2026-10-23
  backupwhatsapp.py --since 2026-05-01 --until 2026-05-17 --limit 20 | moor
  backupwhatsapp.py --describe | jaq .
"""

from __future__ import annotations

import asyncio
import base64
import datetime as dt
import hashlib
import json
import os
import re
import sys
import time
from pathlib import Path
from typing import Any
from urllib.parse import urlparse
from urllib.request import urlopen
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import typer
import websockets

# The archived script imports a helper from the repository root.
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import sanand_observability as obs

app = typer.Typer(add_completion=False, help=__doc__)

OUT_DIR = Path("~/Documents/data/whatsapp").expanduser()
CACHE_DIR = Path("~/.cache/sanand-scripts/backupwhatsapp").expanduser()
SCRAPER = Path("/home/sanand/code/tools/whatsappscraper/whatsappscraper.min.js")
CDP_URL = "http://localhost:9222"
CHAT_LIST_SELECTOR = "#pane-side"
MAIN_SELECTOR = "div#main"
INCREMENTAL_SORT_SAFETY = 4
INCREMENTAL_LOOKBACK_DAYS = 3
INCREMENTAL_PAST_CUTOFF_PAGES = 2
CHAT_LIST_SCROLL_PAGE_FACTOR = 0.8
RUN_FIELDS = {"scrapedAt"}
METADATA_FIELDS = {"conversationTitle", "conversationId", "userId"}


class _UnsupportedLocator:
    async def aria_snapshot(self, timeout: int = 0) -> str:
        raise NotImplementedError("ARIA snapshots are unavailable through the lightweight CDP client")


class CDPPage:
    """Small direct-CDP page adapter for the operations this script needs.

    Connecting Playwright at the browser target can stall when another CDP client
    already auto-attached to many tabs. A page-target WebSocket remains independent
    and avoids taking ownership of (or closing) the user's browser.
    """

    def __init__(self, socket: Any, url: str, browser_version: str) -> None:
        self.socket = socket
        self.url = url
        self.browser_version = browser_version
        self.command_id = 0

    async def command(self, method: str, *, timeout: int = 120, **params: Any) -> dict[str, Any]:
        self.command_id += 1
        command_id = self.command_id
        await self.socket.send(compact_json({"id": command_id, "method": method, "params": params}))
        try:
            async with asyncio.timeout(timeout):
                while True:
                    response = json.loads(await self.socket.recv())
                    if response.get("id") != command_id:
                        continue
                    if response.get("error"):
                        raise RuntimeError(f"CDP {method}: {response['error'].get('message', response['error'])}")
                    return response.get("result") or {}
        except TimeoutError as exc:
            raise TimeoutError(f"CDP {method} did not respond within {timeout}s") from exc

    async def evaluate(self, expression: str, arg: Any = ..., *, timeout: int = 120) -> Any:
        source = f"({expression})()" if arg is ... else f"({expression})({compact_json(arg)})"
        result = await self.command("Runtime.evaluate", timeout=timeout, expression=source, awaitPromise=True, returnByValue=True, userGesture=True)
        if details := result.get("exceptionDetails"):
            exception = details.get("exception") or {}
            raise RuntimeError(exception.get("description") or details.get("text") or "JavaScript evaluation failed")
        return (result.get("result") or {}).get("value")

    async def eval_on_selector(self, selector: str, expression: str) -> Any:
        source = f"(selector => ({expression})(document.querySelector(selector)))({compact_json(selector)})"
        result = await self.command("Runtime.evaluate", expression=source, awaitPromise=True, returnByValue=True, userGesture=True)
        if details := result.get("exceptionDetails"):
            exception = details.get("exception") or {}
            raise RuntimeError(exception.get("description") or details.get("text") or "JavaScript evaluation failed")
        return (result.get("result") or {}).get("value")

    async def wait_for_selector(self, selector: str, timeout: int) -> None:
        deadline = time.monotonic() + timeout / 1000
        while time.monotonic() < deadline:
            if await self.evaluate("selector => Boolean(document.querySelector(selector))", selector):
                return
            await asyncio.sleep(0.1)
        raise TimeoutError(f"selector not found after {timeout}ms: {selector}")

    async def wait_for_timeout(self, timeout: int) -> None:
        await asyncio.sleep(timeout / 1000)

    async def title(self) -> str:
        return await self.evaluate("() => document.title")

    def locator(self, selector: str) -> _UnsupportedLocator:
        return _UnsupportedLocator()

    def on(self, event: str, callback: Any) -> None:
        # Runtime events are deliberately not enabled: they can contain private
        # chat text, while command failures still flow through observability.
        return None

    async def close(self) -> None:
        await self.socket.close()


def cdp_http_base(cdp_url: str) -> str:
    parsed = urlparse(cdp_url)
    if parsed.scheme not in {"http", "https", "ws", "wss"} or not parsed.netloc:
        raise ValueError(f"invalid CDP URL: {cdp_url}")
    scheme = {"ws": "http", "wss": "https"}.get(parsed.scheme, parsed.scheme)
    return f"{scheme}://{parsed.netloc}"


async def connect_whatsapp_page(cdp_url: str) -> CDPPage:
    base = cdp_http_base(cdp_url)

    def fetch(path: str) -> Any:
        with urlopen(f"{base}{path}", timeout=5) as response:
            return json.load(response)

    version, targets = await asyncio.gather(asyncio.to_thread(fetch, "/json/version"), asyncio.to_thread(fetch, "/json/list"))
    target = next((item for item in targets if "web.whatsapp.com" in item.get("url", "") and item.get("webSocketDebuggerUrl")), None)
    if not target:
        raise RuntimeError("No WhatsApp Web tab found. Open https://web.whatsapp.com/ in a CDP-enabled browser first.")
    socket = await websockets.connect(target["webSocketDebuggerUrl"], max_size=None, open_timeout=10)
    return CDPPage(socket, target["url"], version.get("Browser") or "")
CHAT_ID_JS = r"""
(root) => {
  const seen = new WeakSet();
  const normalize = (value) => {
    const text = String(value || "").replace(/\u200b/g, "").trim();
    if (!text) return "";
    const match = text.match(/^([^@\s]+@(?:c\.us|g\.us|lid))$/i);
    if (match) return match[1];
    if (/^[a-z0-9._:-]{6,}$/i.test(text)) return text;
    return "";
  };
  const fromChat = (chat) => normalize(chat?.__x_id?._serialized || chat?.id?._serialized || chat?.__x_id?.user || chat?.id?.user);
  const scan = (value, depth = 0) => {
    if (!value || depth > 6) return "";
    if (typeof value === "string") return "";
    if (typeof value !== "object" && typeof value !== "function") return "";
    if (seen.has(value)) return "";
    seen.add(value);
    const direct = fromChat(value);
    if (direct) return direct;
    for (const key of Object.getOwnPropertyNames(value).slice(0, 80)) {
      if (/^(child|sibling|return|alternate|stateNode|_debug|dependencies|memoizedState|updateQueue|ref|refs|containerInfo)$/i.test(key)) continue;
      let next;
      try { next = value[key]; } catch { continue; }
      if (/^(chat|contact|contactId|wid|jid|id|__x_id)$/i.test(key)) {
        const id = fromChat(next) || normalize(next?._serialized || next?.user || next);
        if (id) return id;
      }
      const found = scan(next, depth + 1);
      if (found) return found;
    }
    return "";
  };
  for (const selector of [
    "[data-chat-id]",
    "[data-contact-id]",
    "[data-jid]",
    "#main header [data-chat-id]",
    "#main header [data-contact-id]",
    "#main header [data-jid]",
  ]) {
    const node = (root || document).querySelector?.(selector);
    const id = normalize(node?.getAttribute("data-chat-id") || node?.getAttribute("data-contact-id") || node?.getAttribute("data-jid"));
    if (id) return id;
  }
  for (const node of [root, root?.querySelector?.("header"), document.querySelector("div#main header")].filter(Boolean)) {
    for (const prop of Object.getOwnPropertyNames(node).filter((key) => /reactFiber|reactProps/i.test(key))) {
      const id = scan(node[prop]);
      if (id) return id;
    }
  }
  return "";
}
"""
CHAT_LIST_JS = r"""
() => {
  const pane = document.querySelector("#pane-side");
  if (!pane) return { error: "WhatsApp chat list not found. Open https://web.whatsapp.com/ first." };
  const chatIdFor = %CHAT_ID_JS%;
  const browserTimeZone = Intl.DateTimeFormat().resolvedOptions().timeZone || "";
  const pad = (value) => String(value).padStart(2, "0");
  const localDay = (date) => `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}`;
  const endOfDay = (date) => new Date(date.getFullYear(), date.getMonth(), date.getDate(), 23, 59, 59, 0);
  const parseClock = (text) => {
    const match = String(text || "").trim().match(/^(\d{1,2}):(\d{2})(?:\s?([ap]m))?$/i);
    if (!match) return null;
    let hours = Number(match[1]);
    const minutes = Number(match[2]);
    const meridiem = match[3]?.toLowerCase();
    if (meridiem) {
      hours %= 12;
      if (meridiem === "pm") hours += 12;
    }
    return { hours, minutes };
  };
  const monthNames = "jan|january|feb|february|mar|march|apr|april|may|jun|june|jul|july|aug|august|sep|sept|september|oct|october|nov|november|dec|december";
  const parseListTime = (value) => {
    const text = String(value || "").trim();
    if (!text) return {};
    const now = new Date();
    const clock = parseClock(text);
    if (clock) {
      const date = new Date(now.getFullYear(), now.getMonth(), now.getDate(), clock.hours, clock.minutes, 0, 0);
      return { iso: date.toISOString(), localDay: localDay(date) };
    }
    if (/^today$/i.test(text)) {
      const date = endOfDay(now);
      return { iso: date.toISOString(), localDay: localDay(date) };
    }
    if (/^yesterday$/i.test(text)) {
      const date = endOfDay(new Date(now.getFullYear(), now.getMonth(), now.getDate() - 1));
      return { iso: date.toISOString(), localDay: localDay(date) };
    }
    const weekdays = ["sunday", "monday", "tuesday", "wednesday", "thursday", "friday", "saturday"];
    const weekday = weekdays.indexOf(text.toLowerCase());
    if (weekday >= 0) {
      const days = (now.getDay() - weekday + 7) % 7 || 7;
      const date = endOfDay(new Date(now.getFullYear(), now.getMonth(), now.getDate() - days));
      return { iso: date.toISOString(), localDay: localDay(date) };
    }
    const numeric = text.match(/^(\d{1,2})[/-](\d{1,2})(?:[/-](\d{2,4}))?$/);
    if (numeric) {
      let year = numeric[3] ? Number(numeric[3]) : now.getFullYear();
      if (year < 100) year += 2000;
      const date = endOfDay(new Date(year, Number(numeric[2]) - 1, Number(numeric[1])));
      return { iso: date.toISOString(), localDay: localDay(date) };
    }
    const month = text.match(new RegExp(`^(${monthNames})\\s+(\\d{1,2})$`, "i"));
    if (month) {
      const date = endOfDay(new Date(`${month[1]} ${month[2]}, ${now.getFullYear()}`));
      if (!Number.isNaN(date.getTime())) return { iso: date.toISOString(), localDay: localDay(date) };
    }
    return {};
  };
  const unreadFor = (row) => {
    const label = [
      row.getAttribute("aria-label") || "",
      ...[...row.querySelectorAll("[aria-label]")].map((node) => node.getAttribute("aria-label") || ""),
    ].join(" ");
    const unread = /\bunread\b/i.test(label);
    const count = label.match(/(\d+)\s+unread/i);
    return { unread, unreadCount: count ? Number(count[1]) : (unread ? 1 : 0), unreadText: label.trim() };
  };
  const paneRect = pane.getBoundingClientRect();
  const rows = [...pane.querySelectorAll('[role="listitem"], [role="row"]')]
    .filter((row) => {
      const rect = row.getBoundingClientRect();
      return row.offsetParent && row.innerText.trim() && rect.bottom > paneRect.top && rect.top < paneRect.bottom;
    });
  const timePattern = new RegExp(`^(?:\\d{1,2}:\\d{2}(?:\\s?[ap]m)?|today|yesterday|monday|tuesday|wednesday|thursday|friday|saturday|sunday|\\d{1,2}[/-]\\d{1,2}(?:[/-]\\d{2,4})?|(?:${monthNames})\\s+\\d{1,2})$`, "i");
  return {
    scrollTop: pane.scrollTop,
    clientHeight: pane.clientHeight,
    scrollHeight: pane.scrollHeight,
    browserTimeZone,
    chats: rows.map((row, index) => {
      const lines = row.innerText.split(/\n+/).map((line) => line.trim()).filter(Boolean);
      const titled = [...row.querySelectorAll("[title]")]
        .map((node) => node.getAttribute("title") || "")
        .map((text) => text.trim())
        .filter((text) => text && !timePattern.test(text));
      const title = titled[0] || lines.find((line) => !timePattern.test(line)) || "";
      const lastActiveText = [...lines].reverse().find((line) => timePattern.test(line)) || "";
      const conversationId = chatIdFor(row);
      const parsed = parseListTime(lastActiveText);
      const unread = unreadFor(row);
      return {
        index,
        title,
        conversationId,
        lastActiveText,
        lastActiveTime: parsed.iso || "",
        lastActiveDay: parsed.localDay || "",
        browserTimeZone,
        ...unread,
        preview: lines.slice(0, 5).join(" | "),
      };
    }).filter((chat) => chat.title),
  };
}
""".replace("%CHAT_ID_JS%", CHAT_ID_JS)
CLICK_CHAT_JS = r"""
({ title, conversationId }) => {
  const pane = document.querySelector("#pane-side");
  const chatIdFor = %CHAT_ID_JS%;
  const paneRect = pane.getBoundingClientRect();
  const rows = [...pane.querySelectorAll('[role="listitem"], [role="row"]')].filter((row) => {
    const rect = row.getBoundingClientRect();
    return row.offsetParent && rect.bottom > paneRect.top && rect.top < paneRect.bottom;
  });
  const row = rows.find((candidate) => conversationId && chatIdFor(candidate) === conversationId)
    || rows.find((candidate) => [...candidate.querySelectorAll("[title]")].some((node) => node.getAttribute("title") === title));
  const titleNode = row?.querySelector(`[title="${CSS.escape(title)}"]`) || row?.querySelector("[title]") || row;
  if (!titleNode || !row) return false;
  titleNode.scrollIntoView({ block: "center" });
  for (const target of [titleNode, row]) {
    target.dispatchEvent(new MouseEvent("mousedown", { bubbles: true, cancelable: true, view: window }));
    target.dispatchEvent(new MouseEvent("mouseup", { bubbles: true, cancelable: true, view: window }));
    target.click();
  }
  return true;
}
""".replace("%CHAT_ID_JS%", CHAT_ID_JS)
SCROLL_HISTORY_JS = r"""
async ({ cutoff, fallbackTime, maxMessages, maxRounds, settleMs, images, knownMedia }) => {
  const sleep = (ms) => new Promise((done) => setTimeout(done, ms));
  const seen = Object.create(null);
  const richness = (value) => {
    if (value === null || value === undefined || value === "" || value === false) return 0;
    if (typeof value === "string") return value.length;
    if (Array.isArray(value)) return value.length;
    if (typeof value === "object") return Object.keys(value).length;
    return 1;
  };
  const merge = (oldRow, newRow) => {
    const row = { ...(oldRow || {}) };
    for (const [key, value] of Object.entries(newRow)) {
      if (richness(value) >= richness(row[key])) row[key] = value;
    }
    return row;
  };
  const parseClock = (value) => {
    const match = String(value || "").trim().match(/^(\d{1,2}):(\d{2})(?:\s*([ap]m))?$/i);
    if (!match) return null;
    let hours = Number(match[1]);
    const minutes = Number(match[2]);
    const meridiem = match[3]?.toLowerCase();
    if (meridiem) {
      hours %= 12;
      if (meridiem === "pm") hours += 12;
    }
    return { hours, minutes };
  };
  const parseDateLabel = (value) => {
    const text = String(value || "").trim();
    const now = new Date();
    const atEnd = (date) => new Date(date.getFullYear(), date.getMonth(), date.getDate(), 23, 59, 59, 0);
    if (/^today$/i.test(text)) return atEnd(now);
    if (/^yesterday$/i.test(text)) return atEnd(new Date(now.getFullYear(), now.getMonth(), now.getDate() - 1));
    const weekdays = ["sunday", "monday", "tuesday", "wednesday", "thursday", "friday", "saturday"];
    const weekday = weekdays.indexOf(text.toLowerCase());
    if (weekday >= 0) {
      const days = (now.getDay() - weekday + 7) % 7 || 7;
      return atEnd(new Date(now.getFullYear(), now.getMonth(), now.getDate() - days));
    }
    const match = text.match(/^(\d{1,2})\/(\d{1,2})\/(\d{4})$/);
    if (match) return atEnd(new Date(Number(match[3]), Number(match[2]) - 1, Number(match[1])));
    return null;
  };
  const messageIdFromDataId = (value) => {
    const packed = String(value || "").match(/^(?:true|false)_[^@]+@[^_]+_([^_]+)/i);
    return packed ? packed[1] : String(value || "");
  };
  const visibleTimeForRow = (row) => [...row.querySelectorAll('[dir="auto"]')]
    .map((node) => node.textContent.trim())
    .filter((text) => parseClock(text))
    .at(-1);
  const fallbackText = (row, clock) => {
    const lines = String(row.innerText || "")
      .split(/\n+/)
      .map((line) => line.trim())
      .filter(Boolean)
      .filter((line) => line !== clock);
    if (!lines.length) return {};
    const author = lines.length > 1 && !/^(forwarded|forwarded many times|photo|video|pdf|document|voice message|this message was deleted)$/i.test(lines[0])
      ? lines[0]
      : undefined;
    const text = lines.filter((line) => !/^\+?\d[\d\s().-]{6,}$/.test(line)).join("\n").trim();
    return { ...(author ? { author } : {}), ...(text ? { text } : {}) };
  };
  const additionalFields = (row) => {
    const video = row.querySelector('[data-testid~="video-content"], [aria-label="Open video player" i]');
    const image = row.querySelector('[aria-label="Open picture" i]');
    const videoCaption = row.querySelector('[data-testid~="video-caption"]')?.innerText?.trim();
    return {
      ...(row.querySelector('[data-testid="forwarded-header"]') ? { isForwarded: true } : {}),
      ...([...row.querySelectorAll("span")].some((node) => node.innerText?.trim().toLowerCase() === "edited") ? { isEdited: true } : {}),
      ...(video ? { mediaType: "video" } : {}),
      ...(!video && image ? { mediaType: "image" } : {}),
      ...(videoCaption ? { mediaCaption: videoCaption } : {}),
    };
  };
  const rowsFromDateChips = () => {
    const times = Object.create(null);
    const rows = Object.create(null);
    const main = document.querySelector("div#main");
    let currentDate = fallbackTime ? new Date(fallbackTime) : null;
    for (const node of main?.querySelectorAll("div, span") || []) {
      const row = node.matches?.('[role="row"]') ? node : null;
      if (row) {
        const dataId = row.querySelector("[data-id]")?.getAttribute("data-id");
        // A virtualized date separator may be absent; explicit row dates are authoritative.
        const explicit = row.querySelector("[data-pre-plain-text]")?.getAttribute("data-pre-plain-text")
          ?.match(/^\[\d{1,2}:\d{2}(?:\s?[ap]m)?,\s*(\d{1,2})\/(\d{1,2})\/(\d{4})\]/i);
        if (explicit) currentDate = new Date(Number(explicit[3]), Number(explicit[2]) - 1, Number(explicit[1]));
        const clock = visibleTimeForRow(row);
        const parsed = parseClock(clock);
        if (dataId && currentDate && parsed) {
          const when = new Date(currentDate.getFullYear(), currentDate.getMonth(), currentDate.getDate(), parsed.hours, parsed.minutes, 0, 0);
          const messageId = messageIdFromDataId(dataId);
          times[messageId] = when.toISOString();
          rows[messageId] = {
            messageId,
            time: when.toISOString(),
            ...(row.querySelector(".message-out") ? { isOutgoing: true } : {}),
            ...fallbackText(row, clock),
            ...additionalFields(row),
          };
        }
        continue;
      }
      if (node.closest?.('[role="row"]') || node.querySelector?.("[data-id]")) continue;
      const text = node.innerText?.trim();
      if (!text || text.length > 20) continue;
      const date = parseDateLabel(text);
      if (date) currentDate = date;
    }
    return { times, rows };
  };
  const mediaFiles = [];
  const mediaSeen = new Set(knownMedia || []);
  const captureImages = async () => {
    if (!images) return;
    for (const img of document.querySelectorAll('div#main [data-id] [aria-label="Open picture"] img[src^="blob:"]')) {
      const messageId = messageIdFromDataId(img.closest('[data-id]')?.getAttribute('data-id'));
      if (!messageId || mediaSeen.has(messageId)) continue;
      try {
        const blob = await (await fetch(img.currentSrc || img.src)).blob();
        if (!/^image\/(jpeg|png|webp|gif)$/.test(blob.type)) continue;
        const data = await new Promise((resolve, reject) => {
          const reader = new FileReader();
          reader.onload = () => resolve(reader.result);
          reader.onerror = reject;
          reader.readAsDataURL(blob);
        });
        mediaFiles.push({ messageId, data });
        mediaSeen.add(messageId);
      } catch { /* A revoked blob may be available on a later scroll. */ }
    }
  };
  const gather = () => {
    const corrected = rowsFromDateChips();
    const messages = (globalThis.whatsappscraper?.whatsappMessages(document) || [])
      .filter((msg) => msg.messageId);
    for (const msg of messages) {
      const domRow = corrected.rows[msg.messageId];
      if (domRow?.time) msg.time = domRow.time;
      for (const key of ["isForwarded", "isEdited", "mediaType", "mediaCaption"]) {
        if (domRow?.[key] !== undefined) msg[key] = domRow[key];
      }
    }
    const messageIds = new Set(messages.map((msg) => msg.messageId));
    for (const row of Object.values(corrected.rows)) {
      if (!messageIds.has(row.messageId) && (row.text || row.author || row.mediaType)) messages.push(row);
    }
    for (const msg of messages) seen[msg.messageId] = merge(seen[msg.messageId], msg);
    return Object.values(seen);
  };
  const scrollers = [...document.querySelectorAll("div#main div")]
    .filter((el) => el.scrollHeight > el.clientHeight + 200);
  const scroller = scrollers.sort((a, b) => b.scrollHeight - a.scrollHeight)[0];
  if (!scroller) { gather(); await captureImages(); return { rounds: 0, reason: "no-history-scroller", messages: Object.values(seen), mediaFiles }; }
  let bottomJumps = 0;
  let previousBottom = "";
  for (; bottomJumps < 80; bottomJumps += 1) {
    const button = document.querySelector('button[aria-label="Scroll to bottom"]');
    if (!button || scroller.scrollTop + scroller.clientHeight >= scroller.scrollHeight - 4) break;
    button.click();
    await sleep(settleMs);
    const bottom = `${scroller.scrollTop}:${scroller.scrollHeight}`;
    if (bottom === previousBottom) break;
    previousBottom = bottom;
  }
  for (let jump = 0; jump < 4; jump += 1) {
    scroller.scrollTop = scroller.scrollHeight;
    scroller.dispatchEvent(new Event("scroll", { bubbles: true }));
    await sleep(settleMs);
  }
  let stale = 0;
  let previous = "";
  let reason = "max-rounds";
  let rounds = 0;
  for (; rounds < maxRounds; rounds += 1) {
    const messages = gather();
    await captureImages();
    const oldest = messages.map((msg) => msg.time).filter(Boolean).sort()[0] || "";
    const signature = `${scroller.scrollTop}:${scroller.scrollHeight}:${messages.length}:${oldest}`;
    if (maxMessages && messages.length >= maxMessages) {
      reason = "message-limit-reached";
      break;
    }
    if (cutoff && oldest && oldest <= cutoff) {
      reason = "cutoff-reached";
      break;
    }
    if (signature === previous) stale += 1;
    else stale = 0;
    if (stale >= 4) {
      reason = document.querySelector('div#main [title^="Load earlier messages"]') ? "history-unavailable" : "plateau";
      break;
    }
    previous = signature;
    const earlier = document.querySelector('div#main [title^="Load earlier messages"]');
    // Traverse hydrated viewports before prepending more history.
    if (earlier && scroller.scrollTop <= 4) earlier.click();
    else {
      scroller.scrollTop = Math.max(0, scroller.scrollTop - scroller.clientHeight * 0.8);
      scroller.dispatchEvent(new Event("scroll", { bubbles: true }));
    }
    await sleep(settleMs);
  }
  gather();
  await captureImages();
  return { bottomJumps, rounds, reason, messages: Object.values(seen), mediaFiles };
}
"""


def eprint(message: str) -> None:
    print(message, file=sys.stderr, flush=True)


def compact_json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def save_image(path: Path, conversation_id: str, message_id: str, data: str) -> str:
    """Save decrypted WhatsApp image bytes; return a path relative to the JSONL directory."""
    extensions = {"jpeg": ".jpg", "png": ".png", "webp": ".webp", "gif": ".gif"}
    header, separator, encoded = data.partition(",")
    media_type = header.removeprefix("data:image/").removesuffix(";base64")
    if not separator or header != f"data:image/{media_type};base64" or media_type not in extensions:
        raise ValueError(f"Unsupported image data for message {message_id}")
    if not re.fullmatch(r"[A-Za-z0-9_-]+", message_id):
        raise ValueError("Unsafe WhatsApp message ID for image filename")
    image = base64.b64decode(encoded, validate=True)
    signatures = {"jpeg": b"\xff\xd8\xff", "png": b"\x89PNG", "webp": b"RIFF", "gif": b"GIF8"}
    if not image.startswith(signatures[media_type]):
        raise ValueError(f"Invalid {media_type} image bytes for message {message_id}")
    target = path.parent / "media" / safe_name(conversation_id) / f"{message_id}{extensions[media_type]}"
    if not target.exists():
        target.parent.mkdir(parents=True, exist_ok=True)
        tmp = target.with_name(f".{target.name}.{time.time_ns()}.tmp")
        tmp.write_bytes(image)
        tmp.replace(target)
    return target.relative_to(path.parent).as_posix()


def state_path() -> Path:
    return CACHE_DIR / "checked.json"


def load_checked_state() -> dict[str, Any]:
    path = state_path()
    return json.loads(path.read_text()) if path.exists() else {}


def write_checked_state(state: dict[str, Any]) -> None:
    path = state_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{time.time_ns()}.tmp")
    tmp.write_text(json.dumps(state, ensure_ascii=False, indent=2, sort_keys=True) + "\n")
    tmp.replace(path)


def parse_time(value: str) -> dt.datetime:
    text = value.strip()
    if not text:
        raise ValueError("empty time")
    if match := re.fullmatch(r"(\d+)([dhm])", text, re.IGNORECASE):
        amount, unit = int(match[1]), match[2].lower()
        delta = {"d": dt.timedelta(days=amount), "h": dt.timedelta(hours=amount), "m": dt.timedelta(minutes=amount)}[unit]
        return dt.datetime.now(dt.UTC) - delta
    if match := re.fullmatch(r"(\d+)\s+months?\s+ago", text, re.IGNORECASE):
        return dt.datetime.now(dt.UTC) - dt.timedelta(days=30 * int(match[1]))
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", text):
        text += "T00:00:00"
    parsed = dt.datetime.fromisoformat(text.replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=dt.datetime.now().astimezone().tzinfo)
    return parsed.astimezone(dt.UTC)


def parse_chat_list_time(value: str) -> dt.datetime | None:
    text = value.strip().lower()
    now = dt.datetime.now(dt.UTC).astimezone()
    if not text:
        return None
    if match := re.fullmatch(r"(\d{1,2}):(\d{2})(?:\s?([ap]m))?", text):
        hour = int(match[1])
        minute = int(match[2])
        meridiem = match[3]
        if meridiem:
            hour %= 12
            if meridiem == "pm":
                hour += 12
        return now.replace(hour=hour, minute=minute, second=0, microsecond=0).astimezone(dt.UTC)
    if text == "today":
        return now.replace(hour=23, minute=59, second=59, microsecond=0).astimezone(dt.UTC)
    if text == "yesterday":
        return (now - dt.timedelta(days=1)).replace(hour=23, minute=59, second=59, microsecond=0).astimezone(dt.UTC)
    weekdays = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
    if text in weekdays:
        days = (now.weekday() - weekdays.index(text)) % 7 or 7
        return (now - dt.timedelta(days=days)).replace(hour=23, minute=59, second=59, microsecond=0).astimezone(dt.UTC)
    for fmt in ("%d/%m/%Y", "%d/%m/%y", "%d-%m-%Y", "%d-%m-%y"):
        try:
            parsed = dt.datetime.strptime(text.title(), fmt)
            return parsed.replace(hour=23, minute=59, second=59, tzinfo=now.tzinfo).astimezone(dt.UTC)
        except ValueError:
            pass
    for fmt in ("%Y %b %d", "%Y %B %d"):
        try:
            parsed = dt.datetime.strptime(f"{now.year} {text.title()}", fmt)
            return parsed.replace(hour=23, minute=59, second=59, tzinfo=now.tzinfo).astimezone(dt.UTC)
        except ValueError:
            pass
    return None


def safe_name(value: str, fallback: str = "untitled", limit: int = 180) -> str:
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f]+', " ", value)
    name = re.sub(r"\s+", " ", name).strip(" .")
    if not name:
        name = fallback
    return name[:limit].rstrip(" .") or fallback


def filename_for(title: str, conversation_id: str = "") -> Path:
    name = safe_name(title)
    if conversation_id:
        safe_id = safe_name(conversation_id, "unknown", 96)
        return OUT_DIR / f"{name[:160]} [{safe_id}].jsonl"
    return OUT_DIR / f"{name}.jsonl"


def files_for_id(conversation_id: str) -> list[Path]:
    if not conversation_id:
        return []
    safe_id = safe_name(conversation_id, "unknown", 96)
    return sorted(OUT_DIR.glob("* [[]" + safe_id + "[]].jsonl"))


def path_for(title: str, conversation_id: str = "") -> Path:
    if conversation_id:
        matches = files_for_id(conversation_id)
        if matches:
            return matches[0]
        return filename_for(title, conversation_id)
    return filename_for(title)


def validate_backup_row(path: Path, row: Any, number: int) -> None:
    """Reject malformed or misattributed records without exposing message text."""
    problem = ""
    if not isinstance(row, dict):
        problem = "expected a JSON object"
    elif any(not isinstance(row.get(key), str) or not row[key].strip() for key in ("messageId", "conversationId")):
        problem = "messageId and conversationId must be non-empty strings"
    elif (match := re.search(r"\[([^\[\]]+)\]$", path.stem)) and row["conversationId"] != match[1]:
        problem = "conversationId does not match the destination filename"
    if problem:
        raise ValueError(f"Invalid backup JSONL at {path}:{number}: {problem}")


def load_jsonl(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    rows = []
    for number, line in enumerate(path.read_text().splitlines(), 1):
        if not line.strip():
            continue
        try:
            row = json.loads(line)
        except json.JSONDecodeError as exc:
            raise ValueError(f"Invalid backup JSONL at {path}:{number}: {exc.msg}. Repair or restore this file before retrying; no lines were skipped.") from exc
        validate_backup_row(path, row, number)
        rows.append(row)
    return rows


def write_jsonl(path: Path, rows: list[dict[str, Any]]) -> None:
    for number, row in enumerate(rows, 1):
        validate_backup_row(path, row, number)
    content = "".join(compact_json(row) + "\n" for row in rows)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{time.time_ns()}.tmp")
    tmp.write_text(content)
    tmp.replace(path)
    sync_mtime_to_latest_message(path, rows)


def history_path(path: Path) -> Path:
    return path.parent / ".history" / f"{path.stem}.history.jsonl"


def append_history(path: Path, rows: list[dict[str, Any]]) -> None:
    if not rows:
        return
    audit_path = history_path(path)
    audit_path.parent.mkdir(parents=True, exist_ok=True)
    with audit_path.open("a", encoding="utf-8") as handle:
        for row in rows:
            handle.write(compact_json(row) + "\n")


def sync_mtime_to_latest_message(path: Path, rows: list[dict[str, Any]] | None = None) -> dt.datetime | None:
    latest = max_message_time(rows if rows is not None else load_jsonl(path))
    if latest is None:
        return None
    stamp = latest.timestamp()
    os.utime(path, (stamp, stamp))
    return latest


def backup_paths() -> list[Path]:
    return sorted([*OUT_DIR.glob("*.jsonl"), *OUT_DIR.glob("*.json")])


def preflight_backups() -> None:
    """Report every damaged backup before browser work; never modify inputs."""
    errors = []
    for path in backup_paths():
        try:
            load_jsonl(path)
        except (ValueError, OSError) as exc:
            errors.append(str(exc))
    if errors:
        raise ValueError("Backup preflight failed; repair or restore these files before retrying:\n" + "\n".join(errors))


def latest_backup_mtime() -> dt.datetime | None:
    times = [dt.datetime.fromtimestamp(path.stat().st_mtime, dt.UTC) for path in backup_paths()]
    return max(times) if times else None


def incremental_stop_time() -> dt.datetime | None:
    latest = latest_backup_mtime()
    return latest - dt.timedelta(days=INCREMENTAL_LOOKBACK_DAYS) if latest else None


def chat_key(title: str, conversation_id: str) -> str:
    return conversation_id or f"title:{title}"


def chat_state(chat: dict[str, Any], list_time: dt.datetime | None, local_since: dt.datetime | None) -> dict[str, Any]:
    return {
        "title": chat["title"],
        "conversationId": chat.get("conversationId") or "",
        "lastActiveText": chat.get("lastActiveText") or "",
        "lastActiveDay": chat.get("lastActiveDay") or "",
        "browserTimeZone": chat.get("browserTimeZone") or "",
        "listTime": list_time.isoformat() if list_time else "",
        "localLatestTime": local_since.isoformat() if local_since else "",
        "checkedAt": dt.datetime.now(dt.UTC).isoformat(),
    }


def already_checked(state: dict[str, Any], key: str, chat: dict[str, Any], list_time: dt.datetime | None) -> bool:
    row = state.get(key)
    if not row:
        return False
    return row.get("lastActiveText") == (chat.get("lastActiveText") or "") and row.get("listTime") == (list_time.isoformat() if list_time else "")


def chat_list_time(chat: dict[str, Any]) -> dt.datetime | None:
    if chat.get("lastActiveTime"):
        try:
            return parse_time(str(chat["lastActiveTime"]))
        except ValueError:
            pass
    return parse_chat_list_time(chat.get("lastActiveText", ""))


def local_day(when: dt.datetime, time_zone: str) -> str:
    try:
        zone = ZoneInfo(time_zone) if time_zone else dt.datetime.now().astimezone().tzinfo
    except ZoneInfoNotFoundError:
        zone = dt.datetime.now().astimezone().tzinfo
    return when.astimezone(zone).date().isoformat()


def known_no_new_content(chat: dict[str, Any], checked_state: dict[str, Any]) -> bool:
    if int(chat.get("unreadCount") or 0) > 0:
        return False
    title = chat["title"]
    conversation_id = chat.get("conversationId") or ""
    path = path_for(title, conversation_id)
    if not path.exists():
        return False
    local_since = max_message_time(load_jsonl(path))
    if local_since is None:
        return False
    list_time = chat_list_time(chat)
    if list_time and list_time <= local_since:
        return True
    key = chat_key(title, conversation_id)
    return already_checked(checked_state, key, chat, list_time)


def sorted_time_violations(chats: list[dict[str, Any]]) -> list[dict[str, Any]]:
    violations = []
    previous_chat: dict[str, Any] | None = None
    previous_time: dt.datetime | None = None
    for chat in chats:
        when = chat_list_time(chat)
        if when is None:
            continue
        if previous_time and when > previous_time:
            violations.append({"previous": previous_chat, "previousTime": previous_time.isoformat(), "current": chat, "currentTime": when.isoformat()})
        previous_chat = chat
        previous_time = when
    return violations


def newest_chat_time(chats: list[dict[str, Any]]) -> dt.datetime | None:
    times = [chat_list_time(chat) for chat in chats]
    return max([when for when in times if when is not None], default=None)


def merge_jsonl_files(target: Path, sources: list[Path]) -> None:
    rows: dict[str, dict[str, Any]] = {}
    history: list[dict[str, Any]] = []
    archived_at = dt.datetime.now(dt.UTC).isoformat()
    for path in [target, *sources]:
        for row in load_jsonl(path):
            key = row_key(row)
            rows[key], conflicts = merge_row(rows.get(key, {}), row)
            if conflicts:
                history.append(
                    {
                        "archivedAt": archived_at,
                        "reason": "file-merge-conflict",
                        "path": str(path),
                        "rowKey": key,
                        "messageId": row.get("messageId") or "",
                        "fields": conflicts,
                    }
                )
    if rows:
        write_jsonl(target, sorted(rows.values(), key=sort_key))
    append_history(target, history)
    for source in sources:
        if source.exists() and source != target:
            source.unlink()


def migrate_path(title: str, conversation_id: str) -> Path:
    target = path_for(title, conversation_id)
    legacy = filename_for(title)
    sources = [legacy] if legacy.exists() and legacy != target else []
    extra = [path for path in files_for_id(conversation_id) if path != target]
    if sources or extra:
        merge_jsonl_files(target, [*sources, *extra])
    return target


def row_key(row: dict[str, Any]) -> str:
    if row.get("messageId"):
        return f"id:{row['messageId']}"
    return "fallback:" + compact_json({key: row.get(key) for key in ["time", "author", "text", "mediaType"]})


def richness(value: Any) -> int:
    if value in (None, "", [], {}, False):
        return 0
    if isinstance(value, str):
        return len(value)
    if isinstance(value, (list, dict)):
        return len(value)
    return 1


def merged_value(key: str, old: Any, new: Any) -> tuple[Any, bool]:
    if key in RUN_FIELDS:
        return new, old != new
    if key == "reactions":
        return new, old != new
    if key in METADATA_FIELDS:
        return (new, old != new) if richness(new) else (old, False)
    if isinstance(old, bool) and isinstance(new, bool):
        selected = old or new
        return selected, selected != old
    if isinstance(old, (int, float)) and not isinstance(old, bool) and isinstance(new, (int, float)) and not isinstance(new, bool):
        selected = max(old, new)
        return selected, selected != old
    if isinstance(old, str) and isinstance(new, str) and key in {"time", "mediaDuration"} and len(new) == len(old) and new != old:
        return new, True
    if richness(new) > richness(old):
        return new, True
    return old, False


def merge_row(old: dict[str, Any], new: dict[str, Any]) -> tuple[dict[str, Any], dict[str, dict[str, Any]]]:
    merged = dict(old)
    conflicts: dict[str, dict[str, Any]] = {}
    for key, value in new.items():
        current = merged.get(key)
        selected, changed = merged_value(key, current, value)
        if changed:
            merged[key] = selected
        if key not in RUN_FIELDS | METADATA_FIELDS | {"reactions"} and richness(value) and current not in (None, "", [], {}, False) and current != value:
            conflicts[key] = {"kept": selected, "incoming": current if changed else value}
    return merged, conflicts


def without_run_fields(row: dict[str, Any]) -> dict[str, Any]:
    return {key: value for key, value in row.items() if key not in RUN_FIELDS}


def sort_key(row: dict[str, Any]) -> tuple[str, str]:
    return (str(row.get("time") or ""), str(row.get("messageId") or ""))


def max_message_time(rows: list[dict[str, Any]]) -> dt.datetime | None:
    times = []
    for row in rows:
        if row.get("time"):
            try:
                times.append(parse_time(str(row["time"])))
            except ValueError:
                pass
    return max(times) if times else None


def in_range(row: dict[str, Any], since: dt.datetime | None, until: dt.datetime | None) -> bool:
    if not row.get("time"):
        return since is None and until is None
    try:
        when = parse_time(str(row["time"]))
    except ValueError:
        return since is None and until is None
    return (since is None or when >= since) and (until is None or when < until)


def filtered_messages(messages: list[dict[str, Any]], since: dt.datetime | None, until: dt.datetime | None, max_messages: int) -> list[dict[str, Any]]:
    rows = [message for message in messages if in_range(message, since, until)]
    if not max_messages or len(rows) <= max_messages:
        return rows
    return sorted(rows, key=sort_key, reverse=True)[:max_messages]


def update_conversation(path: Path, title: str, conversation_id: str, messages: list[dict[str, Any]], since: dt.datetime | None, until: dt.datetime | None, max_messages: int) -> int:
    existing = {row_key(row): row for row in load_jsonl(path)}
    scraped_at = dt.datetime.now(dt.UTC).isoformat()
    history: list[dict[str, Any]] = []
    changed = 0
    if conversation_id:
        user_id = conversation_id.partition("@")[0]
        for key, row in existing.items():
            updates = {}
            if row.get("conversationId") != conversation_id:
                updates["conversationId"] = conversation_id
            if row.get("userId") != user_id:
                updates["userId"] = user_id
            if updates:
                if "conversationId" in updates:
                    history.append(
                        {
                            "archivedAt": scraped_at,
                            "reason": "metadata-update",
                            "path": str(path),
                            "rowKey": key,
                            "messageId": row.get("messageId") or "",
                            "fields": {"conversationId": {"kept": row.get("conversationId"), "incoming": conversation_id}},
                        }
                    )
                existing[key] = {**row, **updates}
                changed += 1
    for message in filtered_messages(messages, since, until, max_messages):
        validate_backup_row(path, {"conversationId": conversation_id, **message}, 1)
        row = {**message, "conversationTitle": title, "conversationId": conversation_id, "scrapedAt": scraped_at}
        key = row_key(row)
        current = existing.get(key)
        merged, conflicts = merge_row(current or {}, row)
        if current and conflicts:
            history.append(
                {
                    "archivedAt": scraped_at,
                        "reason": "field-conflict",
                    "path": str(path),
                    "rowKey": key,
                    "messageId": row.get("messageId") or "",
                    "fields": conflicts,
                }
            )
        if current and without_run_fields(current) == without_run_fields(merged):
            continue
        if current != merged:
            changed += 1
        existing[key] = merged
    rows = sorted(existing.values(), key=sort_key)
    for number, row in enumerate(rows, 1):
        validate_backup_row(path, row, number)
    append_history(path, history)
    write_jsonl(path, rows)
    return changed


def describe() -> dict[str, Any]:
    return {
        "name": "backupwhatsapp.py",
        "output": "~/Documents/data/whatsapp/{conversation title} [{immutable WhatsApp chat id}].jsonl",
        "primary_key": "messageId",
        "conversation_key": "conversationId",
        "history": "~/Documents/data/whatsapp/.history/{conversation file stem}.history.jsonl",
        "images": "~/Documents/data/whatsapp/media/{conversation id}/{message id}.{jpg,png,webp,gif} (default; --no-images to skip; relative mediaPath in JSONL)",
        "logs": "~/.cache/sanand-scripts/backupwhatsapp/{YYYY-MM-runs.jsonl,latest.json}",
        "cdp": CDP_URL,
        "filters": ["--conversation", "--name", "--updated-since", "--updated-until", "--since", "--until", "--max-messages", "--limit"],
        "examples": [
            "backupwhatsapp.py --limit 5",
            "backupwhatsapp.py --conversation Family --format jsonl",
            "backupwhatsapp.py --since 2026-05-01 --until 2026-05-17",
        ],
    }


async def inject_scraper(page: CDPPage, scraper: Path) -> None:
    code = scraper.read_text()
    bundle_hash = hashlib.sha256(code.encode()).hexdigest()[:16]
    await page.evaluate(
        """async ({ src, bundleHash }) => {
          if (globalThis.whatsappscraper?.whatsappMessages && globalThis.whatsappscraper.__backupBundleHash === bundleHash) return;
          const blob = new Blob([src], { type: "text/javascript" });
          const url = URL.createObjectURL(blob);
          try {
            await new Promise((resolve, reject) => {
              const script = document.createElement("script");
              script.src = url;
              script.onload = resolve;
              script.onerror = reject;
              document.head.appendChild(script);
            });
          } finally {
            URL.revokeObjectURL(url);
          }
          if (!globalThis.whatsappscraper?.whatsappMessages) throw new Error("whatsappscraper bundle did not expose whatsappMessages");
          globalThis.whatsappscraper.__backupBundleHash = bundleHash;
        }""",
        {"src": code, "bundleHash": bundle_hash},
    )


async def current_chat_id(page: CDPPage) -> str:
    return await page.evaluate(f"() => ({CHAT_ID_JS})(document.querySelector('div#main') || document)")


async def list_chats(page: CDPPage) -> dict[str, Any]:
    data = await page.evaluate(CHAT_LIST_JS)
    if data.get("error"):
        raise RuntimeError(data["error"])
    return data


async def iter_chats(page: CDPPage, max_scan: int, stop_at: dt.datetime | None = None, checked_state: dict[str, Any] | None = None) -> list[dict[str, Any]]:
    await page.wait_for_selector(CHAT_LIST_SELECTOR, timeout=10000)
    await page.eval_on_selector(CHAT_LIST_SELECTOR, "(pane) => pane.scrollTop = 0")
    await page.wait_for_timeout(400)
    seen: dict[str, dict[str, Any]] = {}
    warned_unsorted = False
    past_cutoff_pages = 0
    for _ in range(max_scan):
        data = await list_chats(page)
        new_chats = []
        for chat in data["chats"]:
            key = chat.get("conversationId") or chat["title"]
            if key in seen:
                continue
            seen[key] = chat
            new_chats.append(chat)
        ordered = list(seen.values())
        if checked_state is not None:
            violations = sorted_time_violations(ordered)
            if violations and not warned_unsorted:
                warned_unsorted = True
                violation = max(violations, key=lambda row: parse_time(row["currentTime"]) - parse_time(row["previousTime"]))
                previous = violation["previous"] or {}
                current = violation["current"] or {}
                eprint(
                    "warning: WhatsApp chat list has out-of-order latest-message dates; "
                    f"{previous.get('title', '?')}={violation['previousTime']} appears before "
                    f"{current.get('title', '?')}={violation['currentTime']}. "
                    "Using paged cutoff safety instead of sorted-list early-stop."
                )
        newest_new = newest_chat_time(new_chats)
        if stop_at and new_chats and newest_new and newest_new <= stop_at:
            past_cutoff_pages += 1
            if past_cutoff_pages >= INCREMENTAL_PAST_CUTOFF_PAGES:
                eprint(
                    f"incremental: stopping chat-list scan after {past_cutoff_pages} newly discovered pages "
                    f"at or before {newest_new.date()} (buffered cutoff {stop_at.date()})"
                )
                break
        elif new_chats:
            past_cutoff_pages = 0
        if checked_state is not None and stop_at is None and not warned_unsorted:
            covered_tail = 0
            for chat in ordered:
                covered_tail = covered_tail + 1 if known_no_new_content(chat, checked_state) else 0
            if covered_tail >= INCREMENTAL_SORT_SAFETY:
                break
        if data["scrollTop"] + data["clientHeight"] >= data["scrollHeight"] - 4:
            break
        await page.eval_on_selector(CHAT_LIST_SELECTOR, f"(pane) => pane.scrollTop += pane.clientHeight * {CHAT_LIST_SCROLL_PAGE_FACTOR}")
        await page.wait_for_timeout(500)
    await page.eval_on_selector(CHAT_LIST_SELECTOR, "(pane) => pane.scrollTop = 0")
    await page.wait_for_timeout(400)
    return list(seen.values())


async def open_chat(page: CDPPage, title: str, conversation_id: str, max_scan: int) -> tuple[bool, str]:
    if conversation_id and await current_chat_id(page) == conversation_id:
        await page.wait_for_timeout(1200)
        return True, "already-open"

    async def click_if_visible() -> bool | None:
        data = await list_chats(page)
        for chat in data["chats"]:
            if (conversation_id and chat.get("conversationId") == conversation_id) or (not conversation_id and chat["title"] == title):
                if not await page.evaluate(CLICK_CHAT_JS, {"title": title, "conversationId": conversation_id}):
                    return False
                await page.wait_for_selector(MAIN_SELECTOR, timeout=10000)
                for _ in range(20):
                    if not conversation_id or await current_chat_id(page) == conversation_id:
                        await page.wait_for_timeout(1200)
                        return True
                    await page.wait_for_timeout(100)
                return False
        return None

    visible = await click_if_visible()
    if visible is not None:
        return visible, "visible"
    for _ in range(max_scan):
        data = await list_chats(page)
        if data["scrollTop"] + data["clientHeight"] >= data["scrollHeight"] - 4:
            break
        await page.eval_on_selector(CHAT_LIST_SELECTOR, f"(pane) => pane.scrollTop += pane.clientHeight * {CHAT_LIST_SCROLL_PAGE_FACTOR}")
        await page.wait_for_timeout(500)
        visible = await click_if_visible()
        if visible is not None:
            return visible, "scroll"
    await page.eval_on_selector(CHAT_LIST_SELECTOR, "(pane) => pane.scrollTop = 0")
    await page.wait_for_timeout(250)
    visible = await click_if_visible()
    if visible is not None:
        return visible, "reset-visible"
    for _ in range(max_scan):
        data = await list_chats(page)
        if data["scrollTop"] + data["clientHeight"] >= data["scrollHeight"] - 4:
            break
        await page.eval_on_selector(CHAT_LIST_SELECTOR, f"(pane) => pane.scrollTop += pane.clientHeight * {CHAT_LIST_SCROLL_PAGE_FACTOR}")
        await page.wait_for_timeout(500)
        visible = await click_if_visible()
        if visible is not None:
            return visible, "reset-scroll"
    return False, "not-found"


async def scrape_open_chat(
    page: CDPPage,
    cutoff: dt.datetime | None,
    fallback_time: dt.datetime | None,
    max_messages: int,
    max_rounds: int,
    settle_ms: int,
    images: bool = True,
    known_media: list[str] | None = None,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    await inject_scraper(page, SCRAPER)
    cutoff_text = cutoff.isoformat() if cutoff else ""
    scroll = await page.evaluate(
        SCROLL_HISTORY_JS,
        {
            "cutoff": cutoff_text,
            "fallbackTime": fallback_time.isoformat() if fallback_time else "",
            "maxMessages": max_messages,
            "maxRounds": max_rounds,
            "settleMs": settle_ms,
            "images": images,
            "knownMedia": known_media or [],
        },
        timeout=max(600, int((max_rounds + 100) * settle_ms / 1000) + 120),
    )
    media_files = {item["messageId"]: item["data"] for item in scroll.pop("mediaFiles", [])}
    messages = scroll.pop("messages", [])
    unique = {row_key(row): row for row in messages if row.get("messageId")}
    conversation_id = await current_chat_id(page)
    dom_counts = await page.evaluate(
        """() => ({
          parser_dom_count: document.querySelectorAll('div#main [data-id]').length,
          history_scroller_found: [...document.querySelectorAll('div#main div')].some((el) => el.scrollHeight > el.clientHeight + 200),
        })"""
    )
    for row in unique.values():
        if row.get("messageId") in media_files:
            row["_imageData"] = media_files[row["messageId"]]
        if conversation_id:
            row.setdefault("userId", conversation_id.partition("@")[0])
    return list(unique.values()), {**scroll, **dom_counts, "scraper_dom_count": len(messages), "conversation_id": conversation_id}


async def run_backup(
    cdp_url: str,
    conversations: set[str],
    name: str,
    since: dt.datetime | None,
    until: dt.datetime | None,
    updated_since: dt.datetime | None,
    updated_until: dt.datetime | None,
    max_messages: int,
    limit: int,
    max_scan: int,
    max_scroll_rounds: int,
    settle_ms: int,
    dry_run: bool,
    format: str,
    images: bool = True,
) -> None:
    cache_dir = Path("~/.cache/sanand-scripts/backupwhatsapp").expanduser()
    trace = obs.new_run(
        "backupwhatsapp",
        cache_dir=cache_dir,
        args=obs.sanitize_args(
            {
                "conversation": sorted(conversations),
                "name": name,
                "since": since.isoformat() if since else "",
                "until": until.isoformat() if until else "",
                "updated_since": updated_since.isoformat() if updated_since else "",
                "updated_until": updated_until.isoformat() if updated_until else "",
                "max_messages": max_messages,
                "limit": limit,
                "cdp_url": cdp_url,
                "out_dir": OUT_DIR,
                "max_scan": max_scan,
                "max_scroll_rounds": max_scroll_rounds,
                "settle_ms": settle_ms,
                "dry_run": dry_run,
                "format": format,
                "images": images,
            }
        ),
    )
    page: CDPPage | None = None
    run_stats: dict[str, Any] = {"opened_chats": 0, "skipped_chats": 0, "messages_seen": 0, "messages_kept": 0, "rows_changed": 0}
    try:
        with trace.span("backup_preflight"):
            preflight_backups()
        with trace.span("cdp_connection", {"cdp_url": cdp_url}):
            page = await connect_whatsapp_page(cdp_url)
            trace.event("runtime", {"browser_version": page.browser_version, "cdp_client": "direct-page-websocket"})
        with trace.span("page_session"):
            obs.attach_page_observers(page, trace)
            trace.event("page", {"url": page.url, "title": await page.title()})
            with trace.span("dom_validation"):
                await inject_scraper(page, SCRAPER)
                counts = await page.evaluate(
                    """() => ({
                      chat_list: document.querySelectorAll('#pane-side [role="listitem"], #pane-side [role="row"]').length,
                      main_data_id: document.querySelectorAll('div#main [data-id]').length,
                      main_present: Boolean(document.querySelector('div#main')),
                      pane_present: Boolean(document.querySelector('#pane-side')),
                    })"""
                )
                trace.event("selector_counts", counts)
            incremental_run = not (conversations or name or updated_since or updated_until or since or until)
            checked_state = load_checked_state() if incremental_run else {}
            stop_at = incremental_stop_time() if incremental_run else None
            if stop_at:
                eprint(
                    f"incremental: scanning chat list until {stop_at.date()} "
                    f"(latest local backup minus {INCREMENTAL_LOOKBACK_DAYS}d buffer; use explicit filters to override)"
                )
            with trace.span("scanning", {"incremental": incremental_run, "stop_at": stop_at.isoformat() if stop_at else ""}):
                chats = await iter_chats(page, max_scan, stop_at, checked_state if incremental_run else None)
                trace.event("chat_list_stats", {"chats": len(chats), "sorted_time_violations": len(sorted_time_violations(chats))})
            if conversations - {chat["title"] for chat in chats}:
                open_title = await page.evaluate("() => document.querySelector('div#main header')?.innerText.split('\\n')[0].trim() || ''")
                if open_title in conversations and open_title not in {chat["title"] for chat in chats}:
                    if open_id := await current_chat_id(page):
                        chats.append({"title": open_title, "conversationId": open_id})
            selected = []
            for chat in chats:
                title = chat["title"]
                conversation_id = chat.get("conversationId") or ""
                path = path_for(title, conversation_id)
                existing = load_jsonl(path)
                local_since = max_message_time(existing)
                list_time = chat_list_time(chat)
                effective_since = since or local_since
                matched = (not conversations or title in conversations) and (not name or name.lower() in title.lower())
                date_matched = (updated_since is None or list_time is None or list_time >= updated_since) and (updated_until is None or list_time is None or list_time < updated_until)
                incremental_window = not incremental_run or stop_at is None or list_time is None or list_time > stop_at
                stale = not path.exists() or list_time is None or local_since is None or list_time > local_since
                checked = incremental_run and stale and known_no_new_content(chat, checked_state)
                if matched and date_matched and incremental_window and not checked and (conversations or name or updated_since or updated_until or since or until or stale):
                    selected.append({**chat, "path": path, "since": effective_since, "local_rows": len(existing), "list_time": list_time, "local_since": local_since})
                if limit and len(selected) >= limit:
                    break
            run_stats["selected_chats"] = len(selected)
            trace.event("selection_stats", {"scanned_chats": len(chats), "selected_chats": len(selected)})
            if not selected and conversations:
                missing = conversations - {chat["title"] for chat in chats}
                if missing:
                    raise RuntimeError(f"conversation(s) not found in scanned chat list: {', '.join(sorted(missing))}")

            for pos, chat in enumerate(selected, 1):
                title = chat["title"]
                path = chat["path"]
                summary = {"conversation": title, "conversation_id": chat.get("conversationId") or "", "path": str(path), "event": "planned" if dry_run else "updated"}
                if dry_run:
                    emit(summary, format)
                    continue
                eprint(f"{pos}/{len(selected)}: {title}")
                expected_id = chat.get("conversationId") or ""
                with trace.span("opening_expanding", {"conversation_hash": obs.short_hash(chat_key(title, expected_id)), "position": pos}):
                    opened, fallback = await open_chat(page, title, expected_id, max_scan)
                    trace.event("open_chat_result", {"fallback_chosen": fallback, "opened": opened})
                if not opened:
                    run_stats["skipped_chats"] += 1
                    trace.event("chat_skipped", {"reason": "could-not-open", "conversation_hash": obs.short_hash(chat_key(title, expected_id))})
                    emit({**summary, "event": "skipped", "reason": "could-not-open"}, format)
                    continue
                run_stats["opened_chats"] += 1
                with trace.span("scrolling", {"conversation_hash": obs.short_hash(chat_key(title, expected_id))}):
                    known_media = [
                        row["messageId"] for row in load_jsonl(path)
                        if images and row.get("mediaPath") and (path.parent / row["mediaPath"]).is_file()
                    ]
                    messages, scroll = await scrape_open_chat(
                        page, chat["since"], chat["list_time"], max_messages, max_scroll_rounds, settle_ms,
                        images=images, known_media=known_media,
                    )
                opened_conversation_id = scroll.get("conversation_id") or ""
                conversation_id = opened_conversation_id or ("" if expected_id else chat.get("conversationId") or "")
                chat_stats = {
                    "selected_chats": 1,
                    "opened_chats": 1,
                    "messages_seen": len(messages),
                    "local_rows": chat["local_rows"],
                    "newer_chat_list_activity": bool(chat["list_time"] and chat["local_since"] and chat["list_time"] > chat["local_since"]),
                    "expected_conversation_id": expected_id,
                    "opened_conversation_id": opened_conversation_id,
                    **scroll,
                }
                anomalies = obs.classify_whatsapp_anomalies(chat_stats)
                if expected_id and opened_conversation_id != expected_id:
                    run_stats["skipped_chats"] += 1
                    trace.event("chat_anomalies", {"anomalies": anomalies, "conversation_hash": obs.short_hash(chat_key(title, expected_id))})
                    reason = f"opened-different-conversation:{opened_conversation_id}" if opened_conversation_id else "opened-conversation-id-missing"
                    emit({**summary, "event": "skipped", "reason": reason, "messages_seen": 0, "messages_kept": 0, "rows_changed": 0, "scroll": scroll}, format)
                    continue
                if scroll.get("reason") == "max-rounds":
                    raise RuntimeError(
                        f"History scan incomplete for {title} after {max_scroll_rounds} rounds; "
                        "backup unchanged. Retry with a larger --max-scroll-rounds."
                    )
                if scroll.get("reason") == "history-unavailable":
                    raise RuntimeError(
                        f"History scan incomplete for {title}: WhatsApp could not load earlier messages; "
                        "backup unchanged. Check WhatsApp Web and retry."
                    )
                path = migrate_path(title, conversation_id) if conversation_id else path
                summary = {**summary, "conversation_id": conversation_id, "path": str(path)}
                with trace.span("validation"):
                    kept = filtered_messages(messages, since, until, max_messages)
                    run_stats["messages_seen"] += len(messages)
                    run_stats["messages_kept"] += len(kept)
                    trace.event("message_stats", {"conversation_hash": obs.short_hash(chat_key(title, conversation_id)), "messages_seen": len(messages), "messages_kept": len(kept), "missing_rates": obs.missing_rates(messages, ["messageId", "time"]), "scroll": scroll, "anomalies": anomalies})
                if not messages:
                    run_stats["skipped_chats"] += 1
                    emit({**summary, "event": "skipped", "reason": scroll.get("reason", "no-messages"), "messages_seen": 0, "messages_kept": 0, "rows_changed": 0, "scroll": scroll}, format)
                    continue
                images_saved = 0
                if images:
                    for message in kept:
                        if data := message.pop("_imageData", None):
                            message["mediaPath"] = save_image(path, conversation_id, message["messageId"], data)
                            images_saved += 1
                    for message in messages:
                        message.pop("_imageData", None)
                before_rows = len(load_jsonl(path))
                with trace.span("writing", {"path": str(path), "before_rows": before_rows}):
                    changed = update_conversation(path, title, conversation_id, messages, since, until, max_messages)
                after_rows = len(load_jsonl(path))
                run_stats["rows_changed"] += changed
                trace.event("output_stats", {"path": str(path), "before_rows": before_rows, "after_rows": after_rows, "rows_changed": changed})
                if incremental_run:
                    local_since = max_message_time(load_jsonl(path))
                    checked_state[chat_key(title, conversation_id)] = chat_state({**chat, "conversationId": conversation_id}, chat["list_time"], local_since)
                    write_checked_state(checked_state)
                emit({**summary, "messages_seen": len(messages), "messages_kept": len(kept), "rows_changed": changed, "images_saved": images_saved, "scroll": scroll}, format)
        dom = await obs.capture_dom_outline(page)
        await page.close()
        page = None
        run_anomalies = obs.classify_whatsapp_anomalies(run_stats)
        if run_anomalies:
            trace.write_zip("anomaly", {**run_stats, "status": "ok", "anomalies": run_anomalies}, dom)
        elif not obs.monthly_baseline_exists(cache_dir, trace.stamp):
            trace.write_zip("baseline", {**run_stats, "status": "ok"}, dom)
        trace.finish({**run_stats, "status": "ok", "anomalies": run_anomalies})
    except Exception as exc:
        trace.exception(exc)
        if page is not None:
            try:
                trace.write_zip("anomaly", {"status": "failed"}, await obs.capture_dom_outline(page))
            except Exception as zip_exc:
                trace.exception(zip_exc, during="failure_zip")
            await page.close()
        trace.finish({"status": "failed", "error_type": type(exc).__name__, "error_message": str(exc)})
        raise


def emit(event: dict[str, Any], format: str) -> None:
    if format == "jsonl":
        print(compact_json(event), flush=True)
        return
    bits = [event["event"], event["conversation"]]
    if event.get("rows_changed") is not None:
        bits.append(f"changed={event['rows_changed']}")
    if event.get("messages_seen") is not None:
        bits.append(f"seen={event['messages_seen']}")
    if event.get("images_saved"):
        bits.append(f"images={event['images_saved']}")
    if event.get("reason"):
        bits.append(str(event["reason"]))
    bits.append(f"-> {event['path']}")
    print(": ".join(bits), flush=True)


@app.command(help=__doc__)
def main(
    conversation: list[str] = typer.Option(None, "--conversation", "-c", help="Exact conversation title to back up. Repeatable."),
    name: str = typer.Option("", "--name", help="Case-insensitive substring filter on conversation titles."),
    since: str = typer.Option("", "--since", help="Inclusive message start: ISO, YYYY-MM-DD, 7d, 12h, or '2 months ago'."),
    until: str = typer.Option("", "--until", help="Exclusive message end: ISO or YYYY-MM-DD. Defaults to open-ended."),
    updated_since: str = typer.Option("", "--updated-since", help="Inclusive chat-list latest-message start."),
    updated_until: str = typer.Option("", "--updated-until", help="Exclusive chat-list latest-message end."),
    max_messages: int = typer.Option(0, "--max-messages", min=0, help="Maximum newest messages to update per conversation after date filtering."),
    limit: int = typer.Option(0, "--limit", "-n", min=0, help="Maximum conversations to process after filtering."),
    cdp_url: str = typer.Option(CDP_URL, "--cdp-url", help="Chrome DevTools Protocol URL."),
    out_dir: Path = typer.Option(OUT_DIR, "--out-dir", help="Directory for per-conversation JSONL files."),
    scraper: Path = typer.Option(SCRAPER, "--scraper", help="Built whatsappscraper.min.js bundle."),
    max_scan: int = typer.Option(120, "--max-scan", help="Maximum chat-list scroll pages to scan."),
    max_scroll_rounds: int = typer.Option(2000, "--max-scroll-rounds", help="Maximum upward history scrolls per conversation."),
    settle_ms: int = typer.Option(900, "--settle-ms", help="Delay after each history scroll in milliseconds."),
    dry_run: bool = typer.Option(False, "--dry-run", help="List conversations that would be backed up."),
    images: bool = typer.Option(True, "--images/--no-images", help="Export available images (default: on)."),
    format: str = typer.Option("text", "--format", help="text or jsonl."),
    describe_schema: bool = typer.Option(False, "--describe", help="Print machine-readable CLI/schema description and exit."),
) -> None:
    if describe_schema:
        print(compact_json(describe()))
        return
    if format not in {"text", "jsonl"}:
        raise typer.BadParameter("--format must be text or jsonl")
    if not scraper.exists():
        raise typer.BadParameter(f"scraper bundle not found: {scraper}")
    if since and until and parse_time(since) >= parse_time(until):
        raise typer.BadParameter("--since must be before --until")
    if updated_since and updated_until and parse_time(updated_since) >= parse_time(updated_until):
        raise typer.BadParameter("--updated-since must be before --updated-until")
    globals()["OUT_DIR"] = out_dir.expanduser()
    globals()["SCRAPER"] = scraper.expanduser()
    try:
        asyncio.run(
            run_backup(
                cdp_url,
                set(conversation or []),
                name,
                parse_time(since) if since else None,
                parse_time(until) if until else None,
                parse_time(updated_since) if updated_since else None,
                parse_time(updated_until) if updated_until else None,
                max_messages,
                limit,
                max_scan,
                max_scroll_rounds,
                settle_ms,
                dry_run,
                format,
                images,
            )
        )
    except Exception as exc:
        typer.echo(f"backupwhatsapp.py: {exc}", err=True)
        raise typer.Exit(1) from exc


if __name__ == "__main__":
    app()
