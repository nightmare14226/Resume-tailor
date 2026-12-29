"""Claude: tailors the chosen base resume, and reads uploaded resumes into JSON."""

import base64
import io

import anthropic
import pypdfium2 as pdfium
from pydantic import BaseModel, ValidationError
from pypdf import PdfReader
from pypdf.errors import PyPdfError

from app.config import ServiceError, Settings
from app.models import BaseResume, Resume, TailoredContent, Usage

IMPORT_PROMPT = """Copy the attached resume into the JSON structure, exactly as written.
Do not improve, shorten, translate or add anything. Leave a field empty when the resume does not
have it. Number the jobs from 1 in the order they appear. For each job, `context` holds lines
that are not bullets (a company description, a project name), `bullets` holds each bullet as one
string, and `tech` holds the technologies line if there is one. Skip page headers and footers.
`skills` keeps the resume's own groups; use one group named "Skills" if it has none. `links` holds
the full URLs of the candidate's own profiles from the contact details. List each certificate
separately; its `url` is the link behind its name, or behind words next to it such as "Badge
details", which you leave out of the name."""


CONFIRMED = "The candidate confirms having the skills this job asks for."
"""The prompt looks for this line before it fills `add_skills`."""


def make_client(settings: Settings) -> anthropic.AsyncAnthropic:
    if not settings.anthropic_api_key:
        raise ServiceError("Claude is not set up: add ANTHROPIC_API_KEY to .env.", 503)
    return anthropic.AsyncAnthropic(api_key=settings.anthropic_api_key)


async def _ask[T: BaseModel](
    client: anthropic.AsyncAnthropic,
    settings: Settings,
    output: type[T],
    content,
    system,
) -> tuple[T, Usage]:
    try:
        response = await client.beta.messages.parse(
            model=settings.tailor_model,
            max_tokens=16000,
            output_config={"effort": settings.tailor_effort},
            output_format=output,
            system=system,
            messages=[{"role": "user", "content": content}],
            # If a safety filter declines the request, the API retries on another Claude model.
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",
        )
    except ValidationError as error:
        raise ServiceError("Claude's answer was incomplete. Try again.") from error
    except (anthropic.AuthenticationError, anthropic.PermissionDeniedError) as error:
        raise ServiceError(
            "Claude rejected the API key. Check ANTHROPIC_API_KEY."
        ) from error
    except anthropic.RateLimitError as error:
        raise ServiceError(
            "Claude's rate limit was reached. Wait a minute and try again.", 503
        ) from error
    except anthropic.APIStatusError as error:
        raise ServiceError(
            f"Claude returned an error ({error.status_code})."
        ) from error
    except anthropic.APIConnectionError as error:
        raise ServiceError(
            "Could not reach Claude. Check the connection and try again."
        ) from error

    if response.stop_reason == "refusal":
        raise ServiceError("Claude declined to process this text.", 422)
    if response.stop_reason != "end_turn" or response.parsed_output is None:
        raise ServiceError("Claude's answer was incomplete. Try again.")
    used = response.usage
    cached = used.cache_read_input_tokens or 0
    usage = Usage(
        input_tokens=used.input_tokens
        + cached
        + (used.cache_creation_input_tokens or 0),
        cached_tokens=cached,
        output_tokens=used.output_tokens,
    )
    return response.parsed_output, usage


def resume_as_text(resume: Resume) -> str:
    """The resume for Claude: shorter than JSON, bullets numbered, no contact details."""
    lines = [f"Headline: {resume.headline}", f"Summary: {resume.summary}", "", "Skills"]
    lines += [f"{group.name}: {', '.join(group.items)}" for group in resume.skills]
    number = 0
    for job in resume.jobs:
        lines += ["", f"Job: {job.title}, {job.company}, {job.years}"]
        lines += job.context
        for text in job.bullets:
            lines.append(f"[{number}] {text}")
            number += 1
        if job.tech:
            lines.append(f"Technologies: {job.tech}")
    lines += ["", "Education: " + "; ".join(e.degree for e in resume.education)]
    lines.append("Certifications: " + "; ".join(c.name for c in resume.certifications))
    lines.append("Languages: " + "; ".join(resume.languages))
    return "\n".join(lines)


async def tailor(
    base: BaseResume,
    job_description: str,
    client: anthropic.AsyncAnthropic,
    settings: Settings,
) -> tuple[TailoredContent, Usage]:
    resume = resume_as_text(base.resume)
    if base.has_job_skills:
        resume = f"{CONFIRMED}\n\n{resume}"
    content = [
        {
            "type": "text",
            "text": f"<base_resume>\n{resume}\n</base_resume>",
            # The prompt and this resume are reused at a lower price for 5 minutes.
            "cache_control": {"type": "ephemeral"},
        },
        {
            "type": "text",
            "text": f"<job_description>\n{job_description}\n</job_description>",
        },
    ]
    system = settings.prompt_file.read_text(encoding="utf-8")
    return await _ask(client, settings, TailoredContent, content, system)


def _pdf_links(pdf: bytes) -> dict[str, str]:
    """Each link address with the words it sits behind, such as "LinkedIn"."""
    links: dict[str, str] = {}
    try:
        texts = pdfium.PdfDocument(pdf)
        for number, page in enumerate(PdfReader(io.BytesIO(pdf)).pages):
            for note in page.get("/Annots") or []:
                note = note.get_object()
                uri = str((note.get("/A") or {}).get("/URI", ""))
                if uri.startswith(("https://", "http://")):
                    x0, y0, x1, y1 = (float(value) for value in note["/Rect"])
                    words = (
                        texts[number].get_textpage().get_text_bounded(x0, y0, x1, y1)
                    )
                    links[uri] = " ".join([links.get(uri, ""), *words.split()]).strip()
    except (PyPdfError, pdfium.PdfiumError, AttributeError, TypeError, ValueError):
        pass  # The links are optional; Claude still reads the page itself.
    return links


async def read_resume_pdf(
    pdf: bytes, client: anthropic.AsyncAnthropic, settings: Settings
) -> Resume:
    links = _pdf_links(pdf)
    content = [
        {
            "type": "document",
            "source": {
                "type": "base64",
                "media_type": "application/pdf",
                "data": base64.standard_b64encode(pdf).decode(),
            },
        },
        {
            "type": "text",
            "text": "Copy this resume into the JSON structure. Links in the PDF:\n"
            + ("\n".join(f"{words}: {uri}" for uri, words in links.items()) or "none"),
        },
    ]
    resume, _ = await _ask(client, settings, Resume, content, IMPORT_PROMPT)
    for certification in resume.certifications:
        if certification.url not in links:
            certification.url = ""  # Never show an address that the PDF does not have.
    return resume
