"""Files on disk: data/base_resumes/<id>.json and data/results/<id>/."""

import re
from pathlib import Path

from pydantic import ValidationError

from app.config import ServiceError, Settings
from app.models import BaseResume, Result, ResultSummary


def slug(label: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", label.lower()).strip("-")


class Store:
    def __init__(self, settings: Settings):
        self.bases = settings.data_dir / "base_resumes"
        self.results = settings.data_dir / "results"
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
                    created=job.stat().st_mtime,
                )
            )
        return found

    def load_result(self, result_id: str) -> Result:
        path = self.result_file(result_id, "result.json")
        try:
            return Result.model_validate_json(path.read_text(encoding="utf-8"))
        except ValidationError as error:
            raise ServiceError(
                "An older version of the app made this result. Tailor it again.", 410
            ) from error

    def result_file(self, result_id: str, name: str) -> Path:
        path = self.results / result_id / name
        if not re.fullmatch(r"[0-9a-f]{32}", result_id) or not path.is_file():
            raise ServiceError("That result does not exist.", 404)
        return path
