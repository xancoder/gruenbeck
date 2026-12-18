"""
gruenbeck-collect --dry-run (P017-S7): the table of what a run would do

A dry run has the checks and the exit code of a run, but writes no file (no log file, no
data folder) and sends no mail. The device is a fake request function, the day of the run
is fixed.
"""

import collections.abc
import datetime
import errno
import logging
import os
import pathlib
import typing

import pytest
import requests

from gruenbeck import cli, collector, device

if typing.TYPE_CHECKING:
    from conftest import FakeSMTP

PREFIX = "gruenbeck_water_consumption"
TODAY = datetime.date(2026, 11, 23)
# the state of the device as it comes with the consumption: days of salt, days until
# maintenance, exchanger in operation (in the order of the request)
DEVICE_STATE = {"D_A_2_3": "99", "D_A_2_2": "118", "D_Y_13": "1"}


def day(day_of_november: int) -> datetime.date:
    return datetime.date(2026, 11, day_of_november)


class Scene:
    """
    one configuration with its data folder in tmp_path, a fake device and a fixed day

    `memory` is what the device sends for D_Y_2_<n> (100 liters every day by default);
    `error` is raised by the request instead.
    """

    def __init__(
        self,
        folder: pathlib.Path,
        monkeypatch: pytest.MonkeyPatch,
        config: dict[str, typing.Any],
        write_config: collections.abc.Callable[..., pathlib.Path],
    ) -> None:
        self.folder = folder
        self.data = folder / "data"
        self.config = config
        self.write_config = write_config
        self.memory = {f"D_Y_2_{place}": "100" for place in range(1, 15)}
        self.error: BaseException | None = None
        self.requests = 0
        self.today = TODAY
        monkeypatch.setattr(device, "get_data_from_mux_http", self.fetch)
        monkeypatch.setattr(
            collector,
            "local_now",
            lambda: datetime.datetime.combine(self.today, datetime.time(16, 0)),
        )

    def fetch(
        self,
        host: str,
        parameters: collections.abc.Iterable[str],
        timeout: float,
        session: object = None,
    ) -> dict[str, str | None]:
        self.requests += 1
        if self.error is not None:
            raise self.error
        return {"D_C_4_2": "16:00", **self.memory, **DEVICE_STATE}

    def set_device(self, values: collections.abc.Mapping[datetime.date, str]) -> None:
        """the values of these days; the other days keep theirs"""
        for of_day, value in values.items():
            self.memory[f"D_Y_2_{(self.today - of_day).days}"] = value

    def year_file(self, year: int) -> pathlib.Path:
        return self.data / f"{PREFIX}_{year}.csv"

    def store(self, values: collections.abc.Mapping[datetime.date, int | str]) -> None:
        """write the yearly files with these values"""
        self.data.mkdir(exist_ok=True)
        for year in {of_day.year for of_day in values}:
            rows = [f"{of_day},{value}" for of_day, value in values.items() if of_day.year == year]
            self.year_file(year).write_text("\n".join(["date,value", *rows, ""]), encoding="utf-8")

    def config_file(self) -> str:
        return str(self.write_config(self.config))

    def dry_run(self, *options: str) -> int:
        return cli.collect(["--dry-run", "-c", self.config_file(), *options])

    def run(self) -> int:
        """a real run, with its log file outside of the data folder"""
        log_file = str(self.folder / "run.log")
        return cli.collect(["-c", self.config_file(), "-e", log_file])


@pytest.fixture
def scene(
    tmp_path: pathlib.Path,
    monkeypatch: pytest.MonkeyPatch,
    config_data: dict[str, typing.Any],
    write_config: collections.abc.Callable[..., pathlib.Path],
    smtp: "FakeSMTP",
    sleeps: list[float],
) -> Scene:
    # the default log file is relative to the current directory: it must not appear
    (tmp_path / "log").mkdir()
    monkeypatch.chdir(tmp_path)
    return Scene(tmp_path, monkeypatch, config_data, write_config)


def snapshot(folder: pathlib.Path) -> dict[str, tuple[int, bytes | None]]:
    """
    every file and folder below `folder` with its time of change and content, without the
    configuration file (the test writes it for every command)
    """
    return {
        str(path.relative_to(folder)): (
            path.stat().st_mtime_ns,
            path.read_bytes() if path.is_file() else None,
        )
        for path in sorted(folder.rglob("*"))
        if path.name != "config.json"
    }


def table_of(output: str) -> dict[str, str]:
    """date -> the rest of its row, with single blanks"""
    return {
        line.split()[0]: " ".join(line.split()[1:])
        for line in output.splitlines()
        if line.startswith("202")
    }


def test_every_day_of_the_device_is_compared_and_nothing_is_changed(
    scene: Scene, smtp: "FakeSMTP", capsys: pytest.CaptureFixture[str]
) -> None:
    scene.config["dataFile"]["firstDate"] = "2026-11-11"
    scene.set_device({day(9): "-"})
    scene.store({day(5): 7, day(9): 55, **{day(n): 100 for n in range(10, 16)}})
    before = snapshot(scene.folder)

    exit_code = scene.dry_run("--log-error", str(scene.folder / "log" / "dry.log"))

    assert exit_code == 0
    assert snapshot(scene.folder) == before
    assert smtp.connections == []
    output = capsys.readouterr()
    new = "".join(f"2026-11-{n}     100          new\n" for n in range(16, 23))
    same = "".join(f"2026-11-{n}     100     100  same\n" for n in range(11, 16))
    assert output.out == (
        "Dry run on 2026-11-23: nothing is written, no mail is sent.\n"
        f"Data folder: {scene.data}\n"
        "\n"
        "Date        Device  Stored  Result\n"
        "2026-11-09       -      55  no value\n"
        "2026-11-10     100     100  before firstDate\n"
        f"{same}{new}"
        "\n"
        "Salt supply for 99 days\n"
        "Next maintenance in 118 days\n"
        "\n"
        "A run would write 12 days (2026-11-11 to 2026-11-22), 7 of them new, into"
        f" {scene.year_file(2026)}.\n"
    )
    assert "no value for D_Y_2_14 (2026-11-09): not written" in output.err
    assert " - ERROR - " not in output.err

    assert scene.run() == 0


def test_a_run_before_the_rollover_is_reported_as_one_day_late(
    scene: Scene, smtp: "FakeSMTP", capsys: pytest.CaptureFixture[str]
) -> None:
    # the device has not moved its values yet: the value of a day is the one of the day before
    scene.store({day(n): 100 + n for n in range(8, 22)})
    scene.set_device({day(n): str(100 + n - 1) for n in range(9, 23)})
    before = snapshot(scene.folder)

    exit_code = scene.dry_run()

    assert exit_code == 1
    assert snapshot(scene.folder) == before
    assert smtp.connections == []
    output = capsys.readouterr()
    rows = table_of(output.out)
    assert rows["2026-11-10"] == "109 110 differs"
    assert rows["2026-11-22"] == "121 new"
    assert output.out.endswith("\nA run would write nothing.\n")
    assert " - ERROR - one day late: " in output.err

    assert scene.run() == 1


def test_differing_values_are_marked_and_named(
    scene: Scene, smtp: "FakeSMTP", capsys: pytest.CaptureFixture[str]
) -> None:
    scene.store({day(14): "-", day(15): 5, day(16): 100})
    before = snapshot(scene.folder)

    exit_code = scene.dry_run()

    assert exit_code == 1
    assert snapshot(scene.folder) == before
    assert smtp.connections == []
    output = capsys.readouterr()
    rows = table_of(output.out)
    assert rows["2026-11-14"] == "100 '-' differs"
    assert rows["2026-11-15"] == "100 5 differs"
    assert rows["2026-11-16"] == "100 100 same"
    assert "A run would write nothing." in output.out
    assert (
        "the new values differ from the stored ones (2026-11-14: stored -, new 100,"
        " 2026-11-15: stored 5, new 100)"
    ) in output.err

    assert scene.run() == 1


def test_all_days_before_first_date_still_show_the_stored_values(
    scene: Scene, capsys: pytest.CaptureFixture[str]
) -> None:
    scene.config["dataFile"]["firstDate"] = "2026-12-01"
    scene.store({day(20): 42})

    assert scene.dry_run() == 1

    output = capsys.readouterr()
    rows = table_of(output.out)
    assert rows["2026-11-20"] == "100 42 before firstDate"
    assert rows["2026-11-22"] == "100 before firstDate"
    assert "A run would write nothing." in output.out
    assert "all 14 values are before dataFile.firstDate 2026-12-01" in output.err

    assert scene.run() == 1


@pytest.mark.parametrize(
    ("content", "stored"),
    [
        ("date,value\n2026-12-30,77\n", "77 "),
        ("day,liters\n2026-12-30,77\n", ""),
    ],
    ids=["readable", "unusable"],
)
def test_a_year_a_run_does_not_read_does_not_decide_on_the_dry_run(
    scene: Scene, capsys: pytest.CaptureFixture[str], content: str, stored: str
) -> None:
    scene.today = datetime.date(2027, 1, 5)
    scene.config["dataFile"]["firstDate"] = "2027-01-03"
    scene.data.mkdir()
    scene.year_file(2026).write_text(content, encoding="utf-8")

    assert scene.dry_run() == 0

    output = capsys.readouterr()
    assert table_of(output.out)["2026-12-30"] == f"100 {stored}before firstDate"
    assert f"into {scene.year_file(2027)}." in output.out
    assert ("the stored values of 2026 are not shown: " in output.err) == (not stored)

    assert scene.run() == 0


def test_a_year_change_names_both_files(scene: Scene, capsys: pytest.CaptureFixture[str]) -> None:
    scene.today = datetime.date(2027, 1, 5)

    assert scene.dry_run() == 0

    assert capsys.readouterr().out.endswith(
        "A run would write 14 days (2026-12-22 to 2027-01-04), 14 of them new, into"
        f" {scene.year_file(2026)}, {scene.year_file(2027)}.\n"
    )
    assert not scene.data.exists()


def test_a_missing_data_folder_is_empty_and_is_not_created(
    scene: Scene, capsys: pytest.CaptureFixture[str]
) -> None:
    assert scene.dry_run() == 0

    assert not scene.data.exists()
    out = capsys.readouterr().out
    assert f"Data folder: {scene.data} (does not exist: taken as empty, a run creates it)\n" in out
    assert table_of(out) == {str(day(n)): "100 new" for n in range(9, 23)}

    assert scene.run() == 0


@pytest.mark.parametrize("problem", ["file", "no-parent", "no-permission", "dangling-link"])
def test_a_data_folder_a_run_cannot_use_fails_before_the_device_is_asked(
    scene: Scene,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    smtp: "FakeSMTP",
    problem: str,
) -> None:
    if problem == "file":
        scene.data.write_text("", encoding="utf-8")
        reason = os.strerror(errno.EEXIST)
    elif problem == "no-parent":
        scene.config["dataPath"] = str(scene.folder / "missing" / "data")
        reason = os.strerror(errno.ENOENT)
    elif problem == "dangling-link":
        scene.data.symlink_to(scene.folder / "nowhere")
        reason = os.strerror(errno.EEXIST)
    else:
        # chmod does not stop root, so the missing permission is simulated
        scene.data.mkdir()
        monkeypatch.setattr(os, "access", lambda path, mode: False)
        reason = os.strerror(errno.EACCES)

    assert scene.dry_run() == 1

    assert scene.requests == 0
    assert smtp.connections == []
    output = capsys.readouterr()
    assert output.out == ""
    assert " - ERROR - data folder not usable: " in output.err
    assert reason in output.err


def test_a_yearly_file_a_run_cannot_use_fails_without_a_table(
    scene: Scene, capsys: pytest.CaptureFixture[str]
) -> None:
    scene.data.mkdir()
    scene.year_file(2026).write_text("day,liters\n2026-11-20,1\n", encoding="utf-8")

    assert scene.dry_run() == 1

    output = capsys.readouterr()
    assert output.out == ""
    assert "has no column" in output.err
    assert "nothing written" in output.err


def test_a_device_that_does_not_answer_sends_no_error_mail(
    scene: Scene, smtp: "FakeSMTP", capsys: pytest.CaptureFixture[str]
) -> None:
    scene.error = requests.exceptions.ConnectionError("refused")

    assert scene.dry_run() == 1

    assert smtp.connections == []
    assert " - ERROR - failed to get device data: " in capsys.readouterr().err


def test_an_unexpected_error_has_its_traceback_on_stderr(
    scene: Scene, smtp: "FakeSMTP", capsys: pytest.CaptureFixture[str]
) -> None:
    scene.error = RuntimeError("boom")

    assert scene.dry_run() == 1

    assert smtp.connections == []
    err = capsys.readouterr().err
    assert " - ERROR - unexpected error: RuntimeError: boom\n" in err
    assert "Traceback (most recent call last):" in err


@pytest.mark.parametrize("problem", ["missing", "invalid"])
def test_a_configuration_problem_is_only_logged(
    scene: Scene, smtp: "FakeSMTP", capsys: pytest.CaptureFixture[str], problem: str
) -> None:
    if problem == "missing":
        exit_code = cli.collect(["--dry-run", "-c", "nowhere.json"])
        expected = " - ERROR - no configuration: "
    else:
        del scene.config["softWaterSystem"]["host"]
        exit_code = scene.dry_run()
        expected = "softWaterSystem.host"

    assert exit_code == 1
    assert scene.requests == 0
    assert smtp.connections == []
    output = capsys.readouterr()
    assert output.out == ""
    assert expected in output.err


def test_the_smtp_password_is_not_needed(scene: Scene) -> None:
    del scene.config["mail"]["senderPassword"]

    assert scene.dry_run() == 0

    # a run does need it
    assert scene.run() == 1


def test_log_console_adds_the_info_messages(
    scene: Scene, caplog: pytest.LogCaptureFixture, capsys: pytest.CaptureFixture[str]
) -> None:
    caplog.set_level(logging.INFO, logger="gruenbeck")

    assert scene.dry_run("-l") == 0

    assert " - INFO - dry run: " in capsys.readouterr().err
    assert list((scene.folder / "log").iterdir()) == []
