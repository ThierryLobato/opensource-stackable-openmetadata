"""Which engine fits a product: what each engine is good at and where it stops, as questions.

The one place this is written down. The command line asks these questions, `vend validate`
compares a product's recorded answers with its engine, the catalog shows every engine with
the same text, and the README is generated from it.

The five engines are equals: none is the fallback and none is prescribed. The tree is walked
from the top and the first step that holds names the engine: first what only one engine can
do, then what a team already has, then the size of the work. The tree advises; the team
that owns the product decides.
"""

from dataclasses import dataclass

from vend.product import Engine


@dataclass(frozen=True)
class Strength:
    key: str
    # A statement about the product that, where it holds, speaks for the engine.
    when: str
    # The same as a question with yes or no for an answer.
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
    # How a model on it loads incrementally, as measured on this platform.
    incremental: str
    # What holds for every product on this engine, whatever the product is.
    always: tuple[str, ...]


@dataclass(frozen=True)
class Step:
    # As the diagram shows it.
    question: str
    # The step holds when one of these does, and none of `unless`.
    keys: tuple[str, ...]
    engine: Engine
    why: str
    unless: tuple[str, ...] = ()


@dataclass(frozen=True)
class Advice:
    # The engine the tree ends in; none when no step holds or every engine is ruled out.
    engine: Engine | None
    # Per engine, the strengths the answers call for.
    matched: dict[Engine, tuple[Strength, ...]]
    # Per engine, the limits that rule it out.
    ruled_out: dict[Engine, tuple[Limit, ...]]
    answers: dict[str, bool]


LAKE_FORMAT = "Iceberg tables on Parquet files, in the lake"
# Asked for often enough to answer where the choice is made.
NOT_OFFERED = (
    "Delta Lake is not offered: the catalog of the lake speaks Iceberg only, and of the five "
    "engines only Spark and Trino write Delta in full. Both formats keep the data in Parquet."
)
WHOLE = "whole, so only where the reading domain holds the right to all its columns and rows"

# What holds for every product, whatever its engine.
PLATFORM = (
    "The templates build every table anew on each run. A model loads incrementally when its "
    "own config says so: every engine can, adding and changing rows on a unique key, and the "
    "table then stays the same table.",
    "A table built anew is a new table on DuckDB, Trino and Postgres; Spark replaces it and "
    "keeps it, and on ClickHouse the right to read goes by the name of the table and stays. "
    "A pipeline of another domain that reads a new table directly gets it back in "
    "the next round of the access sync, up to two minutes later; its DAG retries for that.",
)

LIMITS = (
    Limit(
        "always_readable",
        "readers must never miss the table while it is built anew in full",
        "Must readers never miss the table while it is built anew in full?",
        (Engine.DUCKDB, Engine.TRINO),
        "both build the new table aside and then put it in place of the old one: for a moment "
        "there is no table, measured at 0.2 seconds. A model that loads incrementally keeps "
        "its table on both",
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
        (Engine.POSTGRES, Engine.CLICKHOUSE),
        "each keeps its tables itself: Postgres in the database `warehouse`, ClickHouse in its "
        "own format",
    ),
    Limit(
        "reads_lake",
        "the product reads tables of other products that are kept in the lake",
        "Does the product read tables of other products that are kept in the lake?",
        (Engine.POSTGRES, Engine.CLICKHOUSE),
        "a model on either reads only the store of its own engine, in its own domain as in another",
    ),
    Limit(
        "reads_warehouse",
        "the product reads tables of other products that are kept in the warehouse",
        "Does the product read tables of other products that are kept in the warehouse?",
        (Engine.DUCKDB, Engine.TRINO, Engine.SPARK, Engine.CLICKHOUSE),
        "a model on another engine reads only its own store, in its own domain as in another",
    ),
    Limit(
        "reads_clickhouse",
        "the product reads tables of other products that are kept in ClickHouse",
        "Does the product read tables of other products that are kept in ClickHouse?",
        (Engine.DUCKDB, Engine.TRINO, Engine.SPARK, Engine.POSTGRES),
        "a model on another engine reads only its own store, in its own domain as in another",
    ),
    Limit(
        "other_domain_partly",
        "it reads another domain's table without the right to all its columns and rows",
        "Does it read another domain's table without the right to all its columns and rows?",
        (Engine.DUCKDB, Engine.SPARK, Engine.POSTGRES, Engine.CLICKHOUSE),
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
                "runs_often",
                "it runs at least once an hour, so start-up time counts",
                "Does it run at least once an hour, so that start-up time counts?",
                "the fastest start of the five: it runs inside the task, with no server or "
                "session to start",
            ),
            Strength(
                "on_a_laptop",
                "the team wants to build and test it on a laptop in seconds",
                "Does the team want to build and test it on a laptop, in seconds?",
                "one library: the build that runs in the task runs on a laptop as it is",
            ),
        ),
        "`delete+insert` on a unique key",
        (
            "Runs inside the task, within the memory that task has.",
            "Not a server OpenMetadata can read: the catalog reads its tables in the lake "
            "through Trino, so its database service there carries the type Trino.",
            "Cannot replace a lake table in one step: it builds the new one aside and swaps "
            "it in, and for the moment of the swap the table is not there.",
        ),
    ),
    Engine.TRINO: Profile(
        "Trino",
        LAKE_FORMAT,
        "Tables in the lake, through the policy engine: masked per column and filtered per "
        "row, so also with a right to part of a table",
        (
            Strength(
                "large_joins",
                "it joins large tables, or tables of several products",
                "Does it join large tables, or tables of several products?",
                "built for large queries and joins over many tables",
            ),
            Strength(
                "scale_out",
                "its build must be able to grow by adding machines, without changing the product",
                "Must its build be able to grow by adding machines, without changing the product?",
                "a server that grows by adding workers; here it has one node",
            ),
        ),
        "`merge` on a unique key, with `views_enabled=false`: the catalog of the lake takes no "
        "view from Trino",
        ("Shares the one Trino node with the people who query.",),
    ),
    Engine.SPARK: Profile(
        "Spark",
        LAKE_FORMAT,
        f"Tables in the lake, {WHOLE}",
        (
            Strength(
                "spark_code",
                "there is Spark code, PySpark or Spark SQL, the product should reuse",
                "Is there Spark code, PySpark or Spark SQL, the product should reuse?",
                "Spark code a team already has runs as it is",
            ),
            Strength(
                "to_a_cluster",
                "it is meant to move to a Spark cluster or Databricks later",
                "Is it meant to move to a Spark cluster or Databricks later?",
                "the same models run on a Spark cluster; here Spark runs as a local session",
            ),
        ),
        "`merge` on a unique key",
        (
            "Runs as a local session inside the task: slow to start and no cluster behind it.",
            "Not a server OpenMetadata can read: the catalog reads its tables in the lake "
            "through Trino, so its database service there carries the type Trino.",
        ),
    ),
    Engine.POSTGRES: Profile(
        "Postgres",
        "Tables of Postgres itself, in the database `warehouse`",
        f"Tables in the warehouse, {WHOLE}",
        (
            Strength(
                "in_postgres",
                "the product is meant for a Postgres database, such as one an application uses",
                "Is the product meant for a Postgres database, such as one an application uses?",
                "the tables are in Postgres itself, under a role of the product's own domain",
            ),
            Strength(
                "postgres_tools",
                "the team writes and tests its SQL in Postgres",
                "Does the team write and test its SQL in Postgres?",
                "known by most teams: the same SQL runs in their own Postgres",
            ),
        ),
        "`merge` on a unique key",
        (
            "People read it through Trino; a product on a lake engine does not read it.",
            "Shares a server with the platform's own databases here.",
        ),
    ),
    Engine.CLICKHOUSE: Profile(
        "ClickHouse",
        "Tables of ClickHouse itself, column by column and sorted on the key the model names",
        f"Tables in ClickHouse, {WHOLE}",
        (
            Strength(
                "aggregates_many_rows",
                "it counts and sums over very many rows, by time or by group",
                "Does it count and sum over very many rows, by time or by group?",
                "built for totals over very many rows: it reads only the columns a query names",
            ),
            Strength(
                "events_over_time",
                "it keeps a growing stream of events, clicks or measurements",
                "Does it keep a growing stream of events, clicks or measurements?",
                "takes in large numbers of new rows quickly and keeps them small on disk",
            ),
        ),
        "`legacy` on a unique key, which copies the table and swaps it in one step; "
        "`delete+insert` is lighter on a large table, but readers miss rows until it is done",
        (
            "People read it through Trino, which hands over simple totals and does the rest "
            "itself; a product on another engine does not read it.",
            "Meant for adding rows: changing or deleting single rows is slow.",
            "Keeps a time to the second where people read it: Trino does not read its finer types.",
        ),
    ),
}

STRENGTHS = tuple(strength for profile in PROFILES.values() for strength in profile.strengths)
QUESTIONS: tuple[Limit | Strength, ...] = (*LIMITS, *STRENGTHS)
KEYS = tuple(question.key for question in QUESTIONS)

# From the top: the first step that holds names the engine. The order goes from what leaves
# one engine to what is a preference, so a step never names an engine a limit rules out.
TREE = (
    Step(
        "Does it read another domain's table without the right to all of it?",
        ("other_domain_partly",),
        Engine.TRINO,
        "the only one that masks columns<br/>and filters rows as it reads",
    ),
    Step(
        "Does it read tables in the warehouse,<br/>or is it for Postgres and needs no lake?",
        ("reads_warehouse", "in_postgres", "postgres_tools"),
        Engine.POSTGRES,
        "its tables are in Postgres itself",
        unless=("in_the_lake", "reads_lake", "reads_clickhouse"),
    ),
    Step(
        "Does it read tables in ClickHouse, or does it total very many rows<br/>"
        "or keep a stream of events, and needs no lake?",
        ("reads_clickhouse", "aggregates_many_rows", "events_over_time"),
        Engine.CLICKHOUSE,
        "built for totals over<br/>very many rows",
        unless=("in_the_lake", "reads_lake", "reads_warehouse"),
    ),
    Step(
        "Is there Spark code or a Spark cluster to come,<br/>"
        "or must the table stay readable during a full rebuild?",
        ("spark_code", "to_a_cluster", "always_readable"),
        Engine.SPARK,
        "runs Spark code as it is and<br/>replaces a table in one step",
    ),
    Step(
        "Must new fields of the source arrive by themselves?",
        ("fields_by_themselves",),
        Engine.DUCKDB,
        "takes a new field without a change",
    ),
    Step(
        "large joins, or room to<br/>grow by adding machines",
        ("large_joins", "scale_out"),
        Engine.TRINO,
        "built for large queries",
    ),
    Step(
        "a quick start every hour,<br/>or a build on a laptop",
        ("runs_often", "on_a_laptop"),
        Engine.DUCKDB,
        "the fastest start, one library",
    ),
)


def limits_of(engine: Engine) -> tuple[Limit, ...]:
    return tuple(limit for limit in LIMITS if engine in limit.rules_out)


def _holds(step: Step, answers: dict[str, bool]) -> bool:
    return any(answers.get(key, False) for key in step.keys) and not any(
        answers.get(key, False) for key in step.unless
    )


def advise(answers: dict[str, bool]) -> Advice:
    """The engine the tree ends in. No answer is a no."""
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
    engine = next((step.engine for step in TREE if left and _holds(step, answers)), None)
    return Advice(engine, matched, ruled_out, known)


def next_question(answers: dict[str, bool]) -> Limit | Strength | None:
    """The first question without an answer that can still change the advice."""
    for limit in LIMITS:
        if limit.key not in answers:
            return limit
    gone = {engine for limit in LIMITS if answers[limit.key] for engine in limit.rules_out}
    strengths = {strength.key: strength for strength in STRENGTHS}
    for step in TREE:
        if len(gone) == len(PROFILES) or _holds(step, answers):
            return None
        for key in step.keys:
            if key in strengths and step.engine not in gone and key not in answers:
                return strengths[key]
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
    platform = "\n".join(f"- {text}" for text in PLATFORM)
    return (
        f"**Stores as**\n\n{profile.stores}.\n\n"
        f"**Reads of another domain**\n\n{profile.reads_other_domain}.\n\n"
        f"**Loads incrementally with**\n\n{_sentence(profile.incremental)}\n\n"
        f"**Good at**\n\n{good}\n\n**Limits on this platform**\n\n{limits}\n\n"
        f"**On every engine**\n\n{platform}"
    )


def explain(advice: Advice) -> str:
    """The advice as text for the command line."""
    out = [PROFILES[engine].title for engine, limits in advice.ruled_out.items() if limits]
    if advice.engine:
        lines = [f"advice: {PROFILES[advice.engine].title}"]
    elif len(out) == len(PROFILES):
        lines = [
            "no advice: every engine is ruled out by a limit; see below what stands in the way"
        ]
    else:
        lines = ["no advice: nothing in the tree holds for this product; the team chooses"]
    lines += ["", "what the answers say, per engine:"]
    for engine, profile in PROFILES.items():
        if advice.ruled_out[engine]:
            lines.append(f"   {profile.title}: ruled out")
            lines += [f"       - {limit.when}" for limit in advice.ruled_out[engine]]
            continue
        mark = "*" if engine is advice.engine else " "
        count = f"{len(advice.matched[engine])} of {len(profile.strengths)}"
        lines.append(f" {mark} {profile.title}: {count} strengths")
        lines += [f"       + {strength.gain}" for strength in advice.matched[engine]]
    if advice.engine:
        lines += ["", f"what holds for every product on {PROFILES[advice.engine].title}:"]
        lines += [f"  - {text}" for text in PROFILES[advice.engine].always]
    lines += ["", "what holds on every engine:", *(f"  - {text}" for text in PLATFORM)]
    lines += ["", "the choice stays with the team: --engine takes any of the five"]
    return "\n".join(lines)


def compare() -> str:
    """Every engine with what it is good at and where it stops."""
    lines: list[str] = []
    for engine, profile in PROFILES.items():
        lines += [f"{profile.title} (engine: {engine.value})"]
        lines += [f"  stores as: {profile.stores}"]
        lines += [f"  reads of another domain: {profile.reads_other_domain}"]
        lines += [f"  loads incrementally with: {profile.incremental}"]
        lines += [f"  + {strength.gain}" for strength in profile.strengths]
        lines += [f"  - {stop}" for stop in stops(engine)]
        lines += [""]
    lines += ["On every engine:", *(f"  - {text}" for text in PLATFORM), ""]
    return "\n".join([*lines, NOT_OFFERED])


# Fill, border and text of what the diagram shows, readable on a light and a dark page.
COLOURS = {
    "question": ("#dbeafe", "#1d4ed8", "#0b1f4d"),
    Engine.DUCKDB.value: ("#fef08a", "#a16207", "#3b2a04"),
    Engine.TRINO.value: ("#fbcfe8", "#be185d", "#4a0a26"),
    Engine.SPARK.value: ("#fed7aa", "#c2410c", "#431407"),
    Engine.POSTGRES.value: ("#bbf7d0", "#15803d", "#052e13"),
    Engine.CLICKHOUSE.value: ("#ddd6fe", "#6d28d9", "#2e1065"),
}


def diagram() -> str:
    """The tree as a diagram: every step ends in an engine or goes on to the next."""
    lines = [
        "```mermaid",
        "%%{init: {'flowchart': {'wrappingWidth': 420, 'nodeSpacing': 40, 'rankSpacing': 35}}}%%",
        "flowchart TD",
    ]

    def leaf(name: str, step: Step) -> str:
        title = PROFILES[step.engine].title
        return f'{name}["<b>{title}</b><br/>{step.why}"]:::{step.engine.value}'

    *asked, large, small = TREE
    for number, step in enumerate(asked, 1):
        lines += [
            f'    step{number}{{{{"{number}. {step.question}"}}}}:::question',
            # No first, so the tree runs to the lower left: GitHub puts buttons over the right.
            f'    step{number} -- "no" --> step{number + 1}',
            f'    step{number} -- "yes" --> {leaf(f"end{number}", step)}',
        ]
    last = len(asked) + 1
    lines += [
        f'    step{last}{{{{"{last}. What does the work ask for most?"}}}}:::question',
        f'    step{last} -- "{large.question}" --> {leaf("large", large)}',
        f'    step{last} -- "{small.question}" --> {leaf("small", small)}',
    ]
    for name, (fill, border, text) in COLOURS.items():
        lines += [f"    classDef {name} fill:{fill},stroke:{border},color:{text}"]
    return "\n".join([*lines, "```"])


def for_and_against() -> list[str]:
    """A table with what speaks for an engine and what speaks against it."""
    rows = ["| Engine | For | Against |", "|---|---|---|"]
    for engine, profile in PROFILES.items():
        good = "<br/>".join(f"+ {_sentence(strength.gain)}" for strength in profile.strengths)
        bad = [*profile.always, *(f"Not when {limit.when}." for limit in limits_of(engine))]
        rows.append(
            f"| **{profile.title}** | {good} | {'<br/>'.join(f'- {text}' for text in bad)} |"
        )
    return rows


def markdown() -> str:
    """The tables of the README that are generated from this file."""
    engines = list(PROFILES)
    limits = [
        "| Limit: a yes rules out | " + " | ".join(PROFILES[e].title for e in engines) + " |",
        "|---|" + "---|" * len(engines),
        *(
            f"| {limit.question} | "
            + " | ".join("ruled out" if e in limit.rules_out else "" for e in engines)
            + " |"
            for limit in LIMITS
        ),
    ]
    rows = [
        "| Engine | Stores as | Reads of another domain | Loads incrementally with |",
        "|---|---|---|---|",
    ]
    for engine, profile in PROFILES.items():
        rows.append(
            f"| `{engine.value}` | {profile.stores} | {profile.reads_other_domain} | "
            f"{_sentence(profile.incremental)} |"
        )
    return "\n".join(
        [
            "**For and against.** The same for every engine, side by side.",
            "",
            *for_and_against(),
            "",
            "**The limits in one view.** A yes rules an engine out.",
            "",
            *limits,
            "",
            "**What else differs.** Where the tables are kept, what an engine reads of another "
            "domain and how it loads incrementally.",
            "",
            *rows,
            "",
            "On every engine:",
            "",
            *(f"- {text}" for text in PLATFORM),
            "",
            NOT_OFFERED,
        ]
    )
