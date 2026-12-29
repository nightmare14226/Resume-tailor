"""The whole path, with the real Anthropic SDK and a real PDF. Only the network is replaced."""

import io
import json
import time

import anthropic
import httpx2
import pytest
from fastapi.testclient import TestClient
from pypdf import PdfReader

from app import login, main, prices, writer
from app.config import Settings
from app.models import Selection, Usage
from app.store import Store

JD = (
    "Senior Java Engineer. You will build payment services with Java and Spring Boot. "
    * 3
)


ROLE = {"work": 90, "level": 120, "requirements": 60, "reason": "You fit well."}


def claude(answer, stop_reason="end_turn", status=200, seen=None, role=ROLE):
    def handle(request):
        sent = json.loads(request.content)
        is_scoring = sent["model"] == "claude-haiku-5-5"
        if seen is not None:
            seen.append(sent)
        if is_scoring and role is None:
            return httpx2.Response(500, json={"type": "error", "error": {}})
        if status != 200:
            return httpx2.Response(
                status,
                json={"type": "error", "error": {"type": "api_error", "message": "x"}},
            )
        reply = role if is_scoring else answer
        text = reply if isinstance(reply, str) else json.dumps(reply)
        return httpx2.Response(
            200,
            json={
                "id": "msg_1",
                "type": "message",
                "role": "assistant",
                "model": sent["model"],
                "stop_reason": stop_reason,
                "stop_sequence": None,
                "content": [{"type": "text", "text": text}] if text else [],
                "usage": {"input_tokens": 1, "output_tokens": 1},
            },
        )

    return anthropic.AsyncAnthropic(
        api_key="test",
        max_retries=0,
        http_client=httpx2.AsyncClient(transport=httpx2.MockTransport(handle)),
    )


@pytest.fixture
def web(settings, python_base, java_base, monkeypatch):
    monkeypatch.setattr(main, "settings", settings)
    for base in (python_base, java_base):
        Store(settings).save_base(base)

    async def pick_java(job_description, bases, settings):
        return Selection(
            base_resume_id="java",
            method="jev",
            confidence=0.9,
            probabilities={"java": 0.95, "python-ai": 0.05},
        )

    monkeypatch.setattr(main.selector, "select_base_resume", pick_java)
    return TestClient(main.app, base_url="http://localhost")


GOOD = {
    "job_title": "Senior Java Engineer",
    "company": "Fabrikam",
    "keywords": [
        {"asked": "payment services", "resume": "payment services"},
        {"asked": "not in the job", "resume": "Java"},
    ],
    "required_tech": [
        {"asked": "Java", "resume": "Java"},
        {"asked": "Kubernetes", "resume": ""},
    ],
    "drop_skills": [],
    "add_skills": [
        {"skill": "Kubernetes", "group": "Tools"},
        {"skill": "gRPC", "group": "Tools"},
        {"skill": "Agile", "group": "Made up"},
        {"skill": "8 years", "group": "Tools"},
    ],
    "summary": "Software engineer with 8 years of backend work in Java.",
    "bullets": [
        {
            "source": 0,
            "text": "Delivered payment services in Java and Spring Boot.",
        }
    ],
    "gaps": ["Kubernetes"],
}


def test_job_description_to_pdf(web, monkeypatch):
    seen = []
    monkeypatch.setattr(writer, "make_client", lambda s: claude(GOOD, seen=seen))
    response = web.post("/api/tailor", json={"job_description": JD})
    assert response.status_code == 200, response.text
    result = response.json()
    assert result["selection"]["base_resume_id"] == "java"
    assert (
        result["gaps"] == ["Kubernetes"]
        and result["corrections"] == []
        and result["pages"] == 1
    )

    sent = seen[0]
    assert (
        sent["model"] == "claude-opus-5-6" and sent["output_config"]["effort"] == "low"
    )
    assert (
        sent["output_config"]["format"]["type"] == "json_schema"
        and sent["fallbacks"] == "default"
    )
    resume, job = sent["messages"][0]["content"]
    assert "Truth" in sent["system"] and JD.strip() in job["text"]
    assert "[0] Built payment services in Java and Spring Boot." in resume["text"]
    assert "Languages: English" in resume["text"]
    assert resume["cache_control"] == {"type": "ephemeral"}
    assert "ada@example.com" not in json.dumps(
        sent
    ) and "Ada Example" not in json.dumps(sent)
    assert result["usage"] == {
        "model": "claude-opus-5-6",
        "input_tokens": 1,
        "cached_tokens": 0,
        "written_tokens": 0,
        "output_tokens": 1,
        "cost": pytest.approx(24e-6),
        "estimated": False,
    }
    assert result["skills_kept"] == 1
    assert [c["shown_in"] for c in result["coverage"]] == ["experience", "missing"]
    assert result["resume"]["headline"] == "Senior Java Engineer | Java"
    assert result["ats"]["title_match"] and not result["ats_before"]["title_match"]
    assert result["ats"]["found"] == ["Java", "payment services"]
    assert result["ats"]["missing"] == ["Kubernetes"]
    assert result["ats"]["total"] > result["ats_before"]["total"]

    pdf = web.get(f"/api/results/{result['id']}/resume.pdf")
    text = PdfReader(io.BytesIO(pdf.content)).pages[0].extract_text()
    for expected in (
        "Ada Example",
        "ada@example.com",
        "Northwind",
        "Jan 2022 - Present",
        "Delivered payment services in Java",
    ):
        assert expected in text
    assert "javascript:" not in text
    assert (
        web.get(f"/api/results/{result['id']}/resume.json").json()["resume"]["name"]
        == "Ada Example"
    )


def test_user_can_choose_the_base_resume(web, monkeypatch):
    monkeypatch.setattr(
        writer,
        "make_client",
        lambda s: claude({**GOOD, "summary": "", "bullets": []}),
    )
    result = web.post(
        "/api/tailor", json={"job_description": JD, "base_resume_id": "python-ai"}
    ).json()
    assert result["selection"]["method"] == "manual"
    assert result["resume"]["skills"][0]["items"][0] == "Java"  # the job asks for it


@pytest.mark.parametrize(
    "client",
    [
        claude(GOOD, stop_reason="max_tokens"),
        claude("", stop_reason="refusal"),
        claude("", stop_reason="schema_enforcement_failed"),
        claude('{"summary": "cut'),
        claude("", status=401),
        claude("", status=429),
        claude("", status=500),
    ],
)
def test_claude_failures_have_a_clear_message(web, monkeypatch, client):
    monkeypatch.setattr(writer, "make_client", lambda s: client)
    response = web.post("/api/tailor", json={"job_description": JD})
    assert (
        response.status_code in (422, 502, 503)
        and "Claude" in response.json()["detail"]
    )


def test_upload_reads_a_pdf_into_a_base_resume(web, monkeypatch, java_base):
    monkeypatch.setattr(
        writer, "make_client", lambda s: claude(java_base.resume.model_dump())
    )
    form = {"label": "Go", "description": "Go jobs"}
    assert (
        web.post(
            "/api/base-resumes", data=form, files={"file": ("a.pdf", b"not a pdf")}
        ).status_code
        == 400
    )
    assert (
        web.post(
            "/api/base-resumes", data=form, files={"file": ("a.pdf", b"%PDF-1.7")}
        ).status_code
        == 201
    )
    assert (
        web.post(
            "/api/base-resumes", data=form, files={"file": ("a.pdf", b"%PDF-1.7")}
        ).status_code
        == 409
    )
    assert web.delete("/api/base-resumes/go").status_code == 204
    assert web.delete("/api/base-resumes/go").status_code == 404


def test_bad_requests(web):
    assert web.post("/api/tailor", json={"job_description": "short"}).status_code == 422
    assert web.get("/api/results/..%2F..%2Fx/resume.pdf").status_code == 404
    assert web.get("/api/status", headers={"host": "evil.example"}).status_code == 400


def test_skills_are_added_only_on_the_candidates_word(web, monkeypatch, java_base):
    monkeypatch.setattr(writer, "make_client", lambda s: claude(GOOD))
    job = {"job_description": JD + " Kubernetes, Agile and 8 years of experience."}
    java_base.adds_job_skills = False
    Store(main.settings).save_base(java_base)
    assert web.post("/api/tailor", json=job).json()["on_your_word"] == []

    store = Store(main.settings)
    java_base.adds_job_skills = True
    store.save_base(java_base)
    result = web.post("/api/tailor", json=job).json()
    # gRPC is not in the job, and years are not a skill.
    assert result["on_your_word"] == ["Kubernetes", "Agile"]
    groups = {g["name"]: g["items"] for g in result["resume"]["skills"]}
    assert "Kubernetes" in groups["Tools"]
    assert groups["Engineering practices"] == ["Agile"]
    assert result["coverage"][1]["shown_in"] == "skills"
    assert "Kubernetes" not in json.dumps(result["resume"]["jobs"])

    path = f"/api/results/{result['id']}"
    less = web.post(f"{path}/not-mine", json={"skill": "Kubernetes"}).json()
    assert less["on_your_word"] == ["Agile"]
    assert less["ats"]["total"] < result["ats"]["total"]
    page = PdfReader(io.BytesIO(web.get(f"{path}/resume.pdf").content)).pages[0]
    assert "Kubernetes" not in page.extract_text()
    assert web.post(f"{path}/not-mine", json={"skill": "Java"}).status_code == 404
    again = web.post("/api/tailor", json=job).json()
    assert again["on_your_word"] == ["Agile"]


def test_the_cheap_model_scores_the_role(web, monkeypatch):
    seen = []
    monkeypatch.setattr(writer, "make_client", lambda s: claude(GOOD, seen=seen))
    result = web.post("/api/tailor", json={"job_description": JD}).json()
    [_, scoring] = seen
    assert scoring["model"] == "claude-haiku-5-5" and "fallbacks" not in scoring
    sent = scoring["messages"][0]["content"]
    # Not the parts that copy the job's words, and no contact details.
    assert "Built internal tools" in sent and JD.strip() in sent
    assert "Headline" not in sent and "Skills" not in sent and "@" not in sent
    assert result["role"] == {**ROLE, "level": 100, "total": 83}
    assert result["usage"]["cost"] == pytest.approx(24e-6)
    assert result["scoring"]["cost"] == pytest.approx(0.6e-6)


def test_a_resume_is_delivered_without_the_role_score(web, monkeypatch):
    for bad in (None, "not json"):
        monkeypatch.setattr(
            writer, "make_client", lambda s, bad=bad: claude(GOOD, role=bad)
        )
        response = web.post("/api/tailor", json={"job_description": JD})
        assert response.status_code == 200 and response.json()["role"] is None
    assert {r["role_match"] for r in web.get("/api/dashboard").json()["resumes"]} == {
        None
    }


def test_dashboard_counts_every_paid_call_once(web, monkeypatch):
    assert web.get("/api/dashboard").json() == {"resumes": [], "calls": []}
    monkeypatch.setattr(writer, "make_client", lambda s: claude(GOOD))
    made = web.post("/api/tailor", json={"job_description": JD}).json()
    # Claude answered, so this costs money although there is no resume.
    monkeypatch.setattr(writer, "make_client", lambda s: claude(GOOD, "max_tokens"))
    assert web.post("/api/tailor", json={"job_description": JD}).status_code == 502
    data = web.get("/api/dashboard").json()
    [resume] = data["resumes"]
    assert resume["ats"] == made["ats"]["total"] and resume["role_match"] == 83
    assert sorted(c["purpose"] for c in data["calls"]) == [
        "scoring",
        "tailoring",
        "tailoring",
    ]

    # A result from before the log: its call is added, with a cost worked out from its tokens.
    path = main.settings.data_dir / "results" / made["id"] / "result.json"
    old = json.loads(path.read_text())
    for new_field in ("role", "scoring", "created"):
        del old[new_field]
    old["usage"] = {
        "input_tokens": 10_000,
        "cached_tokens": 5_000,
        "output_tokens": 2_000,
    }
    path.write_text(json.dumps(old))
    (main.settings.data_dir / "usage.jsonl").write_text('{"cut')
    for _ in range(2):
        data = web.get("/api/dashboard").json()
        [call] = data["calls"]
        assert call["estimated"] and call["cost"] == pytest.approx(0.061)
        assert call["time"] == pytest.approx(time.time(), abs=60)
        assert data["resumes"][0]["role_match"] is None
    old["usage"]["cached_tokens"] = 0  # So the prompt was saved to the cache.
    path.write_text(json.dumps(old))
    [call] = web.get("/api/dashboard").json()["calls"]
    assert call["cost"] == pytest.approx(0.09)


def test_prices():
    million = 1_000_000
    usage = Usage(
        model="claude-opus-5-6",
        input_tokens=3 * million,
        cached_tokens=million,
        written_tokens=million,
        output_tokens=million,
    )
    assert prices.cost(usage) == pytest.approx(4 + 5 + 0.20 + 20)
    usage.model = "claude-haiku-5-5-20260901"
    assert prices.cost(usage) == pytest.approx(0.10 + 0.125 + 0.01 + 0.50)
    usage.model = "claude-opus-9"
    assert prices.cost(usage) is None


PASSWORD = "correct horse é"


@pytest.fixture
def locked(web, monkeypatch):
    monkeypatch.setattr(main.settings, "app_password", PASSWORD)
    login._wrong.clear()
    web.follow_redirects = False
    return web


def test_nothing_but_the_sign_in_page_opens_without_the_password(locked):
    page = {"accept": "text/html"}
    for path in ("/", "/docs", "/api/results", "/static/app.js", "/api/dashboard"):
        assert locked.get(path).status_code == 401
        assert locked.get(path, headers=page).headers["location"] == "/login"
    assert locked.post("/api/tailor", json={}).status_code == 401
    assert locked.get("/healthz").text == "ok"
    for path in ("/static/app.css", "/static/icon.svg", "/static/login.js"):
        assert locked.get(path).status_code == 200


def test_sign_in_and_out(locked):
    assert "Password" in locked.get("/login").text
    wrong = locked.post("/login", data={"password": "<b>no"})
    assert wrong.status_code == 401 and "not right" in wrong.text
    assert "<b>no" not in wrong.text and "set-cookie" not in wrong.headers

    right = locked.post("/login", data={"password": PASSWORD})
    assert right.status_code == 303 and right.headers["location"] == "/"
    assert "httponly" in right.headers["set-cookie"].lower()
    assert locked.get("/").status_code == 200
    assert locked.get("/login").headers["location"] == "/"
    assert locked.get("/api/status").json()["sign_out"]

    assert locked.post("/logout").status_code == 204
    assert locked.get("/api/results").status_code == 401


def test_only_a_fresh_cookie_for_this_password_counts(monkeypatch):
    cookie = login.new_session(PASSWORD)
    assert login.is_signed_in(cookie, PASSWORD)
    assert not login.is_signed_in(cookie, "another password")
    expires, signature = cookie.split(".")
    for bad in ("", ".", "é.é", expires, f"{int(expires) + 9}.{signature}"):
        assert not login.is_signed_in(bad, PASSWORD)
    now = login.time.time()
    monkeypatch.setattr(login.time, "time", lambda: now + login.LASTS + 1)
    assert not login.is_signed_in(cookie, PASSWORD)


def test_guessing_the_password_is_stopped(locked):
    for _ in range(login.MAX_WRONG):
        assert locked.post("/login", data={"password": "guess"}).status_code == 401
    assert locked.post("/login", data={"password": PASSWORD}).status_code == 429


def test_recent_results_skip_those_from_an_older_version(web, monkeypatch):
    monkeypatch.setattr(writer, "make_client", lambda s: claude(GOOD))
    made = web.post("/api/tailor", json={"job_description": JD}).json()
    old = main.settings.data_dir / "results" / ("0" * 32)
    old.mkdir()
    (old / "job.txt").write_text("Old job")
    (old / "result.json").write_text('{"id": "1"}')
    [recent] = web.get("/api/results").json()
    assert (recent["id"], recent["title"]) == (made["id"], "Senior Java Engineer")
    assert recent["score"] == made["ats"]["total"]
    assert web.get(f"/api/results/{made['id']}").json() == made
    assert web.get(f"/api/results/{old.name}").status_code == 410


def test_other_websites_cannot_send_changes(web):
    headers = {"sec-fetch-site": "cross-site"}
    assert web.delete("/api/base-resumes/java", headers=headers).status_code == 403
    assert web.delete("/api/base-resumes/java").status_code == 204


@pytest.mark.parametrize("password", ["", "too short"])
def test_the_app_does_not_start_online_without_a_password(password):
    with pytest.raises(ValueError, match="APP_PASSWORD") as error:
        Settings(
            _env_file=None,
            app_host="0.0.0.0",
            app_password=password,
            anthropic_api_key="secret-key",
        )
    message = str(error.value)
    assert ("It has 9." if password else "not set") in message
    assert "secret" not in message and "too short" not in message


def test_resumes_saved_before_the_switch_follow_the_rule(web, monkeypatch, java_base):
    monkeypatch.setattr(writer, "make_client", lambda s: claude(GOOD))
    old = java_base.model_dump()
    del old["adds_job_skills"]
    old["has_job_skills"] = False
    path = main.settings.data_dir / "base_resumes" / "java.json"
    path.write_text(json.dumps(old))
    job = {"job_description": JD + " Kubernetes."}
    assert web.post("/api/tailor", json=job).json()["on_your_word"] == ["Kubernetes"]


def test_the_job_skills_rule_is_set_on_the_page(web, monkeypatch, java_base):
    def is_on(base_id):
        [base] = [b for b in web.get("/api/base-resumes").json() if b["id"] == base_id]
        return base["adds_job_skills"]

    path = "/api/base-resumes/java/job-skills"
    for on in (False, True):
        assert web.put(path, json={"on": on}).status_code == 204
        assert is_on("java") is on
    assert Store(main.settings).load_base("java") == java_base
    missing = web.put("/api/base-resumes/nobody/job-skills", json={"on": True})
    assert missing.status_code == 404

    async def read(*_):
        return java_base.resume

    monkeypatch.setattr(writer, "read_resume_pdf", read)
    monkeypatch.setattr(writer, "make_client", lambda s: None)
    for label, box in (("On", {"adds_job_skills": "true"}), ("Off", {})):
        form = {"label": label, "description": "Any job", **box}
        file = {"file": ("a.pdf", b"%PDF-1.7")}
        added = web.post("/api/base-resumes", data=form, files=file)
        assert added.status_code == 201
        assert is_on(label.lower()) is (label == "On")


def test_a_base_resume_moves_as_json(web, java_base):
    java_base.id, java_base.label, java_base.adds_job_skills = "../x", "Moved", True
    file = {"file": ("a.json", java_base.model_dump_json())}
    added = web.post("/api/base-resumes/json", files=file)
    assert added.status_code == 201 and added.json()["id"] == "moved"
    assert added.json()["adds_job_skills"]
    assert web.post("/api/base-resumes/json", files=file).status_code == 409
    bad = {"file": ("a.json", b'{"name": 1}')}
    assert web.post("/api/base-resumes/json", files=bad).status_code == 400


@pytest.mark.parametrize(
    ("name", "company", "file_name"),
    [
        ("Ada Example", "CI&T", "Ada-Example-CI&T.pdf"),
        ("ADA EXAMPLE", "Fabrikam", "Ada-Example-Fabrikam.pdf"),
        ("Zoë d'Example", "", "Zoë-d'Example.pdf"),
        ("Ada", '../a\\b: "c"\n', "Ada-..-a-b-c.pdf"),
        ("", "", "resume.pdf"),
    ],
)
def test_file_is_named_after_the_person_and_company(
    web, monkeypatch, name, company, file_name
):
    monkeypatch.setattr(writer, "make_client", lambda s: claude(GOOD))
    answer = web.post("/api/tailor", json={"job_description": JD}).json()
    assert answer["company"] == ""  # The ad never says Fabrikam.
    result = Store(main.settings).load_result(answer["id"])
    result.resume.name, result.company = name, company
    assert result.file_name == file_name
    Store(main.settings).update_result(result, b"%PDF-1.7")
    header = web.get(f"/api/results/{result.id}/resume.pdf").headers
    assert "inline" in header["content-disposition"]
    assert "Java" not in header["content-disposition"]


def test_company_is_read_from_the_job_ad(web, monkeypatch):
    monkeypatch.setattr(writer, "make_client", lambda s: claude(GOOD))
    job = {"job_description": f"Fabrikam is hiring. {JD}"}
    answer = web.post("/api/tailor", json=job).json()
    assert answer["file_name"] == "Ada-Example-Fabrikam.pdf"
    assert web.get("/api/results").json()[0]["company"] == "Fabrikam"
    pdf = web.get(f"/api/results/{answer['id']}/resume.pdf")
    assert "Ada-Example-Fabrikam.pdf" in pdf.headers["content-disposition"]
