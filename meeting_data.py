"""Local dictionaries and per-meeting annotations. No model or UI dependencies."""
import csv
import json
import os
import re
import tempfile
from datetime import datetime
from pathlib import Path


def save_json(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as f:
        try:
            json.dump(data, f, ensure_ascii=False, indent=2)
            f.close()
            os.replace(f.name, path)
        finally:
            Path(f.name).unlink(missing_ok=True)


def validated_terms(rows):
    terms = {}
    seen = set()
    for line, row in enumerate(rows, 1):
        if not row:
            continue
        if len(row) != 2 or not all(isinstance(v, str) and v.strip() for v in row):
            raise ValueError(f"{line}행의 영어 원문과 지정 번역을 확인하세요.")
        source, target = (v.strip() for v in row)
        if source.casefold() in seen:
            raise ValueError(f"{line}행의 원문이 중복됩니다.")
        seen.add(source.casefold())
        terms[source] = target
    return terms


def import_terms(path):
    with open(path, encoding="utf-8-sig", newline="") as f:
        rows = list(csv.reader(f, strict=True))
    if rows and rows[0] in (["source", "target"], ["영어 원문", "지정 번역"]):
        rows.pop(0)
    return validated_terms(rows)


def export_terms(path, terms):
    with open(path, "w", encoding="utf-8-sig", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(["source", "target"])
        writer.writerows(terms.items())


class Glossary:
    def __init__(self, path=None):
        self.path = Path(path) if path else Path.home() / "Library/Application Support/ZoomTrans/glossary.json"
        self.active = "기본"
        self.projects = {self.active: {}}
        self.error = ""
        if self.path.is_file():
            try:
                data = json.loads(self.path.read_text(encoding="utf-8"))
                projects = {key: validated_terms(value.items()) for key, value in data["projects"].items()}
                if data["active"] not in projects:
                    raise ValueError()
                self.active, self.projects = data["active"], projects
            except (OSError, ValueError, TypeError, KeyError, AttributeError):
                self.error = "용어 사전을 읽지 못했습니다. 원본 파일을 확인하세요."
        self._compile()

    def _compile(self):
        # Publish an immutable snapshot to the inference threads.
        self._entries = tuple((source, target, re.compile(r"(?<!\w)" + re.escape(source) + r"(?!\w)", re.I))
                              for source, target in self.projects[self.active].items())

    def save(self, projects, active):
        if self.error:
            raise ValueError(self.error)
        checked = {key: validated_terms(terms.items()) for key, terms in projects.items()}
        if active not in checked:
            raise ValueError("사용할 프로젝트를 선택하세요.")
        save_json(self.path, {"active": active, "projects": checked})
        self.projects, self.active = checked, active
        self._compile()

    def hint(self):
        terms = []
        remaining = 160
        for source, _, _ in self._entries:
            if len(source) + 2 <= remaining:
                terms.append(source)
                remaining -= len(source) + 2
        return ", ".join(terms)

    def matches(self, text):
        return {source: target for source, target, pattern in self._entries if pattern.search(text)}


class Bookmarks:
    def __init__(self, transcript):
        path = Path(transcript)
        self.path = path.with_name(path.stem + "_bookmarks.json")
        self.items = {}
        if self.path.exists():
            for row in json.loads(self.path.read_text(encoding="utf-8")):
                row["timestamp"] = datetime.fromisoformat(row["timestamp"])
                self.items[row["id"]] = row

    def _commit(self, updated):
        rows = [dict(row, timestamp=row["timestamp"].isoformat()) for row in updated.values()]
        save_json(self.path, rows)
        self.items = updated

    def save(self, pair, note=""):
        if not pair["final"]:
            raise ValueError("확정된 발화를 선택하세요.")
        updated = self.items.copy()
        updated[pair["id"]] = dict(pair, note=note)
        self._commit(updated)

    def remove(self, identity):
        updated = self.items.copy()
        updated.pop(identity, None)
        self._commit(updated)

    def receive(self, event):
        row = self.items.get(event.utterance_id)
        if not row or event.revision != row["revision"] or event.kind not in ("en_ko", "en_error"):
            return False
        updated = dict(row, ko=event.translation, error=event.error, streaming=False,
                       state="done" if event.kind == "en_ko" else "error")
        self.save(updated, row["note"])
        return True

    def highlights(self):
        return "\n".join(f'[{p["timestamp"]:%H:%M:%S}] {p["en"] or ""} {p["ko"] or ""}'
                         for p in self.items.values())
