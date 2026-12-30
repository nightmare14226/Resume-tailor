import pytest

from app import ats
from app.checks import (
    _asked_for,
    add_on_your_word,
    build_resume,
    clean,
    in_resume_language,
    with_same_jobs,
)
from app.models import (
    DraftBullet,
    SkillCategory,
    SkillGroup,
    TailoredBullet,
    TailoredContent,
    TechNeed,
)

JD = "We need Java, Spring Boot and Kubernetes. You will build scalable services and own delivery."


def content(bullets, summary="", needs=(), drop=(), keywords=(), categories=()):
    return TailoredContent(
        job_title="",
        role_name="",
        main_tech=[],
        skill_categories=[SkillCategory(name=n, groups=g) for n, g in categories],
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
    assert [group.name for group in resume.skills] == ["Other", "Languages"]
    assert resume.skills[1].items[0] == "Java"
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


def test_skill_groups_are_joined_into_a_few_categories(python_base):
    base = python_base.resume.model_copy(deep=True)
    base.skills = [
        SkillGroup(name=f"Group {n}", items=[f"Tool{n}{i}" for i in range(n)])
        for n in range(1, 11)
    ]
    chosen = [("Cloud", ["Group 9", "Group 2", "Made up"]), ("Empty", ["No group"])]
    resume, _, _ = build_resume(base, content([], categories=chosen), JD)
    names = [group.name for group in resume.skills]
    assert len(names) == 7 and names[0] == "Cloud"
    assert len(resume.skills[0].items) == 11
    everything = sorted(item for group in resume.skills for item in group.items)
    assert everything == sorted(item for group in base.skills for item in group.items)


def test_the_summary_has_no_results(python_base):
    text = (
        "Software engineer with 8 years of backend work. Cut p95 latency from 850ms to 340ms. "
        "Works in Python and PostgreSQL."
    )
    resume, corrections, _ = build_resume(python_base.resume, content([], text), JD)
    assert corrections == []
    assert resume.summary == (
        "Software engineer with 8 years of backend work. Works in Python and PostgreSQL."
    )


GOOD_LINES = [
    "Software engineer with 8 years of backend work.",
    "Experienced in Python and PostgreSQL.",
    "Brings a careful approach to design.",
]
INVENTED = "Runs services on Kubernetes."


def test_only_the_invented_sentence_leaves_the_summary(python_base):
    text = " ".join([*GOOD_LINES[:2], INVENTED, GOOD_LINES[2]])
    resume, corrections, _ = build_resume(python_base.resume, content([], text), JD)
    assert resume.summary == " ".join(GOOD_LINES)
    assert [c.rejected_text for c in corrections] == [INVENTED]


@pytest.mark.parametrize(
    "lines", [[*GOOD_LINES[:2], INVENTED], [INVENTED, *GOOD_LINES]]
)
def test_a_summary_that_is_too_short_or_has_no_start_is_not_used(python_base, lines):
    answer = content([], " ".join(lines))
    resume, _, _ = build_resume(python_base.resume, answer, JD)
    assert resume.summary == python_base.resume.summary


def _finish(base, answer):
    """The resume after the last step, with nothing added on the candidate's word."""
    base.adds_job_skills = False
    resume, _, _ = build_resume(base.resume, answer, JD)
    add_on_your_word(resume, answer, base, JD)
    return resume


def test_recent_jobs_have_a_fixed_number_of_bullets(python_base):
    first, second = python_base.resume.jobs
    first.bullets = [f"Built service {name}." for name in "ABCDEFGHIJ"]
    first.bullets[8] = "Led the design of service I."
    first.bullets[9] = "Moved service J to Kafka."
    second.bullets = [f"Ran task {name}." for name in "ABCDEFGHIJKL"]
    # Everything was chosen for the first job, and too little for the second.
    answer = content(
        [*((n, "") for n in range(10)), (12, "Ran task C well.")], needs=["Kafka"]
    )
    resume = _finish(python_base, answer)
    kept = resume.jobs[0].bullets
    assert len(kept) == 7 and {first.bullets[8], first.bullets[9]} <= set(kept)
    assert first.bullets[0] in kept and first.bullets[7] not in kept
    assert len(resume.jobs[1].bullets) == 9
    assert resume.jobs[1].bullets[0] == "Ran task C well."
    assert "Ran task C." not in resume.jobs[1].bullets


def test_each_job_shows_its_main_technologies_only(python_base):
    first, second = python_base.resume.jobs
    names = [f"Tool{n}" for n in range(20)]
    first.tech = ", ".join(names) + "."
    first.bullets = ["Built services with Tool18."]
    python_base.resume.skills[1].items += ["Tool19", "internal tools"]
    second.bullets.append("Wrote Python scripts.")
    resume = _finish(python_base, content([], needs=["Tool19"]))
    shown = resume.jobs[0].tech.split(", ")
    assert shown == [*names[:13], "Tool18", "Tool19"]
    assert resume.jobs[1].tech == "Python"  # From its bullets, and no practices.


def _tailored(base, answer, job):
    job = in_resume_language(answer, job)
    answer = clean(answer, base.resume, job)
    resume, _, _ = build_resume(base.resume, answer, job, base.adds_job_skills)
    added, *_ = add_on_your_word(resume, answer, base, job)
    return resume, added, answer


def _skills(resume):
    return [item for group in resume.skills for item in group.items]


def test_every_technology_of_the_job_reaches_the_skills(python_base):
    answer = content([], categories=[("Backend", ["Languages"]), ("Data", ["Tools"])])
    answer.required_tech = [
        TechNeed(asked="Postgres", resume="PostgreSQL", category="Data"),
        TechNeed(asked="RAG", resume="RAG", category="Backend"),
        TechNeed(asked="Kafka", resume="", category="Data"),
        TechNeed(asked="Rust", resume="", category="Data"),  # Not in the ad.
    ]
    answer.keywords = [
        TechNeed(asked="unit testing", resume="", category="Data"),
        TechNeed(asked="mentor", resume=""),
    ]
    job = "Postgres, RAG, Kafka and unit testing. You mentor others."
    resume, added, _ = _tailored(python_base, answer, job)
    assert "PostgreSQL (Postgres)" in _skills(resume)
    assert "RAG" in resume.skills[0].items
    assert {"Kafka", "Unit Testing"} <= set(resume.skills[1].items)
    assert added == [
        "Kafka",
        "Unit Testing",
    ]  # RAG and Postgres are the candidate's own.
    assert not {"Rust", "Mentor"} & set(_skills(resume))


def test_nothing_unproven_is_added_without_the_candidates_word(python_base):
    python_base.adds_job_skills = False
    python_base.not_my_skills = ["RAG"]
    answer = content([])
    answer.required_tech = [
        TechNeed(asked=name, resume="", category="Tools") for name in ("Kafka", "RAG")
    ]
    resume, added, _ = _tailored(python_base, answer, "Kafka and RAG.")
    assert added == [] and _skills(resume) == _skills(python_base.resume)


def test_an_ad_in_another_language_is_compared_in_the_resumes_own(python_base):
    answer = content([])
    answer.job_title = "Senior Software Engineer"
    answer.required_tech = [
        TechNeed(asked="messaging", resume="", category="Tools", ad_words="mensageria"),
        TechNeed(asked="Rust", resume="", category="Tools", ad_words="ferrugem"),
    ]
    answer.keywords = [
        TechNeed(asked="internal tools", resume="", ad_words="ferramentas internas")
    ]
    job = "Engenheiro de Software Sênior: mensageria e ferramentas internas."
    resume, added, answer = _tailored(python_base, answer, job)
    assert added == ["Messaging"]  # The ad does not say "ferrugem".
    assert [need.asked for need in answer.keywords] == ["internal tools"]
    score = ats.score(
        resume, answer.job_title, answer.required_tech[:1], answer.keywords
    )
    assert score.total == 100


def test_the_version_that_the_job_asks_for_is_not_an_invented_number(java_base):
    answer = content([], needs=["Java"])
    answer.add_bullets = [
        DraftBullet(job=1, text=f"Built services in Java {v}.", result="")
        for v in (17, 21)
    ]
    resume, _, _ = _tailored(java_base, answer, "You know Java 17+ and Spring Boot.")
    assert "Built services in Java 17." in resume.jobs[0].bullets
    assert "Built services in Java 21." not in resume.jobs[0].bullets


def _with_old_job(base, bullets):
    old = base.resume.jobs[1].model_copy(
        update={"id": 3, "company": "Fabrikam", "bullets": bullets}
    )
    base.resume.jobs.append(old)


def test_older_jobs_have_five_bullets(python_base):
    own = [f"Built internal tool {letter} for the team." for letter in "ABCDEFG"]
    _with_old_job(python_base, own)
    for kept in (range(7), range(2)):  # Claude keeps too many, and too few.
        answer = content([(3 + number, "") for number in kept])
        resume, _, _ = _tailored(python_base, answer, JD)
        assert len(resume.jobs[2].bullets) == 5
        assert set(resume.jobs[2].bullets) <= set(own)


def test_an_older_job_borrows_from_the_other_resume(python_base, java_base):
    _with_old_job(java_base, ["Built reports."])
    _with_old_job(python_base, ["Built reports.", "Wrote tests.", "Used Django."])
    full = with_same_jobs(java_base, [java_base, python_base])
    # This resume does not name Django, and the recent jobs stay as they are.
    assert full.resume.jobs[2].bullets == ["Built reports.", "Wrote tests."]
    assert full.resume.jobs[:2] == java_base.resume.jobs[:2]
    assert java_base.resume.jobs[2].bullets == ["Built reports."]


def test_an_older_job_is_not_filled_with_the_same_work_twice(python_base):
    own = [
        "Defined integrity constraints and indexes in PostgreSQL for customer records.",
        "Contributed to PostgreSQL indexes and integrity constraints for customers.",
        "Refactored duplicated logic in shared interface components.",
        *(f"Wrote {what}." for what in ("release notes", "deploy scripts", "reports")),
    ]
    _with_old_job(python_base, own)
    resume, _, _ = _tailored(python_base, content([(3, "")]), JD)
    assert len(resume.jobs[2].bullets) == 5 and own[1] not in resume.jobs[2].bullets
