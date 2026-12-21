"""UI-independent subtitle state, including a frozen presentation snapshot."""

import time
from collections import deque
from messages import MAX_HISTORY, RuntimeStatus


class SubtitleStore:
    def __init__(self):
        self.pairs = []
        self._trimmed = False
        self._snapshot = None
        self._last_done = self._frozen_done = None
        self.latencies = deque(maxlen=5)
        self.last_model = ""
        self._unseen_count = 0
        self.runtime = {}
        self.input_level = 0.0
        self.input_updated_at = 0.0
        self.warning = ""
        self.warning_until = 0.0

    @property
    def frozen(self):
        return self._snapshot is not None

    @property
    def unseen_count(self):
        return self._unseen_count

    @property
    def visible_pairs(self):
        return self._snapshot if self.frozen else self.pairs

    def live_pairs(self, mini=False):
        pairs = self.visible_pairs
        if not pairs:
            return []
        latest = pairs[-1]
        completed = [p for p in pairs if p["state"] == "done" and p["ko"]]
        if latest["state"] == "done":
            return completed[-1:] if mini else completed[-2:]
        previous = self._frozen_done if self.frozen else self._last_done
        if previous and previous["id"] != latest["id"]:
            return [previous, latest]
        return [latest]

    def freeze(self, enabled):
        if enabled and not self.frozen:
            for pair in self.pairs:
                pair["unseen"] = False
            self._snapshot = [dict(pair) for pair in self.pairs]
            self._frozen_done = self._last_done
        elif not enabled:
            self._snapshot = None
            self._frozen_done = None
            self._unseen_count = 0

    def apply(self, event):
        if isinstance(event, RuntimeStatus):
            if event.component == "recovery" and event.state == "warning":
                self.warning = event.detail
                self.warning_until = time.monotonic() + 8
            elif event.component == "input" and event.state == "level":
                self.input_level = max(0.0, min(1.0, event.level))
                self.input_updated_at = time.monotonic()
            else:
                self.runtime[event.component] = event
            return False
        if event.kind == "status":
            self.warning = event.text
            self.warning_until = time.monotonic() + 8
            return False
        if event.kind == "en_ko":
            self.last_model = event.translation_model
            if event.translated_at and event.speech_ended_at:
                self.latencies.append(max(0, event.translated_at - event.speech_ended_at))
        pair = next((p for p in self.pairs if p["id"] == event.utterance_id), None)
        if pair and event.revision < pair["revision"]:
            return False
        if event.kind == "discard":
            self._trimmed = True
            if pair:
                if self.frozen and pair["unseen"]:
                    self._unseen_count -= 1
                self.pairs.remove(pair)
                return True
            return False
        if event.kind not in {"en_only", "native", "ko_partial", "en_ko", "en_skip", "en_error"}:
            return False
        if pair is None:
            # The live bus always enqueues the original first. Once entries have
            # been removed, a result alone must never put an old row back.
            if self._trimmed and event.kind not in {"en_only", "native"}:
                return False
            pair = {"id": event.utterance_id, "revision": -1, "unseen": self.frozen}
            self.pairs.append(pair)
            if len(self.pairs) > MAX_HISTORY:
                self.pairs.pop(0)
                self._trimmed = True
            if self.frozen:
                self._unseen_count += 1
        if event.revision > pair["revision"]:
            pair.update(
                revision=event.revision, en=event.text, ko=None,
                native=False, streaming=False, error="", state="pending",
                timestamp=event.timestamp, final=event.final,
            )
        if event.kind == "native":
            pair.update(en=None, ko=event.text, native=True, streaming=False, error="", state="done")
        elif event.kind == "en_only":
            pair["en"] = event.text
        elif event.kind == "ko_partial":
            if pair["state"] != "pending":
                return False
            pair.update(ko=event.translation, streaming=True)
        elif event.kind == "en_ko":
            pair.update(ko=event.translation, streaming=False, error="", state="done")
        elif pair["state"] != "done":
            pair.update(streaming=False, state="error" if event.kind == "en_error" else "skipped")
            if event.kind == "en_error":
                pair["error"] = event.error
            else:
                pair["ko"] = ""
        if pair["state"] == "done":
            self._last_done = dict(next(p for p in reversed(self.pairs) if p["state"] == "done"))
        return True

    def active_input_level(self, now=None):
        now = time.monotonic() if now is None else now
        return self.input_level if now - self.input_updated_at < 1.5 else 0.0
