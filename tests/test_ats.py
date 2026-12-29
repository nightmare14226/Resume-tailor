import pytest

from app import ats
from app.models import SkillGroup, TechNeed


@pytest.mark.parametrize(
    ("text", "term", "found"),
    [
        ("Built JavaScript apps", "Java", False),
        ("Java-based services", "Java", True),
        ("Tuned PostgreSQL", "Postgres", False),
        ("A REST API", "REST APIs", True),
        ("full stack work", "Full-Stack", True),
        ("fullstack work", "full stack", True),
        ("C# and C++", "C", False),
        ("Runs on AWS.", "AWS", True),
        ("anything", "", False),
    ],
)
def test_whole_word_search(text, term, found):
    assert ats.mentions(text, term) is found


def test_one_of_several_is_enough():
    assert ats.options("Java, Kotlin, or C#") == ["Java", "Kotlin", "C#"]
    assert ats.options("CI/CD") == ["CI/CD"]
    assert ats.shows("Wrote C# services", "Java, Kotlin or C#")


def test_labels_use_the_jobs_word_only_when_a_skill_proves_it(python_base):
    resume = python_base.resume.model_copy(deep=True)
    resume.skills = [
        SkillGroup(name="Languages", items=["Java"]),
        SkillGroup(name="Data", items=["PostgreSQL"]),
        SkillGroup(name="Cloud", items=["AWS", "Docker", "Terraform"]),
        SkillGroup(name="AI tools", items=["Cursor", "Claude Code"]),
    ]
    job = (
        "JVM services, Postgres, DevOps, mobile apps, K8s and AI-assisted development."
    )
    groups = ats.label_skills(resume, job)
    assert [(g.name, g.items) for g in groups] == [
        ("Languages", ["Java (JVM)"]),
        ("Data", ["PostgreSQL (Postgres)"]),
        ("Cloud (DevOps)", ["AWS", "Docker", "Terraform"]),
        ("AI-assisted development", ["Cursor", "Claude Code"]),
    ]
    assert ats.label_skills(resume, "A plain job.") == resume.skills


def test_rest_is_labelled_once(python_base):
    resume = python_base.resume.model_copy(deep=True)
    resume.skills = [SkillGroup(name="APIs", items=["REST APIs"])]
    groups = ats.label_skills(resume, "RESTful microservices and RESTful APIs")
    assert groups[0].items == ["REST APIs (RESTful APIs)"]


def test_spring_boot_and_coding_agents_prove_the_jobs_wider_words(python_base):
    resume = python_base.resume.model_copy(deep=True)
    resume.skills = [
        SkillGroup(name="Java", items=["Spring Boot"]),
        SkillGroup(name="AI tools", items=["Cursor", "Claude Code"]),
    ]
    groups = ats.label_skills(resume, "Spring Framework, AI-powered development tools")
    assert [(g.name, g.items) for g in groups] == [
        ("Java", ["Spring Boot (Spring Framework)"]),
        ("AI-powered development tools", ["Cursor", "Claude Code"]),
    ]


OWN = "Senior Software Engineer"


def test_a_long_headline_stays_on_one_line(python_base):
    names = ["Python", "FastAPI", "PostgreSQL", "Java"]
    needs = [TechNeed(asked=name, resume=name) for name in names]
    made = ats.make_headline(
        python_base.resume, "Senior Machine Learning Engineer", needs, any_role=True
    )
    assert (
        made
        == f"{OWN} | Senior Machine Learning Engineer | Python, FastAPI, PostgreSQL"
    )


@pytest.mark.parametrize(
    ("title", "headline"),
    [
        ("Senior Backend Engineer", f"{OWN} | Senior Backend Engineer | Python"),
        (
            "Senior Software Engineer, Backend Engineer",
            "Senior Software Engineer, Backend Engineer | Python",
        ),
        ("Software Engineer", f"{OWN} | Python"),
        ("Principal Backend Engineer", f"{OWN} | Backend Engineer | Python"),
        ("Staff Software Engineer", "Senior Software Engineer | Python"),
        (
            "Sr Backend Engineer - Payments (Remote)",
            f"{OWN} | Senior Backend Engineer | Python",
        ),
        (
            "Senior Backend Engineer, Payments",
            f"{OWN} | Senior Backend Engineer | Python",
        ),
        (
            "Senior Backend Engineer, Software Engineer",
            f"{OWN} | Senior Backend Engineer, Software Engineer | Python",
        ),
        ("Senior Nurse", "Senior Software Engineer | Python"),
        ("", "Senior Software Engineer | Python"),
    ],
)
def test_headline_never_claims_a_title_the_history_does_not_support(
    python_base, title, headline
):
    needs = [
        TechNeed(asked="Python", resume="Python"),
        TechNeed(asked="Rust", resume=""),
    ]
    assert ats.make_headline(python_base.resume, title, needs) == headline


@pytest.mark.parametrize(
    ("title", "headline"),
    [
        ("Blockchain Developer", f"{OWN} | Blockchain Developer | Python"),
        ("Staff Blockchain Developer", f"{OWN} | Blockchain Developer | Python"),
        ("Engineering Manager", f"{OWN} | Python"),
        ("Senior Nurse", f"{OWN} | Python"),
    ],
)
def test_headline_names_the_role_on_the_candidates_word(python_base, title, headline):
    needs = [TechNeed(asked="Python", resume="Python")]
    made = ats.make_headline(python_base.resume, title, needs, any_role=True)
    assert made == headline


def test_table_words_and_other_word_forms_count_as_proof():
    text = ats.with_same_meaning(
        "Built REST APIs on AWS. Integrated systems with APIs."
    )
    assert ats.mentions(text, "RESTful") and ats.mentions(text, "Amazon Web Services")
    assert not ats.mentions(text, "DevOps")
    assert ats.supports(text, "API integration")
    assert ats.supports("Cached repeated lookups.", "caching")
    assert not ats.supports("Kept customer records.", "customer-facing")
