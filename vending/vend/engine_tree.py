"""Which engine fits a product: what each engine is good at, asked as questions.

The one place this is written down. The command line asks these questions, `vend validate`
compares a product's recorded answers with its engine, the catalog shows every engine with
the same text, and the README is generated from it.

The four engines are equals: none is the fallback. Every engine has strengths, each strength
is a statement about a product, and the engine with the most statements that hold is the
advice. The tree advises; the team that owns the product decides.
"""

from dataclasses import dataclass

from vend.product import Engine


@dataclass(frozen=True)
class Strength:
    key: str
    # A statement about the product, as a question with yes or no for an answer.
    question: str
    # What the engine brings when the answer is yes.
    gain: str


@dataclass(frozen=True)
class Profile:
    title: str
    # Where the tables end up and in which format.
    stores: str
    strengths: tuple[Strength, ...]
    limits: tuple[str, ...]


@dataclass(frozen=True)
class Advice:
    # The engines with the most strengths that hold: one, several on a tie, none when no
    # statement holds.
    engines: tuple[Engine, ...]
    # Per engine, the strengths the answers call for.
    matched: dict[Engine, tuple[Strength, ...]]
    # The rule decided, not the count.
    by_rule: bool
    answers: dict[str, bool]


# Not a strength to weigh but a rule of the platform: the other engines read another
# domain's tables through the catalog, whole, so `vend validate` refuses them there.
RULE = Strength(
    "other_domain",
    "Does the product read gold tables of another domain?",
    "the only engine that reads another domain's data through the policy engine, "
    "masked and filtered",
)
RULE_ENGINE = Engine.TRINO

LAKE_FORMAT = "Iceberg tables on Parquet files, in the lake"
# Asked for often enough to answer where the choice is made.
NOT_OFFERED = (
    "Delta Lake is not offered: the catalog of the lake speaks Iceberg only, and of the four "
    "engines only Spark and Trino write Delta in full. Both formats keep the data in Parquet."
)

PROFILES = {
    Engine.DUCKDB: Profile(
        "DuckDB",
        LAKE_FORMAT,
        (
            Strength(
                "one_machine",
                "Does the data of the product fit on one machine?",
                "runs inside the task itself: no cluster to wait for or to share",
            ),
            Strength(
                "runs_often",
                "Does the product run often, so that seconds of start-up count?",
                "the fastest start of the four",
            ),
        ),
        (
            "The data has to fit on one machine.",
            "Every run rebuilds the table: drop, then create. Readers can briefly miss it, and "
            "a build that fails after the drop leaves no table until the next run that "
            "succeeds. No incremental models.",
        ),
    ),
    Engine.TRINO: Profile(
        "Trino",
        LAKE_FORMAT,
        (
            Strength(
                "large_joins",
                "Does the product join large tables or many products?",
                "built for large queries and joins over many tables",
            ),
            Strength(
                "consumers_sql",
                "Should consumers be able to run the product's SQL as it is?",
                "the engine consumers query with: what the product builds is what they run",
            ),
        ),
        (
            "Shares the one Trino node with the contract tests.",
            "A new source field arrives in bronze only after `sources.yml` names it.",
        ),
    ),
    Engine.SPARK: Profile(
        "Spark",
        LAKE_FORMAT,
        (
            Strength(
                "spark_logic",
                "Is there Spark logic the product should reuse?",
                "Spark logic a team already has runs as it is",
            ),
            Strength(
                "spark_sql",
                "Does the product need Spark SQL, or does the team work in Spark?",
                "Spark SQL with its functions, for a team that knows them",
            ),
        ),
        (
            "Runs as a local session inside the Airflow worker: slow to start and no cluster "
            "behind it.",
        ),
    ),
    Engine.POSTGRES: Profile(
        "Postgres",
        "Tables of Postgres itself, in the database `warehouse`",
        (
            Strength(
                "in_postgres",
                "Must the tables of the product be in a Postgres database?",
                "the tables are in Postgres itself, under a role of the product's own domain",
            ),
            Strength(
                "postgres_tools",
                "Do the team or its tools work in Postgres?",
                "known by most teams, and their tools connect to it directly",
            ),
        ),
        (
            "Not in the lake: the tables are in the database `warehouse`.",
            "Reads only its own landing data; other products read it through Trino.",
            "Shares a server with the platform's own databases here.",
        ),
    ),
}

QUESTIONS = (RULE, *(strength for profile in PROFILES.values() for strength in profile.strengths))
KEYS = tuple(question.key for question in QUESTIONS)


def advise(answers: dict[str, bool]) -> Advice:
    """The engines whose strengths the answers call for most. No answer counts as a no."""
    matched = {
        engine: tuple(s for s in profile.strengths if answers.get(s.key, False))
        for engine, profile in PROFILES.items()
    }
    known = {key: answer for key, answer in answers.items() if key in KEYS}
    if answers.get(RULE.key, False):
        return Advice((RULE_ENGINE,), matched, True, known)
    most = max(len(strengths) for strengths in matched.values())
    engines = tuple(e for e, strengths in matched.items() if most and len(strengths) == most)
    return Advice(engines, matched, False, known)


def next_question(answers: dict[str, bool]) -> Strength | None:
    """The first question without an answer, or none when the advice is settled."""
    if answers.get(RULE.key, False):
        return None
    return next((question for question in QUESTIONS if question.key not in answers), None)


def _sentence(text: str) -> str:
    return f"{text[0].upper()}{text[1:]}."


def gains(engine: Engine) -> list[str]:
    """What an engine brings, the rule that names it included."""
    found = [strength.gain for strength in PROFILES[engine].strengths]
    return [*found, RULE.gain] if engine is RULE_ENGINE else found


def describe(engine: Engine) -> str:
    """What an engine is good at and where it stops, as the catalog shows it."""
    good = "\n".join(f"- {_sentence(gain)}" for gain in gains(engine))
    limits = "\n".join(f"- {limit}" for limit in PROFILES[engine].limits)
    return (
        f"**Stores as**\n\n{PROFILES[engine].stores}.\n\n**Good at**\n\n{good}\n\n"
        f"**Limits on this platform**\n\n{limits}"
    )


def explain(advice: Advice) -> str:
    """The advice as text for the command line."""
    titles = [PROFILES[engine].title for engine in advice.engines]
    if advice.by_rule:
        lines = [f"advice: {titles[0]}, by rule: {RULE.gain}"]
    elif len(titles) == 1:
        lines = [f"advice: {titles[0]}"]
    elif titles:
        lines = [f"no single advice: {' and '.join(titles)} fit equally; the team chooses"]
    else:
        lines = ["no advice: none of the statements holds for this product; the team chooses"]
    lines += ["", "what the answers call for, per engine:"]
    for engine, profile in PROFILES.items():
        mark = "*" if engine in advice.engines else " "
        count = f"{len(advice.matched[engine])} of {len(profile.strengths)}"
        lines.append(f" {mark} {profile.title}: {count}")
        lines += [f"       + {strength.gain}" for strength in advice.matched[engine]]
    for engine in advice.engines:
        lines += ["", f"the limits of {PROFILES[engine].title} here:"]
        lines += [f"  - {limit}" for limit in PROFILES[engine].limits]
    lines += ["", "the choice stays with the team: --engine takes any of the four"]
    return "\n".join(lines)


def compare() -> str:
    """Every engine with what it is good at and where it stops."""
    lines: list[str] = []
    for engine, profile in PROFILES.items():
        lines += [f"{profile.title} (engine: {engine.value})"]
        lines += [f"  stores as: {profile.stores}"]
        lines += [f"  + {gain}" for gain in gains(engine)]
        lines += [f"  - {limit}" for limit in profile.limits]
        lines += [""]
    return "\n".join([*lines, NOT_OFFERED])


def _wrapped(text: str, width: int = 30) -> str:
    lines, line = [], ""
    for word in text.split():
        if line and len(line) + len(word) + 1 > width:
            lines.append(line)
            line = word
        else:
            line = f"{line} {word}".strip()
    return "<br/>".join([*lines, line])


def mermaid() -> str:
    lines = [
        "flowchart LR",
        f'    rule{{"{_wrapped(RULE.question)}"}}',
        '    count["Which of these hold for the product?<br/>The engine with the most wins"]',
        f"    rule -- yes, by rule --> {RULE_ENGINE.value}",
        "    rule -- no --> count",
    ]
    for engine, profile in PROFILES.items():
        for strength in profile.strengths:
            lines.append(f'    count --> {strength.key}["{_wrapped(strength.question)}"]')
            lines.append(f"    {strength.key} -- yes --> {engine.value}")
    lines += [f'    {engine.value}(["{profile.title}"])' for engine, profile in PROFILES.items()]
    return "\n".join(lines)


def markdown() -> str:
    """The section of the README that is generated from this file."""
    rows = [
        "| Engine | Stores as | Choose it when | It then brings | Limits here |",
        "|---|---|---|---|---|",
    ]
    for engine, profile in PROFILES.items():
        strengths = [*profile.strengths, *([RULE] if engine is RULE_ENGINE else [])]
        when = "<br/>".join(strength.question for strength in strengths)
        brings = "<br/>".join(_sentence(strength.gain) for strength in strengths)
        limits = "<br/>".join(profile.limits)
        rows.append(f"| `{engine.value}` | {profile.stores} | {when} | {brings} | {limits} |")
    return "\n".join(["```mermaid", mermaid(), "```", "", *rows, "", NOT_OFFERED])
