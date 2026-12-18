"""Which engine fits a product: what each engine is good at and where it stops, as questions.

The one place this is written down. The command line asks these questions, `vend validate`
compares a product's recorded answers with its engine, the catalog shows every engine with
the same text, and the README is generated from it.

The four engines are equals: none is the fallback and none is prescribed. A limit that
holds for a product rules an engine out; of the engines that are left, the one with the
most strengths that hold is the advice. The tree advises; the team that owns the product
decides.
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
class Limit:
    key: str
    # A statement about the product; where it holds, the engines below are ruled out.
    when: str
    # The same as a question with yes or no for an answer.
    question: str
    rules_out: tuple[Engine, ...]
    # Why those engines cannot do it, on this platform.
    because: str


@dataclass(frozen=True)
class Profile:
    title: str
    # Where the tables end up and in which format.
    stores: str
    # What it reads of another domain, and how.
    reads_other_domain: str
    strengths: tuple[Strength, ...]
    # What holds for every product on this engine, whatever the product is.
    always: tuple[str, ...]


@dataclass(frozen=True)
class Advice:
    # The engines left with the most strengths that hold: one, several on a tie, none when
    # no statement holds or every engine is ruled out.
    engines: tuple[Engine, ...]
    # Per engine, the strengths the answers call for.
    matched: dict[Engine, tuple[Strength, ...]]
    # Per engine, the limits that rule it out.
    ruled_out: dict[Engine, tuple[Limit, ...]]
    answers: dict[str, bool]


LAKE_FORMAT = "Iceberg tables on Parquet files, in the lake"
# Asked for often enough to answer where the choice is made.
NOT_OFFERED = (
    "Delta Lake is not offered: the catalog of the lake speaks Iceberg only, and of the four "
    "engines only Spark and Trino write Delta in full. Both formats keep the data in Parquet."
)
WHOLE = "whole, so only where the reading domain holds the right to all its columns and rows"

LIMITS = (
    Limit(
        "beyond_one_machine",
        "the data is more than one machine can hold",
        "Is the data more than one machine can hold?",
        (Engine.DUCKDB, Engine.SPARK, Engine.POSTGRES),
        "DuckDB and Spark run inside one task here, and Postgres on one server",
    ),
    Limit(
        "always_readable",
        "readers must never miss the table while it is rebuilt",
        "Must readers never miss the table while it is rebuilt?",
        (Engine.DUCKDB,),
        "DuckDB drops the table and then creates it; a build that fails in between leaves "
        "no table until the next run that succeeds",
    ),
    Limit(
        "fields_by_themselves",
        "a new field of the source must arrive in bronze without a change to the product",
        "Must a new field of the source arrive in bronze without a change to the product?",
        (Engine.TRINO,),
        "Trino reads the landing zone through a table that `sources.yml` declares, so a "
        "field arrives after it is named there",
    ),
    Limit(
        "in_the_lake",
        "the tables must be in the lake, as Iceberg",
        "Must the tables be in the lake, as Iceberg?",
        (Engine.POSTGRES,),
        "Postgres keeps its tables in the database `warehouse`",
    ),
    Limit(
        "other_domain_lake",
        "the product reads tables another domain keeps in the lake",
        "Does the product read tables another domain keeps in the lake?",
        (Engine.POSTGRES,),
        "Postgres does not read the lake",
    ),
    Limit(
        "other_domain_warehouse",
        "the product reads tables another domain keeps in the warehouse",
        "Does the product read tables another domain keeps in the warehouse?",
        (Engine.DUCKDB, Engine.TRINO, Engine.SPARK),
        "a model on a lake engine refers to tables in the lake only",
    ),
    Limit(
        "other_domain_partly",
        "it reads another domain's table without the right to all its columns and rows",
        "Does it read another domain's table without the right to all its columns and rows?",
        (Engine.DUCKDB, Engine.SPARK, Engine.POSTGRES),
        "they read a table straight from where it is stored, where nothing masks a column "
        "or leaves out a row; only Trino reads through the policy engine",
    ),
)

PROFILES = {
    Engine.DUCKDB: Profile(
        "DuckDB",
        LAKE_FORMAT,
        f"Tables in the lake, {WHOLE}",
        (
            Strength(
                "no_server",
                "Should the product build without waiting on a shared server?",
                "runs inside the task itself: no cluster to wait for or to share",
            ),
            Strength(
                "runs_often",
                "Does the product run often, so that seconds of start-up count?",
                "the fastest start of the four",
            ),
        ),
        ("Every run rebuilds the table in full; there are no incremental models.",),
    ),
    Engine.TRINO: Profile(
        "Trino",
        LAKE_FORMAT,
        "Tables in the lake, through the policy engine: masked per column and filtered per "
        "row, so also with a right to part of a table",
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
        ("Shares the one Trino node with the contract tests and with the people who query.",),
    ),
    Engine.SPARK: Profile(
        "Spark",
        LAKE_FORMAT,
        f"Tables in the lake, {WHOLE}",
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
        f"Tables in the warehouse, {WHOLE}",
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
            "Reads only its own landing data; products on other engines read it through Trino.",
            "Shares a server with the platform's own databases here.",
        ),
    ),
}

STRENGTHS = tuple(strength for profile in PROFILES.values() for strength in profile.strengths)
QUESTIONS: tuple[Limit | Strength, ...] = (*LIMITS, *STRENGTHS)
KEYS = tuple(question.key for question in QUESTIONS)


def limits_of(engine: Engine) -> tuple[Limit, ...]:
    return tuple(limit for limit in LIMITS if engine in limit.rules_out)


def advise(answers: dict[str, bool]) -> Advice:
    """The engines no limit rules out, of which the strengths hold most. No answer is a no."""
    ruled_out = {
        engine: tuple(limit for limit in limits_of(engine) if answers.get(limit.key, False))
        for engine in PROFILES
    }
    matched = {
        engine: tuple(s for s in profile.strengths if answers.get(s.key, False))
        for engine, profile in PROFILES.items()
    }
    known = {key: answer for key, answer in answers.items() if key in KEYS}
    left = [engine for engine in PROFILES if not ruled_out[engine]]
    most = max((len(matched[engine]) for engine in left), default=0)
    engines = tuple(engine for engine in left if most and len(matched[engine]) == most)
    # One engine left is an advice by itself: the limits decided.
    if not engines and len(left) == 1 and any(ruled_out.values()):
        engines = (left[0],)
    return Advice(engines, matched, ruled_out, known)


def next_question(answers: dict[str, bool]) -> Limit | Strength | None:
    """The first question without an answer that can still change the advice."""
    for limit in LIMITS:
        if limit.key not in answers:
            return limit
    gone = {engine for limit in LIMITS if answers[limit.key] for engine in limit.rules_out}
    for engine, profile in PROFILES.items():
        for strength in profile.strengths:
            if engine not in gone and strength.key not in answers:
                return strength
    return None


def _sentence(text: str) -> str:
    return f"{text[0].upper()}{text[1:]}."


def stops(engine: Engine) -> list[str]:
    """Where an engine stops: what rules it out, and what holds for all its products."""
    return [
        *(f"Not when {limit.when}: {limit.because}." for limit in limits_of(engine)),
        *PROFILES[engine].always,
    ]


def describe(engine: Engine) -> str:
    """What an engine is good at and where it stops, as the catalog shows it."""
    profile = PROFILES[engine]
    good = "\n".join(f"- {_sentence(strength.gain)}" for strength in profile.strengths)
    limits = "\n".join(f"- {stop}" for stop in stops(engine))
    return (
        f"**Stores as**\n\n{profile.stores}.\n\n"
        f"**Reads of another domain**\n\n{profile.reads_other_domain}.\n\n"
        f"**Good at**\n\n{good}\n\n**Limits on this platform**\n\n{limits}"
    )


def explain(advice: Advice) -> str:
    """The advice as text for the command line."""
    titles = [PROFILES[engine].title for engine in advice.engines]
    out = [PROFILES[engine].title for engine, limits in advice.ruled_out.items() if limits]
    if len(titles) == 1:
        lines = [f"advice: {titles[0]}"]
    elif titles:
        lines = [f"no single advice: {' and '.join(titles)} fit equally; the team chooses"]
    elif len(out) == len(PROFILES):
        lines = [
            "no advice: every engine is ruled out by a limit; see below what stands in the way"
        ]
    else:
        lines = ["no advice: none of the strengths holds for this product; the team chooses"]
    lines += ["", "what the answers say, per engine:"]
    for engine, profile in PROFILES.items():
        if advice.ruled_out[engine]:
            lines.append(f"   {profile.title}: ruled out")
            lines += [f"       - {limit.when}" for limit in advice.ruled_out[engine]]
            continue
        mark = "*" if engine in advice.engines else " "
        count = f"{len(advice.matched[engine])} of {len(profile.strengths)}"
        lines.append(f" {mark} {profile.title}: {count} strengths")
        lines += [f"       + {strength.gain}" for strength in advice.matched[engine]]
    for engine in advice.engines:
        lines += ["", f"what holds for every product on {PROFILES[engine].title}:"]
        lines += [f"  - {text}" for text in PROFILES[engine].always]
    lines += ["", "the choice stays with the team: --engine takes any of the four"]
    return "\n".join(lines)


def compare() -> str:
    """Every engine with what it is good at and where it stops."""
    lines: list[str] = []
    for engine, profile in PROFILES.items():
        lines += [f"{profile.title} (engine: {engine.value})"]
        lines += [f"  stores as: {profile.stores}"]
        lines += [f"  reads of another domain: {profile.reads_other_domain}"]
        lines += [f"  + {strength.gain}" for strength in profile.strengths]
        lines += [f"  - {stop}" for stop in stops(engine)]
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
        '    limits["First the limits:<br/>a yes rules an engine out"]',
        '    count["Then the strengths:<br/>of the engines left,<br/>the one with the most wins"]',
        "    limits --> count",
    ]
    for limit in LIMITS:
        lines.append(f'    limits --> {limit.key}["{_wrapped(limit.question)}"]')
        lines += [f"    {limit.key} -. rules out .-> {engine.value}" for engine in limit.rules_out]
    for engine, profile in PROFILES.items():
        for strength in profile.strengths:
            lines.append(f'    count --> {strength.key}["{_wrapped(strength.question)}"]')
            lines.append(f"    {strength.key} -- yes --> {engine.value}")
    lines += [f'    {engine.value}(["{profile.title}"])' for engine, profile in PROFILES.items()]
    return "\n".join(lines)


def markdown() -> str:
    """The section of the README that is generated from this file."""
    rows = [
        "| Engine | Stores as | Choose it when | Not when | Reads of another domain |",
        "|---|---|---|---|---|",
    ]
    for engine, profile in PROFILES.items():
        when = "<br/>".join(strength.question for strength in profile.strengths)
        not_when = "<br/>".join(_sentence(limit.when) for limit in limits_of(engine))
        rows.append(
            f"| `{engine.value}` | {profile.stores} | {when} | {not_when} | "
            f"{profile.reads_other_domain} |"
        )
    always = [f"- **{profile.title}**: {' '.join(profile.always)}" for profile in PROFILES.values()]
    return "\n".join(
        ["```mermaid", mermaid(), "```", "", *rows, "", "For every product on it:", "", *always]
        + ["", NOT_OFFERED]
    )
