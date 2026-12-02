import json
import sqlite3
import sys
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from scan_coding_cn import scan_qoder, scan_qoder_credits


class QoderTests(unittest.TestCase):
    def test_per_request_compaction_and_assistant_but_no_aggregate_or_placeholder(self):
        usage = dict(input_tokens=110, output_tokens=13, cache_read_input_tokens=70,
                     cache_creation_input_tokens=10)
        timestamp = "2025-01-01T08:00:00+08:00"
        compact = dict(type="system", subtype="compact_boundary", timestamp=timestamp,
                       compactUsage=usage, modelRequestIds=["one"])
        single = dict(type="assistant", timestamp=timestamp,
                      message=dict(role="assistant", model="local-model",
                                   usage=dict(usage, total_tokens=123, request_id="two")))
        def assistant(changes):
            return dict(single, message=dict(single["message"], usage=dict(usage, **changes)))
        hidden = dict(type="assistant", timestamp=timestamp, message=dict(
            role="assistant", usage=dict(input_tokens=0, output_tokens=0, credits=2.5, request_id="zero")))
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            project = root / "example"
            project.mkdir()
            with (project / "session.jsonl").open("wb") as stream:
                rows = [compact, single, hidden, dict(compact, modelRequestIds=["one", "two"]),
                        dict(compact, compactUsage=dict(usage, input_tokens=20)),
                        dict(compact, modelRequestIds=[]), dict(compact, timestamp="2025-01-01"),
                        dict(compact, type="user"), assistant(dict(request_id="ambiguous")),
                        assistant(dict(total_tokens=203, request_id="separate")),
                        assistant(dict(total_tokens=999, request_id="invalid"))]
                for row in rows:
                    stream.write(json.dumps(row).encode() + b"\n")
                stream.write(json.dumps(dict(compact, modelRequestIds=["writing"])).encode())
            result = list(scan_qoder(root))
        self.assertEqual([e["id"] for e in result], ["one", "two", "separate"])
        self.assertEqual([e["input"] for e in result], [30, 30, 110])
        self.assertEqual([e["model"] for e in result], ["unknown", "local-model", "local-model"])
        self.assertEqual(result[0]["timestamp"], 1735689600)
        self.assertEqual([result[0][k] for k in ("input", "output", "cache_read", "cache_write")],
                         [30, 13, 70, 10])


class QoderCreditTests(unittest.TestCase):
    def _write_transcripts(self, root):
        project = root / "example"
        project.mkdir(parents=True)
        rows = [
            dict(type="assistant", sessionId="session-a",
                 message=dict(usage=dict(request_id="one", credits=1.5))),
            dict(type="assistant", sessionId="session-a",
                 message=dict(usage=dict(request_id="two", credits=2.0))),
            dict(type="assistant", sessionId="session-b",
                 message=dict(usage=dict(request_id="three", credits=4.0))),
            dict(type="assistant", sessionId="session-b",
                 message=dict(usage=dict(request_id="zero", credits=0))),
            dict(type="assistant", sessionId="session-b",
                 message=dict(usage=dict(request_id="text", credits="invalid"))),
        ]
        with (project / "session.jsonl").open("wb") as stream:
            for row in rows:
                stream.write(json.dumps(row).encode() + b"\n")
            stream.write(json.dumps(rows[0]).encode() + b"\n")

    def test_desktop_turns_take_precedence_per_session_and_fill_missing_sessions(self):
        with tempfile.TemporaryDirectory() as temp:
            root, db_path = Path(temp) / "projects", Path(temp) / "main.sqlite"
            self._write_transcripts(root)
            with closing(sqlite3.connect(db_path)) as db:
                db.execute("CREATE TABLE chat_session_messages(session_id, turn_id, turn_credits)")
                db.executemany("INSERT INTO chat_session_messages VALUES(?,?,?)", [
                    ("session-a", "turn-one", 3.0),
                    ("session-c", "turn-two", 5.0),
                ])
                db.commit()
            usage = scan_qoder_credits(root, db_path)
        self.assertEqual(usage["credits"], 12.5)
        self.assertEqual(usage["sessions"], 3)
        self.assertEqual(usage["kind"], "used")

    def test_missing_or_incompatible_desktop_database_falls_back_to_transcripts(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp) / "projects"
            self._write_transcripts(root)
            missing = scan_qoder_credits(root, Path(temp) / "missing.sqlite")
            self.assertEqual((missing["credits"], missing["sessions"]), (7.5, 2))
            bad = Path(temp) / "main.sqlite"
            with closing(sqlite3.connect(bad)) as db:
                db.execute("CREATE TABLE unrelated(value)")
                db.commit()
            failed = scan_qoder_credits(root, bad)
            self.assertEqual((failed["credits"], failed["sessions"]), (7.5, 2))
