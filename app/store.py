"""Files on disk: data/base_resumes/<id>.json and data/results/<id>/ and usage.jsonl."""

import re
import time
from pathlib import Path

from pydantic import ValidationError

from app import prices
from app.config import ServiceError, Settings
from app.models import (
    BaseResume,
    Dashboard,
    Result,
    ResultSummary,
    ScoreEntry,
    Usage,
    UsageEntry,
)


def slug(label: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", label.lower()).strip("-")


class Store:
    def __init__(self, settings: Settings):
        self.bases = settings.data_dir / "base_resumes"
        self.results = settings.data_dir / "results"
        self.usage_log = settings.data_dir / "usage.jsonl"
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

    def list_results(self, limit: int = 30) -> list[ResultSummary]:
        """The newest first."""
        jobs = sorted(
            self.results.glob("*/job.txt"),
            key=lambda p: p.stat().st_mtime,
            reverse=True,
        )
        found = []
        for job in jobs[:limit]:
            try:
                result = self.load_result(job.parent.name)
            except ServiceError:
                continue
            first_line = job.read_text(encoding="utf-8").strip().split("\n")[0]
            found.append(
                ResultSummary(
                    id=result.id,
                    title=result.job_title or first_line[:80],
                    company=result.company,
                    base_resume_id=result.selection.base_resume_id,
                    score=result.ats.total,
                    created=result.created,
                )
            )
        return found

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
