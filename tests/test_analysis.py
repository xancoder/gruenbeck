"""
analysis: gruenbeck-analyse, formerly src/data-analyse.py

pandas and matplotlib belong to the extra "analysis". The tests that really need them skip
without the extra (uv sync); CI installs it (uv sync --all-extras). A missing extra is
simulated in-process, so that test runs in both environments.
"""

import builtins
import collections.abc
import pathlib
import re
import subprocess
import sys
import types
import typing

import pytest

from gruenbeck import analysis, cli

BIN = pathlib.Path(sys.executable).parent


def run_command(cwd: pathlib.Path, *args: str) -> subprocess.CompletedProcess[str]:
    path = BIN / "gruenbeck-analyse"
    assert path.exists(), f"{path} is missing: install the package with uv sync"
    return subprocess.run(
        [str(path), *args], cwd=cwd, capture_output=True, text=True, timeout=60, check=False
    )


def test_help_works_without_the_analysis_extra(tmp_path: pathlib.Path) -> None:
    result = run_command(tmp_path, "--help")

    assert result.returncode == 0
    assert result.stdout.startswith("usage: gruenbeck-analyse ")
    assert "--config-file" in result.stdout
    assert "--chart FILE" in result.stdout
    assert "--no-chart" in result.stdout
    assert "monthly statistics of the collected water consumption" in result.stdout


def test_chart_and_no_chart_exclude_each_other(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as excinfo:
        cli.analyse(["--chart", "c.png", "--no-chart"])

    assert excinfo.value.code == 2
    assert "not allowed with argument" in capsys.readouterr().err


@pytest.mark.parametrize(
    "missing",
    [
        ("matplotlib", "matplotlib.pyplot", "pandas"),
        ("matplotlib", "matplotlib.pyplot"),
        ("pandas",),
    ],
    ids=["both", "matplotlib", "pandas"],
)
def test_run_without_the_analysis_extra_fails(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    tmp_path: pathlib.Path,
    missing: tuple[str, ...],
) -> None:
    # None in sys.modules makes the import fail as if the package was not installed, also
    # if the extra is installed and the modules are already imported
    for name in missing:
        monkeypatch.setitem(sys.modules, name, None)

    # the import comes before the configuration is read: no configuration file is needed
    assert cli.analyse(["--config-file", str(tmp_path / "config.json")]) == 1

    captured = capsys.readouterr()
    assert captured.err == (
        "gruenbeck-analyse: the extra 'analysis' is not installed (needs matplotlib and"
        " pandas): uv sync --extra analysis\n"
    )
    assert "Traceback" not in captured.err
    assert captured.out == ""


def test_missing_extra_is_an_analysis_error_with_the_import_error_as_cause(
    monkeypatch: pytest.MonkeyPatch, tmp_path: pathlib.Path
) -> None:
    monkeypatch.setitem(sys.modules, "pandas", None)
    monkeypatch.setitem(sys.modules, "matplotlib", None)

    with pytest.raises(analysis.AnalysisError) as excinfo:
        analysis.main(tmp_path / "config.json")

    assert str(excinfo.value) == analysis.MISSING_EXTRA_TEXT
    assert isinstance(excinfo.value.__cause__, ModuleNotFoundError)
    assert (excinfo.value.__cause__.name or "").split(".")[0] in analysis.EXTRA_PACKAGES


@pytest.mark.parametrize("name", ["kiwisolver", None], ids=["dependency", "no-name"])
def test_other_missing_module_is_not_the_missing_extra(
    monkeypatch: pytest.MonkeyPatch, tmp_path: pathlib.Path, name: str | None
) -> None:
    # e.g. a dependency of matplotlib is missing: that is no missing extra, and the error
    # keeps its type and traceback
    real_import = builtins.__import__

    def fake_import(module: str, *args: typing.Any, **kwargs: typing.Any) -> typing.Any:
        if module == "matplotlib.pyplot":
            raise ModuleNotFoundError(f"No module named {name!r}", name=name)
        return real_import(module, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", fake_import)

    with pytest.raises(ModuleNotFoundError) as excinfo:
        cli.analyse(["--config-file", str(tmp_path / "config.json")])

    assert not isinstance(excinfo.value, analysis.AnalysisError)
    assert excinfo.value.name == name


def test_unreadable_configuration_file_exits_with_1(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    unreadable_config_file: tuple[pathlib.Path, str],
) -> None:
    # the packages of the extra are imported first, but nothing of them is used here
    for name in ("matplotlib", "matplotlib.pyplot", "pandas"):
        monkeypatch.setitem(sys.modules, name, types.ModuleType(name))
    path, message = unreadable_config_file

    assert cli.analyse(["--config-file", str(path)]) == 1

    captured = capsys.readouterr()
    assert captured.err == f"gruenbeck-analyse: {message}\n"
    assert captured.out == ""


@pytest.mark.parametrize(
    ("argv", "config_file"),
    [([], "./src/config.json"), (["-c", "other.json"], "other.json")],
)
def test_command_passes_the_config_file_to_the_analysis(
    monkeypatch: pytest.MonkeyPatch, argv: typing.Any, config_file: str
) -> None:
    calls: list[str] = []
    monkeypatch.setattr(analysis, "main", lambda config_file, **options: calls.append(config_file))

    cli.analyse(argv)

    assert calls == [config_file]


@pytest.fixture
def plots(
    monkeypatch: pytest.MonkeyPatch,
) -> list[tuple[list[typing.Any], list[typing.Any], str]]:
    """matplotlib without a window; records the plotted lines"""
    matplotlib = pytest.importorskip("matplotlib")
    pytest.importorskip("pandas")
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    lines: list[tuple[list[typing.Any], list[typing.Any], str]] = []
    monkeypatch.setattr(plt, "plot", lambda x, y, label: lines.append((list(x), list(y), label)))
    monkeypatch.setattr(plt, "show", lambda: None)
    monkeypatch.setattr(plt, "legend", lambda: None)
    return lines


def test_statistics_use_the_columns_and_the_date_pattern_of_the_configuration(
    plots: list[tuple[list[typing.Any], list[typing.Any], str]],
    config_data: dict[str, typing.Any],
    write_config: collections.abc.Callable[..., pathlib.Path],
    tmp_path: pathlib.Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    config_data["dataFile"].update(
        prefix="p", datePattern="%d.%m.%Y", fieldnames={"date": "day", "value": "litres"}
    )
    (tmp_path / "data").mkdir()
    (tmp_path / "data" / "p_2026.csv").write_text(
        "day,litres\n30.11.2026,100\n01.12.2026,50\n02.12.2026,70\n"
    )

    analysis.main(str(write_config(config_data)))

    out = capsys.readouterr().out.splitlines()
    assert out[0] == f"data folder: {tmp_path / 'data'}"
    assert [line.split() for line in out[2:5]] == [
        ["2026", "11", "100", "100", "100", "nan", "100"],
        ["2026", "12", "60", "50", "70", "14", "120"],
        ["2026", "-", "73", "50", "100", "25", "220"],
    ]
    assert plots == [([11, 12], [100.0, 60.0], "2026")]


def test_output_and_lines_of_two_years(
    plots: list[tuple[list[typing.Any], list[typing.Any], str]],
    config_data: dict[str, typing.Any],
    write_config: collections.abc.Callable[..., pathlib.Path],
    tmp_path: pathlib.Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """characterization (P009-S11): the exact output, whatever the code looks like inside"""
    prefix = config_data["dataFile"]["prefix"]
    data_folder = tmp_path / "data"
    data_folder.mkdir()
    (data_folder / f"{prefix}_2025.csv").write_text(
        "date,value\n2025-11-30,100\n2025-12-01,50\n2025-12-02,70\n2025-12-03,33\n"
    )
    (data_folder / f"{prefix}_2026.csv").write_text(
        "date,value\n2026-01-01,120\n2026-01-02,90\n2026-02-01,200\n"
        "2026-03-01,10\n2026-03-02,11\n2026-03-03,12\n"
    )
    (data_folder / "other_2026.csv").write_text("date,value\n2026-01-01,999\n")

    analysis.main(str(write_config(config_data)))

    assert capsys.readouterr().out.splitlines() == [
        f"data folder: {data_folder}",
        "year month mean  min  max  std    sum",
        "2025    11  100  100  100  nan    100",
        "2025    12   51   33   70   19    153",
        "2025     -   63   33  100   29    253",
        "",
        "year month mean  min  max  std    sum",
        "2026     1  105   90  120   21    210",
        "2026     2  200  200  200  nan    200",
        "2026     3   11   10   12    1     33",
        "2026     -   74   10  200   78    443",
        "",
    ]
    assert plots == [
        ([11, 12], [100.0, 51.0], "2025"),
        ([1, 2, 3], [105.0, 200.0, 11.0], "2026"),
    ]


def test_folder_without_yearly_files_is_an_error(
    plots: list[tuple[list[typing.Any], list[typing.Any], str]],
    config_data: dict[str, typing.Any],
    write_config: collections.abc.Callable[..., pathlib.Path],
    tmp_path: pathlib.Path,
) -> None:
    (tmp_path / "data").mkdir()
    (tmp_path / "data" / "other_2026.csv").write_text("date,value\n2026-01-01,1\n")

    with pytest.raises(analysis.AnalysisError) as excinfo:
        analysis.main(str(write_config(config_data)))

    prefix = config_data["dataFile"]["prefix"]
    assert str(excinfo.value) == f"no data files '{prefix}_<year>.csv' in {tmp_path / 'data'}"
    assert plots == []


def test_analysis_needs_no_smtp_password(
    plots: list[tuple[list[typing.Any], list[typing.Any], str]],
    config_data: dict[str, typing.Any],
    write_config: collections.abc.Callable[..., pathlib.Path],
    tmp_path: pathlib.Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """after the password moved into a credential, the command runs without it"""
    del config_data["mail"]["senderPassword"]
    prefix = config_data["dataFile"]["prefix"]
    (tmp_path / "data").mkdir()
    (tmp_path / "data" / f"{prefix}_2026.csv").write_text("date,value\n2026-01-01,5\n")

    assert cli.analyse(["-c", str(write_config(config_data))]) == 0

    assert plots == [([1], [5.0], "2026")]
    assert capsys.readouterr().out.startswith("data folder: ")


def test_headline_and_rows_of_the_table_are_aligned() -> None:
    # four digits per value and five for a sum, as large as a day and a year get
    large = analysis.Statistics(9999, 1000, 9999, 4000, 99999)
    small = analysis.Statistics(1, 0, 2, float("nan"), 3)
    months = [analysis.MonthStatistics(2026, 1, large), analysis.MonthStatistics(2026, 12, small)]

    lines = analysis.format_year(analysis.YearStatistics("2026", months, large))[:-1]

    ends = [[match.end() for match in re.finditer(r"\S+", line)] for line in lines]
    assert len(ends[0]) == len(analysis.HEADLINE_COLUMNS)
    assert ends == [ends[0]] * len(lines)
    # a blank is left between the columns
    assert [len(line.split()) for line in lines] == [len(analysis.HEADLINE_COLUMNS)] * len(lines)


@pytest.mark.parametrize("error", [FileNotFoundError, PermissionError])
def test_a_chart_that_cannot_be_written_is_an_analysis_error(
    tmp_path: pathlib.Path, error: type[OSError]
) -> None:
    closed: list[bool] = []

    def refuse(path: pathlib.Path, format: str) -> None:  # noqa: A002
        raise error("refused")

    plt = types.ModuleType("plt")
    plt.savefig = refuse  # type: ignore[attr-defined]
    plt.close = lambda: closed.append(True)  # type: ignore[attr-defined]

    with pytest.raises(analysis.AnalysisError) as excinfo:
        analysis.save_chart(plt, tmp_path / "c.png")

    assert str(excinfo.value) == f"cannot write the chart {tmp_path / 'c.png'}: refused"
    assert closed == [True]


@pytest.fixture
def one_year(
    monkeypatch: pytest.MonkeyPatch,
    config_data: dict[str, typing.Any],
    write_config: collections.abc.Callable[..., pathlib.Path],
    tmp_path: pathlib.Path,
) -> str:
    """
    the configuration of a data folder with one yearly file, with the real pandas and
    matplotlib; showing a window fails the test
    """
    matplotlib = pytest.importorskip("matplotlib")
    pytest.importorskip("pandas")
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    def window() -> typing.NoReturn:
        raise AssertionError("no window must be opened")

    monkeypatch.setattr(plt, "show", window)
    prefix = config_data["dataFile"]["prefix"]
    (tmp_path / "data").mkdir()
    (tmp_path / "data" / f"{prefix}_2026.csv").write_text(
        "date,value\n2026-01-01,100\n2026-01-02,90\n2026-02-01,200\n"
    )
    return str(write_config(config_data))


@pytest.mark.parametrize("name", ["chart.png", "chart"])
def test_chart_is_written_into_the_file_as_png(
    one_year: str, tmp_path: pathlib.Path, capsys: pytest.CaptureFixture[str], name: str
) -> None:
    import matplotlib.pyplot as plt

    chart = tmp_path / name

    assert cli.analyse(["-c", one_year, "--chart", str(chart)]) == 0

    assert chart.read_bytes().startswith(b"\x89PNG\r\n\x1a\n")
    assert plt.get_fignums() == []  # the figure is closed
    out = capsys.readouterr().out
    assert "2026     -  130   90  200   61    390\n" in out
    assert out.endswith(f"\nchart: {chart}\n")


def test_no_chart_prints_the_table_only(
    one_year: str,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: pathlib.Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    def draw(*args: object) -> typing.NoReturn:
        raise AssertionError("no chart must be drawn")

    monkeypatch.setattr(analysis, "draw_chart", draw)
    files = sorted(tmp_path.rglob("*"))

    assert cli.analyse(["-c", one_year, "--no-chart"]) == 0

    assert sorted(tmp_path.rglob("*")) == files
    out = capsys.readouterr().out
    assert "year month mean  min  max  std    sum\n" in out
    assert "chart: " not in out


def test_missing_folder_of_the_chart_is_not_a_missing_configuration(
    one_year: str, tmp_path: pathlib.Path, capsys: pytest.CaptureFixture[str]
) -> None:
    chart = tmp_path / "missing" / "chart.png"

    assert cli.analyse(["-c", one_year, "--chart", str(chart)]) == 1

    captured = capsys.readouterr()
    assert captured.err == (
        f"gruenbeck-analyse: cannot write the chart {chart}: [Errno 2] No such file or"
        f" directory: '{chart}'\n"
    )
    assert "2026     -  130" in captured.out  # the table is printed before
    assert not chart.parent.exists()
