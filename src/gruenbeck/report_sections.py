"""
the sections of the data mail: what the text and the HTML part both show

summary() is the head of the mail: the last week at a glance, with its deviation from the
earlier years. sections() turns a Report into the parts below it (the week with every day,
the tables of the periods with the same period of the earlier years, the earlier years as a
whole), with the notes and the legend. subject_suffix() is the week for the subject of the
mail. The text (report_text) and the HTML (report_html) only differ in how they draw them,
so the contents exist once, here.
"""

import collections.abc
import dataclasses

from gruenbeck.report import (
    MAX_COMPARED_YEARS,
    MAX_INTERPOLATED_GAP,
    Comparison,
    Period,
    Report,
)

NO_EARLIER_YEAR_TEXT = "No earlier year has enough values for this period."
NO_EARLIER_YEARS_TEXT = "No earlier year has enough values."
# keep "half" in step with MIN_COVERAGE
OMITTED_YEARS_TEXT = (
    "{count} earlier {years} not shown (older than the latest {latest},"
    " or with values on less than half of the days)."
)
LEGEND_INTERPOLATED = (
    "* includes interpolated days: a gap of up to {gap} days between measured days is filled"
    " with a straight line (whole liters), not stored in the data files."
)
LEGEND_BASIS = "Mean: liters per day with a value. Min and Max: measured days only."


@dataclasses.dataclass(frozen=True)
class Section:
    """
    a part of the statistics: the period of the run and the same period of earlier years

    :param key: week, current-month, last-month, year or years
    :param periods: the period of the run first, then the earlier years; the earlier years
        as a whole in the section "years"
    :param daily: the week with every day
    :param note: a note below the table; the only content if there are no periods
    """

    key: str
    title: str
    periods: tuple[Period, ...]
    daily: Period | None = None
    note: str | None = None


@dataclasses.dataclass(frozen=True)
class Summary:
    """
    the head of the data mail: the last week at a glance (plain texts, ASCII)

    :param headline: the week with its period, its total and its mean per day
    :param comparisons: the deviation of the mean per day from the same week of the latest
        earlier year shown, and from the average of all the earlier years shown (only if there
        are several); a line that cannot be calculated is left out
    :param note: what the figures of the week lack (days missing, without data, interpolated)
    :param run: the day of the run and the unit of the figures
    """

    headline: str
    comparisons: tuple[str, ...]
    note: str | None
    run: str


def summary(report: Report) -> Summary:
    """the last week at a glance, for the top of the text and of the HTML"""
    week = report.week.current
    mean = period_mean(week)
    if week.total is None or mean is None:
        figures = "no values"
    else:
        figures = f"{week.total} l, {mean} l per day"
    note = incomplete_note(week)
    if week.interpolated:
        interpolated = f"{_days(week.interpolated)} interpolated"
        note = f"{note}; {interpolated}" if note else interpolated
    return Summary(
        headline=f"Week {_week_label(week)} ({_range(week)}): {figures}",
        comparisons=_comparison_lines(report.week),
        note=note,
        run=f"Run on {report.today.isoformat()}, all figures in liters.",
    )


def subject_suffix(report: Report) -> str:
    """the last week for the subject of the data mail, e.g. week 47/2026: 707 l"""
    week = report.week.current
    figures = "no values" if week.total is None else f"{week.total} l"
    return f"week {_week_label(week)}: {figures}"


def deviation_percent(current: Period, earlier: collections.abc.Sequence[Period]) -> int | None:
    """
    how far the mean per day of `current` is from the mean per day of the earlier periods, in
    whole percent: -18 means 18 % less per day than before

    The mean is the one of the tables (liters per day with a value, interpolated days
    included). The earlier periods count as one: their total over the number of their days
    with a value, so the average of several years is not the average of their means. The
    result is exact (whole numbers only) and rounded half up like the means: 2.5 gives 3 and
    -2.5 gives -2.
    :param earlier: one period, or several (the earlier years of a comparison)
    :return: None if one side has no day with a value, or the earlier mean is 0 (no percent
        of nothing)
    """
    now = _pooled([current])
    before = _pooled(earlier)
    if now is None or before is None or before[0] == 0:
        return None
    total, days = now
    earlier_total, earlier_days = before
    # total / days / (earlier_total / earlier_days) - 1, in percent, as one fraction
    numerator = 100 * (total * earlier_days - earlier_total * days)
    denominator = earlier_total * days
    return (2 * numerator + denominator) // (2 * denominator)


def _pooled(periods: collections.abc.Sequence[Period]) -> tuple[int, int] | None:
    """the total liters and the number of the days with a value of all periods, None without"""
    total = days = 0
    for period in periods:
        valued = _valued_days(period)
        if period.total is not None and valued:
            total += period.total
            days += valued
    return (total, days) if days else None


def _comparison_lines(comparison: Comparison) -> tuple[str, ...]:
    """the summary lines about the earlier years of the week; a year without a mean is skipped"""
    lines = []
    shown = comparison.previous
    if not shown:
        return ()
    latest = shown[0]
    percent = deviation_percent(comparison.current, [latest])
    latest_mean = period_mean(latest)
    if percent is not None and latest_mean is not None:
        lines.append(
            f"{_signed(percent)} against week {_week_label(latest)} ({latest_mean} l per day)"
        )
    pooled = _pooled(shown)
    percent = deviation_percent(comparison.current, shown)
    if len(shown) > 1 and percent is not None and pooled is not None:
        lines.append(
            f"{_signed(percent)} against the average of {len(shown)} earlier years"
            f" ({mean_liters(*pooled)} l per day)"
        )
    return tuple(lines)


def _signed(percent: int) -> str:
    """a deviation as text: "+5 %", "-18 %", "0 %" (the sign is the ASCII hyphen)"""
    return "0 %" if percent == 0 else f"{percent:+d} %"


def _week_label(week: Period) -> str:
    """the week number and the ISO year of a week, e.g. "47/2026" (Period.year is the same)"""
    iso_year, iso_week, _ = week.start.isocalendar()
    return f"{iso_week}/{iso_year}"


def sections(report: Report) -> list[Section]:
    """the sections of the data mail, in order; the same for the text and the HTML part"""
    week = report.week.current
    parts = [
        _comparison_section(
            "week", f"Last week: week {_week_label(week)}, {_range(week)}", report.week, week
        )
    ]
    if report.current_month is not None:
        title = f"Current month so far: {_range(report.current_month.current)}"
        parts.append(_comparison_section("current-month", title, report.current_month))
    title = f"Last month: {_range(report.last_month.current)}"
    parts.append(_comparison_section("last-month", title, report.last_month))
    if report.year_to_date is not None:
        title = f"Year so far: {_range(report.year_to_date.current)}"
        parts.append(_comparison_section("year", title, report.year_to_date))
    parts.append(
        Section(
            "years",
            "Earlier years as a whole",
            report.previous_years,
            note=_earlier_years_note(
                bool(report.previous_years), report.omitted_previous_years, NO_EARLIER_YEARS_TEXT
            ),
        )
    )
    return parts


def _comparison_section(
    key: str, title: str, comparison: Comparison, daily: Period | None = None
) -> Section:
    return Section(
        key,
        title,
        (comparison.current, *comparison.previous),
        daily,
        _earlier_years_note(bool(comparison.previous), comparison.omitted, NO_EARLIER_YEAR_TEXT),
    )


def _earlier_years_note(shown: bool, omitted: int, nothing_to_show: str) -> str | None:
    """
    the note below a table about the earlier years that are not in it
    :param shown: the table has earlier years
    :param omitted: the number of earlier years with values that are left out
    :param nothing_to_show: the note if the table has no earlier year
    """
    if not shown:
        return nothing_to_show
    if omitted:
        return OMITTED_YEARS_TEXT.format(
            count=omitted,
            years="year is" if omitted == 1 else "years are",
            latest=MAX_COMPARED_YEARS,
        )
    return None


def _range(period: Period) -> str:
    return f"{period.start.isoformat()} .. {period.end.isoformat()}"


def incomplete_note(period: Period) -> str | None:
    parts = []
    if period.missing:
        parts.append(f"{_days(period.missing)} missing")
    if period.no_data:
        parts.append(f"{_days(period.no_data)} without data")
    return f"incomplete: {', '.join(parts)}" if parts else None


def mean_liters(total: int, days: int) -> int:
    """
    total / days in whole liters, rounded half up like the interpolated days (report._between);
    exact with whole numbers, not over a float (whose format rounds half to even: 2.5 -> 2)
    """
    return (2 * total + days) // (2 * days)


def period_mean(period: Period) -> int | None:
    """
    the Mean of the tables: liters per day with a value (measured or interpolated) in whole
    liters, see mean_liters(); None without such a day
    """
    days = _valued_days(period)
    if period.total is None or not days:
        return None
    return mean_liters(period.total, days)


def _valued_days(period: Period) -> int:
    """the number of days with a value, measured or interpolated"""
    return sum(1 for day in period.days if day.liters is not None)


def _days(count: int) -> str:
    return f"{count} day" if count == 1 else f"{count} days"


def _interpolated_legend() -> str:
    return LEGEND_INTERPOLATED.format(gap=MAX_INTERPOLATED_GAP)


def legend(parts: list[Section]) -> list[str]:
    """the lines of the legend below the tables: the one about interpolated days only if needed"""
    lines = [LEGEND_BASIS]
    if any(period.interpolated for section in parts for period in section.periods):
        lines.insert(0, _interpolated_legend())
    return lines
