"""Tests for PC Control, Wake-Word Matching, and Always-On startup files."""
from __future__ import annotations

import py_compile
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

VERONICA_ROOT = Path(__file__).resolve().parents[1]
if str(VERONICA_ROOT) not in sys.path:
    sys.path.insert(0, str(VERONICA_ROOT))

from veronica import pc_control  # noqa: E402
from veronica.wake_service import WakeWordService, match_wake_word  # noqa: E402


class TestPCControl(unittest.TestCase):
    def test_detect_pc_commands_and_ignore_knowledge_questions(self):
        self.assertEqual(pc_control.detect_pc_command("open chrome"), ("open_app", {"app": "chrome"}))
        self.assertEqual(pc_control.detect_pc_command("open youtube"), ("open_app", {"app": "youtube"}))
        self.assertEqual(
            pc_control.detect_pc_command("open chrome and search artificial intelligence"),
            ("web_search", {"query": "artificial intelligence"}),
        )
        self.assertEqual(
            pc_control.detect_pc_command("open github in chrome"),
            ("open_url", {"url": "https://github.com"}),
        )
        self.assertEqual(
            pc_control.detect_pc_command("web search python fastapi"),
            ("web_search", {"query": "python fastapi"}),
        )
        self.assertEqual(
            pc_control.detect_pc_command("search for spacex launch"),
            ("web_search", {"query": "spacex launch"}),
        )
        self.assertEqual(
            pc_control.detect_pc_command("list installed apps"),
            ("list_installed_apps", {}),
        )
        self.assertEqual(pc_control.detect_pc_command("increase volume"), ("volume_control", {"action": "increase"}))
        self.assertEqual(pc_control.detect_pc_command("set volume to 45"), ("volume_control", {"action": "set", "level": 45}))
        self.assertEqual(pc_control.detect_pc_command("lock my pc"), ("lock_screen", {}))
        self.assertEqual(pc_control.detect_pc_command("switch to ultron voice"), ("switch_voice_profile", {"profile": "ULTRON"}))
        self.assertEqual(pc_control.detect_pc_command("set brightness to 80"), ("set_brightness", {"level": 80}))
        self.assertEqual(pc_control.detect_pc_command("type Hello Pranav"), ("type_text", {"text": "Hello Pranav"}))
        self.assertEqual(pc_control.detect_pc_command("press ctrl+c"), ("press_key", {"key": "ctrl+c"}))
        self.assertEqual(pc_control.detect_pc_command("run command echo ok"), ("run_shell", {"command": "echo ok"}))

        # Conceptual questions should go to the LLM, not PC control
        self.assertEqual(pc_control.detect_pc_command("what is volume in physics"), (None, {}))
        self.assertEqual(pc_control.detect_pc_command("explain how wifi works"), (None, {}))

    def test_blocked_shell_commands_and_safe_shell_and_folder_execution(self):
        res_bad = pc_control.execute_pc_command("run_shell", {"command": "rm -rf /"})
        self.assertIn("Blocked", res_bad["result"])

        res_ok = pc_control.execute_pc_command("run_shell", {"command": "echo pranora_ok"})
        self.assertTrue(res_ok["ok"])
        self.assertIn("pranora_ok", res_ok["result"])

        with tempfile.TemporaryDirectory() as tmpdir:
            target = Path(tmpdir) / "new_folder"
            res_dir = pc_control.execute_pc_command("create_folder", {"path": str(target)})
            self.assertTrue(res_dir["ok"])
            self.assertTrue(target.is_dir())

            (target / "ultron_notes.txt").write_text("test", encoding="utf-8")
            res_search = pc_control.execute_pc_command(
                "search_files", {"query": "ultron_notes", "path": tmpdir}
            )
            self.assertTrue(res_search["ok"])
            self.assertIn("ultron_notes.txt", res_search["result"])

    def test_chrome_and_web_search_execution(self):
        with mock.patch("veronica.pc_control._find_chrome_exe", return_value="C:/Chrome/chrome.exe"), \
             mock.patch("subprocess.Popen") as popen_mock:
            res_chrome = pc_control.execute_pc_command("open_app", {"app": "chrome"})
            self.assertTrue(res_chrome["ok"])
            self.assertIn("Google Chrome", res_chrome["result"])
            popen_mock.assert_called_with(["C:/Chrome/chrome.exe"])

            # Minor typo tolerance ("open chromr" -> Chrome)
            res_typo = pc_control.execute_pc_command("open_app", {"app": "chromr"})
            self.assertTrue(res_typo["ok"])
            self.assertIn("Google Chrome", res_typo["result"])
            popen_mock.assert_called_with(["C:/Chrome/chrome.exe"])

            res_yt = pc_control.execute_pc_command("open_app", {"app": "youtube"})
            self.assertTrue(res_yt["ok"])
            popen_mock.assert_called_with(["C:/Chrome/chrome.exe", "https://www.youtube.com"])

        fake_ddg = mock.MagicMock()
        fake_ddg.__enter__.return_value.read.return_value = b'{"AbstractText":"Python is a high-level programming language."}'
        with mock.patch("veronica.pc_control._find_chrome_exe", return_value="C:/Chrome/chrome.exe"), \
             mock.patch("subprocess.Popen") as popen_mock, \
             mock.patch("urllib.request.urlopen", return_value=fake_ddg):
            res_ws = pc_control.execute_pc_command("web_search", {"query": "python language"})
            self.assertTrue(res_ws["ok"])
            self.assertIn("Google Chrome", res_ws["result"])
            self.assertIn("Python is a high-level programming language.", res_ws["result"])
            popen_mock.assert_called_with(["C:/Chrome/chrome.exe", "https://www.google.com/search?q=python%20language"])


class TestWakeWordService(unittest.TestCase):
    def test_wake_word_matching_extracts_trailing_command(self):
        matched, cmd = match_wake_word("Hey Ultron open Chrome")
        self.assertEqual(matched, "hey ultron")
        self.assertEqual(cmd, "open Chrome")

        matched2, cmd2 = match_wake_word("Veronica")
        self.assertEqual(matched2, "veronica")
        self.assertEqual(cmd2, "")

        matched3, cmd3 = match_wake_word("Pranora, lock my pc")
        self.assertEqual(matched3, "pranora")
        self.assertEqual(cmd3, "lock my pc")

        matched4, cmd4 = match_wake_word("good morning everyone")
        self.assertIsNone(matched4)
        self.assertEqual(cmd4, "")

    def test_trigger_wake_executes_pc_command_without_crashing(self):
        svc = WakeWordService()
        with mock.patch("veronica.db.get_setting", return_value=False), \
             mock.patch("veronica.db.get_settings", return_value={"pc_control_enabled": True}):
            res = svc.trigger_wake("run command echo woke_up", speak_reply=False)
            self.assertTrue(res["ok"])
            self.assertIn("woke_up", res["reply"])
            self.assertEqual(res["source"], "pc_control:run_shell")

    def test_startup_and_tray_files_exist_and_compile(self):
        for rel in ("wake_word.py", "tray_icon.py", "status_widget.py", "veronica/pc_control.py", "veronica/wake_service.py", "veronica/server.py", "veronica/routes.py"):
            py_compile.compile(str(VERONICA_ROOT / rel), doraise=True)
        for rel in ("start-veronica-silent.vbs", "wake_launcher.vbs", "install-autostart.bat", "uninstall-autostart.bat"):
            self.assertTrue((VERONICA_ROOT / rel).is_file(), f"Missing {rel}")

        # Ensure server.py explicitly imports asyncio (required in lifespan)
        server_src = (VERONICA_ROOT / "veronica" / "server.py").read_text(encoding="utf-8")
        self.assertIn("import asyncio", server_src)

    def test_routes_has_key_persistence_endpoint_and_upsert(self):
        routes_src = (VERONICA_ROOT / "veronica" / "routes.py").read_text(encoding="utf-8")
        self.assertIn('/settings/keys', routes_src)
        self.assertIn('ELEVENLABS_API_KEY', routes_src)
        self.assertIn('GROQ_API_KEY', routes_src)

    def test_ollama_url_normalisation_handles_bind_all_and_missing_port(self):
        from veronica.config import _normalise_ollama_url

        self.assertEqual(_normalise_ollama_url("0.0.0.0"), "http://127.0.0.1:11434")
        self.assertEqual(_normalise_ollama_url("http://0.0.0.0:11434"), "http://127.0.0.1:11434")
        self.assertEqual(_normalise_ollama_url("127.0.0.1"), "http://127.0.0.1:11434")
        self.assertEqual(_normalise_ollama_url("http://localhost:11434/api"), "http://localhost:11434")

    def test_ultron_persona_prompt_acks_and_pc_reply_formatting(self):
        from veronica import persona

        self.assertIn("ULTRON", persona.system_prompt("ULTRON"))
        self.assertIn("VERONICA", persona.system_prompt("VERONICA"))
        self.assertNotEqual(persona.wake_ack("ULTRON"), persona.wake_ack("VERONICA"))
        self.assertEqual(
            persona.format_pc_reply("open_app", "Opened Google Chrome.", "ULTRON"),
            "Google Chrome initialized.",
        )
        self.assertEqual(
            persona.format_pc_reply("lock_screen", "PC screen locked.", "ULTRON"),
            "Workstation secured.",
        )
        self.assertEqual(
            persona.format_pc_reply("open_app", "Opened Google Chrome.", "VERONICA"),
            "Opened Google Chrome.",
        )
        self.assertEqual(
            pc_control.detect_pc_command("behave like ultron"),
            ("switch_voice_profile", {"profile": "ULTRON"}),
        )


if __name__ == "__main__":
    unittest.main(verbosity=2)
