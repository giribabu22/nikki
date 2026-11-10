"""Who the user is: an optional data/profile.json (role, experience,
projects, skills, interview goals) that Nikki reads so she knows the person
she lives with -- not just their name.

Two consumers:
  * nikki/ai/llm.py puts a short "who they are" block into every AI reply's
    context, so "how's the migration going" and "did the interview go okay"
    land on real ground instead of a stranger's.
  * nikki/companion/interview.py (Interview Buddy) pitches questions at the
    user's actual level and stack, and asks about *their* projects in the
    behavioral/HR rounds ("you led ALMS -- walk me through the approval
    flow") rather than generic textbook prompts.

Entirely optional: no file means an empty Profile and nothing changes. The
file lives in data/ (gitignored) because it IS personal -- a CV, basically.
Copy profile.example.json there to start. Loaded once and cached; reload()
re-reads it (the setup dialog / tests use that).
"""
from __future__ import annotations

from dataclasses import dataclass, field

from nikki.core.config import DATA_DIR
from nikki.core.save import load_json

PROFILE_FILE = DATA_DIR / "profile.json"

# Spoken/typed experience levels Interview Buddy understands; the profile's
# "default_level" is validated against this so a typo in the JSON can't
# push a nonsense level into a prompt.
_LEVELS = ("beginner", "intermediate", "senior", "lead")


@dataclass
class Project:
    name: str
    summary: str = ""
    role: str = ""
    stack: list[str] = field(default_factory=list)


@dataclass
class Experience:
    title: str
    company: str = ""
    period: str = ""
    highlights: list[str] = field(default_factory=list)


@dataclass
class Profile:
    name: str = ""
    full_name: str = ""
    title: str = ""
    years_experience: float | None = None
    location: str = ""
    summary: str = ""
    skills: dict[str, list[str]] = field(default_factory=dict)
    experience: list[Experience] = field(default_factory=list)
    projects: list[Project] = field(default_factory=list)
    achievements: list[str] = field(default_factory=list)
    # Interview Buddy preferences: the level questions default to when none
    # is spoken, the roles being interviewed for, topics to lean on.
    default_level: str = ""
    target_roles: list[str] = field(default_factory=list)
    focus_topics: list[str] = field(default_factory=list)

    def is_set(self) -> bool:
        return bool(self.name or self.title or self.summary or self.projects or self.experience)

    @property
    def current_role(self) -> Experience | None:
        return self.experience[0] if self.experience else None

    def all_skills(self) -> list[str]:
        seen: list[str] = []
        for group in self.skills.values():
            for skill in group:
                if skill not in seen:
                    seen.append(skill)
        return seen

    def project_names(self) -> list[str]:
        return [p.name for p in self.projects if p.name]

    # -- rendering ----------------------------------------------------------

    def context_lines(self, max_projects: int = 4) -> list[str]:
        """Short facts for the AI reply context (llm.py): what to know about
        this person to talk to them like someone who's known them a while.
        Kept to a handful of lines -- the context block is spoken-reply
        sized, not a CV."""
        if not self.is_set():
            return []
        lines: list[str] = []
        who = self.title or ""
        if self.years_experience:
            years = int(self.years_experience) if float(self.years_experience).is_integer() else self.years_experience
            who = f"{who}, about {years} years' experience" if who else f"about {years} years' experience"
        role = self.current_role
        if role:
            at = f"{role.title} at {role.company}" if role.company else role.title
            if role.period:
                at += f" ({role.period})"
            who = f"{who}; currently {at}" if who else f"currently {at}"
        if who:
            lines.append(f"their work: {who}")
        if self.location:
            lines.append(f"based in {self.location}")
        if self.summary:
            lines.append(f"in their words: {self.summary}")
        if self.projects:
            projs = "; ".join(
                f"{p.name} ({p.summary})" if p.summary else p.name for p in self.projects[:max_projects]
            )
            lines.append(f"projects they've built: {projs}")
        skills = self.all_skills()
        if skills:
            lines.append(f"main skills: {', '.join(skills[:18])}")
        if self.achievements:
            lines.append(f"proud of: {'; '.join(self.achievements[:3])}")
        if self.target_roles:
            lines.append(f"interviewing for: {', '.join(self.target_roles)}")
        return lines

    def interview_brief(self) -> str:
        """The candidate as an interviewer would read them off a CV before
        the call -- fuller than context_lines(), because the interviewer
        prompts need the project detail to ask good follow-ups."""
        if not self.is_set():
            return ""
        parts: list[str] = []
        head = self.full_name or self.name
        if self.title:
            head = f"{head} -- {self.title}" if head else self.title
        if self.years_experience:
            head += f" ({self.years_experience:g} years' experience)"
        if head:
            parts.append(head)
        if self.summary:
            parts.append(self.summary)
        if self.experience:
            parts.append("Experience:")
            for role in self.experience:
                line = f"- {role.title}"
                if role.company:
                    line += f", {role.company}"
                if role.period:
                    line += f" ({role.period})"
                if role.highlights:
                    line += ": " + " ".join(role.highlights[:3])
                parts.append(line)
        if self.projects:
            parts.append("Projects:")
            for p in self.projects:
                line = f"- {p.name}"
                if p.stack:
                    line += f" [{', '.join(p.stack)}]"
                if p.role:
                    line += f" -- {p.role}"
                if p.summary:
                    line += f": {p.summary}"
                parts.append(line)
        skills = self.all_skills()
        if skills:
            parts.append("Skills: " + ", ".join(skills))
        if self.target_roles:
            parts.append("Interviewing for: " + ", ".join(self.target_roles))
        return "\n".join(parts)


def _as_list(value) -> list:
    if value is None:
        return []
    if isinstance(value, str):
        return [value]
    return [v for v in value if isinstance(v, str)] if isinstance(value, list) else []


def _parse(data: dict) -> Profile:
    skills_raw = data.get("skills") or {}
    skills: dict[str, list[str]] = {}
    if isinstance(skills_raw, dict):
        skills = {str(k): _as_list(v) for k, v in skills_raw.items()}
    elif isinstance(skills_raw, list):
        skills = {"skills": _as_list(skills_raw)}

    experience = [
        Experience(
            title=str(e.get("title") or ""),
            company=str(e.get("company") or ""),
            period=str(e.get("period") or ""),
            highlights=_as_list(e.get("highlights")),
        )
        for e in (data.get("experience") or [])
        if isinstance(e, dict) and e.get("title")
    ]
    projects = [
        Project(
            name=str(p.get("name") or ""),
            summary=str(p.get("summary") or ""),
            role=str(p.get("role") or ""),
            stack=_as_list(p.get("stack")),
        )
        for p in (data.get("projects") or [])
        if isinstance(p, dict) and p.get("name")
    ]
    interview = data.get("interview") or {}
    if not isinstance(interview, dict):
        interview = {}
    level = str(interview.get("default_level") or "").strip().lower()
    if level not in _LEVELS:
        level = ""
    years = data.get("years_experience")
    try:
        years = float(years) if years is not None else None
    except (TypeError, ValueError):
        years = None

    return Profile(
        name=str(data.get("name") or ""),
        full_name=str(data.get("full_name") or ""),
        title=str(data.get("title") or ""),
        years_experience=years,
        location=str(data.get("location") or ""),
        summary=str(data.get("summary") or ""),
        skills=skills,
        experience=experience,
        projects=projects,
        achievements=_as_list(data.get("achievements")),
        default_level=level,
        target_roles=_as_list(interview.get("target_roles")),
        focus_topics=[t.lower() for t in _as_list(interview.get("focus_topics"))],
    )


_cached: Profile | None = None


def load(path=None) -> Profile:
    """The profile, read once from data/profile.json (or `path`) and cached.
    A missing or malformed file is an empty Profile -- never an error."""
    global _cached
    if path is None and _cached is not None:
        return _cached
    data = load_json(path or PROFILE_FILE, {})
    profile = _parse(data) if isinstance(data, dict) else Profile()
    if path is None:
        _cached = profile
    return profile


def reload() -> Profile:
    """Drop the cache and re-read -- after the file was edited."""
    global _cached
    _cached = None
    return load()
