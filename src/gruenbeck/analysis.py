"""
monthly statistics of the collected water consumption (extra "analysis")

For every yearly file it prints the statistics of each month and of the whole year, and it
plots the mean consumption per month with one line per year, in a window or into a PNG file.
pandas and matplotlib belong to the extra "analysis" and ship no type information, so the data
frames and the plot module are typed as `typing.Any`.
"""

import dataclasses
import os
import pathlib
import types
import typing

from gruenbeck import config as configuration
from gruenbeck import errors, storage

# the statistics of one period, in the order of the columns of the table
STATISTIC_NAMES = ("mean", "min", "max", "std", "sum")
HEADLINE_COLUMNS = ("year", "month", *STATISTIC_NAMES)
# the headline is aligned like the numbers below it; four digits per value, six for a sum
HEADLINE_FORMAT = "{:>4} {:>5} {:>4} {:>4} {:>4} {:>4} {:>6}"
ROW_FORMAT = "{:>4} {:>5} {:>4.0f} {:>4.0f} {:>4.0f} {:>4.0f} {:>6.0f}"
# the packages of the extra "analysis"; a missing one ends the command with MISSING_EXTRA_TEXT
EXTRA_PACKAGES = frozenset({"matplotlib", "pandas"})
MISSING_EXTRA_TEXT = (
    "the extra 'analysis' is not installed (needs matplotlib and pandas): uv sync --extra analysis"
)

# a pandas data frame with the columns "date" (datetime) and "value"
Frame = typing.Any


class AnalysisError(errors.GruenbeckError):
    """
    the analysis cannot do its work: the extra "analysis" is missing, there is nothing to
    analyse, or the chart cannot be written
    """


@dataclasses.dataclass(frozen=True)
class Statistics:
    """mean, minimum, maximum, standard deviation and sum of the values of a period"""

    mean: float
    minimum: float
    maximum: float
    std: float
    total: float


@dataclasses.dataclass(frozen=True)
class MonthStatistics:
    """the statistics of one month; the year comes from the dates, not from the file name"""

    year: int
    month: int
    statistics: Statistics


@dataclasses.dataclass(frozen=True)
class YearStatistics:
    """the statistics of the months and of the whole yearly file"""

    label: str
    months: list[MonthStatistics]
    total: Statistics


def read_year_file(
    pandas: types.ModuleType, path: pathlib.Path, data_file: configuration.DataFile
) -> Frame:
    """
    read a yearly file
    :return: the data frame with the columns of dataFile.fieldnames as "date" and "value"
    """
    frame = pandas.read_csv(path).rename(
        columns={data_file.fieldnames.date: "date", data_file.fieldnames.value: "value"}
    )
    frame["date"] = pandas.to_datetime(frame["date"], format=data_file.date_pattern)
    return frame


def calculate(frame: Frame, label: str) -> YearStatistics:
    """the statistics of every month and of the whole file; one aggregation each"""
    dates = frame["date"].dt
    per_month = frame["value"].groupby([dates.year, dates.month]).agg(list(STATISTIC_NAMES))
    months = [
        MonthStatistics(int(year), int(month), Statistics(*row))
        for (year, month), row in per_month.iterrows()
    ]
    return YearStatistics(label, months, Statistics(*frame["value"].agg(list(STATISTIC_NAMES))))


def format_row(year: int | str, month: int | str, statistics: Statistics) -> str:
    """one line of the table; the whole year has "-" instead of the month"""
    return ROW_FORMAT.format(
        year,
        month,
        statistics.mean,
        statistics.minimum,
        statistics.maximum,
        statistics.std,
        statistics.total,
    )


def format_year(year: YearStatistics) -> list[str]:
    """the lines printed for a file: headline, the months, the whole year and an empty line"""
    return [
        HEADLINE_FORMAT.format(*HEADLINE_COLUMNS),
        *(format_row(m.year, m.month, m.statistics) for m in year.months),
        format_row(year.label, "-", year.total),
        "",
    ]


def draw_chart(plt: types.ModuleType, years: list[YearStatistics]) -> None:
    """plot the mean per month, one line per year"""
    for year in years:
        plt.plot(
            [m.month for m in year.months],
            [m.statistics.mean for m in year.months],
            label=year.label,
        )
    plt.title(r"mean water consumption")
    plt.xlabel("month")
    plt.ylabel("liters")
    plt.grid(True)
    plt.legend()


def save_chart(plt: types.ModuleType, path: pathlib.Path) -> None:
    """
    write the drawn chart as PNG, whatever the name of the file ends with
    :raises AnalysisError: the file cannot be written (e.g. its folder does not exist)
    """
    try:
        plt.savefig(path, format="png")
    except OSError as err:
        raise AnalysisError(f"cannot write the chart {path}: {err}") from err
    finally:
        plt.close()


def main(
    config_file: str | os.PathLike[str],
    *,
    chart_file: pathlib.Path | None = None,
    show_chart: bool = True,
) -> None:
    """
    print the statistics of every yearly file and plot the mean per month
    :param chart_file: write the chart into this PNG file instead of a window (no display
        needed)
    :param show_chart: without chart_file: show the chart in a window
    :raises AnalysisError: the extra "analysis" is not installed, there is no yearly file,
        or the chart cannot be written
    :raises FileNotFoundError: the configuration file does not exist
    :raises errors.GruenbeckError: the configuration is invalid
    """
    # pandas and matplotlib belong to the extra "analysis"; importing them here
    # keeps the module and the help of gruenbeck-analyse usable without it
    try:
        import matplotlib.pyplot as plt
        import pandas
    except ModuleNotFoundError as err:
        # only the packages of the extra themselves; a module missing inside one of them
        # is another problem and keeps its traceback
        if (err.name or "").split(".")[0] not in EXTRA_PACKAGES:
            raise
        raise AnalysisError(MISSING_EXTRA_TEXT) from err

    # FileNotFoundError and ConfigurationError go to the caller (gruenbeck.cli.analyse)
    # the analysis never logs in to the SMTP server
    config = configuration.load_configuration(config_file, password_required=False)
    data_file = config.data_file
    paths = storage.list_year_files(config.data_path, data_file.prefix)
    if not paths:
        raise AnalysisError(f"no data files '{data_file.prefix}_<year>.csv' in {config.data_path}")

    print(f"data folder: {config.data_path}")
    years = []
    for path in paths:
        frame = read_year_file(pandas, path, data_file)
        year = calculate(frame, path.stem.split("_")[-1])
        print("\n".join(format_year(year)))
        years.append(year)

    if chart_file is not None:
        plt.switch_backend("Agg")  # a file needs no window and no display
        draw_chart(plt, years)
        save_chart(plt, chart_file)
        print(f"chart: {chart_file}")
    elif show_chart:
        draw_chart(plt, years)
        plt.show()
