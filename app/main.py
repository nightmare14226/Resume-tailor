"""Job description -> Jev picks the base resume -> Claude tailors it -> JSON -> PDF."""

import asyncio
import time
import uuid
from typing import Annotated

import uvicorn
from fastapi import FastAPI, File, Form, Request, UploadFile
from fastapi.middleware.trustedhost import TrustedHostMiddleware
from fastapi.responses import (
    FileResponse,
    JSONResponse,
    PlainTextResponse,
    RedirectResponse,
    Response,
)
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from pydantic import BaseModel, Field, ValidationError

from app import ats, checks, login, pdf, selector, writer
from app.config import ROOT, ServiceError, Settings
from app.models import (
    BaseResume,
    Dashboard,
    Result,
    ResultSummary,
    Resume,
    RoleMatch,
    Selection,
    Usage,
)
from app.store import Store

MAX_UPLOAD = 5 * 1024 * 1024

settings = Settings()
app = FastAPI(title="Resume Tailor")
if not settings.is_online:
    # Without a password, only this computer may use the app.
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=["localhost", "127.0.0.1"])


STATIC = ROOT / "app" / "static"
app.mount("/static", StaticFiles(directory=STATIC), name="static")
pages = Jinja2Templates(directory=STATIC)

_OPEN = {
    "/healthz",
    "/login",
    "/static/app.css",
    "/static/icon.svg",
    "/static/login.js",
}
"""What works without signing in."""
_PAGE_HEADERS = {
    "Content-Security-Policy": "default-src 'self'; style-src 'self'; img-src 'self' data:; "
    "form-action 'self'; frame-ancestors 'none'; base-uri 'none'",
    "Referrer-Policy": "same-origin",
}


@app.middleware("http")
async def guard(request: Request, call_next) -> Response:
    """Send visitors to the sign-in page, and refuse changes sent from other websites."""
    if (
        request.method not in ("GET", "HEAD")
        and request.headers.get("sec-fetch-site", "same-origin") != "same-origin"
    ):
        return JSONResponse({"detail": "Refused."}, status_code=403)
    password = settings.app_password
    if (
        password
        and request.url.path not in _OPEN
        and not login.is_signed_in(request.cookies.get(login.COOKIE, ""), password)
    ):
        if request.method == "GET" and "text/html" in request.headers.get("accept", ""):
            return RedirectResponse("/login", status_code=303)
        return JSONResponse({"detail": "Sign in again."}, status_code=401)
    response = await call_next(request)
    if request.url.path.startswith("/api/"):
        response.headers["Cache-Control"] = "no-store"
    return response


def _login_page(request: Request, error: str = "", status: int = 200) -> Response:
    return pages.TemplateResponse(
        request, "login.html", {"error": error}, status, headers=_PAGE_HEADERS
    )


@app.get("/healthz")
async def health() -> PlainTextResponse:
    return PlainTextResponse("ok")


@app.get("/login")
async def show_login(request: Request) -> Response:
    password = settings.app_password
    cookie = request.cookies.get(login.COOKIE, "")
    if not password or login.is_signed_in(cookie, password):
        return RedirectResponse("/", status_code=303)
    return _login_page(request)


@app.post("/login")
async def sign_in(
    request: Request, password: Annotated[str, Form(max_length=500)] = ""
) -> Response:
    if login.too_many_wrong():
        return _login_page(
            request, "Too many wrong passwords. Wait a minute, then try again.", 429
        )
    if not settings.app_password or not login.is_right(password, settings.app_password):
        return _login_page(request, "That password is not right. Try again.", 401)
    response = RedirectResponse("/", status_code=303)
    response.set_cookie(
        login.COOKIE,
        login.new_session(settings.app_password),
        max_age=login.LASTS,
        httponly=True,
        samesite="lax",
        secure=settings.is_online,
    )
    return response


@app.post("/logout", status_code=204)
async def sign_out(response: Response) -> None:
    response.delete_cookie(login.COOKIE)


@app.exception_handler(ServiceError)
async def show_error(request: Request, error: ServiceError) -> JSONResponse:
    return JSONResponse({"detail": str(error)}, status_code=error.status)


def _count_skills(resume: Resume) -> int:
    return sum(len(group.items) for group in resume.skills)


async def _rate_role(
    resume: Resume, job_description: str, client
) -> tuple[RoleMatch | None, Usage | None]:
    try:
        return await writer.rate_role(resume, job_description, client, settings)
    except ServiceError as error:
        print(f"The role was not scored: {error}", flush=True)
        return None, None  # The resume is ready and paid for, so still deliver it.


class TailorRequest(BaseModel):
    job_description: str = Field(min_length=100, max_length=40_000)
    base_resume_id: str | None = None
    """Skips Jev when the user chooses the base resume."""


@app.get("/")
async def home() -> FileResponse:
    return FileResponse(STATIC / "index.html", headers=_PAGE_HEADERS)


@app.get("/api/status")
async def status() -> dict[str, bool]:
    return {
        "claude": bool(settings.anthropic_api_key),
        "jev": bool(settings.typesafe_api_key),
        "sign_out": bool(settings.app_password),
    }


@app.get("/api/base-resumes")
async def list_base_resumes() -> list[dict[str, str | bool]]:
    shown = {"id", "label", "description", "adds_job_skills"}
    return [base.model_dump(include=shown) for base in Store(settings).list_bases()]


@app.post("/api/base-resumes", status_code=201)
async def add_base_resume(
    label: Annotated[str, Form(min_length=1, max_length=60)],
    description: Annotated[str, Form(min_length=1, max_length=400)],
    file: Annotated[UploadFile, File()],
    adds_job_skills: Annotated[bool, Form()] = False,
) -> BaseResume:
    store = Store(settings)
    new_id = store.check_new_label(label)
    data = await file.read(MAX_UPLOAD + 1)
    if len(data) > MAX_UPLOAD:
        raise ServiceError("The PDF is larger than 5 MB.", 413)
    if not data.startswith(b"%PDF-"):
        raise ServiceError("Upload the resume as a PDF.", 400)
    resume = await writer.read_resume_pdf(data, writer.make_client(settings), settings)
    base = BaseResume(
        id=new_id,
        label=label,
        description=description,
        adds_job_skills=adds_job_skills,
        resume=resume,
    )
    store.save_base(base)
    return base


@app.post("/api/base-resumes/json", status_code=201)
async def add_base_resume_json(file: Annotated[UploadFile, File()]) -> BaseResume:
    """Add a file from data/base_resumes/ of another copy of this app. Claude is not used."""
    store = Store(settings)
    data = await file.read(MAX_UPLOAD + 1)
    if len(data) > MAX_UPLOAD:
        raise ServiceError("The file is larger than 5 MB.", 413)
    try:
        base = BaseResume.model_validate_json(data)
    except ValidationError as error:
        raise ServiceError(
            "This is not a base resume JSON file from this app.", 400
        ) from error
    base.id = store.check_new_label(base.label)
    store.save_base(base)
    return base


class JobSkills(BaseModel):
    on: bool


@app.put("/api/base-resumes/{base_id}/job-skills", status_code=204)
async def set_job_skills(base_id: str, request: JobSkills) -> None:
    """Whether the candidate has the skills that jobs ask for, also those not listed."""
    store = Store(settings)
    base = store.load_base(base_id)
    base.adds_job_skills = request.on
    store.save_base(base)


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
    (document, pages), (role, scoring) = await asyncio.gather(
        pdf.make_pdf(resume, settings),
        _rate_role(resume, request.job_description, client),
    )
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
        company=content.company,
        required_tech=content.required_tech,
        keywords=content.keywords,
        usage=usage,
        role=role,
        scoring=scoring,
        created=time.time(),
        pages=pages,
    )
    store.save_result(result, document, request.job_description)
    return result


@app.get("/api/dashboard")
async def dashboard() -> Dashboard:
    return Store(settings).dashboard()


@app.get("/api/results")
async def list_results() -> list[ResultSummary]:
    return Store(settings).list_results()


@app.get("/api/results/{result_id}")
async def get_result(result_id: str) -> Result:
    return Store(settings).load_result(result_id)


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
    store = Store(settings)
    path = store.result_file(result_id, "resume.pdf")
    try:
        name = store.load_result(result_id).file_name
    except ServiceError:
        name = "resume.pdf"  # Made by an older version of the app.
    return FileResponse(
        path,
        media_type="application/pdf",
        content_disposition_type="inline",
        filename=name,
    )


@app.get("/api/results/{result_id}/resume.json")
async def result_json(result_id: str) -> FileResponse:
    return FileResponse(
        Store(settings).result_file(result_id, "result.json"),
        media_type="application/json",
    )


if __name__ == "__main__":
    uvicorn.run(app, host=settings.app_host, port=settings.port)
