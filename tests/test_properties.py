"""
properties that hold for every input (P009-S17)

hypothesis generates the inputs; a failing example is shrunk to a small one and printed.
Repeat a run with the seed of pytest-randomly (`--randomly-seed=<seed>`, see the header of the
pytest output). Where the property is about what the code does with *valid* data, the strategy
only makes valid data (e.g. dates of the years 2000 to 2100, the range of the data files).
"""

import datetime
import fractions
import logging
import math
import pathlib
import tempfile
import typing

import hypothesis
import hypothesis.strategies as st

from gruenbeck import config, device, report, report_sections, storage

LITERS = st.integers(min_value=0, max_value=10**9)
DAYS = st.dates(min_value=datetime.date(2000, 1, 1), max_value=datetime.date(2100, 12, 31))


# --- report._between: the steps from one measured day to the next -------------------


@st.composite
def steps_between(draw: st.DrawFn) -> tuple[int, int, int, int]:
    """(before, after, step, steps) with 0 <= step <= steps and steps >= 2"""
    steps = draw(st.integers(min_value=2, max_value=report.MAX_INTERPOLATED_GAP + 1))
    return draw(LITERS), draw(LITERS), draw(st.integers(0, steps)), steps


@hypothesis.given(steps_between())
def test_between_stays_between_the_end_points(case: tuple[int, int, int, int]) -> None:
    before, after, step, steps = case

    assert min(before, after) <= report._between(before, after, step, steps) <= max(before, after)


@hypothesis.given(steps_between())
def test_between_starts_at_before_and_ends_at_after(case: tuple[int, int, int, int]) -> None:
    before, after, _, steps = case

    assert report._between(before, after, 0, steps) == before
    assert report._between(before, after, steps, steps) == after


@hypothesis.given(steps_between())
def test_between_never_turns_around(case: tuple[int, int, int, int]) -> None:
    before, after, _, steps = case
    values = [report._between(before, after, step, steps) for step in range(steps + 1)]

    if before <= after:
        assert values == sorted(values)
    else:
        assert values == sorted(values, reverse=True)


@hypothesis.given(steps_between())
def test_between_rounds_half_up_like_exact_fractions(case: tuple[int, int, int, int]) -> None:
    before, after, step, steps = case
    exact = fractions.Fraction(before * (steps - step) + after * step, steps)

    # x.5 goes up, whatever the direction of the steps
    assert report._between(before, after, step, steps) == math.floor(
        exact + fractions.Fraction(1, 2)
    )


# --- report_sections.mean_liters: the Mean of the tables ----------------------------


# up to 100 years of days with a value
MEAN_DAYS = st.integers(min_value=1, max_value=36600)


@hypothesis.given(MEAN_DAYS, st.data())
def test_mean_liters_rounds_half_up_like_exact_fractions(days: int, data: st.DataObject) -> None:
    total = data.draw(st.integers(min_value=0, max_value=days * 10**9))

    assert report_sections.mean_liters(total, days) == math.floor(
        fractions.Fraction(total, days) + fractions.Fraction(1, 2)
    )


# --- report_sections.deviation_percent: the percent of the summary -------------------


def period_of(values: list[int | None]) -> report.Period:
    """a period with one day per value (None: no value); only what the deviation reads"""
    start = datetime.date(2026, 1, 1)
    days = tuple(
        report.Day(
            start + datetime.timedelta(days=offset),
            report.DayStatus.MEASURED if value is not None else report.DayStatus.MISSING,
            value,
        )
        for offset, value in enumerate(values)
    )
    valued = [value for value in values if value is not None]
    return report.Period(
        year=2026,
        start=start,
        end=start + datetime.timedelta(days=len(values) - 1),
        days=days,
        total=sum(valued) if valued else None,
        mean=sum(valued) / len(valued) if valued else None,
        minimum=None,
        maximum=None,
        measured=len(valued),
        interpolated=0,
        missing=len(values) - len(valued),
        no_data=0,
    )


PERIOD_VALUES = st.lists(st.none() | st.integers(0, 10**6), min_size=1, max_size=40)


@hypothesis.given(PERIOD_VALUES, st.lists(PERIOD_VALUES, min_size=1, max_size=5))
def test_deviation_rounds_half_up_like_exact_fractions(
    now: list[int | None], before: list[list[int | None]]
) -> None:
    current = period_of(now)
    earlier = [period_of(values) for values in before]

    percent = report_sections.deviation_percent(current, earlier)

    now_values = [value for value in now if value is not None]
    earlier_values = [value for values in before for value in values if value is not None]
    if not now_values or not earlier_values or sum(earlier_values) == 0:
        assert percent is None
        return
    ratio = fractions.Fraction(sum(now_values), len(now_values)) / fractions.Fraction(
        sum(earlier_values), len(earlier_values)
    )
    assert percent == math.floor(100 * (ratio - 1) + fractions.Fraction(1, 2))


@hypothesis.given(PERIOD_VALUES)
def test_a_period_does_not_deviate_from_itself(values: list[int | None]) -> None:
    period = period_of(values)

    percent = report_sections.deviation_percent(period, [period])

    assert percent in (None, 0)


# --- report._interpolate: the short gaps between measured days ----------------------


@st.composite
def stored_days(
    draw: st.DrawFn,
) -> tuple[dict[datetime.date, int], datetime.date, datetime.date]:
    """(measured days, first day, last day): a run of days, each measured or not"""
    first = draw(DAYS.filter(lambda day: day < datetime.date(2100, 1, 1)))
    flags = draw(st.lists(st.booleans(), min_size=1, max_size=30))
    values = draw(st.lists(LITERS, min_size=len(flags), max_size=len(flags)))
    measured = {
        first + datetime.timedelta(days=offset): value
        for offset, (flag, value) in enumerate(zip(flags, values, strict=True))
        if flag
    }
    return measured, first, first + datetime.timedelta(days=len(flags) - 1)


def neighbours(
    measured: dict[datetime.date, int],
    first: datetime.date,
    last: datetime.date,
    day: datetime.date,
) -> tuple[datetime.date | None, datetime.date | None]:
    """the nearest measured days before and after a day, searched day by day"""
    one_day = datetime.timedelta(days=1)
    before = day - one_day
    while before >= first and before not in measured:
        before -= one_day
    after = day + one_day
    while after <= last and after not in measured:
        after += one_day
    return (before if before in measured else None, after if after in measured else None)


@hypothesis.given(stored_days())
def test_interpolate_fills_exactly_the_short_gaps_between_measured_days(
    case: tuple[dict[datetime.date, int], datetime.date, datetime.date],
) -> None:
    measured, first, last = case

    interpolated = report._interpolate(measured, first, last)

    expected = set()
    for offset in range((last - first).days + 1):
        day = first + datetime.timedelta(days=offset)
        if day in measured:
            continue
        before, after = neighbours(measured, first, last, day)
        if (
            before is not None
            and after is not None
            and (after - before).days - 1 <= report.MAX_INTERPOLATED_GAP
        ):
            expected.add(day)
    assert set(interpolated) == expected


@hypothesis.given(stored_days())
def test_interpolate_leaves_the_measured_days_alone(
    case: tuple[dict[datetime.date, int], datetime.date, datetime.date],
) -> None:
    measured, first, last = case
    before = dict(measured)

    interpolated = report._interpolate(measured, first, last)

    assert measured == before
    assert not set(interpolated) & set(measured)


@hypothesis.given(stored_days())
def test_interpolated_values_lie_between_the_neighbouring_measured_values(
    case: tuple[dict[datetime.date, int], datetime.date, datetime.date],
) -> None:
    measured, first, last = case

    for day, value in report._interpolate(measured, first, last).items():
        before, after = neighbours(measured, first, last, day)
        assert before is not None
        assert after is not None
        low, high = sorted((measured[before], measured[after]))
        assert low <= value <= high


@hypothesis.given(stored_days())
def test_interpolation_ends_where_the_data_ends(
    case: tuple[dict[datetime.date, int], datetime.date, datetime.date],
) -> None:
    measured, first, last = case

    interpolated = report._interpolate(measured, first, last)

    # no value before the first or after the last measured day: nothing to interpolate from
    if measured:
        assert all(min(measured) < day < max(measured) for day in interpolated)
    else:
        assert interpolated == {}


# --- storage: write_data and read_data_file ----------------------------------------

DATE_PATTERNS = ["%Y-%m-%d", "%d.%m.%Y", "%Y%m%d", "%d/%m/%Y", "%m/%d/%Y", "%Y-%j", "%y-%m-%d"]
# the values of the files: litres, or any text that is not made of digits only ("-", "")
TEXT_VALUES = st.text(st.characters(blacklist_categories=["Cs"])).filter(
    lambda text: not text.isdecimal()
)
VALUES = st.one_of(LITERS, TEXT_VALUES)


@st.composite
def stored_files(
    draw: st.DrawFn,
) -> tuple[str, dict[str, int | str], config.FieldNames]:
    """(date pattern, {date text: value}, column names)"""
    pattern = draw(st.sampled_from(DATE_PATTERNS))
    days = draw(st.lists(DAYS, max_size=15, unique=True))
    values = draw(st.lists(VALUES, min_size=len(days), max_size=len(days)))
    names = draw(st.sampled_from([("date", "value"), ("day", "litres"), ("Datum", "Liter")]))
    data = {day.strftime(pattern): value for day, value in zip(days, values, strict=True)}
    return pattern, data, config.FieldNames(date=names[0], value=names[1])


@hypothesis.given(stored_files())
def test_what_is_written_is_read_back_unchanged(
    case: tuple[str, dict[str, int | str], config.FieldNames],
) -> None:
    pattern, data, names = case
    # one folder per example: tmp_path would be shared by all of them
    with tempfile.TemporaryDirectory() as folder:
        path = pathlib.Path(folder) / "data.csv"

        storage.write_data(path, names, data, pattern)
        read = storage.read_data_file(path, names, pattern)

    assert read == data
    assert all(type(read[text]) is type(value) for text, value in data.items())


@hypothesis.given(stored_files())
def test_the_file_is_written_sorted_by_date(
    case: tuple[str, dict[str, int | str], config.FieldNames],
) -> None:
    pattern, data, names = case
    with tempfile.TemporaryDirectory() as folder:
        path = pathlib.Path(folder) / "data.csv"

        storage.write_data(path, names, data, pattern)
        read = storage.read_data_file(path, names, pattern)

    days = [storage.date_of(text, pattern) for text in read]
    assert days == sorted(days)


# --- device.check_device_clock -----------------------------------------------------


class _Records(logging.Handler):
    """the records of one logger, for a test that must not use the caplog fixture"""

    def __init__(self) -> None:
        super().__init__(logging.WARNING)
        self.records: list[logging.LogRecord] = []

    @typing.override
    def emit(self, record: logging.LogRecord) -> None:
        self.records.append(record)


def check_clock(device_minutes: int, local_minutes: int) -> tuple[int | None, list[str]]:
    """the deviation that check_device_clock returns and the warnings it logs"""
    now = datetime.datetime(2026, 11, 23, local_minutes // 60, local_minutes % 60)
    handler = _Records()
    logger = logging.getLogger(device.__name__)
    logger.addHandler(handler)
    try:
        deviation = device.check_device_clock(
            f"{device_minutes // 60:02d}:{device_minutes % 60:02d}", now
        )
    finally:
        logger.removeHandler(handler)
    return deviation, [record.getMessage() for record in handler.records]


MINUTES = st.integers(min_value=0, max_value=device.MINUTES_PER_DAY - 1)


@hypothesis.given(MINUTES, MINUTES)
def test_clock_deviation_is_the_shortest_way_round_the_clock(
    device_minutes: int, local_minutes: int
) -> None:
    deviation, _ = check_clock(device_minutes, local_minutes)

    assert deviation is not None
    # within (-12 h, +12 h]: exactly 12 h is +12 h
    assert -device.MINUTES_PER_DAY // 2 < deviation <= device.MINUTES_PER_DAY // 2
    # the same time of the day after the deviation is added to the local time
    assert (local_minutes + deviation) % device.MINUTES_PER_DAY == device_minutes


# every deviation of (-12 h, +12 h]; the edges (the tolerance and half a day) are drawn
# often, because two random times of the day are almost never exactly 15 minutes or 12 h apart
EDGES = [-719, -16, -15, -14, -1, 0, 1, 14, 15, 16, 719, 720]
DEVIATIONS = st.one_of(st.integers(min_value=-719, max_value=720), st.sampled_from(EDGES))


@hypothesis.given(MINUTES, DEVIATIONS)
def test_clock_that_is_off_by_a_known_amount_gives_that_deviation(
    local_minutes: int, off: int
) -> None:
    deviation, _ = check_clock((local_minutes + off) % device.MINUTES_PER_DAY, local_minutes)

    # also across midnight; exactly half a day is +12 h, never -12 h
    assert deviation == off


@hypothesis.given(MINUTES, DEVIATIONS)
def test_clock_warns_exactly_when_the_deviation_exceeds_the_tolerance(
    local_minutes: int, off: int
) -> None:
    _, warnings = check_clock((local_minutes + off) % device.MINUTES_PER_DAY, local_minutes)

    # 15 minutes off is still fine, 16 is not; one warning at most
    assert len(warnings) == (1 if abs(off) > device.CLOCK_TOLERANCE_MINUTES else 0)
