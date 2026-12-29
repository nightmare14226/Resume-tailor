import pytest

from app import ats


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


OWN = "Senior Software Engineer"


def test_a_long_headline_stays_on_one_line(python_base):
    names = ["Python", "FastAPI", "PostgreSQL", "Java"]
    role = "Senior Machine Learning Platform Engineer"
    made = ats.make_headline(python_base.resume, [role], names, any_role=True)
    assert made == f"{OWN} | {role} | Python, FastAPI"
    assert len(made) + len(", PostgreSQL") > ats.MAX_HEADLINE


@pytest.mark.parametrize(
    ("title", "headline"),
    [
        ("Senior Backend Engineer", f"{OWN} | Senior Backend Engineer | Python"),
        (
            "Senior Software Engineer, Backend Engineer",
            f"{OWN} | Backend Engineer | Python",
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
    made = ats.make_headline(python_base.resume, [title], ["Python", "Rust"])
    assert made == headline


@pytest.mark.parametrize(
    ("title", "headline"),
    [
        ("Blockchain Developer", f"{OWN} | Blockchain Developer | Python"),
        ("Staff Blockchain Developer", f"{OWN} | Blockchain Developer | Python"),
        ("Engineering Manager", f"{OWN} | Python"),
        ("Senior Nurse", f"{OWN} | Python"),
        ("Senior Software Engineer - Payments", f"{OWN} | Python"),
    ],
)
def test_headline_names_the_role_on_the_candidates_word(python_base, title, headline):
    made = ats.make_headline(python_base.resume, [title], ["Python"], any_role=True)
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


def test_a_plain_title_gives_way_to_the_kind_of_engineer(python_base):
    titles = ["Software Engineer - Payments", "Backend Engineer"]
    made = ats.make_headline(python_base.resume, titles, ["Python"], any_role=True)
    assert made == f"{OWN} | Backend Engineer | Python"
