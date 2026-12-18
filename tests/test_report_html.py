"""report_html: the statistics as HTML document of the data mail (P007-S4)"""

import collections
import datetime
import html
import html.parser
import re
import typing

import pytest

from gruenbeck import device, report, report_html, report_sections, report_text

D = datetime.date
Stored = dict[datetime.date, int | str]

MONDAY = D(2026, 11, 23)
WEEK_START = D(2026, 11, 16)
NBSP = "\N{NO-BREAK SPACE}"
DASH = "\N{EN DASH}"
VOID_TAGS = {"meta", "br"}


def stored_days(start: datetime.date, *values: int | str | None) -> Stored:
    """consecutive days from `start`; None leaves a day without a row"""
    return {
        start + datetime.timedelta(days=offset): value
        for offset, value in enumerate(values)
        if value is not None
    }


def fill(first: datetime.date, last: datetime.date, liters: int = 10) -> Stored:
    """every day from `first` to `last` (both included) with the same value"""
    return {
        first + datetime.timedelta(days=offset): liters for offset in range((last - first).days + 1)
    }


def full_data() -> Stored:
    return {
        **fill(D(2025, 1, 1), D(2025, 12, 31), 20),
        **fill(D(2026, 1, 1), D(2026, 11, 15), 30),
        **stored_days(WEEK_START, 100, 200, 150, 120, 300, 90, 140),
    }


def with_gaps() -> Stored:
    stored = {**fill(D(2024, 3, 1), D(2026, 11, 22), 99), **stored_days(WEEK_START, 100, 200)}
    # a day interpolated, 5 days missing in the middle of the data and the last day
    for day in (D(2026, 11, 19), D(2026, 11, 22), *[D(2025, 7, n) for n in range(10, 15)]):
        del stored[day]
    return stored


def stats_of(stored: Stored, today: datetime.date = MONDAY) -> report.Report:
    return report.compute_report(stored, today)


class Page(html.parser.HTMLParser):
    """the HTML of the mail: checks the nesting, collects headings and the cells of tables"""

    def __init__(self, document: str):
        super().__init__(convert_charrefs=True)
        self.stack: list[str] = []
        self.problems: list[str] = []
        self.tags: collections.Counter[str] = collections.Counter()
        self.headings: list[str] = []
        self.tables: list[list[list[str]]] = []
        self.rows: list[tuple[list[str], bool]] = []
        self.classes: set[str] = set()
        self._text: list[str] | None = None
        self._cell: list[str] | None = None
        self.feed(document)
        self.close()
        if self.stack:
            self.problems.append(f"not closed: {self.stack}")

    @typing.override
    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self.tags[tag] += 1
        self.classes.update((dict(attrs).get("class") or "").split())
        if tag == "br":
            self.handle_data(" ")
        if tag not in VOID_TAGS:
            self.stack.append(tag)
        if tag == "table":
            self.tables.append([])
        elif tag == "tr":
            self.tables[-1].append([])
        elif tag in ("td", "th"):
            self._cell = []
        elif tag == "h2":
            self._text = []

    @typing.override
    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self.tags[tag] += 1

    @typing.override
    def handle_endtag(self, tag: str) -> None:
        if not self.stack or self.stack.pop() != tag:
            self.problems.append(f"unexpected </{tag}>")
        if tag in ("td", "th") and self._cell is not None:
            text = "".join(self._cell).replace(NBSP, " ")
            self.tables[-1][-1].append(" ".join(text.split()))
            self._cell = None
        elif tag == "h2" and self._text is not None:
            self.headings.append(" ".join("".join(self._text).split()))
            self._text = None

    @typing.override
    def handle_data(self, data: str) -> None:
        if self._cell is not None:
            self._cell.append(data)
        if self._text is not None:
            self._text.append(data)

    def rows_of(self, columns: int) -> list[list[str]]:
        """the rows with this number of cells of all tables"""
        return [row for table in self.tables for row in table if len(row) == columns]

    def year_rows(self) -> list[list[str]]:
        """the header and the rows of all tables of periods (without the notes below rows)"""
        tables = [table for table in self.tables if table and table[0][:1] == ["Year"]]
        return [row for table in tables for row in table if len(row) > 1]

    def week_table(self) -> list[list[str]]:
        """the two rows of the table of the days of the week: the days and their values"""
        (table,) = [t for t in self.tables if t and t[0] and t[0][0].startswith("Mon ")]
        return table


def page_of(stored: Stored, today: datetime.date = MONDAY) -> tuple[Page, report.Report]:
    stats = stats_of(stored, today)
    return Page(report_html.format_html(stats)), stats


@pytest.mark.parametrize(
    ("low", "high", "total", "mean"),
    [(1, 2, "45", "2"), (2, 3, "75", "3")],
    ids=["1.5", "2.5"],
)
def test_a_mean_of_exactly_half_a_liter_is_rounded_up(
    low: int, high: int, total: str, mean: str
) -> None:
    # September 2026 has 30 days: 15 days with `low` and 15 with `high` liters
    page, _ = page_of(stored_days(D(2026, 9, 1), *[low, high] * 15), D(2026, 10, 5))

    (row,) = [row for row in page.year_rows() if row[:2] == ["2026", f"09-01 {DASH} 09-30"]]
    assert row[2:4] == [total, mean]


# --- document --------------------------------------------------------------------------------


@pytest.mark.parametrize("stored", [full_data(), with_gaps(), {}], ids=["full", "gaps", "empty"])
def test_document_is_well_formed_html_with_inline_css_and_no_external_resource(
    stored: Stored,
) -> None:
    document = report_html.format_html(stats_of(stored))

    page = Page(document)
    assert page.problems == []
    assert document.startswith('<!DOCTYPE html>\n<html lang="en"><head>')
    assert '<meta charset="utf-8">' in document
    assert '<meta name="viewport" content="width=device-width, initial-scale=1">' in document
    assert '<meta name="color-scheme" content="light dark">' in document
    assert page.tags["script"] == 0
    assert page.tags["style"] == 1
    assert not re.search(r"\b(?:src|href)=|url\(|@import|<link|<img", document)
    # the layout is a table of at most 640 px, every element has its style inline
    assert 'width="640"' in document
    assert "max-width:640px" in document
    assert 'role="presentation"' in document
    assert 'style="' in document
    assert document.count("<table") == document.count("</table>")


def test_head_style_only_switches_the_colors_for_a_dark_color_scheme() -> None:
    # with a period that is not complete, so the class of its note is used
    document = report_html.format_html(stats_of(with_gaps()))

    (style,) = re.findall(r"<style>(.*?)</style>", document)
    assert style.startswith("@media (prefers-color-scheme: dark) {")
    classes = set(re.findall(r"\.(gb-[a-z]+)", style))
    assert classes == {"gb-page", "gb-card", "gb-muted", "gb-warn", "gb-rule", "gb-head"}
    # every class of the style sheet is used, and every class of the page has a rule
    page = Page(document)
    assert classes <= page.classes
    assert page.classes <= classes
    # the colors are in the elements too: the page is complete without the style sheet
    assert "background:#ffffff;color:#1f2937" in document


# --- headings and tables ---------------------------------------------------------------------


def test_sections_are_the_ones_of_the_text() -> None:
    page, _ = page_of(full_data())

    assert page.headings == [
        "Last week: week 47/2026, 2026-11-16 .. 2026-11-22",
        "Current month so far: 2026-11-01 .. 2026-11-22",
        "Last month: 2026-10-01 .. 2026-10-31",
        "Year so far: 2026-01-01 .. 2026-11-22",
        "Earlier years as a whole",
    ]


def test_tables_of_the_run_and_the_earlier_years() -> None:
    page, _ = page_of(full_data())

    rows = page.year_rows()
    assert rows[0] == ["Year", "Period", "Total", "Mean", "Diff", "Min", "Max"]
    assert rows[1:3] == [
        ["2026", "11-16 \N{EN DASH} 11-22", "1100", "157", DASH, "90 11-21", "300 11-20"],
        ["2025", "11-17 \N{EN DASH} 11-23", "140", "20", "+686 %", "20 11-17", "20 11-17"],
    ]
    # the earlier years as a whole
    assert ["2025", "01-01 \N{EN DASH} 12-31", "7300", "20", "20 01-01", "20 01-01"] in rows


def test_days_of_the_week_are_a_table_of_seven_columns() -> None:
    page, _ = page_of(full_data())

    heads, values = page.week_table()
    assert heads == [
        f"{name} 11-{day}" for name, day in zip(report.WEEKDAYS, range(16, 23), strict=True)
    ]
    assert values == ["100", "200", "150", "120", "300", "90", "140"]


@pytest.mark.parametrize(
    "stored",
    [
        full_data(),
        with_gaps(),
        fill(D(2026, 1, 1), D(2026, 11, 22)),
        fill(D(2016, 12, 31), D(2026, 11, 22)),
        {},
    ],
)
def test_html_has_the_rows_and_the_notes_of_the_text(stored: Stored) -> None:
    stats = stats_of(stored)
    text = report_text.format_text(stats)
    page = Page(report_html.format_html(stats))

    text_rows = [
        re.split(r"\s{2,}", line.strip())
        for line in text.splitlines()
        if re.match(r"\d{4}  \d\d-\d\d\.\.", line)
    ]
    html_rows = [
        [row[0], row[1].replace(f" {DASH} ", ".."), *row[2:]]
        for row in page.year_rows()
        if re.fullmatch(r"\d{4}", row[0])
    ]
    # the text writes a dash for no value, the HTML an en dash
    text_rows = [
        [cell.replace("-", DASH) if cell == "-" else cell for cell in r] for r in text_rows
    ]
    assert html_rows == text_rows
    assert len(html_rows) >= 4
    # the notes of the tables (the summary has its own note, see the tests of the summary)
    tables = text.partition("\nLast week:")[2]
    notes = [line.strip() for line in tables.splitlines() if line.strip().startswith("incomplete:")]
    html_notes = [row[0] for row in page.rows_of(1) if row[0].startswith("incomplete:")]
    assert html_notes == notes
    # the notes about the earlier years that are left out, and the lines of the legend
    hints = r"\d+ earlier years? not shown\."
    document = report_html.format_html(stats)
    assert re.findall(hints, document) == re.findall(hints, text)
    for line in report_sections.legend(report_sections.sections(stats)):
        assert html.escape(line) in document
        assert line in " ".join(text.split())


def test_interpolated_values_are_marked_and_explained() -> None:
    stored = stored_days(WEEK_START, 100, "-", 300, 300, 300, 300, 300)

    document = report_html.format_html(stats_of(stored))

    page = Page(document)
    _, values = page.week_table()
    assert values[:3] == ["100", "200*", "300"]
    assert page.year_rows()[1][2:] == ["1800*", "257", DASH, "100 11-16", "300 11-18"]
    assert "* includes interpolated days: a gap of up to 3 days between measured days" in document
    assert "Mean: liters per day with a value. Min and Max: measured days only." in document


def test_legend_of_interpolated_days_is_only_there_if_needed() -> None:
    document = report_html.format_html(stats_of(full_data()))

    assert "*" not in document
    assert "includes interpolated" not in document
    assert "Mean: liters per day with a value." in document


def test_missing_days_and_incomplete_periods_are_named() -> None:
    # data from Wednesday to Friday: Monday and Tuesday are before it, the weekend is missing
    stored = stored_days(D(2026, 11, 18), 100, 100, 100)

    page, _ = page_of(stored)

    _, values = page.week_table()
    assert values == [
        f"{DASH} no data",
        f"{DASH} no data",
        "100",
        "100",
        "100",
        f"{DASH} missing",
        f"{DASH} missing",
    ]
    assert "incomplete: 2 days missing, 2 days without data" in [r[0] for r in page.rows_of(1)]
    assert "gb-warn" in page.classes


def test_period_without_values_has_dashes() -> None:
    page, _ = page_of({})

    assert page.year_rows()[1] == ["2026", "11-16 \N{EN DASH} 11-22", *[DASH] * 5]


def test_without_an_earlier_year_every_table_says_so() -> None:
    document = report_html.format_html(stats_of(fill(D(2026, 1, 1), D(2026, 11, 22))))

    assert document.count("No earlier year has enough values for this period.") == 4
    assert "No earlier year has enough values." in document
    assert "2025" not in document


def test_long_history_has_at_most_five_earlier_years_per_table_and_says_what_is_left_out() -> None:
    page, stats = page_of(fill(D(2016, 12, 31), D(2026, 11, 22)))

    years = [row[0] for row in page.year_rows() if re.fullmatch(r"\d{4}", row[0])]
    five = ["2025", "2024", "2023", "2022", "2021"]
    assert years == ["2026", *five] * 4 + five
    document = report_html.format_html(stats)
    assert document.count("4 earlier years not shown.</p>") == 4
    assert document.count("5 earlier years not shown.</p>") == 1
    assert document.count("Earlier years not shown: older than the latest 5") == 1


def test_one_earlier_year_that_is_left_out_is_named_in_the_singular() -> None:
    document = report_html.format_html(stats_of(fill(D(2020, 1, 1), D(2026, 11, 22))))

    assert document.count("1 earlier year not shown.</p>") == 5
    assert "earlier years not shown" not in document


def test_no_current_month_on_the_first_of_a_month_and_no_year_on_the_first_of_january() -> None:
    first_of_month, _ = page_of(fill(D(2026, 1, 1), D(2026, 11, 30)), today=D(2026, 12, 1))
    first_of_year, _ = page_of(fill(D(2025, 1, 1), D(2026, 12, 31)), today=D(2027, 1, 1))

    assert [h.split(":")[0] for h in first_of_month.headings] == [
        "Last week",
        "Last month",
        "Year so far",
        "Earlier years as a whole",
    ]
    assert [h.split(":")[0] for h in first_of_year.headings] == [
        "Last week",
        "Last month",
        "Earlier years as a whole",
    ]


def test_dates_in_a_heading_do_not_break_at_their_hyphens() -> None:
    document = report_html.format_html(stats_of(full_data()))

    assert (
        '<span style="white-space:nowrap;">2026-11-16</span> .. '
        '<span style="white-space:nowrap;">2026-11-22</span>' in document
    )


# --- no charts (P012-S1) ---------------------------------------------------------------------


@pytest.mark.parametrize("stored", [full_data(), with_gaps(), {}], ids=["full", "gaps", "empty"])
def test_document_has_no_image_and_no_address(stored: Stored) -> None:
    document = report_html.format_html(stats_of(stored), ["No data files found to attach."])

    assert "<svg" not in document
    assert "<img" not in document
    assert "http" not in document


# --- notes and failure -----------------------------------------------------------------------


def test_notes_are_paragraphs_at_the_top_and_escaped() -> None:
    document = report_html.format_html(stats_of(full_data()), notes=["No <data> & files"])

    assert "<p" in document
    assert "No &lt;data&gt; &amp; files" in document
    assert "No <data>" not in document
    assert document.index("No &lt;data") < document.index("Last week")


def test_failure_document_has_the_note_and_no_statistics() -> None:
    message = (
        "The statistics could not be calculated: bad <file> & \"x\" 'y'\n"
        "Details are in the log file."
    )

    document = report_html.format_failure_html(message, ["No data files found to attach."])

    page = Page(document)
    assert page.problems == []
    assert (
        "bad &lt;file&gt; &amp; &quot;x&quot; &#x27;y&#x27;<br>Details are in the log file."
        in document
    )
    assert "<file>" not in document
    assert "No data files found to attach." in document
    assert page.tags["th"] == 0
    assert page.headings == []
    assert "statistics not available" in document
    assert "<style>@media (prefers-color-scheme: dark)" in document


def test_cells_of_the_tables_have_no_markup_of_their_own() -> None:
    document = report_html.format_html(stats_of(with_gaps()))

    # all texts come from numbers and dates: no value can bring its own markup
    cells = [cell for table in Page(document).tables for row in table for cell in row]
    assert not [cell for cell in cells if "<" in cell or ">" in cell or "&" in cell]


# --- the summary at the top (P017-S4) ---------------------------------------------------------


def test_summary_is_at_the_top_above_the_notes_and_the_tables() -> None:
    document = report_html.format_html(stats_of(full_data()), ["No data files found to attach."])

    page = Page(document)
    assert page.problems == []
    assert "Run on 2026-11-23, all figures in liters." in document
    for text in (
        "Week 47/2026 (",
        ": 1100 l, 157 l per day</p>",
        "+686 % against week 47/2025 (20 l per day)",
        "No data files found to attach.",
        "Last week: week 47/2026",
    ):
        assert text in document
    order = [
        document.index("Run on 2026-11-23"),
        document.index("Week 47/2026 ("),
        document.index("+686 %"),
        document.index("No data files found to attach."),
        document.index("Last week: week 47/2026"),
    ]
    assert order == sorted(order)


def test_summary_has_the_same_lines_as_the_text() -> None:
    stats = stats_of(
        {**fill(D(2024, 1, 1), D(2025, 12, 31), 100), **fill(WEEK_START, D(2026, 11, 22), 80)}
    )
    summary = report_sections.summary(stats)

    document = report_html.format_html(stats)

    assert len(summary.comparisons) == 2
    for line in summary.comparisons:
        assert f">{line}</p>" in document
    assert "against the average of 2 earlier years (100 l per day)" in document


def test_summary_note_is_a_warning_and_the_dates_do_not_break() -> None:
    document = report_html.format_html(stats_of(stored_days(WEEK_START, 100, 200, "-", 400, 100)))

    assert (
        '<p class="gb-warn" style="margin:4px 0;font-size:12px;color:#b45309;">'
        "incomplete: 2 days missing; 1 day interpolated</p>"
    ) in document
    assert (
        'Week 47/2026 (<span style="white-space:nowrap;">2026-11-16</span> .. '
        '<span style="white-space:nowrap;">2026-11-22</span>): 1100 l, 220 l per day'
    ) in document


def test_summary_without_comparison_and_note_is_one_line() -> None:
    document = report_html.format_html(stats_of(fill(WEEK_START, D(2026, 11, 22), 80)))

    assert "560 l, 80 l per day</p>" in document
    assert "against" not in document.split("Last week")[0]
    assert "gb-warn" not in document.split("Last week")[0].split("</style>")[1]


# --- the column "Diff" (P017-S5) --------------------------------------------------------------


def test_the_tables_that_compare_have_the_column_diff_and_the_years_table_has_not() -> None:
    page, _ = page_of(full_data())

    heads = [row for row in page.year_rows() if row[0] == "Year"]
    compared = ["Year", "Period", "Total", "Mean", "Diff", "Min", "Max"]
    assert heads == [compared] * 4 + [["Year", "Period", "Total", "Mean", "Min", "Max"]]


def test_the_note_of_an_incomplete_period_spans_all_columns_of_its_table() -> None:
    document = report_html.format_html(stats_of(with_gaps()))

    spans = re.findall(r'colspan="(\d)"', document)
    assert set(spans) == {"6", "7"}
    page = Page(document)
    assert page.problems == []


def test_a_deviation_is_one_word_and_the_dates_in_the_cells_do_not_break() -> None:
    document = report_html.format_html(stats_of(full_data()))

    assert f"+686{NBSP}%</td>" in document
    assert (
        f'<span style="white-space:nowrap;">11-16</span>{NBSP}{DASH} '
        '<span style="white-space:nowrap;">11-22</span></td>'
    ) in document
    # the day of the minimum and maximum: a line break only between the value and the day
    assert (
        '300 <span style="white-space:nowrap;"><span class="gb-muted" '
        'style="font-size:11px;color:#6b7280;">11-20</span></span></td>'
    ) in document


# --- the block "Device" (P017-S6) -------------------------------------------------------------


def test_device_block_is_a_section_before_the_tables() -> None:
    stats = stats_of(full_data())

    document = report_html.format_html(stats, status=device.DeviceStatus(99, 118))

    page = Page(document)
    assert page.problems == []
    assert page.headings[:2] == ["Device", "Last week: week 47/2026, 2026-11-16 .. 2026-11-22"]
    assert ">Salt supply for 99 days</p>" in document
    assert ">Next maintenance in 118 days</p>" in document
    assert "Warning" not in document


def test_device_warnings_are_at_the_top_in_the_warning_color() -> None:
    stats = stats_of(full_data())

    document = report_html.format_html(stats, status=device.DeviceStatus(3, 14))

    warning = '<p class="gb-warn" style="margin:4px 0;font-size:12px;color:#b45309;">'
    assert f"{warning}Warning: salt supply for 3 days only.</p>" in document
    assert f"{warning}Warning: maintenance due in 14 days.</p>" in document
    assert document.index("Warning: salt") < document.index(">Device</h2>")


def test_html_without_a_device_state_has_no_block() -> None:
    page, _ = page_of(full_data())

    assert "Device" not in page.headings


def test_failure_document_keeps_the_warnings_and_the_block_of_the_device() -> None:
    document = report_html.format_failure_html(
        "The statistics failed.", ["No data files found to attach."], device.DeviceStatus(3, 118)
    )

    page = Page(document)
    assert page.problems == []
    assert page.headings == ["Device"]
    order = [
        document.index("Warning: salt supply for 3 days only."),
        document.index("No data files found to attach."),
        document.index(">Device</h2>"),
        document.index("The statistics failed."),
    ]
    assert order == sorted(order)
