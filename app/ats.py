"""Keyword matching for applicant tracking systems (ATS), which search for literal words.

Nothing here calls a model. The two tables hold only facts that are true of any resume: Java runs
on the JVM, and Terraform is a DevOps tool. A label is added only when the job asks for that word
and the resume has the skill behind it.
"""

import re

from app.models import AtsScore, Resume, SkillGroup, TechNeed

# The job's word -> skills that are the same thing. Shown as "PostgreSQL (Postgres)".
SAME_AS = {
    "Postgres": ["PostgreSQL"],
    "JVM": ["Java", "Kotlin", "Scala"],
    "Spring Framework": ["Spring Boot"],
    "K8s": ["Kubernetes"],
    "Golang": ["Go"],
    "GCP": ["Google Cloud", "Google Cloud Platform"],
    "Amazon Web Services": ["AWS"],
    "RESTful APIs": ["REST APIs", "REST API", "REST"],
    "RESTful": ["REST APIs", "REST API", "REST"],
    "ReactJS": ["React"],
    "React.js": ["React"],
    "NodeJS": ["Node.js"],
    "VueJS": ["Vue.js"],
    "NextJS": ["Next.js"],
    "MongoDB": ["Mongo"],
    "OAuth2": ["OAuth 2.0"],
    "continuous integration": ["CI/CD"],
    "retrieval-augmented generation": ["RAG"],
    "large language models": ["LLM Integration", "LLMs"],
    "infrastructure as code": ["Terraform", "Pulumi", "CloudFormation"],
}

# The job's word -> skills that are examples of it. Added to the name of their skill group.
EXAMPLES_OF = {
    "DevOps": [
        "Terraform",
        "Docker",
        "Kubernetes",
        "Jenkins",
        "GitHub Actions",
        "CI/CD",
    ],
    "CI/CD": ["GitHub Actions", "Jenkins", "GitLab CI", "CircleCI"],
    "containers": ["Docker", "Kubernetes"],
    "cloud infrastructure": ["AWS", "Google Cloud", "Azure"],
    "mobile apps": ["Android SDK", "React Native", "Flutter", "Swift"],
    "mobile development": ["Android SDK", "React Native", "Flutter", "Swift"],
    "AI-assisted development tools": [
        "Claude Code",
        "Cursor",
        "GitHub Copilot",
        "OpenAI Codex",
    ],
    "AI-assisted development": [
        "Claude Code",
        "Cursor",
        "GitHub Copilot",
        "OpenAI Codex",
    ],
    "AI-powered development tools": [
        "Claude Code",
        "Cursor",
        "GitHub Copilot",
        "OpenAI Codex",
    ],
    "AI coding tools": ["Claude Code", "Cursor", "GitHub Copilot", "OpenAI Codex"],
    "agentic IDEs": ["Claude Code", "Cursor"],
    "relational databases": ["PostgreSQL", "MySQL", "SQL Server", "Oracle"],
    "NoSQL": ["MongoDB", "DynamoDB", "Cassandra"],
    "vector databases": ["pgvector", "Qdrant", "Pinecone", "Weaviate"],
    "generative AI": [
        "OpenAI",
        "Claude",
        "Anthropic Claude",
        "Gemini",
        "Google Gemini",
    ],
    "LLMs": ["OpenAI", "Claude", "Anthropic Claude", "Gemini", "Google Gemini"],
    "automated testing": ["pytest", "Jest", "Playwright", "Cypress", "JUnit"],
}
# Words that a skill proves but that would look odd as a label.
IMPLIED_BY = {
    "UI": ["React", "Vue.js", "Angular", "Android SDK"],
    "API": ["REST"],
    "async processing": ["asynchronous processing"],
    "LLM": ["OpenAI", "Claude", "Gemini", "LangChain", "LangGraph"],
}
MAX_LABELS = 2
"""Labels added to one skill group, so that its name stays readable."""

_LEVELS = {
    "senior",
    "sr",
    "staff",
    "principal",
    "lead",
    "head",
    "manager",
    "director",
    "chief",
    "architect",
    "vp",
}
_SMALL_WORDS = {"a", "an", "and", "at", "for", "in", "of", "the", "to"}


def _plain(text: str) -> str:
    """Fold "full-stack", "full stack" and "fullstack" together, and the same for the two ends."""
    return re.sub(
        r"\b(full|back|front)[\s-]?(stack|end)\b", r"\1\2", text, flags=re.IGNORECASE
    )


def mentions(text: str, term: str) -> bool:
    """Whole-word search. Ignores case, a plural "s", and hyphens against spaces."""
    words = re.split(r"[\s-]+", _plain(term).strip().removesuffix("s"))
    if not any(words):
        return False
    pattern = r"[\s-]+".join(re.escape(word) for word in words)
    found = re.search(rf"(?<![\w]){pattern}s?(?![\w+#])", _plain(text), re.IGNORECASE)
    return bool(found)


def options(asked: str) -> list[str]:
    """ "Java, Kotlin or C#" -> the three names, "models (LLMs)" -> both. "CI/CD" stays whole."""
    parts = re.split(
        r",\s*(?:and/or |or |and )?|\s+(?:and/or|or)\s+|[()]", asked.strip()
    )
    return [part.strip() for part in parts if part.strip()]


def with_same_meaning(text: str) -> str:
    """The text plus every word from the tables that its skills already prove."""
    words = [
        word
        for table in (SAME_AS, EXAMPLES_OF, IMPLIED_BY)
        for word, skills in table.items()
        if any(mentions(text, skill) for skill in skills)
    ]
    return "\n".join([text, *words])


def supports(text: str, phrase: str) -> bool:
    """The text has each word of the phrase in some form: "integrated APIs", "API integration"."""
    known = {word[:4] for word in re.findall(r"[a-z0-9+#]+", _plain(text).lower())}
    words = re.findall(r"[a-z0-9+#]+", _plain(phrase).lower().removesuffix("s"))
    return bool(words) and all(
        word[:4] in known or f"{word}s" in known for word in words
    )


def shows(text: str, asked: str) -> bool:
    return any(mentions(text, option) for option in options(asked))


def as_text(resume: Resume) -> str:
    """Everything on the finished page that a search can find."""
    lines = [resume.headline, resume.location, resume.summary]
    lines += [f"{group.name}: {', '.join(group.items)}" for group in resume.skills]
    for job in resume.jobs:
        lines += [
            job.title,
            job.company,
            job.location,
            *job.context,
            *job.bullets,
            job.tech,
        ]
    lines += [f"{e.school} {e.degree}" for e in resume.education]
    lines += [c.name for c in resume.certifications]
    return "\n".join(lines + resume.languages)


def label_skills(resume: Resume, job_description: str) -> list[SkillGroup]:
    """Put the job's own word next to the skill that proves it."""
    groups = [group.model_copy(deep=True) for group in resume.skills]
    text = as_text(resume)

    def wanted(word: str) -> bool:
        return mentions(job_description, word) and not mentions(text, word)

    for word, skills in SAME_AS.items():
        known = {skill.casefold() for skill in skills}
        for group in groups:
            for number, item in enumerate(group.items):
                if wanted(word) and item.casefold() in known:
                    group.items[number] = f"{item} ({word})"
                    text += f"\n{word}"

    labels: dict[int, list[str]] = {}
    for word, skills in EXAMPLES_OF.items():
        known = {skill.casefold() for skill in skills}
        counts = [
            sum(item.split(" (")[0].casefold() in known for item in group.items)
            for group in groups
        ]
        if wanted(word) and max(counts, default=0) > 0:
            best = counts.index(max(counts))
            if len(labels.setdefault(best, [])) < MAX_LABELS:
                labels[best].append(word)
                text += f"\n{word}"
    for number, words in labels.items():
        group = groups[number]
        examples = {skill.casefold() for skill in EXAMPLES_OF[words[0]]}
        if all(item.split(" (")[0].casefold() in examples for item in group.items):
            group.name = words[0][0].upper() + words[0][1:]  # The label says it all.
        else:
            group.name += f" ({', '.join(words)})"
    return groups


def _title_parts(title: str) -> tuple[str, str]:
    """ "Sr Engineer, AI Engineer - Payments (Remote)" -> "Senior Engineer, AI Engineer", and
    "Senior Engineer". What follows a comma stays only when it is a role, not a team."""
    full = re.sub(r"\bSr\.?(?=\s)", "Senior", title.strip())
    full = re.split(r"\s+[-–|]\s+|\s*\(", full)[0].strip()
    core, _, rest = full.partition(",")
    is_role = re.search(
        r"engineer\b|developer|architect|scientist", rest, re.IGNORECASE
    )
    return full if is_role else core, core


def title_is_supported(title: str, resume: Resume) -> bool:
    """The job's title may head the resume only if the candidate's own history backs each word."""
    held = " ".join(
        [resume.headline.split("|")[0], *(job.title for job in resume.jobs)]
    )
    everything = as_text(resume)
    words = [
        w for w in re.findall(r"[A-Za-z+#.]+", title) if w.lower() not in _SMALL_WORDS
    ]
    return bool(words) and all(
        mentions(held if word.lower().strip(".") in _LEVELS else everything, word)
        for word in words
    )


MAX_HEADLINE = 90
"""Characters that fit on one line of the PDF."""
_ROLE = re.compile(
    r"\b(?:engineer|developer|architect|scientist|programmer)$", re.IGNORECASE
)


def usable_title(title: str, resume: Resume, any_role: bool = False) -> str:
    """The job's title, or its first part, if the resume supports it. Otherwise empty.

    With any_role, the candidate says they have done the work that their jobs ask for, so an
    engineering role counts too. A level they never held, such as "Staff", is still left out.
    """
    full, core = _title_parts(title)
    if found := next((t for t in (full, core) if title_is_supported(t, resume)), ""):
        return found
    held = " ".join([resume.headline.split("|")[0], *(j.title for j in resume.jobs)])
    role = " ".join(
        word
        for word in core.split()
        if word.lower().strip(".") not in _LEVELS or mentions(held, word)
    )
    if _ROLE.search(role) and (any_role or title_is_supported(role, resume)):
        return role
    return ""


def make_headline(
    resume: Resume, title: str, needs: list[TechNeed], any_role: bool = False
) -> str:
    """The candidate's own title, the job's title, then the skills it asks for that the resume
    has, most important first: "Senior Software Engineer | Backend Engineer | Python, AWS"."""
    own = resume.headline.split("|")[0].strip()
    role = usable_title(title, resume, any_role)
    if mentions(own, role):
        role = ""
    elif mentions(role, own):
        own = ""
    title = " | ".join(filter(None, [own, role]))
    skills = {
        item.split(" (")[0].casefold(): item.split(" (")[0]
        for group in resume.skills
        for item in group.items
    }
    top = [
        skills[key]
        for need in needs
        if (key := need.resume.strip().casefold()) in skills
    ]
    top = list(dict.fromkeys(top))[:5]
    while len(top) > 1 and len(f"{title} | {', '.join(top)}") > MAX_HEADLINE:
        top.pop()
    return f"{title} | {', '.join(top)}" if top else resume.headline


def score(
    resume: Resume, title: str, tech: list[TechNeed], keywords: list[TechNeed]
) -> AtsScore:
    """An estimate from 0 to 100. Real systems differ, and none publishes its formula."""
    text = as_text(resume)
    found = [need.asked for need in tech + keywords if shows(text, need.asked)]
    points = sum(
        (2 if need in tech else 1) * shows(text, need.asked) for need in tech + keywords
    )
    possible = 2 * len(tech) + len(keywords)
    match = points / possible if possible else 0.0
    has_title = mentions(resume.headline, _title_parts(title)[1])
    parts = [
        resume.email or resume.phone,
        resume.summary,
        resume.skills,
        resume.jobs,
        resume.education,
    ]
    complete = sum(bool(part) for part in parts) / len(parts)
    return AtsScore(
        total=round(100 * (0.7 * match + 0.15 * has_title + 0.15 * complete)),
        keyword_match=round(100 * match),
        title_match=has_title,
        found=found,
        missing=[need.asked for need in tech + keywords if need.asked not in found],
    )
