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
    # A statement about the product that, where it holds, speaks for the engine.
    when: str
    # The same as a question with yes or no for an answer.
    question: str
    # The same in a few words, for the diagram.
    short: str
    # What the engine brings when the answer is yes.
    gain: str


@dataclass(frozen=True)
class Limit:
    key: str
    # A statement about the product; where it holds, the engines below are ruled out.
    when: str
    # The same as a question with yes or no for an answer.
    question: str
    # The same in a few words, for the diagram.
    short: str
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

# What holds for every product, whatever its engine.
PLATFORM = (
    "The templates build every table anew on each run. A model loads incrementally when its "
    "own config says so: every engine can, adding and changing rows on a unique key, and the "
    "table then stays the same table.",
    "A table built anew is a new table on DuckDB, Trino and Postgres; Spark replaces it and "
    "keeps it. A pipeline of another domain that reads a new table directly gets it back in "
    "the next round of the access sync, up to two minutes later; its DAG retries for that.",
)

LIMITS = (
    Limit(
        "always_readable",
        "readers must never miss the table while it is built anew in full",
        "Must readers never miss the table while it is built anew in full?",
        "Must the table stay readable during a full rebuild?",
        (Engine.DUCKDB, Engine.TRINO),
        "both build the new table aside and then put it in place of the old one: for a moment "
        "there is no table, measured at 0.2 seconds. A model that loads incrementally keeps "
        "its table on both",
    ),
    Limit(
        "fields_by_themselves",
        "a new field of the source must arrive in bronze without a change to the product",
        "Must a new field of the source arrive in bronze without a change to the product?",
        "Must new source fields arrive by themselves?",
        (Engine.TRINO,),
        "Trino reads the landing zone through a table that `sources.yml` declares, so a "
        "field arrives after it is named there",
    ),
    Limit(
        "in_the_lake",
        "the tables must be in the lake, as Iceberg",
        "Must the tables be in the lake, as Iceberg?",
        "Must the tables be in the lake?",
        (Engine.POSTGRES,),
        "Postgres keeps its tables in the database `warehouse`",
    ),
    Limit(
        "reads_lake",
        "the product reads tables of other products that are kept in the lake",
        "Does the product read tables of other products that are kept in the lake?",
        "Does it read products in the lake?",
        (Engine.POSTGRES,),
        "a model on Postgres reads only the warehouse, in its own domain as in another",
    ),
    Limit(
        "reads_warehouse",
        "the product reads tables of other products that are kept in the warehouse",
        "Does the product read tables of other products that are kept in the warehouse?",
        "Does it read products in the warehouse?",
        (Engine.DUCKDB, Engine.TRINO, Engine.SPARK),
        "a model on a lake engine reads only the lake, in its own domain as in another",
    ),
    Limit(
        "other_domain_partly",
        "it reads another domain's table without the right to all its columns and rows",
        "Does it read another domain's table without the right to all its columns and rows?",
        "Does it read a table of another domain that it may see only in part?",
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
                "runs_often",
                "it runs at least once an hour, so start-up time counts",
                "Does it run at least once an hour, so that start-up time counts?",
                "runs every hour or more often",
                "the fastest start of the four: it runs inside the task, with no server or "
                "session to start",
            ),
            Strength(
                "on_a_laptop",
                "the team wants to build and test it on a laptop in seconds",
                "Does the team want to build and test it on a laptop, in seconds?",
                "is built and tested on a laptop",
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
                "joins large tables, or many",
                "built for large queries and joins over many tables",
            ),
            Strength(
                "scale_out",
                "its build must be able to grow by adding machines, without changing the product",
                "Must its build be able to grow by adding machines, without changing the product?",
                "must grow by adding machines",
                "a server that grows by adding workers; here it has one node",
            ),
        ),
        "`merge` on a unique key, with `views_enabled=false`: the catalog of the lake takes no "
        "view from Trino",
        ("Shares the one Trino node with the contract tests and with the people who query.",),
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
                "reuses Spark code",
                "Spark code a team already has runs as it is",
            ),
            Strength(
                "to_a_cluster",
                "it is meant to move to a Spark cluster or Databricks later",
                "Is it meant to move to a Spark cluster or Databricks later?",
                "moves to a Spark cluster later",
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
                "is meant for a Postgres database",
                "the tables are in Postgres itself, under a role of the product's own domain",
            ),
            Strength(
                "postgres_tools",
                "the team writes and tests its SQL in Postgres",
                "Does the team write and test its SQL in Postgres?",
                "comes from a team that works in Postgres",
                "known by most teams: the same SQL runs in their own Postgres",
            ),
        ),
        "`merge` on a unique key",
        (
            "People read it through Trino; a product on a lake engine does not read it.",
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
    lines += ["", "what holds on every engine:", *(f"  - {text}" for text in PLATFORM)]
    lines += ["", "the choice stays with the team: --engine takes any of the four"]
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


def _titles(engines: list[Engine]) -> str:
    names = [PROFILES[engine].title for engine in engines]
    return " and ".join([", ".join(names[:-1]), names[-1]] if len(names) > 1 else names)


# Fill, border and text of what the diagram shows, readable on a light and a dark page.
COLOURS = {
    "question": ("#dbeafe", "#1d4ed8", "#0b1f4d"),
    "out": ("#fee2e2", "#b91c1c", "#4c0d0d"),
    "team": ("#f3f4f6", "#4b5563", "#111827"),
    Engine.DUCKDB.value: ("#fef08a", "#a16207", "#3b2a04"),
    Engine.TRINO.value: ("#fbcfe8", "#be185d", "#4a0a26"),
    Engine.SPARK.value: ("#fed7aa", "#c2410c", "#431407"),
    Engine.POSTGRES.value: ("#bbf7d0", "#15803d", "#052e13"),
}


def diagram() -> str:
    """The tree as a diagram: the limits one after the other, then the strengths.

    Limits that rule out the same engines are one question in it.
    """
    grouped: dict[tuple[Engine, ...], list[Limit]] = {}
    for limit in LIMITS:
        grouped.setdefault(limit.rules_out, []).append(limit)
    names = [f"limit{number}" for number in range(1, len(grouped) + 1)]
    lines = [
        "```mermaid",
        "%%{init: {'flowchart': {'wrappingWidth': 420, 'nodeSpacing': 25, 'rankSpacing': 28}}}%%",
        "flowchart TD",
    ]
    for name, following, (out, limits) in zip(
        names, [*names[1:], "strengths"], grouped.items(), strict=True
    ):
        asked = "<br/>or: ".join(limit.short for limit in limits)
        lines += [
            f'    {name}{{{{"{asked}"}}}}:::question',
            f'    {name} -- "yes" --> {name}out["Rules out {_titles(list(out))}"]:::out',
            f"    {name}out --> {following}",
            f'    {name} -- "no" --> {following}',
        ]
    lines += ['    strengths{{"Of the engines left: which fits the product best?"}}:::question']
    lines += ['    strengths -- "a tie, or none" --> team["<b>The team chooses</b>"]:::team']
    for engine, profile in PROFILES.items():
        fits = "<br/>".join(strength.short for strength in profile.strengths)
        lines += [
            f'    strengths --> {engine.value}["<b>{profile.title}</b><br/>'
            f'the product<br/>{fits}"]:::{engine.value}'
        ]
    # GitHub puts its buttons over the lower right corner: an empty node keeps it free.
    lines += [f'    {list(PROFILES)[-1].value} ~~~ room["<br/><br/>"]:::room']
    lines += ["    classDef room fill:none,stroke:none"]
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
