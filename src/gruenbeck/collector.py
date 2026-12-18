"""
the run of the data collector: request the device, store the new values in the yearly
files, compose and send the data mail with the statistics; and the dry run, which goes the
same way up to the point where a run writes (compare_with_stored())

The errors are raised to gruenbeck.cli, which logs them, sends the error mail and sets the
exit code; only the statistics and the HTML of the data mail catch their own failures,
because the data is stored already when they are made (see get_statistics()), and the dry
run keeps the reason why a run would write nothing, to show its table first.
"""

import dataclasses
import datetime
import logging
import pathlib
from collections.abc import Callable, Sequence

from gruenbeck import config as configuration
from gruenbeck import (
    device,
    errors,
    mail,
    report,
    report_html,
    report_sections,
    report_text,
    storage,
)

logger = logging.getLogger(__name__)

ONE_DAY = datetime.timedelta(days=1)
# the text of a data mail whose statistics could not be calculated (it has the files and a note)
DATA_MAIL_TEXT = "your stored data"
NO_DATA_FILES_TEXT = "No data files found to attach."
STATISTICS_FAILED_TEXT = (
    "The statistics could not be calculated: {error}\nDetails are in the log file."
)
# the results of the days of a dry run
NEW = "new"
SAME = "same"
DIFFERS = "differs"
BEFORE_FIRST_DATE = "before firstDate"
WITHOUT_VALUE = "no value"


class CollectError(errors.GruenbeckError):
    """the new values are not stored (none left, or they differ from the stored ones)"""


@dataclasses.dataclass(frozen=True)
class CollectResult:
    """what the data collector stored"""

    data_path: pathlib.Path
    """the data folder"""
    today: datetime.date
    """the day of the run: the values were stored under it (the only call of local_now)"""
    status: device.DeviceStatus | None = None
    """the state of the device at the time of the run, for the data mail"""


def collect_and_store(config: configuration.Configuration) -> CollectResult:
    """
    request the device and store the new values in the yearly files

    The time of the run is taken once, after the response of the device (the request can
    take minutes with retries); the day of the run is part of the result, so the statistics
    of the data mail are calculated for the day the values were stored under.
    :return: the data folder, the day of the run and the state of the device
    :raises errors.GruenbeckError: the run fails; nothing is written then
    """
    data_path = get_data_folder(config)
    data_file = config.data_file
    reading = request_reading(config)
    new_values = filter_first_date(reading.values, data_file.first_date)
    # before anything is written: every yearly file involved is read and compared
    stored_by_year = read_stored_years(data_path, data_file, new_values)
    check_stored_overlap(new_values, merge_years(stored_by_year), data_file.date_pattern)

    # provides files per year and handle year change
    written = []
    for year in sorted({day.year for day in new_values}):
        data_existing = dict(stored_by_year[year])
        data_existing.update(
            {
                day.strftime(data_file.date_pattern): value
                for day, value in sorted(new_values.items())
                if day.year == year
            }
        )
        path = storage.get_data_file(data_path, data_file.prefix, year)
        storage.write_data(path, data_file.fieldnames, data_existing, data_file.date_pattern)
        written.append(path)
    # the line of the run in the log file: what is stored now (new_values is never empty)
    logger.info(
        "stored %d days (%s to %s) in %s",
        len(new_values),
        min(new_values),
        max(new_values),
        ", ".join(str(path) for path in written),
    )
    return CollectResult(data_path, reading.today, reading.status)


@dataclasses.dataclass(frozen=True)
class Reading:
    """what the request to the device gave, every value checked"""

    today: datetime.date
    """the day of the run (the only call of local_now)"""
    days: tuple[datetime.date, ...]
    """every day of the 14-day memory"""
    values: dict[datetime.date, int]
    """liters of the days the device has a value for"""
    status: device.DeviceStatus


def request_reading(config: configuration.Configuration) -> Reading:
    """
    request the device and check its values, for a run and for a dry run

    The time of the run is taken once, after the response (the request can take minutes
    with retries).
    :raises errors.GruenbeckError: no usable answer of the device
    """
    water_system = config.soft_water_system
    device_data = device.get_device_data(
        water_system.host,
        water_system.timeout,
        water_system.retries,
        water_system.retry_delay,
    )
    now = local_now()
    device.check_device_clock(device_data.pop(device.DEVICE_CLOCK_PARAMETER, None), now)
    # only the consumption is left for read_consumption(); the state never fails the run
    status = device.read_status(
        {name: device_data.pop(name, None) for name in device.STATUS_PARAMETERS}
    )
    # checks every value before anything is written
    values = device.read_consumption(device_data, today=now.date())
    days = tuple(device.add_timestamp_as_key_device_data(device_data, now.date()))
    return Reading(now.date(), days, values, status)


def read_stored_years(
    data_path: pathlib.Path,
    data_file: configuration.DataFile,
    new_values: dict[datetime.date, int],
) -> dict[int, dict[str, int | str]]:
    """
    the yearly files a run has to read: those it writes and the one of the day before the
    oldest new value (see check_stored_overlap)
    :return: dictionary of year and its stored values
    :raises storage.StorageError: a file is not usable
    """
    years = {day.year for day in new_values}
    if new_values:
        years.add((min(new_values) - ONE_DAY).year)
    try:
        return {year: read_year(data_path, data_file, year) for year in sorted(years)}
    except storage.StorageError as err:
        raise storage.StorageError(f"{err}: nothing written") from err


def read_year(
    data_path: pathlib.Path, data_file: configuration.DataFile, year: int
) -> dict[str, int | str]:
    """the stored values of the yearly file, see storage.read_data_file()"""
    return storage.read_data_file(
        storage.get_data_file(data_path, data_file.prefix, year),
        data_file.fieldnames,
        data_file.date_pattern,
    )


def merge_years(stored_by_year: dict[int, dict[str, int | str]]) -> dict[str, int | str]:
    """the stored values of all the years as one dictionary of date text and value"""
    return {day: value for values in stored_by_year.values() for day, value in values.items()}


@dataclasses.dataclass(frozen=True)
class DayComparison:
    """one day of the device in the table of a dry run"""

    day: datetime.date
    device_value: int | None
    """liters, None if the device has no value"""
    stored_value: int | str | None
    """the value of the yearly file, None without a row"""
    result: str
    """NEW, SAME, DIFFERS, BEFORE_FIRST_DATE or WITHOUT_VALUE"""


@dataclasses.dataclass(frozen=True)
class DryRun:
    """what a run would meet and do"""

    data_path: pathlib.Path
    data_path_exists: bool
    today: datetime.date
    days: tuple[DayComparison, ...]
    """the days of the device, oldest first"""
    new_values: dict[datetime.date, int]
    """what a run would write; meaningless if failure is set"""
    status: device.DeviceStatus
    failure: CollectError | None
    """why a run would write nothing, None if it would write"""


def compare_with_stored(config: configuration.Configuration) -> DryRun:
    """
    a run up to the point where it writes, with its checks; nothing is created or written
    (--dry-run)

    A missing data folder is empty. The mail is not tried.
    :raises errors.GruenbeckError: a run would fail before it has values to compare: the
        data folder, the device or a yearly file is not usable
    """
    data_path = config.data_path
    data_file = config.data_file
    try:
        data_path_exists = storage.inspect_data_folder(data_path)
    except OSError as err:
        raise storage.StorageError(f"data folder not usable: {err}") from err
    reading = request_reading(config)

    new_values: dict[datetime.date, int] = {}
    stored_by_year: dict[int, dict[str, int | str]] = {}
    failure = None
    try:
        new_values = filter_first_date(reading.values, data_file.first_date)
        stored_by_year = read_stored_years(data_path, data_file, new_values)
        check_stored_overlap(new_values, merge_years(stored_by_year), data_file.date_pattern)
    except CollectError as err:
        failure = err

    stored = merge_years(stored_by_year)
    # the table also shows the days of years a run does not read (before firstDate); a file
    # that cannot be read there does not decide on the run
    for year in sorted({day.year for day in reading.days} - stored_by_year.keys()):
        try:
            stored.update(read_year(data_path, data_file, year))
        except (storage.StorageError, OSError, ValueError) as err:
            logger.warning("the stored values of %d are not shown: %s", year, err)

    days = []
    for day in sorted(reading.days):
        value = reading.values.get(day)
        stored_value = stored.get(day.strftime(data_file.date_pattern))
        if value is None:
            result = WITHOUT_VALUE
        elif day not in new_values:
            result = BEFORE_FIRST_DATE
        elif stored_value is None:
            result = NEW
        elif stored_value != value:  # the comparison of check_stored_overlap()
            result = DIFFERS
        else:
            result = SAME
        days.append(DayComparison(day, value, stored_value, result))
    return DryRun(
        data_path=data_path,
        data_path_exists=data_path_exists,
        today=reading.today,
        days=tuple(days),
        new_values=new_values,
        status=reading.status,
        failure=failure,
    )


def describe_dry_run(dry_run: DryRun, data_file: configuration.DataFile) -> list[str]:
    """the lines a dry run prints: the table of the days and what a run would write"""
    folder = f"Data folder: {dry_run.data_path}"
    if not dry_run.data_path_exists:
        folder += " (does not exist: taken as empty, a run creates it)"
    lines = [
        f"Dry run on {dry_run.today}: nothing is written, no mail is sent.",
        folder,
        "",
        f"{'Date':<10}  {'Device':>6}  {'Stored':>6}  Result",
    ]
    for day in dry_run.days:
        device_value = "-" if day.device_value is None else str(day.device_value)
        # a text in the file (e.g. '-' or '') in quotes, to tell it from a number
        stored = day.stored_value
        stored_value = "" if stored is None else repr(stored)
        lines.append(f"{day.day}  {device_value:>6}  {stored_value:>6}  {day.result}")
    lines += ["", *report_sections.device_section(dry_run.status).lines, ""]
    lines.append(_would_write(dry_run, data_file))
    return lines


def _would_write(dry_run: DryRun, data_file: configuration.DataFile) -> str:
    if dry_run.failure is not None:
        return "A run would write nothing."
    new_values = dry_run.new_values
    new_days = sum(day.result == NEW for day in dry_run.days)
    files = ", ".join(
        str(storage.get_data_file(dry_run.data_path, data_file.prefix, year))
        for year in sorted({day.year for day in new_values})
    )
    return (
        f"A run would write {len(new_values)} days ({min(new_values)} to {max(new_values)}),"
        f" {new_days} of them new, into {files}."
    )


def get_data_folder(config: configuration.Configuration) -> pathlib.Path:
    """
    :raises storage.StorageError: the data folder cannot be created
    """
    try:
        return storage.check_data_folder(config.data_path)
    except OSError as err:
        raise storage.StorageError(f"creation data folder failed: {err}") from err


def local_now() -> datetime.datetime:
    """current local time of the run"""
    return datetime.datetime.now()


def filter_first_date[V](
    device_data: dict[datetime.date, V], first_date: datetime.date | None
) -> dict[datetime.date, V]:
    """
    drop the values of days before dataFile.firstDate
    :param device_data: dictionary of datetime.date and value
    :param first_date: datetime.date, or None for no limit
    :return: dictionary of the remaining datetime.date and value
    :raises CollectError: every value is before first_date
    """
    if first_date is None:
        return device_data
    result = {day: value for day, value in device_data.items() if day >= first_date}
    skipped = len(device_data) - len(result)
    if skipped:
        logger.info("%d values before dataFile.firstDate %s are not written", skipped, first_date)
    if device_data and not result:
        raise CollectError(
            f"no data was processed: all {skipped} values are before"
            f" dataFile.firstDate {first_date}"
        )
    return result


def check_stored_overlap(
    new_values: dict[datetime.date, int], stored: dict[str, int | str], date_pattern: str
) -> None:
    """
    compare the new values with the days that are stored already

    Values of past days do not change on the device. If a stored day gets another
    value, the run writes nothing: either the run was before the daily rollover of the
    device (every new value equals the stored value of the day before) or the data
    files and the device disagree.
    :param new_values: dictionary of datetime.date and value (int)
    :param stored: dictionary of date text and stored value of all files involved
    :param date_pattern: dataFile.datePattern, the format of the date texts
    :raises CollectError: a stored day gets another value
    """
    overlap = [day for day in sorted(new_values) if day.strftime(date_pattern) in stored]
    differing = [day for day in overlap if stored[day.strftime(date_pattern)] != new_values[day]]
    if not differing:
        return
    with_day_before = [day for day in overlap if (day - ONE_DAY).strftime(date_pattern) in stored]
    if with_day_before and all(
        stored[(day - ONE_DAY).strftime(date_pattern)] == new_values[day] for day in with_day_before
    ):
        raise CollectError(
            "one day late: the run was probably before the daily rollover of the"
            " device; run again later (the new values of"
            f" {with_day_before[0]} ... {with_day_before[-1]} equal the stored values"
            " of the day before; nothing written)"
        )
    details = ", ".join(
        f"{day}: stored {stored[day.strftime(date_pattern)]}, new {new_values[day]}"
        for day in differing
    )
    raise CollectError(
        f"the new values differ from the stored ones ({details}): nothing written;"
        " check the data files and the device"
    )


@dataclasses.dataclass(frozen=True)
class DataMail:
    """the data mail as it goes out, before it is sent"""

    subject: str
    """mail.subject with the week, its total and warnings (see data_mail_subject())"""
    text: str
    html: str | None
    """the HTML document, None if it could not be made (the mail has the text only)"""
    files: tuple[pathlib.Path, ...]
    """the csv files to attach"""


def compose_data_mail(
    config: configuration.Configuration,
    data_path: pathlib.Path,
    today: datetime.date,
    status: device.DeviceStatus | None = None,
) -> DataMail:
    """
    make the data mail from the csv files of the data folder and the statistics

    Only reads the data folder: nothing is written and nothing is sent. The statistics
    never fail the mail, see get_statistics().
    :param today: day of the run, for the statistics
    :param status: the state of the device, None if it was not asked
    :raises storage.StorageError: the data folder does not exist or is not a folder
    """
    files = storage.list_csv_files(data_path)
    notes = [] if files else [NO_DATA_FILES_TEXT]
    statistics = get_statistics(config, data_path, today, notes, status)
    warnings = () if status is None else report_sections.device_section(status).subject
    suffix = ", ".join(part for part in (statistics.subject_suffix, *warnings) if part)
    subject = data_mail_subject(config.mail.subject, suffix or None)
    return DataMail(subject, statistics.text, statistics.html, tuple(files))


def data_mail_subject(subject: str, suffix: str | None) -> str:
    """
    the subject of the data mail: mail.subject, a hyphen and the suffix, i.e. the week with
    its total and the warnings of the device (`<subject> - week 47/2026: 707 l, salt for
    9 days`); only the suffix if mail.subject is empty, only mail.subject without a suffix
    """
    if suffix is None:
        return subject
    return f"{subject} - {suffix}" if subject.strip() else suffix


def send_data_mail(
    config: configuration.Configuration,
    data_path: pathlib.Path,
    today: datetime.date,
    status: device.DeviceStatus | None = None,
) -> None:
    """
    send the csv files of the data folder as data mail, with the statistics as text and HTML
    :param today: day of the run, for the statistics
    :param status: the state of the device, None if it was not asked
    :raises storage.StorageError: the data folder does not exist or is not a folder
    :raises mail.MailError: the mail cannot be built or sent; an unexpected error becomes an
        unexpected MailError (MailError.unexpected) with the error as its cause
    """
    try:
        data_mail = compose_data_mail(config, data_path, today, status)
        mail.send_mail(
            config.mail,
            data_mail.subject,
            data_mail.text,
            data_mail.files,
            html=data_mail.html,
        )
    except errors.GruenbeckError:
        raise
    except Exception as error:
        raise mail.MailError(
            f"unexpected error: {type(error).__name__}: {error}", unexpected=True
        ) from error
    logger.info("mail sent successfully")


@dataclasses.dataclass(frozen=True)
class Statistics:
    """
    the statistics for the data mail

    :param text: the body of the mail: the summary, the notes and the tables; without
        statistics the note about it
    :param html: the HTML document, None if it could not be made
    :param subject_suffix: the week for the subject, None without statistics
    """

    text: str
    html: str | None
    subject_suffix: str | None


def get_statistics(
    config: configuration.Configuration,
    data_path: pathlib.Path,
    today: datetime.date,
    notes: Sequence[str] = (),
    status: device.DeviceStatus | None = None,
) -> Statistics:
    """
    the statistics of the stored data for the data mail, as text and as HTML

    The data is stored already and the data mail has to go out, so nothing here fails the
    run; every failure is logged as a warning with its traceback:

    - the statistics cannot be calculated (an unusable data file, a bug): a note takes
      their place in the text and in the HTML
    - the HTML cannot be made: the mail has the text only

    :param notes: texts for the top of the mail, below the summary
    :param status: the state of the device; its warnings and block are in the mail even
        without statistics
    """
    try:
        stats = report.build_report(data_path, config.data_file, today)
        text = report_text.format_text(stats, notes, status)
        suffix = report_sections.subject_suffix(stats)
    except Exception as error:
        logger.warning("statistics for the data mail failed: %s", error, exc_info=True)
        note = STATISTICS_FAILED_TEXT.format(error=error)
        return Statistics(
            report_text.format_failure_text(DATA_MAIL_TEXT, note, notes, status),
            _make_html(lambda: report_html.format_failure_html(note, notes, status)),
            None,
        )
    html = _make_html(lambda: report_html.format_html(stats, notes, status))
    return Statistics(text, html, suffix)


def _make_html(build: Callable[[], str]) -> str | None:
    try:
        return build()
    except Exception as error:
        logger.warning("HTML part of the data mail failed: %s", error, exc_info=True)
        return None
