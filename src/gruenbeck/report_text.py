"""
the statistics as plain text for the data mail (ASCII, at most 78 characters per line)

format_text() draws the sections of report_sections as tables; format_failure_text() is the
text without statistics. The HTML part is report_html.
"""

import collections.abc
import textwrap

from gruenbeck import report, report_sections
from gruenbeck.device import DeviceStatus
from gruenbeck.report import Day, DayStatus, Period, Report

# the columns of a table are this wide whatever the values are (up to 7 digits of liters); the
# column "Diff" is left out of a table that does not compare (see Section.diffs)
TABLE_ROW = "{year:<4}  {period:<12}  {total:>8}  {mean:>5}{diff}  {minimum:>11}  {maximum:>11}"
# the column "Diff" with the two spaces before it, up to "+9999 %"
DIFF_CELL = "  {:>7}"
# a note about an incomplete period is indented to the column "Period"
NOTE_INDENT = " " * 6


def format_text(
    stats: Report,
    notes: collections.abc.Sequence[str] = (),
    status: DeviceStatus | None = None,
) -> str:
    """
    the statistics as plain text for the data mail (ASCII, at most 78 characters per line)

    The summary of the last week, the notes and the block "Device", then the last week with
    every day and tables of the week, the current and the last month and the year so far, each
    with the same period of the earlier years and the deviation from them, and the earlier
    years as a whole. A period with missing days or days without data is marked as incomplete
    with their number; a total with interpolated days has a `*`.
    :param notes: texts below the summary (e.g. that no data files are attached)
    :param status: the state of the device, None if it was not asked (no block "Device")
    """
    sections = report_sections.sections(stats)
    parts = [_text_summary(report_sections.summary(stats, status))]
    parts += [textwrap.fill(note, 78) for note in notes]
    if status is not None:
        parts.append(_text_device(report_sections.device_section(status)))
    parts += [_text_section(section) for section in sections]
    # a long line of the legend is wrapped
    legend = [
        textwrap.fill(line, 78, subsequent_indent="  ") for line in report_sections.legend(sections)
    ]
    parts.append("\n".join(legend))
    return "\n\n".join(parts) + "\n"


def format_failure_text(
    intro: str,
    message: str,
    notes: collections.abc.Sequence[str] = (),
    status: DeviceStatus | None = None,
) -> str:
    """
    the text of a data mail whose statistics could not be calculated; the warnings and the
    block of the device stay, they do not depend on the statistics
    """
    device = None if status is None else report_sections.device_section(status)
    parts = [intro]
    if device is not None and device.warnings:
        parts.append("\n".join(device.warnings))
    parts += notes
    if device is not None:
        parts.append(_text_device(device))
    parts.append(message)
    return "\n\n".join(parts)


def _text_device(device: report_sections.DeviceSection) -> str:
    return "\n".join([report_sections.DEVICE_TITLE, "", *(f"  {line}" for line in device.lines)])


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
    details = (*summary.comparisons, summary.note, *summary.warnings)
    lines += [fill(line, "  ") for line in details if line]
    lines += ["", fill(summary.run, "")]
    return "\n".join(lines)


def _text_section(section: report_sections.Section) -> str:
    lines = [section.title, ""]
    if section.daily is not None:
        lines += [_day_line(day) for day in section.daily.days]
        lines.append("")
    if section.periods:
        lines += _table(section.periods, section.diffs)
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


def _table(
    periods: collections.abc.Sequence[Period], diffs: collections.abc.Sequence[str | None] | None
) -> list[str]:
    cells = [""] * len(periods) if diffs is None else [DIFF_CELL.format(d or "-") for d in diffs]
    lines = [_table_header(diffs is not None), _table_rule(diffs is not None)]
    for period, diff in zip(periods, cells, strict=True):
        lines.append(_table_row(period, diff).rstrip())
        note = report_sections.incomplete_note(period)
        if note:
            lines.append(NOTE_INDENT + note)
    return lines


def _table_header(with_diff: bool) -> str:
    return TABLE_ROW.format(
        year="Year",
        period="Period",
        total="Total ",
        mean="Mean",
        diff=DIFF_CELL.format("Diff") if with_diff else "",
        minimum="Min",
        maximum="Max",
    )


def _table_rule(with_diff: bool) -> str:
    return TABLE_ROW.format(
        year="-" * 4,
        period="-" * 12,
        total="-" * 8,
        mean="-" * 5,
        diff=DIFF_CELL.format("-" * 7) if with_diff else "",
        minimum="-" * 11,
        maximum="-" * 11,
    )


def _table_row(period: Period, diff: str) -> str:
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
        diff=diff,
        minimum=_extreme(period.minimum),
        maximum=_extreme(period.maximum),
    )


def _extreme(day: Day | None) -> str:
    if day is None or day.liters is None:
        return "-"
    return f"{day.liters:>5} {day.date:%m-%d}"
