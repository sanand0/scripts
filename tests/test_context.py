from __future__ import annotations

import importlib.util
import json
import sqlite3
import time
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "context.py"
spec = importlib.util.spec_from_file_location("context", SCRIPT)
context = importlib.util.module_from_spec(spec)
assert spec.loader
spec.loader.exec_module(context)


def write(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def jsonl(path: Path, rows: list[dict]) -> Path:
    return write(path, "".join(json.dumps(row) + "\n" for row in rows))


def make_mail_index(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(path)
    connection.executescript(
        """
        CREATE TABLE sources (
          id INTEGER PRIMARY KEY, path TEXT, size INTEGER, fingerprint TEXT,
          next_offset INTEGER, message_count INTEGER, partial_bodies INTEGER, status TEXT
        );
        CREATE TABLE messages (
          id INTEGER PRIMARY KEY, source_id INTEGER, byte_offset INTEGER, byte_length INTEGER,
          date_utc TEXT, sender TEXT, recipients TEXT, subject TEXT, labels TEXT,
          message_id TEXT, in_reply_to TEXT
        );
        CREATE VIRTUAL TABLE search USING fts5(
          subject, sender, recipients, labels, body, content='', detail=column
        );
        INSERT INTO sources VALUES(1, '/archive/old.mbox', 1000, 'x', 1000, 1, 0, 'complete');
        INSERT INTO messages VALUES(
          1, 1, 120, 80, '2024-03-02T10:00:00+00:00', 'Ada <ada@example.com>',
          'Anand <me@example.com>', 'Historical launch', '', '<old-1@example.com>', ''
        );
        INSERT INTO search(rowid, subject, sender, recipients, labels, body) VALUES(
          1, 'Historical launch', 'Ada <ada@example.com>', 'Anand <me@example.com>', '',
          'The cobalt archive launched successfully'
        );
        """
    )
    connection.commit()
    connection.close()


@pytest.fixture
def corpus(tmp_path: Path):
    home = tmp_path / "home"
    transcript = write(
        home / "Dropbox/notes/transcripts/2026-08-01 Alice Project.md",
        """---
summary:
- Alice and Anand reviewed the Cobalt launch.
people: [Alice Example, Anand]
keywords: [cobalt, launch]
actions:
- 'Anand: Send Alice the launch memo by 2026-08-05'
- 'Anand: Send Alice the launch memo by 2026-08-05'
---
# Alice Project

## Transcript

**Alice**: Cobalt should launch next week.
""",
    )
    write(home / "Dropbox/notes/transcripts/not-a-date.md", "# Must not be indexed\n")
    write(home / "Dropbox/notes/transcripts/2026-08-02-Bob Project.md", "# Bob Project\n")
    about = home / "Dropbox/notes/about"
    write(
        about / "Alice Example Organization.md",
        f"""# Alice Example Organization

- Email: alice@example.com
- Chat ID: users/123
- WhatsApp ID: 15550001@lid
- Alias: Alice
- Evidence: [{transcript.name}](../transcripts/{transcript.name})
- Repeated: ~/Dropbox/notes/transcripts/{transcript.name}
- Source: ~/mail/unrelated.source@example.com/message.md

Quoted note about unrelated@example.com, users/999, and 999999@g.us.
""",
    )
    write(about / "Alice Other.md", "# Alice Other\n\n- Alias: Alice\n")
    write(about / "Casey Person Organization A.md", "# Casey Person Organization A\n")
    write(about / "Casey Person Organization B.md", "# Casey Person Organization B\n")

    account = home / "Documents/data/me@example.com"
    jsonl(
        account / "mail.jsonl",
        [
            {
                "time": "2026-08-03T10:00:00+00:00",
                "from": "Anand <me@example.com>",
                "to": "Alice Example",
                "subject": "Project Update",
                "body": "I wrote the cobalt launch memo in my concise style.",
                "snippet": "launch memo",
                "id": "gmail-1",
                "thread_id": "gmail-thread-a",
            },
            {
                "time": "2026-08-04T10:00:00+00:00",
                "from": "Bob <bob@example.com>",
                "to": "Casey Person",
                "subject": "Re: Project Update",
                "body": "A different discussion with the same normalized subject.",
                "id": "gmail-2",
                "thread_id": "gmail-thread-b",
            },
        ],
    )
    jsonl(
        account / "calendar.jsonl",
        [
            {
                "time": "2026-08-05T09:00:00+08:00",
                "title": "Cobalt review",
                "body": "Review the launch",
                "id": "event-instance",
                "recurring_event_id": "event-series",
                "original_start_time": "2026-08-05T09:00:00+08:00",
                "status": "confirmed",
                "attendees": ["me@example.com", "Alice Example"],
                "attendee_status": {"me@example.com": "accepted", "alice@example.com": "tentative"},
            }
        ],
    )
    jsonl(
        account / "chat.jsonl",
        [
            {
                "time": "2026-08-06T10:00:00Z",
                "sender_name": "Alice Example",
                "sender_id": "users/999",
                "space_name": "Cobalt Room",
                "space_id": "spaces/AAA",
                "thread_id": "spaces/AAA/threads/ONE",
                "id": "spaces/AAA/messages/1",
                "body": "Cobalt launch checklist",
            },
            {
                "time": "2026-08-06T11:00:00Z",
                "sender_name": "Bob",
                "sender_id": "users/456",
                "space_name": "Cobalt Room",
                "space_id": "spaces/AAA",
                "thread_id": "spaces/AAA/threads/TWO",
                "id": "spaces/AAA/messages/2",
                "body": "Other cobalt thread",
            },
        ],
    )
    jsonl(
        home / "Documents/data/whatsapp/Family [family@g.us].jsonl",
        [
            {
                "messageId": "wa-1",
                "conversationId": "family@g.us",
                "conversationTitle": "Family",
                "userId": "15550002@lid",
                "authorPhone": "+1 555 0001",
                "author": "Alice Example",
                "time": "2026-08-07T10:00:00Z",
                "text": "Cobalt family update",
            }
        ],
    )
    write(
        home / "Documents/chatgpt/chat-123.md",
        """# Cobalt writing

- Created: Aug 2, 2026, 9:00 AM
- Link: https://chatgpt.com/c/chat-123

## User

> My unmistakable authored phrase about cobalt.

## Assistant

Assistant-only polished cobalt prose.
""",
    )
    write(
        home / "Documents/claude/claude-123.md",
        """# Claude note

- Created: Aug 3, 2026, 9:00 AM
- Link: https://claude.ai/chat/claude-123

## human

Human-authored cobalt note.

## assistant

Assistant-only cobalt answer.
""",
    )
    jsonl(
        account / "drive.jsonl",
        [{"id": "drive-1", "name": "Cobalt plan", "modifiedTime": "2026-08-08T10:00:00Z", "webViewLink": "https://drive/drive-1", "mimeType": "text/plain"}],
    )

    write(home / "code/README.md", "# Code\n\n- [Cobalt tool](cobalt/): Useful tool.\n")
    write(home / "code/talks/README.md", "# Talks\n\n- 01 Aug 2026. **[Cobalt Talk](cobalt-talk/)** — A talk.\n")
    write(home / "code/llmevals/README.md", "# Evals\n\n- [Cobalt Eval](cobalt/): An eval.\n")
    write(home / "code/blog/description.md", "pages/cobalt.md:description: Cobalt essay\npages/cobalt.md:tags: [launch]\n")
    write(home / "code/til/README.md", "# TIL\n\n- `cobalt.md`: Cobalt notes\n")
    write(home / "code/datastories/config.json", json.dumps({"stories": [{"id": "story-a", "title": "Cobalt Story"}, {"id": "story-b", "title": "Other Story"}]}))
    write(home / "code/llmdemos/config.json", json.dumps({"demos": [{"id": "demo-a", "title": "Cobalt Demo"}, {"id": "demo-b", "title": "Other Demo"}]}))
    mail_index = home / "Documents/Mail/mail-index.sqlite"
    make_mail_index(mail_index)

    config = context.SourceConfig.for_home(home)
    db = home / "Documents/data/context/context.sqlite"
    log = home / ".cache/sanand-scripts/context/query-log.jsonl"
    context.rebuild_database(db, config)
    return home, config, db, log


def rows(db: Path, sql: str, params=()):
    connection = sqlite3.connect(db)
    connection.row_factory = sqlite3.Row
    try:
        return [dict(row) for row in connection.execute(sql, params)]
    finally:
        connection.close()


def test_atomic_rebuild_failure_leaves_live_database_untouched(corpus, monkeypatch) -> None:
    _, config, db, _ = corpus
    before = db.read_bytes()
    monkeypatch.setattr(context, "index_sources", lambda *_: (_ for _ in ()).throw(RuntimeError("boom")))

    with pytest.raises(RuntimeError, match="boom"):
        context.rebuild_database(db, config)

    assert db.read_bytes() == before
    assert not list(db.parent.glob(".context-rebuild-*"))


def test_overlapping_rebuilds_publish_independent_databases(corpus, monkeypatch) -> None:
    _, config, db, _ = corpus
    original_index = context.index_sources

    def overlap(connection, config, built_at):
        original_index(connection, config, built_at)
        connection.execute("UPDATE items SET body='outer build' WHERE native_id='chat-123:1'")
        monkeypatch.setattr(context, "index_sources", original_index)
        context.rebuild_database(db, config)
        assert rows(db, "SELECT body FROM items WHERE native_id='chat-123:1'")[0]["body"] != "outer build"

    monkeypatch.setattr(context, "index_sources", overlap)
    context.rebuild_database(db, config)
    assert rows(db, "SELECT body FROM items WHERE native_id='chat-123:1'")[0]["body"] == "outer build"
    assert not list(db.parent.glob(".context-rebuild-*"))


def test_rebuild_is_deterministic_and_fts_matches(corpus) -> None:
    _, config, db, _ = corpus
    first = rows(db, "SELECT source,native_id,timestamp,title,thread_id,conversation_id,role,extra FROM items ORDER BY id")
    context.rebuild_database(db, config)
    second = rows(db, "SELECT source,native_id,timestamp,title,thread_id,conversation_id,role,extra FROM items ORDER BY id")

    assert first == second
    assert rows(db, "SELECT count(*) n FROM items")[0]["n"] == rows(db, "SELECT count(*) n FROM item_fts")[0]["n"]
    assert rows(db, "PRAGMA integrity_check")[0]["integrity_check"] == "ok"
    assert rows(db, "SELECT count(*) n FROM items WHERE native_id='not-a-date.md'")[0]["n"] == 0
    assert rows(db, "SELECT count(*) n FROM items WHERE native_id='2026-08-02-Bob Project.md'")[0]["n"] == 1


def test_validation_checks_fts_postings(corpus) -> None:
    _, _, db, _ = corpus
    with sqlite3.connect(db) as connection:
        connection.execute("UPDATE items SET body='unindexed text' WHERE source='chatgpt'")
        with pytest.raises(sqlite3.DatabaseError):
            context.validate_database(connection)


def test_database_path_with_uri_characters(corpus) -> None:
    _, config, db, _ = corpus
    renamed = db.with_name("context #100%.sqlite")
    db.rename(renamed)
    assert context.status_database(renamed, config)["sources"]["chatgpt"]["row_count"] == 2


def test_monthly_google_archives_preserve_records_and_locators(corpus) -> None:
    home, config, db, _ = corpus
    before = rows(db, "SELECT source,native_id,thread_id,extra FROM items WHERE source IN ('mail','calendar','gchat') ORDER BY source,native_id")
    account = home / "Documents/data/me@example.com"
    for source in ("mail", "calendar", "chat"):
        (account / f"{source}.jsonl").rename(account / f"{source}-2026-08.jsonl")
    jsonl(account / "mail-2026-09.jsonl", [{"id": "september", "time": "2026-09-01", "subject": "New month"}])
    jsonl(account / "chat-spaces-2026-08.jsonl", [{"name": "spaces/ignored"}])
    context.rebuild_database(db, config)
    after = rows(db, "SELECT source,native_id,thread_id,extra FROM items WHERE source IN ('mail','calendar','gchat') AND native_id != 'september' ORDER BY source,native_id")
    assert after == before
    locators = rows(db, "SELECT locator FROM items WHERE source IN ('mail','calendar','gchat')")
    assert len(locators) == len(before) + 1
    assert all("-2026-" in row["locator"] and "#L" in row["locator"] for row in locators)


def test_native_ids_metadata_actions_people_and_unique_edges(corpus) -> None:
    _, _, db, _ = corpus
    mail = rows(db, "SELECT native_id,thread_id FROM items WHERE source='mail' ORDER BY native_id")
    assert mail == [{"native_id": "gmail-1", "thread_id": "gmail-thread-a"}, {"native_id": "gmail-2", "thread_id": "gmail-thread-b"}]
    chat = rows(db, "SELECT thread_id,conversation_id,extra FROM items WHERE source='gchat' ORDER BY native_id")[0]
    assert chat["thread_id"] == "spaces/AAA/threads/ONE"
    assert chat["conversation_id"] == "spaces/AAA"
    assert json.loads(chat["extra"])["sender_id"] == "users/999"
    calendar = json.loads(rows(db, "SELECT extra FROM items WHERE source='calendar'")[0]["extra"])
    assert calendar["recurring_event_id"] == "event-series"
    assert calendar["status"] == "confirmed"
    assert calendar["attendee_status"]["alice@example.com"] == "tentative"
    wa = rows(db, "SELECT native_id,conversation_id,author,extra FROM items WHERE source='whatsapp'")[0]
    assert (wa["native_id"], wa["conversation_id"], wa["author"]) == ("wa-1", "family@g.us", "Alice Example")
    assert json.loads(wa["extra"])["userId"] == "15550002@lid"
    assert rows(db, "SELECT count(*) n FROM actions")[0]["n"] == 2
    assert rows(db, "SELECT count(DISTINCT fingerprint) n FROM actions")[0]["n"] == 1
    assert rows(db, "SELECT count(*) n FROM item_entities WHERE role='evidence'")[0]["n"] == 1


def test_search_filters_threads_and_provenance(corpus) -> None:
    _, config, db, log = corpus
    hits = context.search_database(db, "Project Update", sources=["mail"], since="2026-08-04", until="2026-08-05", config=config, log_path=log)
    assert [hit["native_id"] for hit in hits] == ["gmail-2"]
    assert context.thread_results(db, "gmail-thread-a")[0]["native_id"] == "gmail-1"
    assert [hit["native_id"] for hit in context.thread_results(db, "spaces/AAA/threads/ONE")] == ["spaces/AAA/messages/1"]
    required = {"source", "timestamp", "title", "author", "role", "native_id", "thread_id", "conversation_id", "locator", "snippet", "score", "why"}
    assert all(required <= hit.keys() and hit["locator"] and hit["why"] for hit in hits)


def test_entities_ambiguity_about_links_and_open_loops(corpus) -> None:
    _, _, db, _ = corpus
    ambiguity = context.entity_results(db, "Alice")
    assert ambiguity == [{"ambiguity": "Alice", "matches": ["Alice Example Organization", "Alice Other"]}]
    entity = context.entity_results(db, "Alice Example")
    assert len(entity) == 1
    assert {item["source"] for item in entity[0]["items"]} >= {"about", "transcript", "mail", "calendar", "gchat", "whatsapp"}
    assert context.entity_results(db, "Alice Ex")[0]["canonical_name"] == "Alice Example Organization"
    assert context.entity_results(db, "Alice O")[0]["canonical_name"] == "Alice Other"
    loops = context.open_loop_results(db, "Alice Example")
    assert len(loops) == 1
    assert len(loops[0]["occurrences"]) == 2
    assert loops[0]["completion_evidence"] is None
    assert {item["source"] for item in loops[0]["later_evidence"]} >= {"mail", "calendar", "gchat", "whatsapp"}
    identities = context.status_database(db, context.SourceConfig.for_home(corpus[0]), identities=True)
    assert any(item["alias"] == "alice" for item in identities["identities"]["ambiguous_aliases"])


def test_unique_shortened_name_links_cross_source_evidence(corpus) -> None:
    _, _, db, _ = corpus
    entity_id = rows(db, "SELECT entity_id FROM entities WHERE canonical_name=?", ("Alice Example Organization",))[0]["entity_id"]
    linked = rows(
        db,
        """SELECT i.source,ie.role FROM item_entities ie JOIN items i ON i.id=ie.item_id
           WHERE ie.entity_id=?""",
        (entity_id,),
    )
    assert {(item["source"], item["role"]) for item in linked} >= {
        ("mail", "recipient"), ("calendar", "attendee"), ("gchat", "sender"), ("whatsapp", "sender"),
    }


def test_ambiguous_shortened_name_does_not_link(corpus) -> None:
    _, _, db, _ = corpus
    ambiguity = context.entity_results(db, "Casey Person")
    assert ambiguity == [{
        "ambiguity": "Casey Person",
        "matches": ["Casey Person Organization A", "Casey Person Organization B"],
    }]
    assert not rows(
        db,
        """SELECT ie.entity_id FROM item_entities ie JOIN items i ON i.id=ie.item_id
           WHERE i.native_id='gmail-2' AND ie.role='recipient'""",
    )


def test_generic_search_boosts_unique_shortened_entity(corpus) -> None:
    _, config, db, log = corpus
    hits = context.search_database(db, "Alice Example cobalt", config=config, log_path=log)
    assert any("entity" in hit["why"] for hit in hits)


def test_only_explicit_identity_metadata_becomes_aliases(corpus) -> None:
    _, _, db, _ = corpus
    aliases = {row["alias"] for row in rows(db, "SELECT alias FROM aliases")}
    assert {"alice@example.com", "users/123", "15550001@lid"} <= aliases
    assert not {"unrelated.source@example.com", "unrelated@example.com", "users/999", "999999@g.us"} & aliases


def test_chat_roles_style_and_assets(corpus) -> None:
    _, config, db, log = corpus
    roles = rows(db, "SELECT source,role,count(*) n FROM items WHERE source IN ('chatgpt','claude') GROUP BY source,role ORDER BY source,role")
    assert roles == [
        {"source": "chatgpt", "role": "assistant", "n": 1},
        {"source": "chatgpt", "role": "user", "n": 1},
        {"source": "claude", "role": "assistant", "n": 1},
        {"source": "claude", "role": "user", "n": 1},
    ]
    style = context.style_results(db, "cobalt", config=config, log_path=log)
    assert style
    assert all(hit["role"] != "assistant" for hit in style)
    assert {hit["source"] for hit in style} >= {"chatgpt", "claude", "mail"}
    assert rows(db, "SELECT count(*) n FROM items WHERE source='asset_registry' AND locator LIKE '%config.json%'")[0]["n"] == 4
    assert context.assets_results(db, "Cobalt Story", config=config, log_path=log)[0]["native_id"].endswith("#story-a")


def test_timestamped_chatgpt_markdown(corpus) -> None:
    home, config, db, log = corpus
    write(home / "Documents/chatgpt/export.md", """\ufeff---
title: "An exported conversation"
date: 2026-11-26T12:45:08.324+08:00
source: "https://chatgpt.com/c/export-123/?ref=copy#turn"
---

# User

_2026-11-25T23:49:17.478Z_

Example with role headings in the message.

## Assistant

~~~markdown
# ChatGPT
~~~

# ChatGPT

_2026-11-26T08:50:06.531+08:00_

Response includes independent evidence.

# User

Next question without a timestamp.
""")
    context.rebuild_database(db, config)
    turns = rows(db, """SELECT native_id,title,timestamp,role,body,locator FROM items
                        WHERE conversation_id='export-123' ORDER BY id""")
    assert [(turn["native_id"], turn["role"], turn["timestamp"]) for turn in turns] == [
        ("export-123:1", "user", "2026-11-25T23:49:17.478000+00:00"),
        ("export-123:2", "assistant", "2026-11-26T00:50:06.531000+00:00"),
        ("export-123:3", "user", ""),
    ]
    assert {turn["title"] for turn in turns} == {"An exported conversation"}
    assert [turn["locator"].rsplit("#L", 1)[1] for turn in turns] == ["7", "19", "25"]
    assert "## Assistant\n\n~~~markdown\n# ChatGPT\n~~~" in turns[0]["body"]
    assert turns[1]["body"] == "Response includes independent evidence."
    hits = context.search_database(db, "independent evidence", sources=["chatgpt"], since="2026-11-26", config=config, log_path=log)
    assert [hit["native_id"] for hit in hits] == ["export-123:2"]


def test_legacy_chat_markdown_keeps_nested_headings_and_uses_header_metadata(corpus) -> None:
    home, config, db, _ = corpus
    write(home / "Documents/chatgpt/older.md", """# ChatGPT

- Link: https://chatgpt.com/c/older-123
- Created: 2026-11-24T10:00:00Z

## User

```markdown
## ChatGPT
```

# User

- Link: https://chatgpt.com/c/quoted-link

## ChatGPT

Older response.

```text
An unterminated fence in a captured message.

## User

The next archived turn.
""")
    context.rebuild_database(db, config)
    turns = rows(db, "SELECT title,role,body,timestamp FROM items WHERE conversation_id='older-123' ORDER BY id")
    assert len(turns) == 3
    assert turns[0] == {
        "title": "ChatGPT", "role": "user", "timestamp": "2026-11-24T10:00:00+00:00",
        "body": "```markdown\n## ChatGPT\n```\n\n# User\n\n- Link: https://chatgpt.com/c/quoted-link",
    }
    assert turns[1]["role"] == "assistant" and turns[1]["body"].startswith("Older response.")
    assert turns[2]["role"] == "user" and turns[2]["body"] == "The next archived turn."


def test_native_archive_protects_role_headings_in_message_bodies(corpus) -> None:
    _, config, db, log = corpus
    body = "A literal transcript example.\n\n## User\n\nThis heading belongs to the answer."
    write(config.claude / "duplicate-a.md", f"# Example\n\n- Link: https://claude.ai/chat/example\n\n## User\n\nReal question.\n\n## Assistant\n\n{body}\n\n## User\n\nNext question.\n")
    write(config.claude / "duplicate-b.md", (config.claude / "duplicate-a.md").read_text().replace("# Example", "# Retitledsample", 1))
    write(config.claude / "conversations.json", json.dumps([{
        "uuid": "example", "chat_messages": [{"sender": "assistant", "text": body}],
    }]))
    modern = "A second transcript.\n\n# User\n\n_2026-11-25T12:00:00Z_\n\nCopied heading."
    write(config.chatgpt / "modern.md", f'---\nsource: "https://chatgpt.com/c/modern"\n---\n\n# ChatGPT\n\n{modern}\n\n# User\n\nActual turn.\n')
    node = {"author": {"role": "assistant"}, "content": {"content_type": "text", "parts": [modern]}}
    write(config.chatgpt / "conversations-000.json", json.dumps([{
        "id": "modern", "current_node": "tip", "mapping": {"tip": {"parent": None, "message": node}},
    }]))
    context.rebuild_database(db, config)
    turns = rows(db, "SELECT native_id,body,role,extra FROM items WHERE conversation_id IN ('example','modern') ORDER BY native_id")
    assert [row["native_id"] for row in turns] == ["example:1", "example:2", "example:3", "modern:1", "modern:2"]
    assert turns[1]["body"] == body and turns[1]["role"] == "assistant"
    assert len(json.loads(turns[1]["extra"])["alternate_locators"]) == 1
    assert turns[3]["body"] == modern
    hits = context.search_database(db, "retitledsample", sources=["claude"], config=config, log_path=log)
    assert len(hits) == 3 and {hit["conversation_id"] for hit in hits} == {"example"}


def test_whatsapp_deduplication_prefers_current_and_requires_verified_alias(corpus, monkeypatch) -> None:
    _, config, db, log = corpus
    for file, chat, text, cli in [
        ("legacy", "101@lid", "Old text", False),
        ("copy", "101@lid", "Old text", False),
        ("current", "999@s.whatsapp.net", "New text", True),
        ("unrelated", "777@lid", "Distinct chat", False),
    ]:
        row = {"messageId": "repeated-id", "conversationId": chat, "text": text}
        if cli:
            row["wacli"] = {"Text": text, "Edited": True}
        jsonl(config.whatsapp / f"{file}.jsonl", [row])
    monkeypatch.setattr(context, "whatsapp_aliases", lambda *_: {"101@lid": "999@s.whatsapp.net"})
    context.rebuild_database(db, config)
    copies = rows(db, "SELECT conversation_id,body,locator,extra FROM items WHERE native_id='repeated-id' ORDER BY conversation_id")
    assert [(row["conversation_id"], row["body"]) for row in copies] == [
        ("777@lid", "Distinct chat"), ("999@s.whatsapp.net", "New text"),
    ]
    assert json.loads(copies[1]["extra"])["alternate_locators"] == [
        "~/Documents/data/whatsapp/copy.jsonl#L1", "~/Documents/data/whatsapp/legacy.jsonl#L1",
    ]
    assert len(context.search_database(db, "New text", sources=["whatsapp"], config=config, log_path=log)) == 1


def test_style_applies_authorship_filter_before_ranking(corpus) -> None:
    _, config, db, log = corpus
    with sqlite3.connect(db) as connection:
        for number in range(100):
            context.add_item(connection, source="chatgpt", role="assistant", title="Authorshiptest", locator=f"fixture:{number}")
        context.add_item(connection, source="chatgpt", role="user", body="Authorshiptest", native_id="authored", locator="fixture:user")
        connection.execute("INSERT INTO item_fts(item_fts) VALUES('rebuild')")
    hits = context.style_results(db, "Authorshiptest", limit=1, config=config, log_path=log)
    assert [hit["native_id"] for hit in hits] == ["authored"]
    assert json.loads(log.read_text().splitlines()[-1])["result_count"] == 1


def test_mail_authorship_matches_sender_address(corpus) -> None:
    home, config, db, log = corpus
    jsonl(home / "Documents/data/me@example.com/mail.jsonl", [
        {"id": "sent", "from": "My Name <ME@example.com>", "body": "senderauthorship"},
        {"id": "received", "from": '"me@example.com" <other@example.com>', "body": "senderauthorship"},
    ])
    context.rebuild_database(db, config)
    assert [hit["native_id"] for hit in context.style_results(db, "senderauthorship", config=config, log_path=log)] == ["sent"]


def test_unknown_tokens_cannot_occupy_all_lexical_candidate_terms(corpus) -> None:
    _, config, db, log = corpus
    query = "unindexedone unindexedtwo unindexedthree unindexedfour unindexedfive unindexedsix unindexedseven unindexedeight cobalt"
    assert context.search_database(db, query, config=config, log_path=log)


def test_entity_candidates_are_filtered_before_the_cutoff(corpus) -> None:
    _, config, db, log = corpus
    with sqlite3.connect(db) as connection:
        entity_id = connection.execute("SELECT entity_id FROM entities WHERE canonical_name='Alice Example Organization'").fetchone()[0]
        for number in range(100):
            item_id = context.add_item(connection, source="mail", timestamp="2026-08-20", locator=f"fixture:{number}")
            connection.execute("INSERT INTO item_entities VALUES(?,?,?)", (item_id, entity_id, "recipient"))
    hits = context.search_database(db, "Alice Example", sources=["calendar"], config=config, log_path=log)
    assert any("entity" in hit["why"] for hit in hits)


def test_routing_reasons_recency_and_as_of(corpus) -> None:
    _, config, db, log = corpus
    subject = context.search_database(db, "Subject: Project Update", config=config, log_path=log)
    sender = context.search_database(db, "From: Bob", config=config, log_path=log)
    entity = context.search_database(db, "Alice Example cobalt", config=config, log_path=log)
    action = context.search_database(db, "What should I follow up with Alice Example about?", config=config, log_path=log)
    open_loop = context.search_database(db, "Show open loops for Alice Example", config=config, log_path=log)
    generic_action = context.search_database(db, "Cobalt action", config=config, log_path=log)
    recent = context.search_database(db, "recent cobalt", as_of="2026-08-09", config=config, log_path=log)
    old_as_of = context.search_database(db, "recent cobalt", as_of="2026-08-03", config=config, log_path=log)

    assert "subject" in subject[0]["why"]
    assert "sender" in sender[0]["why"]
    assert any("entity" in hit["why"] and "about-link" in hit["why"] for hit in entity)
    assert action[0]["source"] == "transcript" and "action" in action[0]["why"]
    assert any("action" in hit["why"] for hit in open_loop)
    assert all("action" not in hit["why"] for hit in generic_action)
    assert any("recent" in hit["why"] for hit in recent)
    assert [hit["native_id"] for hit in recent] != [hit["native_id"] for hit in old_as_of]


@pytest.mark.parametrize(
    "phrase",
    [
        "action item", "action items", "next step", "next steps", "prepare for meeting",
        "prepare for the meeting", "prepare me for meeting", "prepare me for the meeting",
    ],
)
def test_action_intent_variants_route_actions(corpus, phrase) -> None:
    _, config, db, log = corpus
    hits = context.search_database(db, f"{phrase} Alice Example", config=config, log_path=log)
    assert any("action" in hit["why"] for hit in hits)


@pytest.mark.parametrize("phrase", ["action", "what happened"])
def test_non_action_intent_phrases_do_not_route_actions(corpus, phrase) -> None:
    _, config, db, log = corpus
    hits = context.search_database(db, f"{phrase} Alice Example", config=config, log_path=log)
    assert all("action" not in hit["why"] for hit in hits)


@pytest.mark.parametrize("phrase", ["open loops", "follow-up"])
def test_intent_only_search_finds_actions(corpus, phrase) -> None:
    _, config, db, log = corpus
    hits = context.search_database(db, phrase, config=config, log_path=log)
    assert any("action" in hit["why"] for hit in hits)


def test_guardrail_boilerplate_cannot_trigger_routing_modes(corpus) -> None:
    _, config, db, log = corpus
    hits = context.search_database(
        db,
        "Cobalt\n\nGuardrails:\nPrepare for a recent follow-up with Alice Example about the last meeting.",
        config=config,
        log_path=log,
    )
    assert hits
    assert all(not {"entity", "action", "recent"} & set(hit["why"]) for hit in hits)


def test_historical_mail_federation_has_no_invented_thread(corpus) -> None:
    _, config, db, log = corpus
    hits = context.search_database(db, "cobalt archive", since="2024-01-01", until="2025-01-01", config=config, log_path=log)
    hit = next(item for item in hits if item["source"] == "historical_mail")
    assert hit["native_id"] == "<old-1@example.com>"
    assert hit["thread_id"] == ""
    assert hit["locator"] == "/archive/old.mbox#byte=120,80"


@pytest.mark.parametrize("sources", [["mail"], ["historical_mail"]])
def test_historical_mail_is_part_of_logical_mail_source(corpus, sources) -> None:
    _, config, db, log = corpus
    hits = context.search_database(
        db, "cobalt archive", sources=sources, since="2024-01-01", until="2025-01-01",
        config=config, log_path=log,
    )
    assert [hit["source"] for hit in hits] == ["historical_mail"]


def test_explicit_historical_mail_search_handles_email_addresses(corpus) -> None:
    _, config, db, log = corpus
    hits = context.search_database(db, "ada@example.com", sources=["historical_mail"], config=config, log_path=log)
    assert [hit["native_id"] for hit in hits] == ["<old-1@example.com>"]


def test_realistic_long_prompt_search_is_fast_and_ignores_boilerplate(corpus) -> None:
    _, config, db, log = corpus
    connection = sqlite3.connect(db)
    template = (
        "INSERT INTO items(source,native_id,timestamp,title,body,summary,locator) "
        "VALUES('mail',?,?,?,?,?,?)"
    )
    connection.executemany(
        template,
        [
            (f"bulk-{index}", "2025-01-01", f"Routine newsletter {index}",
             "generic planning update and operational status", "weekly digest", f"fixture://bulk/{index}")
            for index in range(3000)
        ],
    )
    connection.execute("INSERT INTO item_fts(item_fts) VALUES('rebuild')")
    connection.commit()
    connection.close()
    prompt = """Draft a concise reply to Alice about the Cobalt launch memo.

From: Alice Example <alice@example.com>
Subject: Project Update

Guardrails:
- Use relevant skills and search past conversations extensively.
- Read all instructions, cite sources, and prepare for a recent follow-up with Alice Example.
<skill name="mail">Boilerplate that must not become retrieval terms.</skill>
"""
    context.search_database(db, prompt, config=config, log_path=log)
    timings = []
    results = []
    for _ in range(5):
        started = time.perf_counter()
        results = context.search_database(db, prompt, config=config, log_path=log)
        timings.append(time.perf_counter() - started)
    mail = next(hit for hit in results if hit["native_id"] == "gmail-1")
    assert {"subject", "entity"} <= set(mail["why"])
    assert max(timings) < 0.2


def test_long_research_prompt_matches_shortened_name_quickly(corpus) -> None:
    _, config, db, log = corpus
    prompt = """Prepare a source-grounded research brief on the Cobalt launch for an executive discussion. Search my transcripts, email, calendar, chat, and project notes, and connect evidence across sources rather than relying on a single mention. Focus especially on what Alice Example decided, said, or was asked to do, and identify the launch memo, dates, owners, open questions, risks, follow-up context, and any disagreement. Distinguish direct evidence from summaries, preserve the original source locators, and prefer the newest relevant material when multiple records overlap. Explain the sequence of events, note which claims are supported by more than one source, and call out missing evidence or uncertainty. The result should be concise enough to review quickly but detailed enough to support a research conversation about the Cobalt launch and the decisions around it."""
    assert "Guardrails:" not in prompt

    context.search_database(db, prompt, config=config, log_path=log)
    timings = []
    results = []
    for _ in range(5):
        started = time.perf_counter()
        results = context.search_database(db, prompt, config=config, log_path=log)
        timings.append(time.perf_counter() - started)

    mail = next(hit for hit in results if hit["native_id"] == "gmail-1")
    assert "entity" in mail["why"]
    assert max(timings) < 0.2


def test_status_and_compact_query_log(corpus) -> None:
    home, config, db, log = corpus
    assert config.log_path == home / ".cache/sanand-scripts/context/query-log.jsonl"
    status = context.status_database(db, config)
    assert status["database_bytes"] > 0
    assert status["built_at"]
    assert status["sources"]["mail"]["row_count"] == 2
    assert "latest_item_time" in status["sources"]["mail"]
    assert "source_mtime" in status["sources"]["mail"]
    assert "missing_sources" in status and "stale_sources" in status

    context.search_database(db, "secret body marker", config=config, log_path=log)
    entry = json.loads(log.read_text().splitlines()[-1])
    assert {"timestamp", "mode", "query", "filters", "result_count", "result_sources", "latency_ms"} <= entry.keys()
    assert "body" not in entry and "secret body marker" == entry["query"]
    assert str(home) not in json.dumps(entry)


def test_wacli_current_fields_preserve_legacy_text_and_sender_identity(corpus):
    home, config, db, _ = corpus
    path = home / "Documents/data/whatsapp/Family [family@g.us].jsonl"
    jsonl(path, [{
        "messageId": "wa-1", "conversationId": "family@g.us", "conversationTitle": "Old Family",
        "author": "Alice Example", "userId": "wrong-group-id", "isOutgoing": True,
        "time": "2026-08-07T10:00:00Z", "text": "old preserved text",
        "mediaPath": "media/picture.jpg", "reactions": "heart 2",
        "wacli": {"ChatName": "Current Family", "Timestamp": "2026-08-07T10:00:01Z",
                  "SenderJID": "15550001@lid", "SenderName": "", "Text": "current edited text",
                  "FromMe": False, "Edited": True, "Revoked": False, "DeletedForMe": False},
    }])
    context.rebuild_database(db, config)
    r = rows(db, "select body,title,author,role,extra from items where source='whatsapp'")[0]
    assert (r["body"], r["title"], r["author"], r["role"]) == ("current edited text", "Current Family", "Alice Example", "other")
    extra = json.loads(r["extra"])
    assert extra["legacyText"] == "old preserved text"
    assert extra["userId"] == "15550001@lid"
    assert extra["mediaPath"] == "media/picture.jpg"
    assert extra["reactions"] == "heart 2" and extra["isEdited"] is True
    assert json.loads(path.read_text())["text"] == "old preserved text"


def test_wacli_empty_current_text_does_not_resurrect_old_text(corpus):
    home, config, db, _ = corpus
    jsonl(home / "Documents/data/whatsapp/Family [family@g.us].jsonl", [{
        "messageId": "wa-1", "conversationId": "family@g.us", "text": "old retained payload",
        "wacli": {"Text": "", "FromMe": False, "Revoked": True, "DeletedForMe": True},
    }])
    context.rebuild_database(db, config)
    r = rows(db, "select body,extra from items where source='whatsapp'")[0]
    assert r["body"] == ""
    extra = json.loads(r["extra"])
    assert extra["legacyText"] == "old retained payload"
    assert extra["isRecalled"] is True and extra["deletedForMe"] is True

def test_swipe_current_decisions(tmp_path):
    config = context.SourceConfig.for_home(tmp_path / "home")
    root = config.home / "Dropbox/Apps/swipe"
    card = {"id": "q1", "question": "Which cobalt demo?", "a": "Old demo", "b": "New demo",
            "context": "Agent-written background"}
    def event(seq, op, snapshot=card, **extra):
        return {"id": f"e{seq}", "seq": seq, "time": f"2026-12-08T01:{seq:02}:00Z",
                "op": op, "snapshot": snapshot, **extra}
    path = jsonl(root / "decisions-2026-12.jsonl", [
        event(1, "vote", option="a", answer="Old demo"),
        event(2, "vote", option="b", answer="New demo"),
        event(3, "comment", comment="Cobalt is relatable"),
        event(4, "undo", target="e2"),
        event(5, "vote", snapshot=card | {"question": "Which copper demo?"}, option="b", answer="New demo"),
        event(6, "skip", snapshot=card | {"question": "Which copper demo?"}),
        event(7, "comment", comment=""),
        event(8, "undo", target="e7"),
        event(9, "vote", option="equal", answer="Equal"),
        event(10, "undo", target="e9", orphaned=True),
    ])
    jsonl(root / "pending.jsonl", [card | {"id": "pending", "question": "Unanswered zinc"}])
    db = tmp_path / "index.sqlite"
    context.rebuild_database(db, config)
    got = rows(db, "SELECT * FROM items WHERE source='swipe'")
    assert len(got) == 1
    assert "Equal" in got[0]["body"] and "Cobalt is relatable" in got[0]["body"]
    assert got[0]["locator"].endswith("#L9")
    assert "Agent-written background" in got[0]["summary"]
    assert "Agent-written background" not in got[0]["body"]
    assert context.search_database(db, "cobalt", sources=["swipe"], config=config)[0]["source"] == "swipe"
    with path.open("a") as handle:
        handle.write("{broken\n")
    context.rebuild_database(db, config)
    assert not rows(db, "SELECT * FROM items WHERE source='swipe'")
    assert context.status_database(db, config)["sources"]["swipe"]["warning"]


def test_feedly_read_and_pending_sources(tmp_path):
    config = context.SourceConfig.for_home(tmp_path / "home")
    base = {"id": "a", "title": "Cobalt article", "body": "A novel verification workflow",
            "url": "https://example.com", "feed": "Example", "author": "Author",
            "published": "2026-12-10T00:00:00+00:00", "observed_at": "2026-12-14T00:00:00+00:00"}
    root = config.data / "feedly"
    jsonl(root / "read-2026-12.jsonl", [{**base, "status": "read", "action_at": "2026-12-12T01:00:00+00:00"}])
    jsonl(root / "pending.jsonl", [{**base, "id": "b", "status": "pending", "action_at": ""}])
    db = tmp_path / "index.sqlite"
    context.rebuild_database(db, config)
    with sqlite3.connect(db) as conn:
        got = conn.execute("SELECT timestamp,summary,locator FROM items WHERE source='feedly' ORDER BY timestamp").fetchall()
    assert len(got) == 2
    assert got[0][0].startswith("2026-12-10") and "pending" in got[0][1]
    assert got[1][0].startswith("2026-12-12") and "read" in got[1][1]
    assert got[1][2].endswith("read-2026-12.jsonl#L1")



def test_phone_sources_are_searchable_and_keep_observation_semantics(tmp_path):
    import hashlib
    from contextlib import closing

    home = tmp_path / "home"
    root = home / "Documents/data/phone-test"
    manifest = {"format": 2, "device": {"device_id": "test"}, "sources": {}}
    stamp = 1796659200000

    def source(name, records):
        entries = [{"_sync": {"id": str(i), "missing_since": None}, "data": row}
                   for i, row in enumerate(records)]
        p = jsonl(root / f"{name}.jsonl", entries)
        manifest["sources"][name] = {
            "path": p.name, "sha256": hashlib.sha256(p.read_bytes()).hexdigest(),
        }

    source("calls", [{"date": stamp, "type": 3, "name": "Alice Example", "number": "+15551234567", "duration": 0}])
    source("sms", [{"date": stamp, "type": 1, "address": "BANK", "body": "OTP 123456 do not disclose"}])
    source("shared_files", [{"path": "/sdcard/Download/The Negotiator.epub", "size": 100, "mtime": stamp, "readable": True},
                            {"path": "/sdcard/Music/Breathless.mp3", "size": 4194304, "mtime": stamp, "readable": True}])
    source("app_usage", [{"kind": "summary", "interval": "daily", "begin_ms": stamp,
                          "lastTimeUsed": stamp + 5000, "package": "com.microsoft.emmx",
                          "totalTimeUsed": 120000, "appLaunchCount": 3},
                         {"kind": "summary", "interval": "weekly", "begin_ms": stamp, "package": "com.microsoft.emmx", "totalTimeUsed": 999999}])
    source("readera", [{"kind": "book", "record": {"data": {"doc_title": "The Negotiator", "doc_authors": "Frederick Forsyth",
                              "doc_last_read_time": stamp, "doc_position": '{"ratio":0.484,"page":356,"pagesCount":735}'}}}])
    manifest["sources"]["readera"]["export_mtime"] = stamp // 1000
    source("antennapod", [{"kind": "playback", "record": {"episode_title": "AI research", "podcast_title": "Example Podcast",
                                                          "position": 60000, "duration": 180000, "last_played_time": stamp}}])
    source("settings_system", [{"name": "screen_brightness_mode", "value": "1"},
                               {"name": "secret_token", "value": "do-not-index"}])
    write(root / "manifest.json", json.dumps(manifest))
    jsonl(home / "Music/music-events/phone/2026-12-07-fixture.jsonl",
          [{"id": "one", "time": "2026-12-07T09:00:00+08:00", "event": "startup", "track": "Test song"}])
    usage = home / "Documents/data/usage/usage.sqlite"
    usage.parent.mkdir(parents=True)
    with closing(sqlite3.connect(usage)) as conn:
        conn.execute("CREATE TABLE events(time,action,target,duration_ms,source_id,part,source,device)")
        conn.executemany("INSERT INTO events VALUES(?,?,?,?,?,?,?,?)", [
            ("2026-12-07T01:00:00+00:00", "startup", "Test song", 10, "one", "journal", "music-events", "phone"),
            ("2026-12-07T02:00:00+00:00", "audible-start", "Second song", 20, "two", "journal", "music-events", "phone"),
            ("2026-12-07T03:00:00+00:00", "audible-start", "Laptop song", 20, "three", "journal", "music-events", "laptop"),
        ])
        conn.commit()
    db = tmp_path / "index.sqlite"
    context.rebuild_database(db, context.SourceConfig.for_home(home))
    for query, source_name, expected in [
        ("missed call", "phone_calls", "Alice Example"),
        ("BANK", "phone_sms", "BANK"),
        ("The Negotiator", "phone_reading", "48.4%"),
        ("Breathless", "phone_files", "4194304"),
        ("Edge browser", "phone_usage", "120000"),
        ("podcast playback", "phone_podcast", "AI research"),
        ("screen brightness", "phone_settings", "screen_brightness_mode"),
        ("startup", "phone_music", "startup"),
    ]:
        hits = context.search_database(db, query, sources=[source_name], limit=5)
        assert hits and expected.casefold() in json.dumps(hits).casefold(), (query, hits)
        assert all(hit["locator"] for hit in hits)
    with closing(sqlite3.connect(db)) as conn:
        assert conn.execute("select count(*) from items where source='phone_usage'").fetchone()[0] == 1
        assert conn.execute("select count(*) from items where source='phone_music'").fetchone()[0] == 2
        text = " ".join(row[0] for row in conn.execute("select body from items"))
        assert "123456" not in text and "do-not-index" not in text and "+15551234567" not in text
        assert not conn.execute("select 1 from items where source like 'phone_%' and role='user'").fetchone()
    # A half-copied source must be reported as unavailable, not indexed.
    (root / "calls.jsonl").write_text("{}\n", encoding="utf-8")
    context.rebuild_database(db, context.SourceConfig.for_home(home))
    with closing(sqlite3.connect(db)) as conn:
        assert conn.execute("select count(*) from items where source='phone_calls'").fetchone()[0] == 0
        assert "hash" in conn.execute("select warning from source_status where source='phone_calls'").fetchone()[0].lower()


def test_gemini_team_sites_and_weekly_packs(tmp_path):
    home = tmp_path / "home"
    write(home / "Documents/gemini/note.md", """# Gemini note

- Link: https://gemini.google.com/app/abc123
- Created: 2026-12-24T05:23:29.461000Z

## User

Quartz question

## Assistant

Quartz answer
""")
    write(home / "code/innovation-team/meetings/2026-12-16-team-1.yaml", """headline: Quartz day
summary: Two demos.
items:
  - at: "0:37"
    demo: quartz-builder
    who: [Alice, Bob]
    title: Build it in quartz
    text: Alice built a model.
  - at: "6:44"
    who: [Bob]
    title: Why is one person faster?
    text: Compare recordings.
""")
    write(home / "code/innovation-team/demos/quartz-builder.md", """---
title: Quartz Builder
tagline: Describe it, and AI builds it.
people: [Alice]
url: https://example.com/quartz
clip: 2026-11-01-team-1@1:00
---
## Limits

- It does not know weight.
""")
    write(home / "code/aibuilders/notes/voice.md", """---
title: Run voice surveys
updated: '2026-11-27'
contributors: [bob-example]
---

## In 30 seconds

Bob phoned a clinic.
""")
    jsonl(home / "Documents/data/weekly/2026-12-13/artifacts.jsonl", [
        {"ref": "codex:1", "src": "codex-session", "time": "2026-12-14T02:00:00Z", "ctx": "/repo", "text": "Fix the quartz script"},
        {"ref": "~/code/til/til.md:1-1", "src": "til", "time": "3 Dec 2026", "text": "Learnt about quartz"},
        {"ref": "codex:2", "src": "codex-session", "time": "2026-12-14T03:00:00Z", "ctx": "/repo", "text": "Fix the  quartz script"},
        {"ref": "swipe:1", "src": "swipe", "time": "2026-12-14T02:00:00Z", "text": "Already indexed"},
    ])
    config, db = context.SourceConfig.for_home(home), home / "context.sqlite"
    counts = context.rebuild_database(db, config)["counts"]
    assert {key: counts[key] for key in ("gemini", "innovation_team", "aibuilders", "weekly")} == {
        "gemini": 2, "innovation_team": 4, "aibuilders": 1, "weekly": 2,
    }
    found = {row["native_id"]: row for row in rows(db, "SELECT native_id,timestamp,author,summary,locator,role FROM items")}
    assert found["abc123:1"]["role"] == "user" and found["abc123:1"]["timestamp"].startswith("2026-12-24T05:23")
    assert found["2026-12-16-team-1@6:44"]["locator"] == "~/code/innovation-team/meetings/2026-12-16-team-1.yaml#L9"
    demo = found["demos/quartz-builder"]
    assert (demo["timestamp"], demo["author"]) == ("2026-12-16", "Alice")  # the latest meeting beats the clip
    assert demo["summary"].endswith("https://example.com/quartz")
    assert (found["notes/voice"]["timestamp"], found["notes/voice"]["summary"]) == ("2026-11-27", "Bob phoned a clinic.")
    assert found["~/code/til/til.md:1-1#2"]["timestamp"] == "2026-12-03"
    hits = context.assets_results(db, "quartz builder", config=config, log_path=home / "log.jsonl")
    assert {hit["native_id"] for hit in hits[:2]} == {"demos/quartz-builder", "2026-12-16-team-1@0:37"}  # the demo and its showing


def test_notes_to_self_are_searchable_and_bad_yaml_does_not_stop_the_build(corpus, capsys) -> None:
    home, config, db, _ = corpus
    folder = home / "Dropbox/notes/transcripts"
    write(folder / "2026-08-03 Notes.md", "---\nnotes-to-self:\n  - {kind: todo, note: Learn zorbing., quote: zorb}\n---\n\nHello\n")
    write(folder / "2026-08-04 Broken.md", "---\nkeywords: [Why?, a: b: c]\n---\n\nThe quokka call\n")
    write(folder / "2026-08-05 ScalarFM.md", "---\njust a string\n---\n\nThe capybara call\n")
    write(home / "Documents/chatgpt/2026-08-broken.md", "---\nkeywords: [unclosed\n---\n\n# User\n\nTell me about pangolins\n")
    write(home / "code/innovation-team/meetings/2026-08-06-broken.yaml", "items: [unclosed\n")
    write(home / "code/innovation-team/demos/broken-demo.md", "---\ntags: [unclosed\n---\n\n## In 30 seconds\nAxolotl demo\n")
    context.rebuild_database(db, config)
    assert [hit["native_id"] for hit in context.search_database(db, "zorbing", config=config)] == ["2026-08-03 Notes.md"]
    assert [hit["native_id"] for hit in context.search_database(db, "quokka", config=config)] == ["2026-08-04 Broken.md"]
    assert [hit["native_id"] for hit in context.search_database(db, "capybara", config=config)] == ["2026-08-05 ScalarFM.md"]
    assert [hit["native_id"] for hit in context.search_database(db, "pangolins", config=config)] == ["2026-08-broken:1"]
    assert [hit["native_id"] for hit in context.search_database(db, "axolotl", config=config)] == ["demos/broken-demo"]
    stderr = capsys.readouterr().err
    assert "fix the YAML" in stderr and "Skipped malformed YAML" in stderr
