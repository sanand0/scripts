import json
import sqlite3
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import browsing_history


def history_row(source: str, visit_id: int) -> dict[str, object]:
    return {
        "activity_source": "history",
        "timestamp": "2026-07-17T12:00:00Z",
        "_sort_visit_time": 13_450_000_000_000_000,
        "url": "https://example.com/page",
        "title": "Example",
        "profile": "Default",
        "profile_name": "Synced account",
        "source": source,
        "visit_id": visit_id,
        "url_id": visit_id,
    }


class BrowsingHistoryTest(unittest.TestCase):
    def test_device_labels_and_canonical_visit_keys(self):
        mapping = {"phone-guid": "phone", "": "graphene"}
        self.assertEqual(browsing_history.device_label("phone-guid", mapping), "phone")
        self.assertEqual(browsing_history.device_label("unmapped-guid", mapping), "unknown:unmapped")
        self.assertEqual(browsing_history.device_label("", mapping), "graphene")

        first = history_row("/edge-a/Default/History", 10) | {
            "originator_cache_guid": "sync-guid",
            "originator_visit_id": 42,
        }
        second = history_row("/edge-b/Default/History", 900) | {
            "originator_cache_guid": "sync-guid",
            "originator_visit_id": 42,
        }
        self.assertEqual(browsing_history.visit_key(first), browsing_history.visit_key(second))
        self.assertNotEqual(
            browsing_history.visit_key(history_row("/edge-a/Default/History", 10)),
            browsing_history.visit_key(history_row("/edge-b/Default/History", 10)),
        )

    def test_history_rows_preserve_edge_device_fields(self):
        with tempfile.TemporaryDirectory() as directory:
            history = Path(directory) / "Default" / "History"
            history.parent.mkdir()
            with sqlite3.connect(history) as con:
                con.execute("CREATE TABLE urls (id INTEGER, url TEXT, title TEXT, visit_count INTEGER, typed_count INTEGER, last_visit_time INTEGER, hidden INTEGER)")
                con.execute("CREATE TABLE visits (id INTEGER, url INTEGER, visit_time INTEGER, transition INTEGER, originator_cache_guid TEXT, originator_visit_id INTEGER, is_known_to_sync INTEGER, app_id TEXT)")
                con.execute("INSERT INTO urls VALUES (7, 'https://example.test', 'Example', 1, 0, 0, 0)")
                con.execute("INSERT INTO visits VALUES (9, 7, 13450000000000000, 0, 'phone-guid', 31, 1, 'edge-app')")
            with patch.object(browsing_history, "device_map", return_value={"phone-guid": "phone"}):
                row = next(browsing_history.iter_history_rows(history, None, None, None))

        self.assertEqual(row["device"], "phone")
        self.assertEqual(row["originator_cache_guid"], "phone-guid")
        self.assertEqual(row["originator_visit_id"], 31)
        self.assertEqual(row["is_known_to_sync"], 1)
        self.assertEqual(row["app_id"], "edge-app")
        self.assertEqual(row["visit_key"], "sync:phone-guid:31")

    def test_query_device_filter_and_dedupes_synced_visits(self):
        rows = [
            history_row("/edge-a/Default/History", 10) | {
                "profile": "Default",
                "originator_cache_guid": "sync-guid",
                "originator_visit_id": 42,
                "device": "phone",
                "visit_key": "sync:sync-guid:42",
            },
            history_row("/edge-b/Profile 2/History", 11) | {
                "profile": "Profile 2",
                "originator_cache_guid": "sync-guid",
                "originator_visit_id": 42,
                "device": "phone",
                "visit_key": "sync:sync-guid:42",
            },
            history_row("/edge-a/Default/History", 12) | {"profile": "Default 2", "device": "graphene"},
        ]
        with tempfile.TemporaryDirectory() as directory:
            db = Path(directory) / "history.db"
            with patch.object(browsing_history, "merged_rows", return_value=iter(rows)):
                browsing_history.sync_database(db, [])
            phone = list(browsing_history.query_database(db, None, None, None, None, "phone"))
            all_rows = list(browsing_history.query_database(db, None, None, None, None))

        self.assertEqual(len(phone), 1)
        self.assertEqual(phone[0]["device"], "phone")
        self.assertEqual(len(all_rows), 2)

    def test_sync_backfills_archived_visit_by_source_id_url_and_time(self):
        live_row = history_row("/live/Default/History", 10) | {
            "originator_cache_guid": "phone-guid",
            "originator_visit_id": 22,
            "is_known_to_sync": 1,
            "app_id": "edge-app",
            "device": "phone",
            "visit_key": "sync:phone-guid:22",
        }
        old_columns = browsing_history.DB_COLUMNS[:-6]
        with tempfile.TemporaryDirectory() as directory:
            db = Path(directory) / "history.db"
            with sqlite3.connect(db) as con:
                names = ", ".join(f"{name} TEXT" for name in old_columns)
                con.execute(f"CREATE TABLE activity ({names}, first_seen_at TEXT, updated_at TEXT, PRIMARY KEY (activity_source, record_id))")
                old_row = browsing_history.normalize_db_row(live_row)
                old_row["record_id"] = "legacy-record-id"
                old_values = [old_row.get(name) for name in old_columns]
                con.execute(
                    f"INSERT INTO activity ({', '.join(old_columns)}, first_seen_at, updated_at) VALUES ({', '.join('?' for _ in range(len(old_columns) + 2))})",
                    [*old_values, "2026-07-17", "2026-07-17"],
                )

            report = {}
            with patch.object(browsing_history, "merged_rows", return_value=iter([live_row])):
                browsing_history.sync_database(db, [], report)
            with sqlite3.connect(db) as con:
                stored = con.execute("SELECT device, originator_cache_guid, originator_visit_id, visit_key FROM activity").fetchone()

        self.assertEqual(report, {"phone": 1})
        self.assertEqual(stored, ("phone", "phone-guid", "22", "sync:phone-guid:22"))

    def test_phone_alignment_checks_visits_inside_app_usage_coverage(self):
        with tempfile.TemporaryDirectory() as directory:
            history = Path(directory) / "Default" / "History"
            history.parent.mkdir()
            first = datetime(2026, 12, 10, 8, tzinfo=timezone.utc)
            ten_minutes_later = first.replace(minute=10)
            twenty_minutes_later = first.replace(minute=20)
            with sqlite3.connect(history) as con:
                con.execute("CREATE TABLE visits (originator_cache_guid TEXT, visit_time INTEGER)")
                con.executemany(
                    "INSERT INTO visits VALUES ('phone-guid', ?)",
                    [(browsing_history.chrome_time(first),), (browsing_history.chrome_time(ten_minutes_later),)],
                )
            usage = Path(directory) / "app_usage.jsonl"
            usage.write_text("\n".join(json.dumps({"data": {
                "timestamp_ms": int(value.timestamp() * 1000),
                "package": package,
                "type": event_type,
            }}) for value, package, event_type in (
                (first, "com.microsoft.emmx", "ACTIVITY_RESUMED"),
                (ten_minutes_later, "com.example.other", "ACTIVITY_RESUMED"),
                (ten_minutes_later, "com.microsoft.emmx", "ACTIVITY_PAUSED"),
                (twenty_minutes_later, "com.microsoft.emmx", "ACTIVITY_RESUMED"),
            )))

            matched, visits = browsing_history.check_phone_alignment(
                [history], [usage], {"phone-guid": "phone"}
            )

        self.assertEqual((matched, visits), (1, 2))

    def test_query_reads_an_unmigrated_archive_without_writes(self):
        with tempfile.TemporaryDirectory() as directory:
            db = Path(directory) / "history.db"
            with sqlite3.connect(db) as con:
                con.execute("CREATE TABLE activity (record_id, source, sort_visit_time, activity_source)")
                con.execute("INSERT INTO activity VALUES ('existing', 'edge', 1, 'history')")
            before = db.read_bytes()
            rows = list(browsing_history.query_database(db, None, None, None, None))
            assert rows[0]["device"] == "unknown:unbackfilled"
            assert not list(browsing_history.query_database(db, None, None, None, None, "phone"))
            assert db.read_bytes() == before

    def test_default_roots_prioritize_cdp_and_still_include_both_config_trees(self):
        with tempfile.TemporaryDirectory() as directory:
            home = Path(directory)
            edge = home / ".config/microsoft-edge"
            cdp = home / ".config/microsoft-edge-cdp"
            edge.mkdir(parents=True)
            cdp.mkdir()

            with patch.object(browsing_history.Path, "home", return_value=home):
                roots = browsing_history.default_roots()

        self.assertEqual(roots[:2], [cdp, edge])
        self.assertEqual(len(roots), len(set(roots)))

    def test_history_identity_ignores_source_path_and_local_visit_id(self):
        cdp = history_row("/home/me/.config/microsoft-edge-cdp/Default/History", 10)
        edge = history_row("/home/me/.config/microsoft-edge/Default/History", 900)

        self.assertEqual(browsing_history.record_id(cdp), browsing_history.record_id(edge))

    def test_sync_keeps_one_logical_visit_and_prefers_first_root(self):
        rows = [
            history_row("/home/me/.config/microsoft-edge-cdp/Default/History", 10),
            history_row("/home/me/.config/microsoft-edge/Default/History", 900),
        ]
        with tempfile.TemporaryDirectory() as directory:
            db = Path(directory) / "history.db"
            with patch.object(browsing_history, "merged_rows", return_value=iter(rows)):
                count = browsing_history.sync_database(db, [Path(row["source"]) for row in rows])
            with sqlite3.connect(db) as con:
                stored = con.execute("SELECT source, visit_id FROM activity").fetchall()

        self.assertEqual(count, 1)
        self.assertEqual(stored, [(rows[0]["source"], "10")])

    def test_existing_cross_root_duplicates_are_collapsed_during_schema_migration(self):
        rows = [
            history_row("/home/me/.config/microsoft-edge/Default/History", 900),
            history_row("/home/me/.config/microsoft-edge-cdp/Default/History", 10),
        ]
        with tempfile.TemporaryDirectory() as directory:
            db = Path(directory) / "history.db"
            with sqlite3.connect(db) as con:
                columns = ", ".join(f"{name} TEXT" for name in browsing_history.DB_COLUMNS)
                con.execute(
                    f"CREATE TABLE activity ({columns}, first_seen_at TEXT, updated_at TEXT)"
                )
                for row in rows:
                    data = browsing_history.normalize_db_row(row)
                    data["record_id"] = str(row["visit_id"])
                    names = [*browsing_history.DB_COLUMNS, "first_seen_at", "updated_at"]
                    values = [data.get(name, "2026-07-17 12:00:00") for name in names]
                    con.execute(
                        f"INSERT INTO activity ({', '.join(names)}) VALUES ({', '.join('?' for _ in names)})",
                        values,
                    )

            with patch.object(browsing_history, "merged_rows", return_value=iter(())):
                browsing_history.sync_database(db, [])
            with sqlite3.connect(db) as con:
                pk = [
                    row[1]
                    for row in sorted(con.execute("PRAGMA table_info(activity)"), key=lambda row: row[5])
                    if row[5]
                ]
                stored = con.execute("SELECT source, visit_id FROM activity").fetchall()

        self.assertEqual(pk, ["activity_source", "record_id"])
        self.assertEqual(stored, [(rows[1]["source"], "10")])


if __name__ == "__main__":
    unittest.main()
