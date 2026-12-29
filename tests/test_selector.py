import json

import httpx
import pytest

from app.config import ServiceError
from app.selector import select_base_resume


def jev(answer=None, status=200, seen=None):
    def handle(request):
        if seen is not None:
            seen.append(request)
        return httpx.Response(
            status,
            json={
                "model": "jev-1.14.0",
                "answers": {"base_resume": answer},
                "usage": {},
            },
        )

    return httpx.MockTransport(handle)


def choice(name, confidence, java):
    return {
        "type": "choice",
        "choice": name,
        "confidence": confidence,
        "probabilities": {"java": java, "python-ai": 1 - java},
    }


async def test_jev_gets_the_job_and_every_resume(python_base, java_base, settings):
    seen = []
    result = await select_base_resume(
        "Java job",
        [python_base, java_base],
        settings,
        jev(choice("java", 0.95, 0.97), seen=seen),
    )
    assert (result.base_resume_id, result.method, result.uncertain) == (
        "java",
        "jev",
        False,
    )
    body = json.loads(seen[0].content)
    assert str(seen[0].url) == "https://api.typesafe.ai/v1/systemone"
    assert seen[0].headers["authorization"] == "Bearer test"
    assert body["state"] == "Java job"
    assert set(body["questions"]["base_resume"]["criteria"]) == {"python-ai", "java"}
    assert "ada@example.com" not in seen[0].content.decode()


async def test_close_call_is_flagged(python_base, java_base, settings):
    result = await select_base_resume(
        "Mixed", [python_base, java_base], settings, jev(choice("java", 0.1, 0.55))
    )
    assert result.uncertain


async def test_one_resume_needs_no_call(python_base, settings):
    assert (
        await select_base_resume("Any", [python_base], settings, jev(status=500))
    ).method == "only_one"


@pytest.mark.parametrize(
    "transport",
    [
        jev(status=401),
        jev(status=500),
        jev({"type": "choice"}),
        jev(None),
        jev(choice("other", 1, 1)),
    ],
)
async def test_jev_failures_have_a_clear_message(
    python_base, java_base, settings, transport
):
    with pytest.raises(ServiceError, match="Jev"):
        await select_base_resume("Any", [python_base, java_base], settings, transport)
