import pytest

from app.checks import _asked_for, build_resume, clean
from app.models import (
    SkillGroup,
    TailoredBullet,
    TailoredContent,
    TechNeed,
)

JD = "We need Java, Spring Boot and Kubernetes. You will build scalable services and own delivery."


def content(bullets, summary="", needs=(), drop=(), keywords=()):
    return TailoredContent(
        job_title="",
        company="",
        keywords=[TechNeed(asked=a, resume=r) for a, r in keywords],
        required_tech=[TechNeed(asked=term or "Kotlin", resume=term) for term in needs],
        drop_skills=list(drop),
        add_skills=[],
        skill_jobs=[],
        add_bullets=[],
        add_results=[],
        summary=summary,
        bullets=[TailoredBullet(source=s, text=t) for s, t in bullets],
        gaps=[],
    )


def test_honest_rewording_and_reordering_is_kept(python_base):
    good = [
        (1, "Delivered scalable RAG pipelines in Python."),
        (0, "Cut p95 latency from 850ms to 340ms using FastAPI and PostgreSQL."),
    ]
    resume, corrections, _ = build_resume(python_base.resume, content(good), JD)
    assert corrections == []
    assert resume.jobs[0].bullets == [text for _, text in good]


@pytest.mark.parametrize(
    "text",
    [
        "Built RAG pipelines in Java.",  # only in the skills list, not in this job
        "Java services built for RAG pipelines.",  # first word of the sentence
        "Built RAG pipelines in Python on kubernetes.",  # lowercase name taken from the job description
        "Built RAG pipelines in Python for 40 clients.",  # new number
        "Built RAG pipelines in Python, saving 850ms.",  # number moved from another bullet
        "Built RAG pipelines in C#.",
    ],
)
def test_invented_claim_goes_back_to_the_original(python_base, text):
    resume, corrections, _ = build_resume(python_base.resume, content([(1, text)]), JD)
    assert resume.jobs[0].bullets == ["Built RAG pipelines in Python."]
    assert len(corrections) == 1


def test_a_rewrite_cannot_lose_a_result(python_base):
    base = python_base.resume.model_copy(deep=True)
    base.jobs[0].bullets[1] = "Built RAG pipelines in Python, serving 12 teams."
    vague = content([(1, "Delivered RAG pipelines in Python for teams.")])
    resume, corrections, _ = build_resume(base, vague, JD)
    assert resume.jobs[0].bullets == base.jobs[0].bullets[1:2]
    assert corrections[0].reason == "leaves out a result: 12"


def test_java_is_not_accepted_as_javascript(python_base):
    base = python_base.resume.model_copy(deep=True)
    base.jobs[0].bullets[1] = "Built interfaces in JavaScript."
    resume, _, _ = build_resume(base, content([(1, "Built interfaces in Java.")]), JD)
    assert resume.jobs[0].bullets == ["Built interfaces in JavaScript."]


def test_invented_summary_goes_back_to_the_original(python_base):
    made_up = content([], summary="Engineer with 12 years of Kubernetes.")
    resume, corrections, _ = build_resume(python_base.resume, made_up, JD)
    assert resume.summary == python_base.resume.summary
    assert [c.where for c in corrections] == ["Summary"]


def test_empty_text_keeps_the_original_bullet(python_base):
    resume, corrections, _ = build_resume(python_base.resume, content([(1, "")]), JD)
    assert resume.jobs[0].bullets == ["Built RAG pipelines in Python."]
    assert corrections == []


def test_at_least_90_percent_of_skills_stay_and_needed_ones_come_first(python_base):
    base = python_base.resume.model_copy(deep=True)
    base.skills = [
        SkillGroup(name="Other", items=[f"Tool{n}" for n in range(15)]),
        SkillGroup(
            name="Languages",
            items=["Python", "Bash", "JavaScript", "Java Flight Recorder", "Java"],
        ),
    ]
    drop = ["Java", "Bash", "Made up", *(f"Tool{n}" for n in range(15))]
    resume, _, _ = build_resume(base, content([], needs=["Java"], drop=drop), JD)
    assert [group.name for group in resume.skills] == ["Languages", "Other"]
    assert resume.skills[0].items[0] == "Java"
    assert sum(len(group.items) for group in resume.skills) == 18


def test_dropped_proof_of_a_needed_technology_comes_back(python_base):
    base = python_base.resume.model_copy(deep=True)
    base.jobs[0].tech = ""
    needs = ["PostgreSQL", "Java", ""]
    left_out = content([(1, "")], needs=needs)
    resume, _, coverage = build_resume(base, left_out, JD)
    assert resume.jobs[0].bullets == [base.jobs[0].bullets[1], base.jobs[0].bullets[0]]
    assert [c.shown_in for c in coverage] == ["experience", "skills", "missing"]

    reworded = content([(0, "Reduced p95 latency from 850ms to 340ms.")], needs=needs)
    resume, _, _ = build_resume(base, reworded, JD)
    assert resume.jobs[0].bullets == [base.jobs[0].bullets[0]]


def test_jobs_dates_and_contact_details_come_from_the_base_resume(python_base):
    bad = content(
        [
            (9, "Ran a team."),
            (1, "Built RAG pipelines."),
            (1, "Built RAG pipelines again."),
        ]
    )
    resume, corrections, _ = build_resume(python_base.resume, bad, JD)
    assert [(j.company, j.title, j.years) for j in resume.jobs] == [
        (j.company, j.title, j.years) for j in python_base.resume.jobs
    ]
    assert resume.jobs[0].bullets == ["Built RAG pipelines."]
    assert (
        resume.jobs[1].bullets == python_base.resume.jobs[1].bullets
    )  # Claude left this job out
    assert resume.email == python_base.resume.email
    assert len(corrections) == 2


def test_job_ad_wording_needs_proof_in_the_same_job(python_base):
    keywords = [("customer-facing", ""), ("mentoring", "finance team")]
    for text in (
        "Built customer-facing RAG pipelines in Python.",
        "Built RAG pipelines, mentoring others.",
    ):
        resume, corrections, _ = build_resume(
            python_base.resume, content([(1, text)], keywords=keywords), JD
        )
        assert resume.jobs[0].bullets == ["Built RAG pipelines in Python."]
        assert "only the job description says" in corrections[0].reason


def test_clean_drops_false_keywords_and_false_proof(python_base):
    raw = content(
        [],
        needs=["Python"],
        keywords=[
            ("scalable", "Contoso"),
            ("own delivery", "led a team"),
            ("remote", "Python"),
        ],
    )
    cleaned = clean(raw, python_base.resume, JD)
    assert [(k.asked, k.resume) for k in cleaned.keywords] == [
        ("scalable", "Contoso"),
        ("own delivery", ""),
    ]


def test_a_keyword_the_resume_had_is_never_lost(python_base):
    lost = content(
        [(0, "Cut p95 latency from 850ms to 340ms.")],
        keywords=[("pipelines", "RAG pipelines"), ("indexes", "indexes")],
    )
    resume, _, _ = build_resume(python_base.resume, lost, JD)
    assert resume.jobs[0].bullets == python_base.resume.jobs[0].bullets


def test_short_form_of_a_technology_is_accepted(python_base):
    base = python_base.resume.model_copy(deep=True)
    base.jobs[0].bullets[1] = "Built forms in Vue.js."
    resume, corrections, _ = build_resume(
        base, content([(1, "Designed forms in Vue.")]), "Vue and Java"
    )
    assert corrections == [] and resume.jobs[0].bullets == ["Designed forms in Vue."]


def test_leadership_stays_in_the_two_most_recent_jobs_only(python_base):
    base = python_base.resume.model_copy(deep=True)
    led = "Led code reviews for the payments team."
    base.jobs[0].bullets.append(led)
    base.jobs.append(base.jobs[1].model_copy(update={"id": 3}, deep=True))
    base.jobs[2].bullets = ["Built forms.", "Mentored an intern."]
    chosen = content([(1, ""), (0, ""), (4, "")])
    resume, _, _ = build_resume(base, chosen, JD)
    original = base.jobs[0].bullets
    assert resume.jobs[0].bullets == [original[1], led, original[0]]
    assert resume.jobs[2].bullets == ["Built forms."]

    weaker = content([(2, "Completed code reviews for the payments team.")])
    resume, _, _ = build_resume(base, weaker, JD)
    assert resume.jobs[0].bullets == [led]


def test_shared_work_does_not_become_the_candidates_own(python_base):
    base = python_base.resume.model_copy(deep=True)
    base.jobs[0].bullets[1] = "Collaborated with analysts to define standards."
    claimed = content([(1, "Defined standards with analysts.")])
    resume, corrections, _ = build_resume(base, claimed, JD)
    assert resume.jobs[0].bullets == [base.jobs[0].bullets[1]]
    assert "shared work" in corrections[0].reason

    honest = "Collaborated with analysts to set standards."
    resume, corrections, _ = build_resume(base, content([(1, honest)]), JD)
    assert resume.jobs[0].bullets == [honest] and corrections == []


def test_a_bullet_number_finds_its_job_in_any_order(python_base):
    rewritten = "Built internal reporting tools for the finance team."
    answer = content([(2, rewritten), (1, "Built RAG pipelines.")])
    resume, corrections, _ = build_resume(python_base.resume, answer, JD)
    assert [job.bullets for job in resume.jobs] == [
        ["Built RAG pipelines."],
        [rewritten],
    ]
    assert corrections == []


def test_a_misspelled_word_in_the_job_ad_still_counts():
    job = "LLMs, RAG, Fine Tunning, React and PostgreSQL"
    assert _asked_for("Fine Tuning", job) and _asked_for("RAG", job)
    for other in ("Preact", "MySQL", "Fine Grained Access", "Kubernetes"):
        assert not _asked_for(other, job)
