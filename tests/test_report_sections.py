"""report_sections: the contents the text and the HTML part of the data mail share"""

import datetime

import pytest

from gruenbeck import device, report, report_sections

D = datetime.date
Stored = dict[datetime.date, int | str]


def fill(first: datetime.date, last: datetime.date, liters: int = 10) -> Stored:
    """every day from `first` to `last` (both included) with the same value"""
    return {
        first + datetime.timedelta(days=offset): liters for offset in range((last - first).days + 1)
    }


def sections_of(stored: Stored, today: datetime.date) -> list[report_sections.Section]:
    return report_sections.sections(report.compute_report(stored, today))


def period_with(missing: int = 0, no_data: int = 0) -> report.Period:
    return report.Period(
        year=2026,
        start=D(2026, 11, 1),
        end=D(2026, 11, 7),
        days=(),
        total=None,
        mean=None,
        minimum=None,
        maximum=None,
        measured=0,
        interpolated=0,
        missing=missing,
        no_data=no_data,
    )


def test_sections_come_in_a_fixed_order() -> None:
    stored = fill(D(2025, 1, 1), D(2026, 11, 22))

    found = sections_of(stored, D(2026, 11, 23))

    assert [section.key for section in found] == [
        "week",
        "current-month",
        "last-month",
        "year",
        "years",
    ]
    assert found[0].title == "Last week: week 47/2026, 2026-11-16 .. 2026-11-22"
    assert found[0].daily is not None
    assert [section.daily for section in found[1:]] == [None] * 4
    assert found[1].title == "Current month so far: 2026-11-01 .. 2026-11-22"
    assert found[2].title == "Last month: 2026-10-01 .. 2026-10-31"
    assert found[3].title == "Year so far: 2026-01-01 .. 2026-11-22"
    assert found[4].title == "Earlier years as a whole"


def test_there_is_no_current_month_on_the_1st_and_no_year_on_1_january() -> None:
    stored = fill(D(2025, 1, 1), D(2026, 11, 30))

    on_the_first = sections_of(stored, D(2026, 12, 1))
    on_new_year = sections_of(fill(D(2024, 1, 1), D(2025, 12, 31)), D(2026, 1, 1))

    assert "current-month" not in [section.key for section in on_the_first]
    assert "year" not in [section.key for section in on_new_year]


def test_on_the_second_day_of_a_month_the_current_month_has_its_first_day() -> None:
    found = sections_of(fill(D(2025, 1, 1), D(2026, 12, 1)), D(2026, 12, 2))

    (current_month,) = [section for section in found if section.key == "current-month"]
    assert current_month.title == "Current month so far: 2026-12-01 .. 2026-12-01"
    assert current_month.periods[0].total == 10


def test_a_section_has_the_period_of_the_run_first_then_the_earlier_years() -> None:
    found = sections_of(fill(D(2024, 1, 1), D(2026, 11, 22)), D(2026, 11, 23))

    week = found[0]
    assert [period.year for period in week.periods] == [2026, 2025, 2024]
    assert week.note is None


def test_note_if_no_earlier_year_has_enough_values() -> None:
    found = sections_of(fill(D(2026, 1, 1), D(2026, 11, 22)), D(2026, 11, 23))

    assert found[0].note == "No earlier year has enough values for this period."
    assert found[-1].note == "No earlier year has enough values."
    assert found[-1].periods == ()


@pytest.mark.parametrize(
    ("first_year", "note"),
    [
        (2020, "1 earlier year not shown."),
        (2018, "3 earlier years not shown."),
    ],
)
def test_note_about_the_earlier_years_that_are_left_out(first_year: int, note: str) -> None:
    found = sections_of(fill(D(first_year, 1, 1), D(2026, 11, 22)), D(2026, 11, 23))

    assert found[-1].note == note
    assert found[-1].omitted == 2021 - first_year
    assert len(found[-1].periods) == 5
    # the reason is in the legend
    assert report_sections.legend(found)[-1] == (
        "Earlier years not shown: older than the latest 5, or with values on less than half of"
        " the days."
    )


@pytest.mark.parametrize(
    ("missing", "no_data", "note"),
    [
        (0, 0, None),
        (1, 0, "incomplete: 1 day missing"),
        (3, 0, "incomplete: 3 days missing"),
        (0, 1, "incomplete: 1 day without data"),
        (2, 5, "incomplete: 2 days missing, 5 days without data"),
    ],
)
def test_incomplete_note_names_the_days(missing: int, no_data: int, note: str | None) -> None:
    assert report_sections.incomplete_note(period_with(missing, no_data)) == note


@pytest.mark.parametrize(
    ("total", "days", "mean"),
    [
        (0, 1, 0),
        (7, 7, 1),
        (15, 30, 1),  # 0.5
        (45, 30, 2),  # 1.5
        (75, 30, 3),  # 2.5: half up, not half to even
        (10, 4, 3),  # 2.5
        (14, 4, 4),  # 3.5
        (44, 30, 1),  # 1.47
        (1100, 7, 157),
    ],
)
def test_mean_liters_rounds_half_up(total: int, days: int, mean: int) -> None:
    assert report_sections.mean_liters(total, days) == mean


def test_period_mean_counts_the_interpolated_days_and_rounds_half_up() -> None:
    # 11-17 interpolated (3), 11-22 missing: 2 + 3 + 4 + 2 + 2 + 2 = 15 liters on 6 days
    stored = {**fill(D(2026, 11, 1), D(2026, 11, 15), 2), D(2026, 11, 16): 2}
    stored.update({D(2026, 11, 18): 4, D(2026, 11, 19): 2, D(2026, 11, 20): 2})
    stored[D(2026, 11, 21)] = 2

    week = sections_of(stored, D(2026, 11, 23))[0].periods[0]

    assert (week.start, week.total, week.interpolated, week.missing) == (
        D(2026, 11, 16),
        15,
        1,
        1,
    )
    assert week.mean == 2.5
    assert report_sections.period_mean(week) == 3


def test_period_mean_without_a_day_with_a_value_is_none() -> None:
    assert report_sections.period_mean(period_with(no_data=7)) is None


def test_legend_explains_interpolated_days_only_if_a_shown_period_has_some() -> None:
    complete = fill(D(2025, 1, 1), D(2026, 11, 22))
    with_gap = {day: value for day, value in complete.items() if day != D(2026, 11, 18)}

    plain = report_sections.legend(sections_of(complete, D(2026, 11, 23)))
    explained = report_sections.legend(sections_of(with_gap, D(2026, 11, 23)))

    assert plain == [report_sections.LEGEND_BASIS, report_sections.LEGEND_DIFF]
    assert explained == [
        "* includes interpolated days: a gap of up to 3 days between measured days is filled"
        " with a straight line (whole liters), not stored in the data files.",
        report_sections.LEGEND_BASIS,
        report_sections.LEGEND_DIFF,
    ]


# --- the summary of the week and the deviation from the earlier years (P017-S4) ---------------


def week_stored(year: int, *values: int | str) -> Stored:
    """the values of the days of week 47 of the year, from its Monday on"""
    start = D.fromisocalendar(year, 47, 1)
    return {start + datetime.timedelta(days=offset): value for offset, value in enumerate(values)}


def week_of(*years: Stored) -> report.Comparison:
    """the comparison of the week of 2026-11-16 with the weeks of the other stored years"""
    stored: Stored = {}
    for year in years:
        stored.update(year)
    return report.compute_report(stored, D(2026, 11, 23)).week


def summary_of(*years: Stored) -> report_sections.Summary:
    stored: Stored = {}
    for year in years:
        stored.update(year)
    return report_sections.summary(report.compute_report(stored, D(2026, 11, 23)))


def test_deviation_is_the_percent_of_the_mean_per_day() -> None:
    week = week_of(week_stored(2026, *[80] * 7), week_stored(2025, *[100] * 7))

    assert report_sections.deviation_percent(week.current, week.previous) == -20
    assert report_sections.deviation_percent(week.previous[0], [week.current]) == 25


def test_deviation_is_rounded_half_up_and_exact() -> None:
    # +2.5 %, -2.5 %: 41 and 39 l per day against 40 l per day
    higher = week_of(week_stored(2026, *[41] * 7), week_stored(2025, *[40] * 7))
    lower = week_of(week_stored(2026, *[39] * 7), week_stored(2025, *[40] * 7))
    # +2.14 %: 286 l against 280 l
    below_half = week_of(week_stored(2026, *[40] * 6, 46), week_stored(2025, *[40] * 7))

    assert report_sections.deviation_percent(higher.current, higher.previous) == 3
    # half up: -2.5 is -2, not -3
    assert report_sections.deviation_percent(lower.current, lower.previous) == -2
    assert report_sections.deviation_percent(below_half.current, below_half.previous) == 2


def test_deviation_of_several_years_is_their_total_over_their_days_with_a_value() -> None:
    # 2025: 7 days of 100 l, 2024: 4 days of 10 l (3 days missing): 740 l on 11 days, 67 l per
    # day, not the 55 l of the average of the two means
    week = week_of(
        week_stored(2026, *[67] * 7),
        week_stored(2025, *[100] * 7),
        week_stored(2024, 10, 10, 10, 10),
    )

    assert len(week.previous) == 2
    assert report_sections.deviation_percent(week.current, week.previous) == 0
    assert report_sections.deviation_percent(week.current, week.previous[:1]) == -33


def test_deviation_counts_the_interpolated_days_like_the_mean_does() -> None:
    # 2025: 100, (interpolated 200), 300 and four more days of 100: 1000 l on 7 days
    earlier = week_stored(2025, 100, "-", 300, 100, 100, 100, 100)
    week = week_of(week_stored(2026, *[143] * 7), earlier)

    assert week.previous[0].interpolated == 1
    assert report_sections.period_mean(week.previous[0]) == 143
    assert report_sections.deviation_percent(week.current, week.previous) == 0


def test_no_deviation_without_a_mean_on_one_side_or_from_a_mean_of_0() -> None:
    nothing = week_of(week_stored(2025, *[100] * 7))
    zero = week_of(week_stored(2026, *[5] * 7), week_stored(2025, *[0] * 7))

    assert nothing.current.total is None
    assert report_sections.deviation_percent(nothing.current, nothing.previous) is None
    assert report_sections.deviation_percent(zero.current, zero.previous) is None
    assert report_sections.deviation_percent(zero.current, []) is None
    # the other way round it is a plain -100 %
    assert report_sections.deviation_percent(zero.previous[0], [zero.current]) == -100


def test_summary_names_the_week_its_total_and_the_deviation_from_the_latest_year() -> None:
    found = summary_of(
        week_stored(2026, 100, 200, 150, 120, 300, 90, 140), week_stored(2025, *[50] * 7)
    )

    assert found.headline == "Week 47/2026 (2026-11-16 .. 2026-11-22): 1100 l, 157 l per day"
    # one earlier year: no second line for the average
    assert found.comparisons == ("+214 % against week 47/2025 (50 l per day)",)
    assert found.note is None
    assert found.run == "Run on 2026-11-23, all figures in liters."


def test_summary_compares_with_the_latest_year_and_the_average_of_the_years_shown() -> None:
    found = summary_of(
        week_stored(2026, *[80] * 7),
        week_stored(2025, *[100] * 7),
        week_stored(2024, *[60] * 7),
    )

    assert found.comparisons == (
        "-20 % against week 47/2025 (100 l per day)",
        "0 % against the average of 2 earlier years (80 l per day)",
    )


def test_summary_without_an_earlier_year_has_no_comparison() -> None:
    found = summary_of(week_stored(2026, *[80] * 7))

    assert found.headline == "Week 47/2026 (2026-11-16 .. 2026-11-22): 560 l, 80 l per day"
    assert found.comparisons == ()
    assert found.note is None


def test_summary_of_a_week_without_a_value_has_the_note_and_no_comparison() -> None:
    found = summary_of(week_stored(2025, *[100] * 7), {D(2026, 11, 1): 10})

    assert found.headline == "Week 47/2026 (2026-11-16 .. 2026-11-22): no values"
    assert found.comparisons == ()
    assert found.note == "incomplete: 7 days missing"


def test_summary_says_if_the_week_is_incomplete_or_has_interpolated_days() -> None:
    incomplete = summary_of(week_stored(2026, 100, 100, 100, 100))
    interpolated = summary_of(week_stored(2026, 100, "-", 300, 100, 100, 100, 100))
    both = summary_of(week_stored(2026, 100, "-", 300, 100, 100))

    assert incomplete.note == "incomplete: 3 days missing"
    assert interpolated.note == "1 day interpolated"
    assert both.note == "incomplete: 2 days missing; 1 day interpolated"
    assert incomplete.headline.endswith(": 400 l, 100 l per day")


def test_summary_leaves_out_a_comparison_with_an_earlier_mean_of_0() -> None:
    found = summary_of(week_stored(2026, *[80] * 7), week_stored(2025, *[0] * 7))

    assert found.comparisons == ()


def test_summary_shows_the_plus_sign_and_no_sign_for_0() -> None:
    more = summary_of(week_stored(2026, *[105] * 7), week_stored(2025, *[100] * 7))
    same = summary_of(week_stored(2026, *[100] * 7), week_stored(2025, *[100] * 7))

    assert more.comparisons == ("+5 % against week 47/2025 (100 l per day)",)
    assert same.comparisons == ("0 % against week 47/2025 (100 l per day)",)


def test_subject_suffix_is_the_week_and_its_total() -> None:
    found = report.compute_report(
        week_stored(2026, 100, 200, 150, 120, 300, 90, 140), D(2026, 11, 23)
    )
    empty = report.compute_report({D(2026, 11, 1): 10}, D(2026, 11, 23))

    assert report_sections.subject_suffix(found) == "week 47/2026: 1100 l"
    assert report_sections.subject_suffix(empty) == "week 47/2026: no values"


def test_week_over_the_new_year_is_named_by_its_iso_year_in_the_summary_and_the_subject() -> None:
    stats = report.compute_report(fill(D(2025, 1, 1), D(2026, 1, 4)), D(2026, 1, 5))

    assert report_sections.summary(stats).headline.startswith(
        "Week 1/2026 (2025-12-29 .. 2026-01-04)"
    )
    assert report_sections.subject_suffix(stats) == "week 1/2026: 70 l"


# --- the column "Diff" of the tables (P017-S5) ------------------------------------------------


def diffs_of_the_week(*years: Stored) -> tuple[str | None, ...] | None:
    stored: Stored = {}
    for year in years:
        stored.update(year)
    return sections_of(stored, D(2026, 11, 23))[0].diffs


def test_diff_is_the_run_against_each_earlier_year_with_its_sign() -> None:
    diffs = diffs_of_the_week(
        week_stored(2026, *[80] * 7),
        week_stored(2025, *[100] * 7),
        week_stored(2024, *[40] * 7),
        week_stored(2023, *[80] * 7),
    )

    # the row of the run has no deviation from itself
    assert diffs == (None, "-20 %", "+100 %", "0 %")


def test_diff_is_rounded_half_up() -> None:
    higher = diffs_of_the_week(week_stored(2026, *[41] * 7), week_stored(2025, *[40] * 7))
    lower = diffs_of_the_week(week_stored(2026, *[39] * 7), week_stored(2025, *[40] * 7))

    assert higher == (None, "+3 %")
    assert lower == (None, "-2 %")


def test_diff_is_missing_without_a_mean_on_one_side_or_from_a_mean_of_0() -> None:
    no_value_now = diffs_of_the_week(week_stored(2025, *[100] * 7))
    zero_before = diffs_of_the_week(week_stored(2026, *[5] * 7), week_stored(2025, *[0] * 7))

    assert no_value_now == (None, None)
    assert zero_before == (None, None)


def test_the_tables_that_compare_have_one_diff_per_period_and_the_years_have_none() -> None:
    found = sections_of(fill(D(2024, 1, 1), D(2026, 11, 22)), D(2026, 11, 23))

    for section in found[:-1]:
        assert section.diffs is not None
        assert len(section.diffs) == len(section.periods) == 3
    assert found[-1].key == "years"
    assert found[-1].diffs is None


def test_without_an_earlier_year_the_only_row_has_no_diff() -> None:
    found = sections_of(fill(D(2026, 1, 1), D(2026, 11, 22)), D(2026, 11, 23))

    assert [section.diffs for section in found] == [(None,)] * 4 + [None]
    assert report_sections.LEGEND_DIFF in report_sections.legend(found)


def test_legend_says_why_years_are_left_out_only_if_a_table_leaves_some_out() -> None:
    all_shown = sections_of(fill(D(2021, 1, 1), D(2026, 11, 22)), D(2026, 11, 23))
    # 2025 has too few values for every table, so no year is shown and no number of years named
    too_few = sections_of(
        {**fill(D(2025, 6, 1), D(2025, 6, 10)), **fill(D(2026, 1, 1), D(2026, 11, 22))},
        D(2026, 11, 23),
    )

    for found in (all_shown, too_few):
        assert [section.omitted for section in found] == [0] * len(found)
        assert not any("not shown" in line for line in report_sections.legend(found))


# --- the block "Device" (P017-S6) -------------------------------------------------------------


def test_device_block_names_salt_and_maintenance_without_a_warning() -> None:
    found = report_sections.device_section(device.DeviceStatus(99, 118))

    assert found.lines == ("Salt supply for 99 days", "Next maintenance in 118 days")
    assert found.warnings == ()
    assert found.subject == ()


@pytest.mark.parametrize(
    ("salt", "maintenance", "subject"),
    [
        (15, 15, ()),
        (14, 15, ("salt for 14 days",)),
        (15, 14, ("maintenance in 14 days",)),
        (0, 1, ("salt for 0 days", "maintenance in 1 day")),
    ],
)
def test_a_value_of_at_most_14_days_is_a_warning_and_part_of_the_subject(
    salt: int, maintenance: int, subject: tuple[str, ...]
) -> None:
    found = report_sections.device_section(device.DeviceStatus(salt, maintenance))

    assert found.subject == subject
    assert len(found.warnings) == len(subject)


def test_device_warnings_are_sentences() -> None:
    found = report_sections.device_section(device.DeviceStatus(9, 1))

    assert found.warnings == (
        "Warning: salt supply for 9 days only.",
        "Warning: maintenance due in 1 day.",
    )


def test_unknown_values_are_named_in_the_block_and_warn_nothing() -> None:
    found = report_sections.device_section(device.DeviceStatus(None, None))

    assert found.lines == ("Salt supply: unknown", "Next maintenance: unknown")
    assert found.warnings == ()
    assert found.subject == ()


def test_summary_has_the_warnings_of_the_device_only_if_it_was_asked() -> None:
    stats = report.compute_report(week_stored(2026, *[80] * 7), D(2026, 11, 23))

    assert report_sections.summary(stats).warnings == ()
    assert report_sections.summary(stats, device.DeviceStatus(99, 118)).warnings == ()
    assert report_sections.summary(stats, device.DeviceStatus(3, 118)).warnings == (
        "Warning: salt supply for 3 days only.",
    )
