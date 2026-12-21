"""Local transport, transcript naming and summary safety without model access."""
import os
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import main
from local_ollama import close_client, local_client
from messages import SubtitleEvent
from summarizer import CHUNK_CHAR_LIMIT, FINAL_SYSTEM_PROMPT, MeetingSummarizer


def reply(content, reason="stop", done=True):
    return {"message": {"content": content}, "done": done, "done_reason": reason}


class LocalMeetingTests(unittest.TestCase):
    def test_client_ignores_host_proxy_and_redirects(self):
        with patch.dict(os.environ, {"OLLAMA_HOST": "https://example.invalid",
                                     "HTTP_PROXY": "http://proxy.invalid"}):
            client = local_client(3)
            try:
                http = client._client
                self.assertEqual(str(http.base_url), "http://127.0.0.1:11434")
                self.assertFalse(http.trust_env)
                self.assertFalse(http.follow_redirects)
            finally:
                close_client(client)
            self.assertTrue(http.is_closed)

    def test_simultaneous_sessions_preserve_paths_and_recovery_marker(self):
        with tempfile.TemporaryDirectory(suffix=".txt") as folder, patch("main.datetime") as clock, \
             patch("ollama.Client"):
            clock.now.return_value.strftime.return_value = "meeting_20260101_010101_"
            args = SimpleNamespace(log_dir=folder, device="fake", whisper_model="small",
                                   stt_mode="batch", model="base")
            sessions = [main.create_session(args, False) for _ in range(2)]
            self.assertNotEqual(sessions[0].log_filename, sessions[1].log_filename)
            for i, session in enumerate(sessions):
                path = Path(session.log_filename)
                self.assertTrue(path.is_file())
                self.assertEqual(session.performance.filepath,
                                 path.with_name(path.stem + "_performance.jsonl"))
                session.broadcast.put_nowait(SubtitleEvent(
                    "en_only", str(i), 1, f"Test {i}", incomplete=True,
                    finish_reason="recognition_recovery"))
                session.logger.start()
                session.logger.stop()
                self.assertIn(f"[미완성] Test {i}", path.read_text())

    def test_failed_summary_closes_client_and_keeps_transcript(self):
        for result in (reply("  "), reply("partial", "length"), reply("partial", None, False),
                       RuntimeError("offline")):
            with self.subTest(result=result), tempfile.TemporaryDirectory() as folder, \
                 patch("ollama.Client") as factory:
                source = Path(folder) / "meeting.txt"
                source.write_text("Original")
                factory.return_value.chat.side_effect = [result]
                with self.assertRaises(RuntimeError):
                    MeetingSummarizer("base").summarize_file(source)
                self.assertEqual(source.read_text(), "Original")
                factory.return_value.close.assert_called_once()

    def test_recursive_summary_bounds_large_entries_and_combined_partials(self):
        with tempfile.TemporaryDirectory() as folder, patch("ollama.Client") as factory:
            source = Path(folder) / "meeting.txt"
            source.write_text("A" * (CHUNK_CHAR_LIMIT * 2))
            client = factory.return_value
            client.chat.side_effect = [reply("B" * 3200), reply("C" * 3200),
                                       reply("first"), reply("second"), reply("final")]
            self.assertEqual(MeetingSummarizer("base").summarize_file(source), "final")
            calls = [call.kwargs["messages"] for call in client.chat.call_args_list]
            self.assertTrue(all(0 < len(m[1]["content"]) <= CHUNK_CHAR_LIMIT for m in calls))
            self.assertEqual(calls[-1][0]["content"], FINAL_SYSTEM_PROMPT)
            self.assertIn("first", calls[-1][1]["content"])
            self.assertIn("second", calls[-1][1]["content"])
            client.close.assert_called_once()

    def test_nonshrinking_summary_stops(self):
        with tempfile.TemporaryDirectory() as folder, patch("ollama.Client") as factory:
            source = Path(folder) / "meeting.txt"
            source.write_text("X" * (CHUNK_CHAR_LIMIT + 1))
            factory.return_value.chat.return_value = reply("Y" * CHUNK_CHAR_LIMIT)
            with self.assertRaisesRegex(RuntimeError, "짧아지지"):
                MeetingSummarizer("base").summarize_file(source)
            factory.return_value.close.assert_called_once()
