"""Builds the final resume, and puts back the original text wherever Claude added a claim.

Also keeps the skills and the work that match the technologies the job asks for.

Catches new numbers and new named technologies. It cannot judge meaning, such as
"contributed to" becoming "led", so a person still has to read the result.
"""

import re
from difflib import get_close_matches

from app import ats
from app.models import (
    AddedBullet,
    BaseResume,
    Correction,
    Coverage,
    Job,
    Result,
    Resume,
    SkillGroup,
    TailoredContent,
    TechNeed,
)

MAX_DROPPED = 0.1
"""The largest share of skills that tailoring may leave out."""

SENIOR_JOBS = 2
"""How many of the most recent jobs always keep the bullets that show leadership."""

_LEADS = re.compile(
    r"\b(?:led|leading|mentor\w*|architect(?:ed|ing|ural)|establish\w*)\b",
    re.IGNORECASE,
)
_SHARED = re.compile(
    r"(?:collaborat|contribut|participat|assist|support|help)\w*", re.IGNORECASE
)
"""First words that say the candidate did the work with others, or in part."""

_NUMBER = re.compile(r"\d+(?:[.,]\d+)*")
_WORD = re.compile(r"[A-Za-z][A-Za-z0-9]*(?:\.[A-Za-z0-9]+)*[+#]*")
_SENTENCE = re.compile(r"(?<=[.!?:])\s+|\n+")


def _key(word: str) -> str:
    return word.casefold().rstrip("s")


def _words(text: str) -> set[str]:
    return {_key(word) for word in _WORD.findall(text)}


def _names(text: str) -> set[str]:
    """Words that look like names: Java, C#, n8n. Skips a plain capitalized first word."""
    found = set()
    for sentence in _SENTENCE.split(text):
        for position, word in enumerate(_WORD.findall(sentence)):
            if position == 0 and word.istitle() and word.isalpha():
                continue
            if any(c.isupper() or c.isdigit() or c in "+#" for c in word):
                found.add(_key(word))
    return found


def _job_only_names(job_description: str) -> set[str]:
    """Names the job description never writes as ordinary lowercase words."""
    lowercase = {_key(w) for w in _WORD.findall(job_description) if w.islower()}
    return _names(job_description) - lowercase


def clean(
    content: TailoredContent, base: Resume, job_description: str
) -> TailoredContent:
    """Keep only what the job really says, and only proof the resume really has."""
    held = ats.as_text(base)
    tech, keywords, seen = [], [], set()
    for needs, kept in ((content.required_tech, tech), (content.keywords, keywords)):
        for need in needs:
            key = need.asked.strip().casefold()
            in_job = ats.shows(job_description, need.asked)
            if not key or key in seen or (kept is keywords and not in_job):
                continue
            seen.add(key)
            proof = need.resume if ats.mentions(held, need.resume) else ""
            kept.append(TechNeed(asked=need.asked.strip(), resume=proof.strip()))
    company = content.company.strip()
    if not ats.mentions(job_description, company):
        company = ""
    return content.model_copy(
        update={"required_tech": tech, "keywords": keywords, "company": company}
    )


def _problem(
    text: str,
    numbers_from: str,
    names_from: str,
    jd_names: set[str],
    needs: list[TechNeed],
) -> str | None:
    if extra := set(_NUMBER.findall(text)) - set(_NUMBER.findall(numbers_from)):
        return "number not in the original: " + ", ".join(sorted(extra))
    claimed = _names(text) | (_words(text) & jd_names)
    extra = claimed - _words(names_from)
    shown = {
        word
        for word in _WORD.findall(text)
        if _key(word) in extra and not ats.mentions(names_from, word)
    }
    if shown:
        return "not in the original: " + ", ".join(sorted(shown))
    borrowed = [
        phrase
        for need in needs
        for phrase in ats.options(need.asked)
        if ats.mentions(text, phrase)
        and not ats.mentions(names_from, phrase)
        and not ats.mentions(names_from, need.resume)
        and not ats.supports(names_from, phrase)
    ]
    if borrowed:
        return "only the job description says: " + ", ".join(borrowed)
    return None


def _job_text(job: Job) -> str:
    return "\n".join(
        [job.title, job.company, job.location, *job.context, *job.bullets, job.tech]
    )


def _work_text(jobs: list[Job]) -> str:
    return "\n".join("\n".join([*job.context, *job.bullets, job.tech]) for job in jobs)


def _choose_skills(
    groups: list[SkillGroup], drop: list[str], needed: list[str]
) -> list[SkillGroup]:
    """Drop at most MAX_DROPPED of the skills, and put the ones the job asks for first."""

    def rank(skill: str) -> int:
        """Position of the needed technology this skill is: 0 is most important."""
        name = _key(skill.split(" (")[0].strip())
        return next(
            (i for i, term in enumerate(needed) if _key(term.strip()) == name),
            len(needed),
        )

    total = sum(len(group.items) for group in groups)
    unwanted = {skill.strip().casefold() for skill in drop}
    droppable = [
        skill
        for group in groups
        for skill in group.items
        if skill.casefold() in unwanted
        and not any(ats.mentions(skill, term) for term in needed)
    ]
    dropped = set(droppable[: int(total * MAX_DROPPED)])
    kept = [
        SkillGroup(
            name=group.name,
            items=sorted(
                (skill for skill in group.items if skill not in dropped),
                key=rank,
            ),
        )
        for group in groups
    ]
    kept = [group for group in kept if group.items]
    return sorted(kept, key=lambda group: rank(group.items[0]))


def _keep_leadership(jobs: list[Job], chosen: list[dict[int, str]]) -> None:
    """Never lose a bullet that shows leadership, or the leadership in it."""
    for position, job in enumerate(jobs[:SENIOR_JOBS]):
        bullets = chosen[position]
        lost = {}
        for number, original in enumerate(job.bullets):
            if _LEADS.search(original) and not _LEADS.search(bullets.get(number, "")):
                if number in bullets:
                    bullets[number] = original
                else:
                    lost[number] = original
        # After the strongest bullet, so that they are read and not left at the end.
        ordered = list(bullets.items())
        chosen[position] = dict(ordered[:1] + list(lost.items()) + ordered[1:])


def _restore_proof(base: Resume, chosen: list[dict[int, str]], term: str) -> None:
    """Bring back an original bullet when a needed technology lost its only proof."""
    for job, bullets in zip(base.jobs, chosen, strict=True):
        shown = "\n".join([*job.context, *bullets.values(), job.tech])
        if ats.mentions(shown, term):
            return
    for job, bullets in zip(base.jobs, chosen, strict=True):
        for number, original in enumerate(job.bullets):
            if ats.mentions(original, term):
                bullets[number] = original
                return


def _coverage(resume: Resume, content: TailoredContent) -> list[Coverage]:
    work, everything = _work_text(resume.jobs), ats.as_text(resume)
    found = []
    for need in content.required_tech:
        if ats.mentions(work, need.resume):
            shown_in = "experience"
        elif ats.mentions(everything, need.resume):
            shown_in = "skills"
        else:
            shown_in = "missing"
        found.append(Coverage(asked=need.asked, proof=need.resume, shown_in=shown_in))
    return found


_NOT_A_SKILL = re.compile(
    r"\b(?:years?|degree|bachelor\w*|master\w*|phd|certifi\w*|licen[cs]e\w*|clearance"
    r"|visa|citizen\w*)\b",
    re.IGNORECASE,
)
OTHER_SKILLS = "Engineering practices"
MAX_ADDED_BULLETS = 6
_TEAM = re.compile(r"\b(?:led|leading|mentor\w*|managed|supervis\w*)\b", re.IGNORECASE)
MAX_OWN_RESULTS = 5
_MEASURES = "p50 p90 p95 p99 SLA SLO MTTR API CI CD PR KB MB GB TB RPS QPS"
"""Words for a result that are not technologies."""
_HIDDEN_LINK = re.compile(r"://(?:[\w-]+\.)?github\.(?:com|io)\b", re.IGNORECASE)
"""Links that the resume does not show."""


def _asked_for(skill: str, job_description: str) -> bool:
    """The job names the skill, perhaps misspelled: "Fine Tunning" for "Fine Tuning"."""
    if ats.mentions(job_description, skill):
        return True
    known = set(re.findall(r"[\w+#.]+", job_description.casefold()))
    # Short names are too alike to guess: Preact is not a misspelled React.
    long_words = [word for word in known if len(word) > 5]
    return all(
        word in known or get_close_matches(word, long_words, 1, 0.9)
        for word in re.findall(r"[\w+#.]+", skill.casefold())
    )


def add_on_your_word(
    resume: Resume, content: TailoredContent, base: BaseResume, job_description: str
) -> tuple[list[str], list[AddedBullet], list[Correction], list[Coverage]]:
    """Add the skills and the experience that the job asks for and the candidate says they have.

    The candidate never said in which job, so the page lists every addition for them to check.
    """
    refused = {skill.casefold() for skill in base.not_my_skills}
    added: list[str] = []
    for new in content.add_skills if base.adds_job_skills else []:
        skill = new.skill.strip()
        if (
            not skill
            or len(skill.split()) > 4
            or skill.casefold() in refused
            or _NOT_A_SKILL.search(skill)
            or not _asked_for(skill, job_description)
            or ats.mentions(ats.as_text(resume), skill)
        ):
            continue
        # A group may have a new name by now, so find it by the skills it holds.
        old = next((g.items for g in base.resume.skills if g.name == new.group), [])
        group = next(
            (g for g in resume.skills if any(i.split(" (")[0] in old for i in g.items)),
            next((g for g in resume.skills if g.name == OTHER_SKILLS), None),
        )
        if group is None:
            group = SkillGroup(name=OTHER_SKILLS, items=[])
            resume.skills.append(group)
        group.items.append(skill)
        added.append(skill)
    for need in content.required_tech:
        if not need.resume:
            need.resume = next((s for s in added if ats.shows(s, need.asked)), "")
    bullets, corrections = [], []
    if base.adds_job_skills:
        bullets, corrections = _add_bullets(resume, content, base, job_description)
    _fill_technologies(resume, content, base, bullets)
    if base.adds_job_skills:
        bullets += _own_results(resume, content, base, job_description)
    return added, bullets, corrections, _coverage(resume, content)


def _add_bullets(
    resume: Resume, content: TailoredContent, base: BaseResume, job_description: str
) -> tuple[list[AddedBullet], list[Correction]]:
    """Put the drafted bullets in the recent jobs. They may name only what the job ad or the
    resume names, and no number, team role, degree or certificate."""
    known = f"{ats.as_text(resume)}\n{job_description}"
    if ats.mentions(known, "AWS"):
        known += "\nAmazon"
    asked = [need.asked for need in content.required_tech + content.keywords]
    numbers = "\n".join(asked + [i for group in resume.skills for i in group.items])
    kept: list[AddedBullet] = []
    corrections = []
    for bullet in content.add_bullets:
        text = bullet.text.strip()
        recent = min(SENIOR_JOBS, len(resume.jobs))
        position = bullet.job - 1 if 1 <= bullet.job <= recent else 0
        if not text or not resume.jobs or len(kept) == MAX_ADDED_BULLETS:
            continue
        job = resume.jobs[position]
        reason = _problem(text, numbers, known, set(), [])
        if refused := [s for s in base.not_my_skills if ats.mentions(text, s)]:
            reason = "you removed this skill before: " + ", ".join(refused)
        elif _TEAM.search(text) or _NOT_A_SKILL.search(text):
            reason = "a drafted bullet cannot claim a team role, years or a certificate"
        if reason:
            corrections.append(
                Correction(where=job.company, reason=reason, rejected_text=text)
            )
            continue
        # After the job's own three strongest bullets.
        job.bullets.insert(3 + sum(b.job == position + 1 for b in kept), text)
        result = _suggestion(bullet.result, known, base)
        kept.append(AddedBullet(job=position + 1, text=text, result=result))
    return kept, corrections


def _suggestion(result: str, known: str, base: BaseResume) -> str:
    """A result for the candidate to approve, or empty when it is no use to them.

    Only they know if its numbers are true, so it stays off the resume until they say so.
    """
    result = result.strip(" ,.")
    if (
        "__" in result
        or not _NUMBER.search(re.sub(r"\bp\d\d\b", "", result))  # p95 is a name.
        or _problem(result, result, f"{known}\n{_MEASURES}", set(), [])
        or _TEAM.search(result)
        or any(ats.mentions(result, skill) for skill in base.not_my_skills)
    ):
        return ""
    return result


def _own_results(
    resume: Resume, content: TailoredContent, base: BaseResume, job_description: str
) -> list[AddedBullet]:
    """Suggest results for the candidate's own bullets that state none."""
    known = f"{ats.as_text(resume)}\n{job_description}"
    sources = [
        (position, text)
        for position, job in enumerate(base.resume.jobs)
        for text in job.bullets
    ]
    tailored = {bullet.source: bullet.text.strip() for bullet in content.bullets}
    found: dict[int, AddedBullet] = {}
    for new in content.add_results:
        if not 0 <= new.source < len(sources) or len(found) == MAX_OWN_RESULTS:
            continue
        position, own = sources[new.source]
        shown = resume.jobs[position].bullets
        text = next((t for t in (tailored.get(new.source), own) if t in shown), "")
        result = _suggestion(new.result, known, base)
        if text and result and not _NUMBER.search(own):
            found[new.source] = AddedBullet(
                job=position + 1, text=text, result=result, own=own
            )
    return list(found.values())


def _fill_technologies(
    resume: Resume,
    content: TailoredContent,
    base: BaseResume,
    bullets: list[AddedBullet],
) -> None:
    """Give each job its technologies line, so that the experience shows the skills list too."""
    skills = [
        item.split(" (")[0]
        for group in resume.skills
        if group.name != OTHER_SKILLS  # "On-call" is not a technology.
        for item in group.items
    ]

    def add(job: Job, names: list[str]) -> None:
        new = [name for name in names if not ats.mentions(job.tech, name)]
        job.tech = ", ".join([*filter(None, [job.tech.strip().rstrip(".")]), *new])

    for position, job in enumerate(resume.jobs):
        if not job.tech:
            held = _job_text(base.resume.jobs[position])
            add(job, [skill for skill in skills if ats.mentions(held, skill)])
        drafted = "\n".join(b.text for b in bullets if b.job == position + 1)
        add(job, [skill for skill in skills if ats.mentions(drafted, skill)])
    if not base.adds_job_skills or not resume.jobs:
        return
    places = {
        skill.split(" (")[0].strip().casefold(): place.job - 1
        for place in content.skill_jobs
        if 1 <= place.job <= len(resume.jobs)
        for skill in place.skills
    }
    for skill in skills:
        if not ats.mentions(_work_text(resume.jobs), skill):
            add(resume.jobs[places.get(skill.casefold(), 0)], [skill])


def take_back(result: Result, skill: str) -> None:
    """Remove a skill that was added on the candidate's word, and score the resume again."""
    for group in result.resume.skills:
        group.items = [item for item in group.items if item != skill]
    result.resume.skills = [group for group in result.resume.skills if group.items]
    for job in result.resume.jobs:
        job.tech = ", ".join(item for item in job.tech.split(", ") if item != skill)
    for bullet in list(result.added_bullets):
        if ats.mentions(f"{bullet.text}\n{bullet.result}", skill):
            _remove_bullet(result, bullet)
    result.on_your_word.remove(skill)
    for entry in result.coverage:
        if entry.proof == skill:
            entry.proof, entry.shown_in = "", "missing"
    _score_again(result)


def take_back_bullet(result: Result, bullet: AddedBullet) -> None:
    """Remove a drafted bullet, or the suggested result of the candidate's own bullet."""
    _remove_bullet(result, bullet)
    _score_again(result)


def complete_bullet(result: Result, bullet: AddedBullet, text: str) -> AddedBullet:
    """Put the text that the candidate approved on the resume."""
    bullets = result.resume.jobs[bullet.job - 1].bullets
    bullets[bullets.index(bullet.text)] = text
    done = AddedBullet(
        job=bullet.job,
        text=text,
        saved=True,
        own=bullet.own,
        before=bullet.text if bullet.own else "",
    )
    result.added_bullets[result.added_bullets.index(bullet)] = done
    _score_again(result)
    return done


def _in_base(bullet: AddedBullet) -> str:
    """The bullet as the base resume has it: without the wording made for this one job."""
    if not bullet.own:
        return bullet.text
    if not bullet.saved:
        return bullet.own
    start = bullet.before.rstrip(". ")
    if not bullet.text.startswith(start):
        return bullet.text  # The candidate rewrote it.
    return bullet.own.rstrip(". ") + bullet.text.removeprefix(start)


def update_base(
    base: BaseResume, result: Result, old: AddedBullet, new: AddedBullet | None
) -> None:
    """Save an approved bullet in the base resume, or undo that when there is no new one."""
    done = result.resume.jobs[old.job - 1]
    for job in base.resume.jobs:
        if (job.title, job.company, job.years) == (
            done.title,
            done.company,
            done.years,
        ):
            now = _in_base(old)
            if old.own:
                text = _in_base(new) if new else old.own
                job.bullets = [text if b == now else b for b in job.bullets]
                return
            job.bullets = [b for b in job.bullets if b != now]
            if new:
                job.bullets.append(new.text)
            return


def _remove_bullet(result: Result, bullet: AddedBullet) -> None:
    bullets = result.resume.jobs[bullet.job - 1].bullets
    if not bullet.own:
        bullets.remove(bullet.text)
    elif bullet.saved:
        bullets[bullets.index(bullet.text)] = bullet.before
    result.added_bullets.remove(bullet)


def _score_again(result: Result) -> None:
    result.ats = ats.score(
        result.resume, result.job_title, result.required_tech, result.keywords
    )


def build_resume(
    base: Resume,
    content: TailoredContent,
    job_description: str,
    any_role: bool = False,
) -> tuple[Resume, list[Correction], list[Coverage]]:
    corrections: list[Correction] = []
    jd_names = _job_only_names(job_description)
    everything = ats.with_same_meaning(ats.as_text(base))

    needs = content.required_tech + content.keywords

    summary = content.summary.strip()
    if not summary:
        summary = base.summary
    elif reason := _problem(summary, everything, everything, jd_names, needs):
        corrections.append(
            Correction(where="Summary", reason=reason, rejected_text=summary)
        )
        summary = base.summary

    total = sum(len(job.bullets) for job in base.jobs)
    tailored: dict[int, str] = {}
    for bullet in content.bullets:
        if 0 <= bullet.source < total and bullet.source not in tailored:
            tailored[bullet.source] = bullet.text.strip()
        else:
            corrections.append(
                Correction(
                    where="Experience",
                    reason="no matching original bullet",
                    rejected_text=bullet.text,
                )
            )

    first = 0
    chosen: list[dict[int, str]] = []
    for job in base.jobs:
        source_text = ats.with_same_meaning(_job_text(job))
        bullets: dict[int, str] = {}
        for source, rewritten in tailored.items():
            number = source - first
            if not 0 <= number < len(job.bullets):
                continue  # It belongs to another job.
            original = job.bullets[number]
            text = rewritten or original
            reason = _problem(text, original, source_text, jd_names, needs)
            if _SHARED.match(original) and not _SHARED.match(text):
                reason = reason or "claims more than the original: it was shared work"
            if lost := set(_NUMBER.findall(original)) - set(_NUMBER.findall(text)):
                reason = reason or f"leaves out a result: {', '.join(sorted(lost))}"
            if reason:
                corrections.append(
                    Correction(where=job.company, reason=reason, rejected_text=text)
                )
                text = original
            bullets[number] = text
        first += len(job.bullets)
        chosen.append(bullets or dict(enumerate(job.bullets)))

    _keep_leadership(base.jobs, chosen)

    needed = [need.resume for need in content.required_tech if need.resume.strip()]
    # Tailoring must never lose a word that the job asks for and the resume already had.
    held = [
        phrase
        for need in needs
        for phrase in ats.options(need.asked)
        if not ats.mentions(summary, phrase)
    ]
    for term in needed + held:
        _restore_proof(base, chosen, term)
    jobs = [
        job.model_copy(update={"bullets": list(bullets.values())})
        for job, bullets in zip(base.jobs, chosen, strict=True)
    ]
    skills = _choose_skills(base.skills, content.drop_skills, needed)
    resume = base.model_copy(
        update={
            "summary": summary,
            "skills": skills,
            "jobs": jobs,
            "links": [link for link in base.links if not _HIDDEN_LINK.search(link)],
        }
    )
    resume.headline = ats.make_headline(
        resume, content.job_title, content.required_tech, any_role
    )
    resume.skills = ats.label_skills(resume, job_description)
    return resume, corrections, _coverage(resume, content)
