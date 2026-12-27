"""Pick how the staff page shows a query result: bar chart, line chart or table (4.5).

Simple rules on the SHAPE of the result decide, not the model: no model call, the same
answer every time, and every rule has a test. The page (4.7) always shows the table;
this only decides whether a chart is drawn above it.

A chart is drawn only for the simplest shape: two columns, one label and one number.
The rules, in order (the first one that matches wins):

1. not exactly 2 columns with different names -> table  (which label? which number?)
2. fewer than 2 rows                          -> table  (nothing to compare)
3. a missing value (NULL) anywhere            -> table  (a bar without a name or height)
4. not one number column + one label column   -> table  (a label is text or a date)
5. the same label twice                       -> table  (a chart would merge them silently)
6. the label is a date                        -> line   (a trend over time)
7. the label is text, at most MAX_BARS rows   -> bar    (compare categories)
   the label is text, more rows               -> table  (the labels would overlap)

Why exactly one number column: in "month, orders, revenue_jod" both lines would share
one axis, so orders (~30) would look flat next to revenue (~30,000). And picking "the
first number column" could draw an id such as product_id. The table shows these fully.
"""

from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Any, Literal

# More bars than this and the labels overlap, so the table reads better. Our data has
# 8 categories and 12 cities, and "top N" questions usually ask for 5 or 10.
MAX_BARS = 20

ChartKind = Literal["bar", "line", "table"]
ColumnKind = Literal["number", "date", "text", "other"]

# Column kinds that can name a bar or a point on the time axis.
LABEL_KINDS: tuple[ColumnKind, ...] = ("text", "date")


@dataclass(frozen=True)
class ChartSpec:
    """What to draw: the chart type and which column goes on which axis.

    For "table" there are no axes (x and y are None). For "bar" and "line", x is the
    label column (names or dates) and y the number column. Bars keep the order of the
    rows, because the query's ORDER BY means something ("top 5 by revenue").
    """

    kind: ChartKind
    x: str | None = None
    y: str | None = None


TABLE_ONLY = ChartSpec(kind="table")


def choose_chart(columns: tuple[str, ...], rows: tuple[tuple[Any, ...], ...]) -> ChartSpec:
    """Apply the rules from the module docstring to one query result."""
    # Rule 1. Different names, because the page picks the chart's columns by name.
    if len(columns) != 2 or columns[0] == columns[1]:
        return TABLE_ONLY
    # Rule 2.
    if len(rows) < 2:
        return TABLE_ONLY
    # Rule 3.
    if any(value is None for row in rows for value in row):
        return TABLE_ONLY

    # Rule 4: find which column is the label and which is the number.
    first_kind = column_kind(column_values(rows, 0))
    second_kind = column_kind(column_values(rows, 1))
    if second_kind == "number" and first_kind in LABEL_KINDS:
        label_index, number_index, label_kind = 0, 1, first_kind
    elif first_kind == "number" and second_kind in LABEL_KINDS:
        label_index, number_index, label_kind = 1, 0, second_kind
    else:
        return TABLE_ONLY

    # Rule 5.
    labels = column_values(rows, label_index)
    if len(set(labels)) != len(labels):
        return TABLE_ONLY

    x, y = columns[label_index], columns[number_index]
    # Rule 6.
    if label_kind == "date":
        return ChartSpec(kind="line", x=x, y=y)
    # Rule 7.
    if len(rows) <= MAX_BARS:
        return ChartSpec(kind="bar", x=x, y=y)
    return TABLE_ONLY


def column_values(rows: tuple[tuple[Any, ...], ...], index: int) -> list[Any]:
    """All values of one column, top to bottom."""
    return [row[index] for row in rows]


def column_kind(values: list[Any]) -> ColumnKind:
    """What one column holds, judged from its values (Python types from psycopg).

    Postgres gives each column a single type, so all values agree; we still check every
    one instead of trusting the first. Called only with at least one value (rule 2).
    """
    if all(is_number(value) for value in values):
        return "number"
    # A datetime is also a date in Python (subclass), so timestamps count here too.
    if all(isinstance(value, date) for value in values):
        return "date"
    if all(isinstance(value, str) for value in values):
        return "text"
    return "other"  # e.g. booleans, intervals (timedelta), times of day


def is_number(value: Any) -> bool:
    """A quantity we can draw: int (bigint, count), Decimal (numeric), float.

    bool is excluded on purpose: in Python True is an int (True + True == 2), but a
    yes/no column isn't a quantity.
    """
    if isinstance(value, bool):
        return False
    return isinstance(value, int | float | Decimal)
