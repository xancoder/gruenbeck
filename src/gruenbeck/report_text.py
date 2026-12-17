"""
the statistics as plain text for the data mail (ASCII, at most 78 characters per line)

format_text() draws the sections of report_sections as tables; the HTML part is report_html.
"""

import collections.abc
import textwrap

from gruenbeck import report, report_sections
from gruenbeck.report import Day, DayStatus, Period, Report

# the columns of a table are this wide whatever the values are (up to 7 digits of liters)
TABLE_ROW = "{year:<4}  {period:<12}  {total:>8}  {mean:>5}  {minimum:>11}  {maximum:>11}"
TABLE_HEADER = TABLE_ROW.format(
    year="Year", period="Period", total="Total ", mean="Mean", minimum="Min", maximum="Max"
)
TABLE_RULE = TABLE_ROW.format(
    year="-" * 4, period="-" * 12, total="-" * 8, mean="-" * 5, minimum="-" * 11, maximum="-" * 11
)
# a note about an incomplete period is indented to the column "Period"
NOTE_INDENT = " " * 6


def format_text(stats: Report, notes: collections.abc.Sequence[str] = ()) -> str:
    """
    the statistics as plain text for the data mail (ASCII, at most 78 characters per line)

    The summary of the last week, the notes, then the last week with every day and tables of
    the week, the current and the last month and the year so far, each with the same period
    of the earlier years, and the earlier years as a whole. A period with missing days or
    days without data is marked as incomplete with their number; a total with interpolated
    days has a `*`.
    :param notes: texts below the summary (e.g. that no data files are attached)
    """
    sections = report_sections.sections(stats)
    parts = [_text_summary(report_sections.summary(stats))]
    parts += [textwrap.fill(note, 78) for note in notes]
    parts += [_text_section(section) for section in sections]
    # only the legend of the interpolated days is longer than a line
    legend = [
        textwrap.fill(line, 78, subsequent_indent="  ") for line in report_sections.legend(sections)
    ]
    parts.append("\n".join(legend))
    return "\n\n".join(parts) + "\n"


def _text_summary(summary: report_sections.Summary) -> str:
    """the week at a glance; a date is never broken at its hyphens"""

    def fill(text: str, indent: str) -> str:
        return textwrap.fill(
            text,
            78,
            initial_indent=indent,
            subsequent_indent=indent + "  ",
            break_on_hyphens=False,
            break_long_words=False,
        )

    lines = [fill(summary.headline, "")]
    lines += [fill(line, "  ") for line in (*summary.comparisons, summary.note) if line]
    lines += ["", fill(summary.run, "")]
    return "\n".join(lines)


def _text_section(section: report_sections.Section) -> str:
    lines = [section.title, ""]
    if section.daily is not None:
        lines += [_day_line(day) for day in section.daily.days]
        lines.append("")
    if section.periods:
        lines += _table(section.periods)
        if section.note:
            lines += ["", textwrap.fill(section.note, 78)]
    elif section.note:
        lines.append(textwrap.fill(section.note, 78))
    return "\n".join(lines)


def _day_line(day: Day) -> str:
    label = f"  {report.WEEKDAYS[day.date.weekday()]} {day.date.isoformat()}"
    if day.liters is None:
        note = "  missing" if day.status is DayStatus.MISSING else "  no data"
        return f"{label}  {'-':>7} {note}"
    mark = "*" if day.status is DayStatus.INTERPOLATED else " "
    return f"{label}  {day.liters:>7}{mark}".rstrip()


def _table(periods: collections.abc.Sequence[Period]) -> list[str]:
    lines = [TABLE_HEADER, TABLE_RULE]
    for period in periods:
        lines.append(_table_row(period).rstrip())
        note = report_sections.incomplete_note(period)
        if note:
            lines.append(NOTE_INDENT + note)
    return lines


def _table_row(period: Period) -> str:
    liters = report_sections.period_mean(period)
    if period.total is None or liters is None:
        total, mean = f"{'-':>7} ", "-"
    else:
        total = f"{period.total:>7}{'*' if period.interpolated else ' '}"
        mean = str(liters)
    return TABLE_ROW.format(
        year=period.year,
        period=f"{period.start:%m-%d}..{period.end:%m-%d}",
        total=total,
        mean=mean,
        minimum=_extreme(period.minimum),
        maximum=_extreme(period.maximum),
    )


def _extreme(day: Day | None) -> str:
    if day is None or day.liters is None:
        return "-"
    return f"{day.liters:>5} {day.date:%m-%d}"
