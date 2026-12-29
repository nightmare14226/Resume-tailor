import re

from pydantic import BaseModel, computed_field


class Job(BaseModel):
    id: int
    title: str
    company: str
    location: str
    years: str
    context: list[str]
    bullets: list[str]
    tech: str


class Education(BaseModel):
    school: str
    degree: str
    years: str


class Certification(BaseModel):
    name: str
    url: str
    """Where an employer can verify it, or empty."""


class SkillGroup(BaseModel):
    name: str
    items: list[str]


class Resume(BaseModel):
    name: str
    headline: str
    email: str
    phone: str
    location: str
    links: list[str]
    summary: str
    skills: list[SkillGroup]
    jobs: list[Job]
    education: list[Education]
    certifications: list[Certification]
    languages: list[str]


class BaseResume(BaseModel):
    id: str
    label: str
    """Short name, such as "Python and AI"."""
    description: str
    """Which jobs this resume is for. Jev reads this to choose."""
    adds_job_skills: bool = True
    """The candidate says they have the skills a job asks for, even those not listed here.

    Files from before this could be set on the page hold `has_job_skills: false`, which nobody
    chose. That old name is ignored, so those resumes follow the rule too.
    """
    not_my_skills: list[str] = []
    """Skills the candidate removed from a result. They are never added again."""
    resume: Resume


class Selection(BaseModel):
    base_resume_id: str
    method: str
    """"jev", "manual", or "only_one"."""
    confidence: float | None = None
    probabilities: dict[str, float] = {}
    uncertain: bool = False


# What Claude returns. It has no field for employers, titles, dates or contact
# details, so those can only come from the base resume.
class TailoredBullet(BaseModel):
    source: int
    """The bullet's number, counted across the whole resume, so it also tells the job."""
    text: str
    """Empty means: keep the original bullet. This saves output tokens."""


class TechNeed(BaseModel):
    asked: str
    resume: str


class AddedSkill(BaseModel):
    skill: str
    group: str


class TailoredContent(BaseModel):
    job_title: str
    company: str
    required_tech: list[TechNeed]
    keywords: list[TechNeed]
    drop_skills: list[str]
    add_skills: list[AddedSkill]
    summary: str
    bullets: list[TailoredBullet]
    gaps: list[str]


class Correction(BaseModel):
    where: str
    reason: str
    rejected_text: str


class Coverage(BaseModel):
    """Where the finished resume shows a technology the job asks for."""

    asked: str
    proof: str
    shown_in: str
    """"experience", "skills" or "missing"."""


class AtsScore(BaseModel):
    total: int
    keyword_match: int
    title_match: bool
    found: list[str]
    missing: list[str]


class RoleRating(BaseModel):
    """What the scoring model returns, each from 0 to 100."""

    work: int
    level: int
    requirements: int
    reason: str


class RoleMatch(RoleRating):
    total: int


class Usage(BaseModel):
    """One Claude call."""

    model: str = ""
    input_tokens: int
    """Everything Claude read, cached or not."""
    cached_tokens: int
    """Part of the input: read from the cache, at a lower price."""
    written_tokens: int = 0
    """Part of the input: saved to the cache, at a higher price."""
    output_tokens: int
    cost: float | None = None
    """Dollars, or None when the price is not known."""
    estimated: bool = False
    """An older version of the app made this call and did not save its cost."""


class UsageEntry(Usage):
    """A line of the usage log."""

    time: float
    purpose: str
    """"tailoring", "scoring" or "reading a resume"."""


class ScoreEntry(BaseModel):
    time: float
    keyword_match: int
    role_match: int | None
    ats: int


class Dashboard(BaseModel):
    """One entry per resume and per Claude call. The page groups them by its own days."""

    resumes: list[ScoreEntry]
    calls: list[UsageEntry]


class ResultSummary(BaseModel):
    id: str
    title: str
    company: str
    base_resume_id: str
    score: int
    created: float
    """Seconds since 1970."""


class Result(BaseModel):
    id: str
    selection: Selection
    resume: Resume
    gaps: list[str]
    corrections: list[Correction]
    coverage: list[Coverage]
    ats_before: AtsScore
    """The base resume as it was, against the same job."""
    ats: AtsScore
    skills_kept: float
    """Share of the base resume's skills that the result keeps, from 0 to 1."""
    on_your_word: list[str] = []
    """Skills added because the candidate says they have them. The base resume lacks them."""
    job_title: str = ""
    company: str = ""
    """The employer, or empty when the job ad does not name it."""
    required_tech: list[TechNeed] = []
    keywords: list[TechNeed] = []
    usage: Usage
    """The tailoring call."""
    role: RoleMatch | None = None
    """Missing when the scoring model did not answer."""
    scoring: Usage | None = None
    created: float = 0
    """Seconds since 1970, or 0 for a result from an older version of the app."""
    pages: int

    @computed_field
    @property
    def file_name(self) -> str:
        """The candidate and the company, and nothing about the job or its technologies."""
        name = self.resume.name
        if name.isupper():
            name = name.title()
        words = re.sub(r'[\\/:*?"<>|\x00-\x1f]', " ", f"{name} {self.company}").split()
        return ("-".join(words)[:120].strip("-.") or "resume") + ".pdf"
