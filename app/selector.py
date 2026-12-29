"""Base Resume Selector: Jev chooses which base resume fits the job description."""

import httpx

from app.config import ServiceError, Settings
from app.models import BaseResume, Selection

# Below this, the result is flagged so the user can choose another base resume.
UNCERTAIN_BELOW = 0.6


def _describe(base: BaseResume) -> str:
    skills = [skill for group in base.resume.skills for skill in group.items][:25]
    return (
        f"{base.label}. {base.description} Headline: {base.resume.headline}. "
        f"Main skills: {', '.join(skills)}."
    )


async def select_base_resume(
    job_description: str,
    bases: list[BaseResume],
    settings: Settings,
    transport: httpx.AsyncBaseTransport | None = None,
) -> Selection:
    if not bases:
        raise ServiceError("Add a base resume first.", 400)
    if len(bases) == 1:
        return Selection(base_resume_id=bases[0].id, method="only_one")
    if not settings.typesafe_api_key:
        raise ServiceError(
            "Jev is not set up: add TYPESAFE_API_KEY to .env, or choose a base resume yourself.",
            503,
        )

    body = {
        "model": settings.jev_model,
        "state": job_description,
        "questions": {
            "base_resume": {
                "type": "choice",
                "instructions": (
                    "The state is a job description. Which resume best matches the main "
                    "programming language and the main work of this job? Judge by what the job "
                    "requires, not by technologies it only mentions as optional."
                ),
                "criteria": {base.id: _describe(base) for base in bases},
            }
        },
    }
    try:
        async with httpx.AsyncClient(timeout=30, transport=transport) as client:
            response = await client.post(
                settings.jev_url,
                json=body,
                headers={"Authorization": f"Bearer {settings.typesafe_api_key}"},
            )
            response.raise_for_status()
            answer = response.json()["answers"]["base_resume"]
            chosen, confidence = answer["choice"], float(answer["confidence"])
            probabilities = {k: float(v) for k, v in answer["probabilities"].items()}
    except httpx.HTTPStatusError as error:
        code = error.response.status_code
        hint = " Check TYPESAFE_API_KEY." if code in (401, 403) else ""
        raise ServiceError(f"Jev returned an error ({code}).{hint}") from error
    except httpx.HTTPError as error:
        raise ServiceError(
            "Could not reach Jev. Try again, or choose a base resume yourself."
        ) from error
    except (KeyError, TypeError, ValueError, AttributeError) as error:
        raise ServiceError(
            "Jev sent an answer this app does not understand."
        ) from error

    if chosen not in {base.id for base in bases}:
        raise ServiceError("Jev chose a resume that does not exist.")
    return Selection(
        base_resume_id=chosen,
        method="jev",
        confidence=confidence,
        probabilities=probabilities,
        uncertain=confidence < UNCERTAIN_BELOW,
    )
