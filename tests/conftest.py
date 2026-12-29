import pytest

from app.config import Settings
from app.models import BaseResume, Certification, Education, Job, Resume, SkillGroup


def person(skills, bullets, tech) -> Resume:
    """A made-up candidate."""
    return Resume(
        name="Ada Example",
        headline="Senior Software Engineer",
        email="ada@example.com",
        phone="+1 555 0100",
        location="Lisbon, Portugal",
        links=["https://example.com/ada", "javascript:alert(1)"],
        summary="Software engineer with 8 years of backend work.",
        skills=[
            SkillGroup(name="Languages", items=skills[:1]),
            SkillGroup(name="Tools", items=skills[1:]),
        ],
        jobs=[
            Job(
                id=1,
                title="Senior Engineer",
                company="Northwind",
                location="Remote",
                years="Jan 2022 - Present",
                context=["Project: Payments"],
                bullets=bullets,
                tech=tech,
            ),
            Job(
                id=2,
                title="Engineer",
                company="Contoso",
                location="Porto",
                years="2018 - 2021",
                context=[],
                bullets=["Built internal tools for the finance team."],
                tech="",
            ),
        ],
        education=[
            Education(
                school="Example University",
                degree="B.Sc. Computer Science",
                years="2014 - 2018",
            )
        ],
        certifications=[
            Certification(name="Example Cert", url="https://example.com/cert"),
            Certification(name="Unsafe Cert", url="javascript:alert(2)"),
        ],
        languages=["English"],
    )


@pytest.fixture
def python_base() -> BaseResume:
    return BaseResume(
        id="python-ai",
        label="Python and AI",
        description="Python and LLM jobs.",
        resume=person(
            ["Python", "FastAPI", "PostgreSQL", "Java"],
            [
                "Reduced p95 latency from 850ms to 340ms with FastAPI and PostgreSQL indexes.",
                "Built RAG pipelines in Python.",
            ],
            "Python, FastAPI, PostgreSQL",
        ),
    )


@pytest.fixture
def java_base() -> BaseResume:
    return BaseResume(
        id="java",
        label="Java",
        description="Java and Spring Boot jobs.",
        resume=person(
            ["Java", "Spring Boot", "Kafka"],
            ["Built payment services in Java and Spring Boot."],
            "Java, Spring Boot, Kafka",
        ),
    )


@pytest.fixture
def settings(tmp_path) -> Settings:
    return Settings(
        _env_file=None,
        anthropic_api_key="test",
        typesafe_api_key="test",
        database_url="",
        data_dir=tmp_path,
    )
