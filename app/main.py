"""Job description -> Jev picks the base resume -> Claude tailors it -> JSON -> PDF."""

import uuid
from typing import Annotated

import uvicorn
from fastapi import FastAPI, File, Form, Request, UploadFile
from fastapi.middleware.trustedhost import TrustedHostMiddleware
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel, Field

from app import ats, checks, pdf, selector, writer
from app.config import ROOT, ServiceError, Settings
from app.models import BaseResume, Result, Resume, Selection
from app.store import Store

MAX_UPLOAD = 5 * 1024 * 1024

settings = Settings()
app = FastAPI(title="Resume Tailor")
# There is no sign-in yet, so the app only answers on this computer.
app.add_middleware(TrustedHostMiddleware, allowed_hosts=["localhost", "127.0.0.1"])


@app.exception_handler(ServiceError)
async def show_error(request: Request, error: ServiceError) -> JSONResponse:
    return JSONResponse({"detail": str(error)}, status_code=error.status)


def _count_skills(resume: Resume) -> int:
    return sum(len(group.items) for group in resume.skills)


class TailorRequest(BaseModel):
    job_description: str = Field(min_length=100, max_length=40_000)
    base_resume_id: str | None = None
    """Skips Jev when the user chooses the base resume."""


@app.get("/")
async def home() -> FileResponse:
    return FileResponse(ROOT / "app" / "static" / "index.html")


@app.get("/api/status")
async def status() -> dict[str, bool]:
    return {
        "claude": bool(settings.anthropic_api_key),
        "jev": bool(settings.typesafe_api_key),
    }


@app.get("/api/base-resumes")
async def list_base_resumes() -> list[dict[str, str]]:
    bases = Store(settings).list_bases()
    return [{"id": b.id, "label": b.label, "description": b.description} for b in bases]


@app.post("/api/base-resumes", status_code=201)
async def add_base_resume(
    label: Annotated[str, Form(min_length=1, max_length=60)],
    description: Annotated[str, Form(min_length=1, max_length=400)],
    file: Annotated[UploadFile, File()],
) -> BaseResume:
    store = Store(settings)
    new_id = store.check_new_label(label)
    data = await file.read(MAX_UPLOAD + 1)
    if len(data) > MAX_UPLOAD:
        raise ServiceError("The PDF is larger than 5 MB.", 413)
    if not data.startswith(b"%PDF-"):
        raise ServiceError("Upload the resume as a PDF.", 400)
    resume = await writer.read_resume_pdf(data, writer.make_client(settings), settings)
    base = BaseResume(id=new_id, label=label, description=description, resume=resume)
    store.save_base(base)
    return base


@app.delete("/api/base-resumes/{base_id}", status_code=204)
async def delete_base_resume(base_id: str) -> None:
    Store(settings).delete_base(base_id)


@app.post("/api/tailor")
async def tailor(request: TailorRequest) -> Result:
    store = Store(settings)
    client = writer.make_client(settings)
    bases = {base.id: base for base in store.list_bases()}

    if request.base_resume_id:
        if request.base_resume_id not in bases:
            raise ServiceError("That base resume does not exist.", 404)
        selection = Selection(base_resume_id=request.base_resume_id, method="manual")
    else:
        selection = await selector.select_base_resume(
            request.job_description, list(bases.values()), settings
        )

    base = bases[selection.base_resume_id]
    content, usage = await writer.tailor(
        base, request.job_description, client, settings
    )
    content = checks.clean(content, base.resume, request.job_description)
    resume, corrections, _ = checks.build_resume(
        base.resume, content, request.job_description
    )
    skills_kept = _count_skills(resume) / max(_count_skills(base.resume), 1)
    added, coverage = checks.add_on_your_word(
        resume, content, base, request.job_description
    )
    wanted = (content.job_title, content.required_tech, content.keywords)
    document, pages = await pdf.make_pdf(resume, settings)
    result = Result(
        id=uuid.uuid4().hex,
        selection=selection,
        resume=resume,
        gaps=content.gaps,
        corrections=corrections,
        coverage=coverage,
        ats_before=ats.score(base.resume, *wanted),
        ats=ats.score(resume, *wanted),
        skills_kept=skills_kept,
        on_your_word=added,
        job_title=content.job_title,
        required_tech=content.required_tech,
        keywords=content.keywords,
        usage=usage,
        pages=pages,
    )
    store.save_result(result, document, request.job_description)
    return result


class NotMine(BaseModel):
    skill: str


@app.post("/api/results/{result_id}/not-mine")
async def not_mine(result_id: str, request: NotMine) -> Result:
    """Take a skill back out of this resume, and never add it to that base resume again."""
    store = Store(settings)
    result = store.load_result(result_id)
    if request.skill not in result.on_your_word:
        raise ServiceError("That skill was not added to this resume.", 404)
    checks.take_back(result, request.skill)
    document, result.pages = await pdf.make_pdf(result.resume, settings)
    store.update_result(result, document)
    for base in store.list_bases():
        if base.id == result.selection.base_resume_id:
            base.not_my_skills.append(request.skill)
            store.save_base(base)
    return result


@app.get("/api/results/{result_id}/resume.pdf")
async def result_pdf(result_id: str) -> FileResponse:
    path = Store(settings).result_file(result_id, "resume.pdf")
    return FileResponse(
        path,
        media_type="application/pdf",
        content_disposition_type="inline",
        filename="resume.pdf",
    )


@app.get("/api/results/{result_id}/resume.json")
async def result_json(result_id: str) -> FileResponse:
    return FileResponse(
        Store(settings).result_file(result_id, "result.json"),
        media_type="application/json",
    )


if __name__ == "__main__":
    uvicorn.run(app, host="127.0.0.1", port=8100)
