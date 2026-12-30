"""Job description -> Jev picks the base resume -> Claude tailors it -> JSON -> PDF."""

import asyncio
import time
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Annotated

import uvicorn
from fastapi import FastAPI, File, Form, Query, Request, UploadFile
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
    AddedBullet,
    BaseResume,
    Dashboard,
    History,
    Result,
    Resume,
    RoleMatch,
    Selection,
    Usage,
)
from app.store import Store

MAX_UPLOAD = 5 * 1024 * 1024

settings = Settings()


def _open_history() -> None:
    try:
        Store(settings).history(limit=1)
        print("The history database is connected.", flush=True)
    except ServiceError as error:
        print(f"History: {error}", flush=True)


@asynccontextmanager
async def _start(app: FastAPI) -> AsyncIterator[None]:
    """Connect to a database far away in the background, so that the first page does not wait."""
    if settings.database_url:
        app.state.opening = asyncio.create_task(asyncio.to_thread(_open_history))
    yield


app = FastAPI(title="Resume Tailor", lifespan=_start)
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

    original = bases[selection.base_resume_id]
    base = checks.with_same_jobs(original, list(bases.values()))
    content, usage = await writer.tailor(
        base, request.job_description, client, settings
    )
    job = checks.in_resume_language(content, request.job_description)
    content = checks.clean(content, base.resume, job)
    resume, corrections, _ = checks.build_resume(
        base.resume, content, job, base.adds_job_skills
    )
    skills_kept = _count_skills(resume) / max(_count_skills(base.resume), 1)
    proven = resume.model_copy(deep=True)
    added, added_bullets, rejected, coverage = checks.add_on_your_word(
        resume, content, base, job
    )
    wanted = (content.job_title, content.required_tech, content.keywords)
    (document, pages), (role, scoring) = await asyncio.gather(
        pdf.make_pdf(resume, settings),
        _rate_role(proven, request.job_description, client),
    )
    result = Result(
        id=uuid.uuid4().hex,
        selection=selection,
        resume=resume,
        gaps=content.gaps,
        corrections=corrections + rejected,
        coverage=coverage,
        ats_before=ats.score(original.resume, *wanted),
        ats=ats.score(resume, *wanted),
        skills_kept=skills_kept,
        on_your_word=added,
        added_bullets=added_bullets,
        job_title=content.job_title,
        company=content.company,
        ad_language=content.ad_language.strip(),
        required_tech=content.required_tech,
        keywords=content.keywords,
        usage=usage,
        role=role,
        scoring=scoring,
        created=time.time(),
        pages=pages,
    )
    await asyncio.to_thread(
        store.save_result, result, document, request.job_description
    )
    return result


@app.get("/api/dashboard")
async def dashboard() -> Dashboard:
    return Store(settings).dashboard()


@app.get("/api/history")
def history(
    search: Annotated[str, Query(max_length=100)] = "",
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> History:
    """The resumes made so far, for one role or company when there is a search."""
    return Store(settings).history(search.strip(), limit, offset)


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
    before = list(result.added_bullets)
    checks.take_back(result, request.skill)
    document, result.pages = await pdf.make_pdf(result.resume, settings)
    await asyncio.to_thread(store.update_result, result, document)
    if base := _base_of(result, store):
        base.not_my_skills.append(request.skill)
        for bullet in before:
            if bullet.saved and bullet not in result.added_bullets:
                checks.update_base(base, result, bullet, None)
        store.save_base(base)
    return result


def _base_of(result: Result, store: Store) -> BaseResume | None:
    """The base resume of a result, unless it was deleted since."""
    wanted = result.selection.base_resume_id
    return next((base for base in store.list_bases() if base.id == wanted), None)


@app.post("/api/results/{result_id}/not-true")
async def not_true(result_id: str, request: AddedBullet) -> Result:
    """Take back a drafted bullet, or the suggested result of the candidate's own bullet."""
    store = Store(settings)
    result = store.load_result(result_id)
    if request not in result.added_bullets:
        raise ServiceError("That bullet was not added to this resume.", 404)
    checks.take_back_bullet(result, request)
    document, result.pages = await pdf.make_pdf(result.resume, settings)
    await asyncio.to_thread(store.update_result, result, document)
    if request.saved and (base := _base_of(result, store)):
        checks.update_base(base, result, request, None)
        store.save_base(base)
    return result


class CompletedBullet(BaseModel):
    bullet: AddedBullet
    text: str = Field(min_length=20, max_length=500)


@app.post("/api/results/{result_id}/complete")
async def complete(result_id: str, request: CompletedBullet) -> Result:
    """Save a bullet with the result that the candidate approved, here and in the base resume."""
    store = Store(settings)
    result = store.load_result(result_id)
    if request.bullet not in result.added_bullets:
        raise ServiceError("That bullet was not added to this resume.", 404)
    text = " ".join(request.text.split())
    if "__" in text:
        raise ServiceError("Fill in every blank, or delete that part.", 400)
    done = checks.complete_bullet(result, request.bullet, text)
    document, result.pages = await pdf.make_pdf(result.resume, settings)
    await asyncio.to_thread(store.update_result, result, document)
    if base := _base_of(result, store):
        checks.update_base(base, result, request.bullet, done)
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
