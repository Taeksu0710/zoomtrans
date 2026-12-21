"""Meeting tool regressions with synthetic input and isolated files."""
from dataclasses import replace
import json
from pathlib import Path
import queue
import tempfile
import threading
import unittest
from unittest.mock import Mock, patch

import numpy as np

from audio_capture import AudioCapture, SystemAudioCapture
from meeting_data import Bookmarks, Glossary, export_terms, import_terms
from messages import AudioChunk, SubtitleEvent
from subtitle_model import SubtitleStore
from summarizer import MeetingSummarizer
from transcriber import Transcriber
from streaming_transcriber import StreamingTranscriber
from translator import Translator


class MeetingToolsTests(unittest.TestCase):
    def test_interim_stream_yields_to_live_work_without_showing_partial(self):
        closed = []
        def interrupted():
            try:
                yield {"message": {"content": "중단"}}
            finally:
                closed.append(True)
        with patch("ollama.Client") as factory:
            factory.return_value.chat.side_effect = [
                interrupted(), iter([{"done": True, "message": {"content": "완료"}}])]
            idle = Mock()
            result = MeetingSummarizer("base").summarize_snapshot(
                "Test", "", idle, threading.Event(), busy=lambda: True)
            self.assertEqual(result, "완료")
            self.assertEqual(idle.call_count, 2)
            self.assertEqual(closed, [True])

    def test_pause_stops_input_and_splits_even_short_speech_in_both_modes(self):
        for cls in (Transcriber, StreamingTranscriber):
            with self.subTest(cls=cls):
                q, jobs, ui = queue.Queue(), queue.Queue(), queue.Queue()
                capture = AudioCapture(None, q, ui)
                capture._stream = Mock()
                system = SystemAudioCapture(q)
                system._capture = capture
                closing = threading.Event()
                for state, count in ((False, 2), (True, 20), (False, 2)):
                    system.set_paused(state, closing)
                    for _ in range(count):
                        capture._callback(np.full((1600, 1), .1, np.float32), 1600, None, None)
                self.assertEqual(q.qsize(), 5)
                capture._stream.stop.assert_called_once()
                capture._stream.start.assert_called_once()
                worker = cls("small", q, jobs, ui)
                worker._warmup = Mock()
                worker._stop_event.set()
                with patch("transcriber.mlx_whisper.transcribe", side_effect=[
                    {"text": "Before."}, {"text": "After."}
                ]) as model:
                    worker._run()
                self.assertEqual([len(c.args[0]) for c in model.call_args_list], [3200, 3200])
                self.assertEqual([j.finish_reason for j in jobs.queue], ["pause", "shutdown"])
                self.assertNotEqual(jobs.queue[0].utterance_id, jobs.queue[1].utterance_id)

    def test_pause_can_stop_during_full_queue(self):
        capture = AudioCapture(None, queue.Queue(1))
        capture._stream = Mock()
        capture.audio_queue.put(AudioChunk(np.zeros(1600)))
        closing = threading.Event()
        worker = threading.Thread(target=capture.set_paused, args=(True, closing))
        worker.start()
        closing.set()
        worker.join(1)
        self.assertFalse(worker.is_alive())
        capture.stop()
        self.assertIsNone(capture._stream)

    def test_glossary_csv_roundtrip_and_bad_import(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "terms.csv"
            terms = {"Production": "운영 환경", "A, B": "에이, 비"}
            export_terms(path, terms)
            self.assertEqual(import_terms(path), terms)
            path.write_text("test,테스트\nTest,다른 뜻")
            with self.assertRaises(ValueError):
                import_terms(path)
            path.write_text("one column")
            with self.assertRaises(ValueError):
                import_terms(path)

    def test_active_project_limits_whisper_and_ollama_terms(self):
        with tempfile.TemporaryDirectory() as folder, patch("ollama.Client") as client:
            path = Path(folder) / "terms.json"
            glossary = Glossary(path)
            glossary.save({"기본": {}, "개발": {"POC": "개념 검증", "AI": "인공지능",
                                             "Production": "운영 환경", "Z"*200: "긴 단어"}}, "개발")
            glossary = Glossary(path)
            self.assertEqual(glossary.active, "개발")
            stt = Transcriber("small", queue.Queue(), queue.Queue(), queue.Queue())
            stt.glossary = glossary
            self.assertIsNone(stt._prompt(500))
            self.assertIn("Production", stt._prompt(32000))
            self.assertLessEqual(len(stt._prompt(32000)), 160)
            t = Translator("base", queue.Queue(), queue.Queue())
            t.glossary = glossary
            client.return_value.chat.return_value = iter([{"message": {"content": "완료"}, "done": True}])
            t._translate(SubtitleEvent("en_only", "a", 1, "Email the poc to production."))
            payload = json.loads(client.return_value.chat.call_args.kwargs["messages"][1]["content"])
            self.assertEqual(payload["glossary"], {"POC": "개념 검증", "Production": "운영 환경"})
            glossary.save(glossary.projects, "기본")
            self.assertEqual(glossary.matches("POC"), {})

    def test_damaged_glossary_is_not_overwritten(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "terms.json"
            path.write_text("broken")
            glossary = Glossary(path)
            self.assertTrue(glossary.error)
            with self.assertRaises(ValueError):
                glossary.save(glossary.projects, "기본")
            self.assertEqual(path.read_text(), "broken")

    def test_late_bookmark_retains_note_without_sending_it_to_model(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "meeting.txt"
            marks = Bookmarks(path)
            store = SubtitleStore()
            item = SubtitleEvent("en_only", "id", 1, "Hello.")
            store.apply(item)
            marks.save(store.pairs[0], "개인 메모")
            for i in range(150):
                store.apply(replace(item, utterance_id=str(i)))
            self.assertFalse(marks.receive(replace(item, kind="en_ko", revision=0, translation="이전")))
            marks.receive(replace(item, kind="en_ko", translation="안녕하세요."))
            saved = Bookmarks(path)
            self.assertEqual(saved.items["id"]["note"], "개인 메모")
            self.assertNotIn("개인 메모", saved.highlights())
            self.assertIn("안녕하세요.", saved.highlights())
            saved.remove("id")
            self.assertFalse(Bookmarks(path).items)

    def test_visible_translation_retained_beyond_history_limit(self):
        store = SubtitleStore()
        item = SubtitleEvent("en_ko", "initial", 1, "Done.", "완료")
        store.apply(item)
        for i in range(125):
            store.apply(SubtitleEvent("en_only", str(i), 1, "Pending."))
        self.assertEqual([p["id"] for p in store.live_pairs(True)], ["initial", "124"])
        store.freeze(True)
        store.apply(replace(item, utterance_id="124"))
        self.assertEqual(store.live_pairs()[0]["id"], "initial")
        store.freeze(False)
        self.assertEqual(store.live_pairs(True)[0]["id"], "124")
