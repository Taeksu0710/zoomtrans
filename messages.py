"""Messages shared by STT, translation, subtitles and the transcript writer."""

import threading
from collections import OrderedDict
from dataclasses import dataclass, field
from datetime import datetime

MAX_HISTORY = 100


@dataclass(frozen=True)
class SubtitleEvent:
    kind: str
    utterance_id: str = ""
    revision: int = 0
    text: str = ""
    translation: str = ""
    final: bool = True
    error: str = ""
    timestamp: datetime = field(default_factory=datetime.now)
    language: str = "en"
    incomplete: bool = False
    finish_reason: str = "sentence"
    queued_at: float = 0.0
    speech_ended_at: float = 0.0
    stt_seconds: float = 0.0
    audio_seconds: float = 0.0
    translation_model: str = ""
    translation_fallback: bool = False
    translated_at: float = 0.0


@dataclass(frozen=True)
class AudioChunk:
    """Capture timestamp preserved through calibration and STT backlog."""

    samples: object
    captured_at: float = 0.0
    epoch: int = 0


@dataclass(frozen=True)
class RuntimeStatus:
    """Operational state only; never written to the meeting transcript."""

    component: str
    state: str
    detail: str = ""
    level: float = 0.0
    model: str = ""


class Broadcaster:
    """Publish originals before translation jobs; reject superseded results.

    The log queue must be unbounded so a slow disk never silently drops speech.
    Only final recognition/translation results belong in the transcript.
    """

    LOGGABLE_TYPES = {"en_only", "en_ko", "native"}

    def __init__(self, subtitle_queue, log_queue):
        self._subtitle_queue = subtitle_queue
        self._log_queue = log_queue
        # Keep revision metadata only. A slow translator may outlive the UI history.
        self._latest = OrderedDict()
        self._pending = {}
        self.warnings = {}
        self._lock = threading.RLock()

    def is_current(self, event):
        with self._lock:
            if event.utterance_id in self._pending:
                return self._pending[event.utterance_id] == event.revision
            current = self._latest.get(event.utterance_id)
            return current is None or current == (event.revision, "en_only")

    @property
    def pending_translations(self):
        with self._lock:
            return len(self._pending)

    def put_nowait(self, event):
        with self._lock:
            if isinstance(event, RuntimeStatus):
                if event.state == "warning":
                    self.warnings[event.component] = event.detail
                self._subtitle_queue.put_nowait(event)
                return
            identity = event.utterance_id
            if event.kind in {"en_only", "native", "discard"}:
                revision = self._pending.get(identity, self._latest.get(identity, (-1, ""))[0])
                if event.revision <= revision:
                    return
                self._latest[identity] = (event.revision, event.kind)
                self._latest.move_to_end(identity)
                if len(self._latest) > MAX_HISTORY:
                    self._latest.popitem(last=False)
                if event.kind == "en_only" and event.final:
                    self._pending[identity] = event.revision
                else:
                    self._pending.pop(identity, None)
            elif identity:
                if self._pending.get(identity) != event.revision:
                    return
                if event.kind in {"en_ko", "en_error", "en_skip"}:
                    del self._pending[identity]
            self._subtitle_queue.put_nowait(event)
            if event.final and event.kind in self.LOGGABLE_TYPES:
                self._log_queue.put_nowait(event)
