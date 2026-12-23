"""Unit and integration tests for Google Meet / Zoom meeting attendant and summarizer."""
from __future__ import annotations

import asyncio
import py_compile
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

VERONICA_DIR = Path(__file__).resolve().parents[1]
if str(VERONICA_DIR) not in sys.path:
    sys.path.insert(0, str(VERONICA_DIR))

from veronica import config, db, meeting, pc_control


class TestMeetingAttendant(unittest.TestCase):
    def test_parse_meeting_target_supports_meet_and_zoom(self):
        p1 = meeting.parse_meeting_target("attend https://meet.google.com/abc-defg-hij please")
        self.assertEqual(p1, ("google_meet", "https://meet.google.com/abc-defg-hij", "Google Meet (abc-defg-hij)"))

        p2 = meeting.parse_meeting_target("join google meet xyz-pqrs-tuv")
        self.assertEqual(p2, ("google_meet", "https://meet.google.com/xyz-pqrs-tuv", "Google Meet (xyz-pqrs-tuv)"))

        p3 = meeting.parse_meeting_target("join zoom https://us02web.zoom.us/j/987654321?pwd=abc")
        self.assertEqual(p3[0], "zoom")
        self.assertIn("zoom.us/j/987654321", p3[1])

        p4 = meeting.parse_meeting_target("join zoom meeting 1234567890")
        self.assertEqual(p4, ("zoom", "https://zoom.us/j/1234567890", "Zoom Meeting (1234567890)"))

    def test_pc_control_detects_meeting_commands(self):
        act, args = pc_control.detect_pc_command("attend google meet https://meet.google.com/abc-defg-hij")
        self.assertEqual(act, "attend_meeting")
        self.assertEqual(args["platform"], "google_meet")

        act2, _ = pc_control.detect_pc_command("leave the meeting")
        self.assertEqual(act2, "leave_meeting")

        act3, _ = pc_control.detect_pc_command("give me the meeting summary")
        self.assertEqual(act3, "summarize_meeting")

        # Non-meeting informational question still ignored
        act4, _ = pc_control.detect_pc_command("what is a google meet")
        self.assertIsNone(act4)

    def test_meeting_lifecycle_persistence_and_summary(self):
        with tempfile.TemporaryDirectory() as td:
            old_db = config.DB_PATH
            try:
                config.DB_PATH = Path(td) / "test_meetings.db"
                db.init_db()

                mgr = meeting.MeetingManager()

                async def run_flow():
                    status = await mgr.start_meeting(
                        "https://meet.google.com/abc-defg-hij",
                        title="Architecture Sync",
                        capture_mode="manual",
                    )
                    self.assertTrue(status["active"])
                    mid = status["meeting"]["id"]

                    db.append_meeting_transcript(
                        mid,
                        "[10:01] Pranav: We decided to deploy PRANAV-LLM Pro with CAG and MAG.\n"
                        "[10:03] Team: Action item: Pranav will run final integration tests on Friday.",
                    )
                    ended = await mgr.stop_active_meeting(mark_completed=True)
                    self.assertEqual(ended["status"], "completed")

                    # Verify offline extractive fallback summary + memory saving cleanly without API calls
                    with mock.patch.object(
                        meeting.MeetingManager,
                        "_generate_summary_text",
                        side_effect=lambda tr, ti, pl: meeting._extractive_fallback_summary(tr, ti),
                    ):
                        summarized = await mgr.summarize_meeting(mid, save_to_memory=True)

                    self.assertIn("Executive Summary", summarized["summary"])
                    self.assertIn("Key Decisions", summarized["summary"])
                    self.assertIn("Action Items", summarized["summary"])

                    memories = db.list_memories(kind="meeting")
                    self.assertEqual(len(memories), 1)
                    self.assertIn("Architecture Sync", memories[0]["value"])

                    # Verify Real Chrome default mode uses _open_url rather than test Chromium
                    with mock.patch.object(pc_control, "_open_url", return_value="Opened in Google Chrome.") as mock_open:
                        st_real = await mgr.start_meeting(
                            "https://meet.google.com/abc-defg-hij",
                            capture_mode="auto",
                        )
                        await asyncio.sleep(0.05)
                        self.assertTrue(mock_open.called)
                        self.assertEqual(st_real["meeting"]["platform"], "google_meet")
                        await mgr.stop_active_meeting(mark_completed=False)

                asyncio.run(run_flow())
            finally:
                config.DB_PATH = old_db

    def test_meeting_modules_and_routes_compile(self):
        for path in (
            VERONICA_DIR / "veronica" / "db.py",
            VERONICA_DIR / "veronica" / "meeting.py",
            VERONICA_DIR / "veronica" / "pc_control.py",
            VERONICA_DIR / "veronica" / "routes.py",
        ):
            py_compile.compile(str(path), doraise=True)

        routes_src = (VERONICA_DIR / "veronica" / "routes.py").read_text(encoding="utf-8")
        for ep in ('"/meetings"', '"/meetings/join"', '"/meetings/leave"', '"/meetings/{mid}/summarize"'):
            self.assertIn(ep, routes_src)


if __name__ == "__main__":
    unittest.main()
