"""The SQL guard: decides whether SQL written by the LLM may run, before it runs.

"Ask your data" turns a staff question into SQL with an LLM. We treat that SQL as
untrusted (a prompt injection, or just a bad guess), so `check_sql()` accepts only:

1. exactly one statement,
2. a read-only query (SELECT, or SELECTs joined by UNION / INTERSECT / EXCEPT),
3. with no write hidden inside it (a DELETE in a CTE, SELECT INTO, FOR UPDATE),
4. reading only the views in the `analytics` schema (or CTEs defined in the query),
5. calling only functions from an allowlist (so no pg_sleep, set_config, dblink...),
6. and returning at most MAX_ROWS rows (a LIMIT is added or lowered).

How it works: sqlglot parses the text into a tree (an AST), we check the tree, and we
return SQL that sqlglot writes back FROM THAT TREE, with every view written as
`analytics.<view>` and comments removed. So what runs is exactly what was checked, not
the original text. The leftover risk is that sqlglot and Postgres read some odd text
differently; the read-only database role (db/migrations/005_analytics.sql) is the last
line of defence for that.

Allowlists, not blocklists: a list of dangerous things is never complete, a list of
needed things is short. A rejected query raises UnsafeSqlError with a reason written
for the model, so the SQL flow (4.4) can feed it back and let the model retry.
"""

from dataclasses import dataclass

import sqlglot
from sqlglot import exp
from sqlglot.errors import SqlglotError

# The only relations a query may read. Must match the views in
# db/migrations/005_analytics.sql (a unit test checks this).
ANALYTICS_SCHEMA = "analytics"
ALLOWED_VIEWS = (
    "products",
    "orders",
    "order_items",
    "tickets",
    "suppliers",
    "invoices",
    "invoice_items",
)

# Enough rows for a table and a chart; more is a mistake or an attempt to dump data.
MAX_ROWS = 200

# A real analytics query is a few hundred characters. The cap keeps a huge input from
# making the parser slow.
MAX_SQL_CHARS = 5000

# Functions a query may call, as sqlglot names them -> how they're written in Postgres
# (used in the error message, so the model knows what it may use instead).
# Anything else is refused, including every function sqlglot doesn't know
# (exp.Anonymous): pg_sleep, set_config, current_setting, pg_read_file, dblink, ...
ALLOWED_FUNCTIONS: dict[type[exp.Func], str] = {
    # Aggregates
    exp.Count: "count",
    exp.Sum: "sum",
    exp.Avg: "avg",
    exp.Min: "min",
    exp.Max: "max",
    exp.Stddev: "stddev",
    exp.GroupConcat: "string_agg",
    exp.PercentileCont: "percentile_cont",
    # Window functions (used with OVER)
    exp.RowNumber: "row_number",
    exp.Rank: "rank",
    exp.DenseRank: "dense_rank",
    exp.Lag: "lag",
    exp.Lead: "lead",
    # Numbers
    exp.Round: "round",
    exp.Abs: "abs",
    exp.Ceil: "ceil",
    exp.Floor: "floor",
    exp.Greatest: "greatest",
    exp.Least: "least",
    # Text
    exp.Lower: "lower",
    exp.Upper: "upper",
    exp.Length: "length",
    exp.Trim: "trim",
    exp.Concat: "concat",
    # Dates
    exp.TimestampTrunc: "date_trunc",
    exp.DateTrunc: "date_trunc",
    exp.Extract: "extract / date_part",
    exp.TimeToStr: "to_char",
    exp.Date: "date",
    # No now() / current_date: see CLOCK_FUNCTIONS below.
    # Logic and types
    exp.Coalesce: "coalesce",
    exp.Nullif: "nullif",
    exp.Case: "case",
    exp.If: "case",  # sqlglot stores each WHEN ... THEN of a CASE as an If node
    exp.Cast: "cast / ::",
}

# Plain SQL operators that sqlglot happens to model as functions (found in 4.3: with
# only ALLOWED_FUNCTIONS, every WHERE with an AND was refused, and the 4.2 tests had
# missed it because none of their good queries had one).
ALLOWED_OPERATORS: tuple[type[exp.Func], ...] = (exp.And, exp.Or, exp.Exists)

# The database clock is refused on purpose (owner's decision, 4.3). "Today" comes from
# our code, in the prompt, and the model writes dates as literals (DATE '2026-10-01').
# The demo data is frozen, so now() would make "this month" empty, and answers would
# change from day to day, which breaks evaluating them against known answers (Phase 5).
# Same idea as the reply language: decided in code, not by the model.
# (clock_timestamp() and friends are unknown to sqlglot, so they're refused anyway.)
CLOCK_FUNCTIONS = (exp.CurrentTimestamp, exp.CurrentDate, exp.CurrentTime, exp.Localtimestamp)

# Query shapes allowed at the top: a SELECT, or SELECTs combined with
# UNION / INTERSECT / EXCEPT (sqlglot calls those "set operations").
QUERY_TYPES = (exp.Select, exp.SetOperation)

# Nodes that must not appear ANYWHERE in the tree. Postgres allows a write inside a
# SELECT through a CTE: WITH x AS (DELETE ... RETURNING *) SELECT * FROM x.
# Into = SELECT ... INTO new_table (creates a table). Lock = FOR UPDATE / FOR SHARE.
FORBIDDEN_NODES: dict[type[exp.Expression], str] = {
    exp.Insert: "INSERT",
    exp.Update: "UPDATE",
    exp.Delete: "DELETE",
    exp.Merge: "MERGE",
    exp.Into: "SELECT ... INTO",
    exp.Lock: "FOR UPDATE / FOR SHARE",
}


class UnsafeSqlError(ValueError):
    """The SQL was refused. The message says why, in words the model can act on."""


@dataclass(frozen=True)
class SafeQuery:
    """SQL that passed the guard, rewritten by it. Run `sql`, never the original text."""

    sql: str
    row_limit: int


def check_sql(sql: str) -> SafeQuery:
    """Check SQL written by the model and return the version that may run.

    Raises UnsafeSqlError if any rule is broken.
    """
    tree = parse_one_statement(sql)
    check_is_read_only_query(tree)
    cte_names = check_ctes(tree)
    check_tables(tree, cte_names)
    check_functions(tree)
    row_limit = enforce_row_limit(tree)
    safe_sql = tree.sql(dialect="postgres", comments=False)
    return SafeQuery(sql=safe_sql, row_limit=row_limit)


def parse_one_statement(sql: str) -> exp.Expression:
    """Parse `sql` as Postgres and return its single statement.

    More than one statement is refused: "SELECT 1; DROP TABLE x" is the classic
    stacked-query attack. sqlglot sees semicolons inside comments and strings for what
    they are, which a text split on ";" would not.
    """
    if len(sql) > MAX_SQL_CHARS:
        raise UnsafeSqlError(f"The SQL is too long (over {MAX_SQL_CHARS} characters).")
    try:
        parsed = sqlglot.parse(sql, read="postgres")
    except SqlglotError as error:
        first_line = str(error).splitlines()[0]
        raise UnsafeSqlError(f"The SQL could not be parsed: {first_line}") from None

    statements = [statement for statement in parsed if not is_empty_statement(statement)]
    if not statements:
        raise UnsafeSqlError("No SQL statement was given.")
    if len(statements) > 1:
        raise UnsafeSqlError("Exactly one SQL statement is allowed, without extra ';'.")
    return statements[0]


def is_empty_statement(statement: exp.Expression | None) -> bool:
    """True for what sqlglot returns for text after the last ';' that holds no code.

    Nothing at all ("SELECT 1;;") gives None; only a comment ("SELECT 1; -- done")
    gives a Semicolon node carrying that comment. Models often end SQL that way.
    """
    return statement is None or isinstance(statement, exp.Semicolon)


def check_is_read_only_query(tree: exp.Expression) -> None:
    """Refuse anything that isn't a plain read-only query, at the top or nested."""
    if not isinstance(tree, QUERY_TYPES):
        # Also catches what sqlglot can't model and keeps as a raw "Command"
        # (DO, CALL, EXPLAIN, SHOW, ALTER ROLE ...), plus SET, COPY, BEGIN, GRANT.
        raise UnsafeSqlError("Only a SELECT query is allowed.")
    for node in tree.walk():
        for node_type, label in FORBIDDEN_NODES.items():
            if isinstance(node, node_type):
                raise UnsafeSqlError(f"{label} is not allowed: only reading data is.")


def check_ctes(tree: exp.Expression) -> set[str]:
    """Check the WITH clauses and return the CTE names the query defines.

    * WITH RECURSIVE is refused: no sales question needs it, and it's the easiest way
      to make a query spin until the timeout.
    * A CTE may not reuse a view's name: `WITH orders AS (...)` would make "orders"
      mean two things, and the rewrite below couldn't tell which one is meant.
    """
    for with_clause in tree.find_all(exp.With):
        if with_clause.args.get("recursive"):
            raise UnsafeSqlError("WITH RECURSIVE is not allowed.")

    cte_names: set[str] = set()
    for cte in tree.find_all(exp.CTE):
        name = cte.alias.lower()
        if name in ALLOWED_VIEWS:
            raise UnsafeSqlError(
                f"A WITH clause may not be named like a view ({name!r}); choose another name."
            )
        cte_names.add(name)
    return cte_names


def check_tables(tree: exp.Expression, cte_names: set[str]) -> None:
    """Allow only the analytics views (and the query's own CTEs), and qualify the views.

    Every view is rewritten as `analytics.<view>`, so the database can't resolve the
    name to some other table through its search_path (Postgres looks in pg_catalog
    first, so a bare `pg_roles` would find the system catalog).
    """
    for table in tree.find_all(exp.Table):
        if not isinstance(table.this, exp.Identifier):
            # e.g. FROM generate_series(...): a function used as a table.
            raise UnsafeSqlError("Only the analytics views can be used in FROM / JOIN.")

        name = table.name.lower()
        schema = table.db.lower()
        is_cte = not schema and not table.catalog and name in cte_names
        if is_cte:
            continue

        if table.catalog or schema not in ("", ANALYTICS_SCHEMA) or name not in ALLOWED_VIEWS:
            raise UnsafeSqlError(
                f"{table.sql(dialect='postgres')!r} can't be used. "
                f"Allowed views: {', '.join(ALLOWED_VIEWS)} (schema {ANALYTICS_SCHEMA})."
            )
        table.set("this", exp.to_identifier(name))
        table.set("db", exp.to_identifier(ANALYTICS_SCHEMA))


def check_functions(tree: exp.Expression) -> None:
    """Allow only the functions in ALLOWED_FUNCTIONS (and the operators in ALLOWED_OPERATORS).

    The exact type is compared (not isinstance), so a function class that happens to
    inherit from an allowed one is not let through by accident.
    """
    for function in tree.find_all(exp.Func):
        if type(function) in ALLOWED_FUNCTIONS or type(function) in ALLOWED_OPERATORS:
            continue
        if isinstance(function, CLOCK_FUNCTIONS):
            raise UnsafeSqlError(
                f"Don't use {function_name(function)}: write dates as literals relative to "
                "the date given as today, e.g. ordered_at >= DATE '2026-10-01'."
            )
        allowed = ", ".join(sorted(set(ALLOWED_FUNCTIONS.values())))
        raise UnsafeSqlError(
            f"The function {function_name(function)}() is not allowed. Allowed: {allowed}."
        )


def function_name(function: exp.Func) -> str:
    """The function's name as the model wrote it, for error messages."""
    if isinstance(function, exp.Anonymous):
        return function.name
    return function.sql_name().lower()


def enforce_row_limit(tree: exp.Expression) -> int:
    """Make the query return at most MAX_ROWS rows, and return the limit it now has.

    No LIMIT, LIMIT ALL, a LIMIT that isn't a plain number, or one above MAX_ROWS all
    become LIMIT MAX_ROWS. A smaller plain LIMIT is kept ("top 5 products").
    FETCH FIRST n ROWS is rewritten as LIMIT too. OFFSET is left alone.
    """
    requested = requested_row_count(tree.args.get("limit"))
    row_limit = MAX_ROWS
    if requested is not None and requested <= MAX_ROWS:
        row_limit = requested
    tree.set("limit", exp.Limit(expression=exp.Literal.number(row_limit)))
    return row_limit


def requested_row_count(clause: exp.Expression | None) -> int | None:
    """The number in LIMIT n / FETCH FIRST n ROWS, or None if there is no plain number."""
    if isinstance(clause, exp.Limit):
        value = clause.expression
    elif isinstance(clause, exp.Fetch):
        value = clause.args.get("count")
    else:
        return None

    if isinstance(value, exp.Literal) and not value.is_string and value.this.isdigit():
        return int(value.this)
    return None
