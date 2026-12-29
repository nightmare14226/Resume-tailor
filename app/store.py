"""What the app keeps in its data folder: base_resumes/<id>.json, results/<id>/ and usage.jsonl.
The list of tailored resumes is in the history database."""

import re
import time
from pathlib import Path

from pydantic import ValidationError

from app import prices
from app.config import ServiceError, Settings
from app.history import HistoryDatabase
from app.models import (
    BaseResume,
    Dashboard,
    History,
    HistoryEntry,
    Result,
    ScoreEntry,
    Usage,
    UsageEntry,
)

_compared: set[Path] = set()
"""Folders whose resumes are all in the history database."""


def slug(label: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", label.lower()).strip("-")


class Store:
    def __init__(self, settings: Settings):
        self.bases = settings.data_dir / "base_resumes"
        self.results = settings.data_dir / "results"
        self.usage_log = settings.data_dir / "usage.jsonl"
        self.database = HistoryDatabase(settings)
        self.bases.mkdir(parents=True, exist_ok=True)
        self.results.mkdir(parents=True, exist_ok=True)

    def list_bases(self) -> list[BaseResume]:
        return [
            BaseResume.model_validate_json(path.read_text(encoding="utf-8"))
            for path in sorted(self.bases.glob("*.json"))
        ]

    def check_new_label(self, label: str) -> str:
        """Return the id for a new base resume, or fail if the name is unusable or taken."""
        new_id = slug(label)
        if not new_id:
            raise ServiceError("Give the resume a name with letters or numbers.", 400)
        if (self.bases / f"{new_id}.json").exists():
            raise ServiceError(f'A base resume named "{label}" already exists.', 409)
        return new_id

    def save_base(self, base: BaseResume) -> None:
        path = self.bases / f"{base.id}.json"
        path.write_text(base.model_dump_json(indent=1), encoding="utf-8")

    def load_base(self, base_id: str) -> BaseResume:
        for base in self.list_bases():
            if base.id == base_id:
                return base
        raise ServiceError("That base resume does not exist.", 404)

    def delete_base(self, base_id: str) -> None:
        self.load_base(base_id)
        (self.bases / f"{base_id}.json").unlink()

    def save_result(self, result: Result, pdf: bytes, job_description: str) -> None:
        folder = self.results / result.id
        folder.mkdir()
        (folder / "job.txt").write_text(job_description, encoding="utf-8")
        self.update_result(result, pdf)

    def update_result(self, result: Result, pdf: bytes) -> None:
        folder = self.results / result.id
        (folder / "result.json").write_text(
            result.model_dump_json(indent=1), encoding="utf-8"
        )
        (folder / "resume.pdf").write_bytes(pdf)
        try:
            self.database.save([self._history_entry(result)])
        except ServiceError as error:
            _compared.discard(self.results)
            # The resume itself is saved. The history adds it when it is next opened.
            print(f"The history was not updated: {error}", flush=True)

    def _history_entry(self, result: Result) -> HistoryEntry:
        role = result.job_title
        if not role:
            job = self.result_file(result.id, "job.txt").read_text(encoding="utf-8")
            role = job.strip().split("\n")[0][:80]
        calls = [call for call in (result.usage, result.scoring) if call]
        costs = [call.cost for call in calls if call.cost is not None]
        savings = [s for call in calls if (s := prices.saved(call)) is not None]
        return HistoryEntry(
            id=result.id,
            created=result.created,
            role=role,
            company=result.company,
            base_resume_id=result.selection.base_resume_id,
            ats=result.ats.total,
            keyword_match=result.ats.keyword_match,
            role_match=result.role.total if result.role else None,
            tokens=sum(call.input_tokens + call.output_tokens for call in calls),
            cached_tokens=sum(call.cached_tokens for call in calls),
            cost=sum(costs) if costs else None,
            saved=sum(savings) if savings else None,
            estimated=result.usage.estimated,
        )

    def history(self, search: str = "", limit: int = 50, offset: int = 0) -> History:
        # A file is quick to compare each time. A database far away is compared once.
        if not self.database.url or self.results not in _compared:
            self._add_missing()
            _compared.add(self.results)
        found = self.database.find(search, limit, offset)
        for entry in found.entries:
            entry.is_here = (self.results / entry.id / "resume.pdf").is_file()
        return found

    def _add_missing(self) -> None:
        """Add the resumes made before there was a database, or while it could not be reached."""
        made = {path.parent.name for path in self.results.glob("*/result.json")}
        entries = []
        for result_id in made - self.database.ids():
            try:
                entries.append(self._history_entry(self.load_result(result_id)))
            except ServiceError:
                continue  # Made by an older version of the app.
        if entries:
            self.database.save(entries)

    def log_usage(self, usage: Usage, purpose: str) -> None:
        entry = UsageEntry(time=time.time(), purpose=purpose, **usage.model_dump())
        with self.usage_log.open("a", encoding="utf-8") as log:
            log.write(entry.model_dump_json() + "\n")

    def dashboard(self) -> Dashboard:
        calls = []
        if self.usage_log.exists():
            for line in self.usage_log.read_text(encoding="utf-8").splitlines():
                try:
                    calls.append(UsageEntry.model_validate_json(line))
                except ValidationError:
                    continue  # Cut short, such as by a full disk.
        resumes = []
        for path in self.results.glob("*/result.json"):
            try:
                result = self.load_result(path.parent.name)
            except ServiceError:
                continue
            resumes.append(
                ScoreEntry(
                    time=result.created,
                    keyword_match=result.ats.keyword_match,
                    role_match=result.role.total if result.role else None,
                    ats=result.ats.total,
                )
            )
            if result.usage.estimated:  # Made before there was a log.
                calls.append(
                    UsageEntry(
                        time=result.created,
                        purpose="tailoring",
                        **result.usage.model_dump(),
                    )
                )
        return Dashboard(resumes=resumes, calls=calls)

    def load_result(self, result_id: str) -> Result:
        path = self.result_file(result_id, "result.json")
        try:
            result = Result.model_validate_json(path.read_text(encoding="utf-8"))
        except ValidationError as error:
            raise ServiceError(
                "An older version of the app made this result. Tailor it again.", 410
            ) from error
        if not result.created:
            result.created = path.with_name("job.txt").stat().st_mtime
        if not result.usage.model:
            result.usage.model, result.usage.estimated = "claude-opus-5-6", True
            if not result.usage.cached_tokens:
                # Nearly all of a new prompt was saved to the cache, at that price.
                result.usage.written_tokens = result.usage.input_tokens
            result.usage.cost = prices.cost(result.usage)
        return result

    def result_file(self, result_id: str, name: str) -> Path:
        path = self.results / result_id / name
        if not re.fullmatch(r"[0-9a-f]{32}", result_id) or not path.is_file():
            raise ServiceError("That result does not exist.", 404)
        return path
