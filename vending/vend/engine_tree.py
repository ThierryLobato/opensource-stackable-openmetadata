"""Which engine fits a product: the questions, and what each engine is good and bad at.

The one place this is written down. The command line asks these questions, `vend validate`
compares a product's recorded answers with its engine, and the README is generated from it.
The tree advises; the team that owns the product decides.
"""

from dataclasses import dataclass

from vend.product import Engine


@dataclass(frozen=True)
class Question:
    key: str
    text: str
    # Where a yes leads, and why; `otherwise` says what a no means for that engine.
    engine: Engine
    because: str
    otherwise: str
    polars: bool = False


@dataclass(frozen=True)
class Profile:
    title: str
    summary: str
    strengths: tuple[str, ...]
    limits: tuple[str, ...]


@dataclass(frozen=True)
class Advice:
    engine: Engine
    polars: bool
    because: str
    # The questions that were needed, in order, with their answers.
    path: tuple[tuple[Question, bool], ...]

    @property
    def answers(self) -> dict[str, bool]:
        return {question.key: answer for question, answer in self.path}


# In order: the first yes decides. The first is a rule of the platform, the others preferences.
QUESTIONS = (
    Question(
        "other_domain",
        "Does the product read gold tables of another domain?",
        Engine.TRINO,
        "only Trino reads another domain's data through the policy engine, masked and filtered",
        "it reads no other domain, so nothing has to be masked on the way in",
    ),
    Question(
        "postgres",
        "Must the tables be in Postgres, or do the team's tools speak Postgres?",
        Engine.POSTGRES,
        "the tables are then where the team and its tools already work",
        "nothing asks for the tables to be in Postgres",
    ),
    Question(
        "spark",
        "Is there Spark logic to reuse, or does the product need Spark SQL?",
        Engine.SPARK,
        "existing Spark logic runs as it is",
        "there is no Spark logic to reuse",
    ),
    Question(
        "large",
        "Is the data too large for one machine, or does it join many products?",
        Engine.TRINO,
        "Trino is built for large queries and joins over many products",
        "the data fits on one machine",
    ),
    Question(
        "dataframe",
        "Is the logic easier in DataFrame code than in SQL?",
        Engine.DUCKDB,
        "dbt-duckdb runs Polars models next to SQL models",
        "the logic reads well in SQL",
        polars=True,
    ),
)
DEFAULT = Engine.DUCKDB
DEFAULT_BECAUSE = "no question asked for more than the fastest and simplest engine"

PROFILES = {
    Engine.DUCKDB: Profile(
        "DuckDB",
        "fastest start, no cluster",
        (
            "Fastest start: runs inside the task, no cluster to wait for.",
            "Polars models (`--polars`) for logic that is easier in DataFrame code.",
            "Writes Iceberg to the lake, so every other engine reads its tables.",
        ),
        (
            "The data has to fit on one machine.",
            "Every run rebuilds the table: drop, then create. Readers can briefly miss it, and "
            "a build that fails after the drop leaves no table until the next run that "
            "succeeds. No incremental models.",
            "A Polars model loads its inputs into memory, and its columns are checked only in "
            "the contract test.",
        ),
    ),
    Engine.TRINO: Profile(
        "Trino",
        "large joins, masked reads across domains",
        (
            "Large queries and joins over many products.",
            "The engine consumers query with: what the product builds is what they run.",
            "The only engine that reads another domain's gold masked and filtered.",
        ),
        (
            "No Python models.",
            "Shares the one Trino node with the contract tests.",
            "A new source field arrives in bronze only after `sources.yml` names it.",
        ),
    ),
    Engine.SPARK: Profile(
        "Spark",
        "Spark SQL, existing Spark logic",
        (
            "Spark SQL, and Spark logic a team already has runs as it is.",
            "Writes Iceberg to the lake, so every other engine reads its tables.",
        ),
        (
            "Runs as a local session inside the Airflow worker: slow to start and no cluster "
            "behind it.",
        ),
    ),
    Engine.POSTGRES: Profile(
        "Postgres",
        "known by every team, tools connect directly",
        (
            "Known by most teams, and their tools speak it.",
            "A role of its own per domain: the database itself keeps domains apart.",
            "Loading takes the domain from the role that logged in, not from an argument.",
        ),
        (
            "Not in the lake: the tables are in the database `warehouse`.",
            "Reads only its own landing data; other products read it through Trino.",
            "Shares a server with the platform's own databases here.",
        ),
    ),
}

KEYS = tuple(question.key for question in QUESTIONS)


def advise(answers: dict[str, bool]) -> Advice:
    """Walk the tree. A question that has no answer counts as a no."""
    path: list[tuple[Question, bool]] = []
    for question in QUESTIONS:
        answer = answers.get(question.key, False)
        path.append((question, answer))
        if answer:
            return Advice(question.engine, question.polars, question.because, tuple(path))
    return Advice(DEFAULT, False, DEFAULT_BECAUSE, tuple(path))


def next_question(answers: dict[str, bool]) -> Question | None:
    """The first question the advice still depends on, or none when it is settled."""
    for question in QUESTIONS:
        if question.key not in answers:
            return question
        if answers[question.key]:
            return None
    return None


def not_chosen(advice: Advice) -> dict[Engine, str]:
    """For every other engine, why these answers did not lead to it."""
    said = advice.answers
    reasons: dict[Engine, str] = {}
    for engine in Engine:
        if engine is advice.engine:
            continue
        mine = [q for q in QUESTIONS if q.engine is engine and not q.polars]
        answered = [question.otherwise for question in mine if question.key in said]
        if not mine:
            reasons[engine] = "the choice when no question asks for another engine"
        elif answered:
            reasons[engine] = "; ".join(answered)
        else:
            reasons[engine] = "not asked: an earlier answer decided"
    return reasons


def explain(advice: Advice) -> str:
    """The advice as text for the command line."""
    profile = PROFILES[advice.engine]
    name = profile.title + (" with a Polars model" if advice.polars else "")
    lines = [f"advice: {name} ({advice.because})", "", "how the answers led there:"]
    lines += [
        f"  {'yes' if answer else 'no ':3}  {question.text}" for question, answer in advice.path
    ]
    lines += ["", f"what {profile.title} is good at:"]
    lines += [f"  + {strength}" for strength in profile.strengths]
    lines += ["its limits here:"]
    lines += [f"  - {limit}" for limit in profile.limits]
    lines += ["", "why not another engine:"]
    lines += [f"  {PROFILES[e].title}: {why}" for e, why in not_chosen(advice).items()]
    option = f"--engine {advice.engine.value}" + (" --polars" if advice.polars else "")
    lines += ["", f"the choice stays yours: any engine can be given with --engine ({option})"]
    return "\n".join(lines)


def compare() -> str:
    """Every engine with what it is good at and where it stops."""
    lines: list[str] = []
    for engine, profile in PROFILES.items():
        lines += [f"{profile.title} (engine: {engine.value})"]
        lines += [f"  + {strength}" for strength in profile.strengths]
        lines += [f"  - {limit}" for limit in profile.limits]
        lines += [""]
    return "\n".join(lines).rstrip()


def _wrapped(text: str, width: int = 28) -> str:
    lines, line = [], ""
    for word in text.split():
        if line and len(line) + len(word) + 1 > width:
            lines.append(line)
            line = word
        else:
            line = f"{line} {word}".strip()
    return "<br/>".join([*lines, line])


def mermaid() -> str:
    lines = ["flowchart TD"]
    for number, question in enumerate(QUESTIONS, start=1):
        profile = PROFILES[question.engine]
        title = profile.title + (" with Polars" if question.polars else "")
        leaf = f"{title}<br/>{_wrapped(question.because)}"
        lines.append(f'    q{number}{{"{_wrapped(question.text)}"}} -- yes --> e{number}["{leaf}"]')
        last = number == len(QUESTIONS)
        target = "e0" if last else f"q{number + 1}"
        lines.append(f"    q{number} -- no --> {target}")
    default = PROFILES[DEFAULT]
    lines.append(f'    e0["{default.title}<br/>{_wrapped(default.summary)}"]')
    return "\n".join(lines)


def markdown() -> str:
    """The section of the README that is generated from this file."""
    rows = ["| Engine | Good at | Limits here |", "|---|---|---|"]
    for engine, profile in PROFILES.items():
        good = " ".join(profile.strengths)
        limits = " ".join(profile.limits)
        rows.append(f"| `{engine.value}` | {good} | {limits} |")
    questions = [
        f"{number}. {question.text} Yes: **{PROFILES[question.engine].title}"
        f"{' with a Polars model' if question.polars else ''}**, because {question.because}."
        for number, question in enumerate(QUESTIONS, start=1)
    ]
    return "\n".join(
        [
            "```mermaid",
            mermaid(),
            "```",
            "",
            "The first question answered with yes decides:",
            "",
            *questions,
            "",
            f"No to all of them: **{PROFILES[DEFAULT].title}**, because {DEFAULT_BECAUSE}.",
            "",
            *rows,
        ]
    )
