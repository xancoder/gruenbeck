"""yearly data files <prefix>_<year>.csv in the data folder"""

import collections.abc
import csv
import datetime
import errno
import logging
import os
import pathlib
import re
import shutil

from gruenbeck import config, errors

logger = logging.getLogger(__name__)


class StorageError(errors.GruenbeckError):
    """the data folder or a yearly data file is not usable (e.g. columns, dates)"""


def date_of(text: str, date_pattern: str) -> datetime.date:
    """
    the day of a date text of the yearly files
    :raises ValueError: the text is not exactly what date_pattern gives for a day
    """
    day = datetime.datetime.strptime(text, date_pattern).date()
    if day.strftime(date_pattern) != text:
        raise ValueError(f"{text!r} is not written as {date_pattern!r}")
    return day


def check_data_folder(data_folder: str | os.PathLike[str]) -> pathlib.Path:
    """
    create the data folder if it does not exist; only the last folder, not its parents
    :param data_folder: folder to store data
    :return: object: pathlib.Path of the given string
    :raises FileNotFoundError: the parent folder does not exist
    :raises FileExistsError: the path exists, but is no folder (e.g. a file)
    :raises OSError: the folder cannot be created (e.g. no permission)
    """
    path_object = pathlib.Path(data_folder)
    path_object.mkdir(exist_ok=True)
    return path_object


def inspect_data_folder(data_folder: str | os.PathLike[str]) -> bool:
    """
    what check_data_folder() and writing into the folder would meet, without creating anything
    :return: True if the folder exists, False if check_data_folder() would create it
    :raises FileNotFoundError: the parent folder does not exist
    :raises FileExistsError: the path exists, but is no folder (e.g. a file)
    :raises PermissionError: no permission to write into the folder (or to create it)
    """
    path_object = pathlib.Path(data_folder)
    exists = path_object.is_dir()
    if not exists and (path_object.exists() or path_object.is_symlink()):
        raise FileExistsError(errno.EEXIST, os.strerror(errno.EEXIST), str(path_object))
    written_to = path_object if exists else path_object.parent
    if not written_to.is_dir():
        raise FileNotFoundError(errno.ENOENT, os.strerror(errno.ENOENT), str(path_object))
    if not os.access(written_to, os.W_OK | os.X_OK):
        raise PermissionError(errno.EACCES, os.strerror(errno.EACCES), str(written_to))
    return exists


def get_data_file(data_path: str | os.PathLike[str], prefix: str, year: int | str) -> pathlib.Path:
    """path of the yearly data file"""
    return pathlib.Path(data_path) / f"{prefix}_{year}.csv"


def list_year_files(data_path: str | os.PathLike[str], prefix: str) -> list[pathlib.Path]:
    """
    find the yearly data files written by the data collector
    :param data_path: data folder (dataPath)
    :param prefix: dataFile.prefix
    :return: sorted list of pathlib.Path of '<prefix>_<year>.csv' in the data folder
    """
    data_path = pathlib.Path(data_path)
    year_file = re.compile(rf"{re.escape(prefix)}_\d{{4}}\.csv")
    return sorted(
        input_file for input_file in data_path.glob("*.csv") if year_file.fullmatch(input_file.name)
    )


def list_csv_files(data_folder: pathlib.Path) -> list[pathlib.Path]:
    """
    the csv files directly in the data folder (not in subfolders), sorted by name
    :raises StorageError: the data folder does not exist or is not a folder
    """
    if not data_folder.is_dir():
        raise StorageError(f"data folder does not exist or is not a directory: {data_folder}")
    return sorted(data_folder.glob("*.csv"))


def read_data_file(
    file_obj: pathlib.Path, fieldnames: config.FieldNames, date_pattern: str
) -> dict[str, int | str]:
    """
    stored values of one yearly file

    A value is a number if it is made of decimal digits only (str.isdecimal(): exactly the
    characters int() accepts, also digits of other scripts). Anything else stays text without
    an error: "-", an empty value, a sign, a decimal point or blanks, and characters such as
    "²" or "½" that str.isnumeric() accepts but int() does not. A row that ends before the
    value column (e.g. a date without a comma) has no value at all and is an error; an empty
    value after the comma is the text "".
    :param fieldnames: column names of date and value (dataFile.fieldnames)
    :param date_pattern: format of the dates (dataFile.datePattern)
    :return: dictionary of date text and value (int if a number, else the text), empty without
        file
    :raises StorageError: a column is missing, a date does not match date_pattern, or a row
        has no value
    """
    data: dict[str, int | str] = {}
    if file_obj.exists():
        with file_obj.open(mode="r", newline="", encoding="utf-8") as csv_file:
            reader = csv.DictReader(csv_file)
            columns = reader.fieldnames or []
            missing = [name for name in (fieldnames.date, fieldnames.value) if name not in columns]
            # an empty file has no header and no values
            if missing and columns:
                raise StorageError(
                    f"{file_obj} has no column {', '.join(map(repr, missing))} of"
                    f" dataFile.fieldnames (columns: {', '.join(columns)})"
                )
            for row in reader:
                text = row[fieldnames.date]
                try:
                    date_of(text, date_pattern)
                except (TypeError, ValueError):  # TypeError: short row without date
                    raise StorageError(
                        f"{file_obj}, line {reader.line_num}: the date {text!r} does not match"
                        f" dataFile.datePattern {date_pattern!r}"
                    ) from None
                value = row[fieldnames.value]
                if value is None:  # short row: csv.DictReader fills the missing columns with None
                    raise StorageError(
                        f"{file_obj}, line {reader.line_num}: no value in the column"
                        f" {fieldnames.value!r}"
                    )
                data[text] = int(value) if value.isdecimal() else value
    return data


def write_data(
    file_object: pathlib.Path,
    fieldnames: config.FieldNames,
    data: collections.abc.Mapping[str, int | str],
    date_pattern: str,
) -> None:
    """
    write data to csv file, sorted by date
    :param file_object: pathlib.Path of output file
    :param fieldnames: column names of date and value (dataFile.fieldnames)
    :param data: dictionary of date text and value
    :param date_pattern: format of the date texts (dataFile.datePattern)
    :raises StorageError: a date text does not match date_pattern (nothing is written)
    """
    days = {}
    for text in data:
        try:
            days[text] = date_of(text, date_pattern)
        except ValueError:
            raise StorageError(
                f"the date {text!r} does not match dataFile.datePattern {date_pattern!r}"
            ) from None
    # build data structure to write
    write_list = [
        {fieldnames.date: text, fieldnames.value: data[text]}
        for text in sorted(data, key=days.__getitem__)
    ]

    # write into a temporary file next to the target and replace the target
    # afterwards, so an interruption never leaves a truncated data file
    logger.info("writing %d rows to %s", len(write_list), file_object.name)
    tmp_file = file_object.with_name(f".{file_object.name}.tmp")
    try:
        with tmp_file.open(mode="w", newline="", encoding="utf-8") as csv_out_file:
            writer = csv.DictWriter(csv_out_file, fieldnames=[fieldnames.date, fieldnames.value])
            writer.writeheader()
            writer.writerows(write_list)
            csv_out_file.flush()
            os.fsync(csv_out_file.fileno())
        if file_object.exists():
            shutil.copymode(file_object, tmp_file)
        tmp_file.replace(file_object)
    except BaseException:
        tmp_file.unlink(missing_ok=True)
        raise
