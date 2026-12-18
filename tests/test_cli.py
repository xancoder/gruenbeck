"""
command line of the data collector: gruenbeck-collect, formerly src/data-collector.py

The characterization of P006-S1 holds for the command: same options and defaults.
"""

import collections.abc
import datetime
import importlib.metadata
import logging
import os
import pathlib
import re
import subprocess
import sys
import typing

import pytest

from gruenbeck import analysis, cli, device, mail, preview, rollover

# the state of the device as it comes with the consumption: days of salt, days until
# maintenance, exchanger in operation (in the order of the request)
DEVICE_STATE = {"D_A_2_3": "99", "D_A_2_2": "118", "D_Y_13": "1"}
# the commands are installed next to the interpreter of the virtual environment (uv sync)
BIN = pathlib.Path(sys.executable).parent


def run_command(command: str, cwd: pathlib.Path, *args: str) -> subprocess.CompletedProcess[str]:
    path = BIN / command
    assert path.exists(), f"{path} is missing: install the package with uv sync"
    return subprocess.run(
        [str(path), *args],
        cwd=cwd,
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )


def test_commands_are_entry_points_of_the_package() -> None:
    scripts = {
        entry.name: entry.value
        for entry in importlib.metadata.entry_points(group="console_scripts")
        if entry.name.startswith("gruenbeck-")
    }

    assert scripts == {
        "gruenbeck-collect": "gruenbeck.cli:collect",
        "gruenbeck-analyse": "gruenbeck.cli:analyse",
        "gruenbeck-preview-mail": "gruenbeck.preview:main",
        "gruenbeck-log-rollover": "gruenbeck.rollover:main",
    }


@pytest.mark.parametrize(
    ("command", "options"),
    [
        ("gruenbeck-preview-mail", ("--config-file", "--today", "--output-dir", "--send-to")),
        ("gruenbeck-log-rollover", ("--config-file", "--interval", "--hours", "--output")),
    ],
)
def test_tools_list_their_options(
    command: str, options: tuple[str, ...], tmp_path: pathlib.Path
) -> None:
    result = run_command(command, tmp_path, "--help")

    assert result.returncode == 0
    assert result.stdout.startswith(f"usage: {command} ")
    for option in options:
        assert option in result.stdout


def test_help_lists_the_options(tmp_path: pathlib.Path) -> None:
    result = run_command("gruenbeck-collect", tmp_path, "--help")

    assert result.returncode == 0
    assert result.stdout.startswith("usage: gruenbeck-collect ")
    # the layout of the help text differs between Python versions
    for long_option, short_option, text in (
        ("--config-file", "-c", "set config file"),
        ("--log-console", "-l", "also log info messages to the console"),
        ("--log-error", "-e", "log file for info messages, warnings and errors"),
    ):
        assert re.search(rf"{long_option}\b.*, {short_option}\b", result.stdout), long_option
        assert text in result.stdout
    assert "--dry-run" in result.stdout


def test_defaults_are_relative_to_the_working_directory(tmp_path: pathlib.Path) -> None:
    (tmp_path / "log").mkdir()

    result = run_command("gruenbeck-collect", tmp_path)

    assert result.returncode == 1
    log = (tmp_path / "log" / "gruenbeck_error.log").read_text()
    # default ./src/config.json, normalized by pathlib
    error = (
        "ERROR - no configuration: src/config.json not found (relative to the working directory"
        f" {tmp_path}); use --config-file / -c or set GRUENBECK_CONFIG"
    )
    assert error in log
    # without -l stderr (the journal of the service) has only the error, the file also the start
    assert " - INFO - run script: " in log
    (line,) = result.stderr.splitlines()
    assert line.endswith(f" - gruenbeck.cli - {error}")
    assert line in log


def test_missing_log_folder_fails_before_the_run(tmp_path: pathlib.Path) -> None:
    result = run_command("gruenbeck-collect", tmp_path)

    assert result.returncode == 1
    # up to P006-S4 a traceback
    assert result.stderr == (
        "gruenbeck-collect: cannot open the log file: [Errno 2] No such file or directory:"
        f" '{tmp_path / 'log' / 'gruenbeck_error.log'}'; ./log/gruenbeck_error.log is relative"
        f" to the working directory {tmp_path}: run from the repository root or use"
        " --log-error / -e\n"
    )
    assert not (tmp_path / "log").exists()


@pytest.mark.parametrize("relative", [True, False], ids=["relative", "absolute"])
def test_log_file_error_names_the_working_directory_only_for_a_relative_path(
    tmp_path: pathlib.Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    relative: bool,
) -> None:
    monkeypatch.chdir(tmp_path)
    log_file = "missing/e.log" if relative else str(tmp_path / "missing" / "e.log")

    assert cli.collect(["--log-error", log_file]) == 1

    err = capsys.readouterr().err
    assert err.startswith("gruenbeck-collect: cannot open the log file: ")
    hint = f"; missing/e.log is relative to the working directory {tmp_path}: run from"
    assert (hint in err) == relative
    assert ("working directory" in err) == relative


COMMANDS = (
    "gruenbeck-collect",
    "gruenbeck-analyse",
    "gruenbeck-preview-mail",
    "gruenbeck-log-rollover",
)


@pytest.mark.parametrize("command", COMMANDS)
@pytest.mark.parametrize("from_environment", [False, True], ids=["default", "environment"])
def test_every_command_says_where_it_looked_for_the_configuration(
    command: str, from_environment: bool, tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    if command == "gruenbeck-analyse":
        # without the extra the command stops before it reads the configuration
        pytest.importorskip("pandas")
        pytest.importorskip("matplotlib")
    (tmp_path / "log").mkdir()  # of gruenbeck-collect
    if from_environment:
        monkeypatch.setenv("GRUENBECK_CONFIG", "elsewhere.json")
        expected = (
            "no configuration: elsewhere.json not found (from GRUENBECK_CONFIG, relative to the"
            f" working directory {tmp_path}); correct GRUENBECK_CONFIG or use --config-file / -c"
        )
    else:
        expected = (
            "no configuration: src/config.json not found (relative to the working directory"
            f" {tmp_path}); use --config-file / -c or set GRUENBECK_CONFIG"
        )

    result = run_command(command, tmp_path)

    assert result.returncode == 1
    (line,) = result.stderr.splitlines()
    if command == "gruenbeck-collect":
        assert line.endswith(f" - gruenbeck.cli - ERROR - {expected}")
    else:
        assert line == f"{command}: {expected}"


@pytest.fixture
def package_logger() -> collections.abc.Iterator[logging.Logger]:
    """the logger with the handlers of setup_logging(); added handlers are removed afterwards"""
    existing = list(cli.package_logger.handlers)
    yield cli.package_logger
    for handler in [h for h in cli.package_logger.handlers if h not in existing]:
        cli.package_logger.removeHandler(handler)
        handler.close()


def test_run_with_options(
    tmp_path: pathlib.Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    package_logger: logging.Logger,
    config_data: dict[str, typing.Any],
    write_config: collections.abc.Callable[..., pathlib.Path],
) -> None:
    now = datetime.datetime.now()
    config_data["dataFile"]["prefix"] = "p"
    config_file = write_config(config_data)
    log_file = tmp_path / "errors.log"
    sent: list[pathlib.Path] = []

    def fetch(
        host: str, parameters: list[str], timeout: float, session: object = None
    ) -> dict[str, str | None]:
        return {"D_C_4_2": f"{now:%H:%M}", **dict.fromkeys(parameters[1:], "1"), **DEVICE_STATE}

    monkeypatch.setattr(device, "get_data_from_mux_http", fetch)
    monkeypatch.setattr(
        mail,
        "send_mail",
        lambda settings, subject, text, attachments=(), html=None: sent.extend(attachments),
    )

    cli.collect(["-c", str(config_file), "-e", str(log_file), "-l"])

    files = sorted((tmp_path / "data").glob("p_*.csv"))
    assert len(files) in (1, 2)  # 2 at the year change
    # the data mail attaches the yearly files
    assert sent == files
    # -l: INFO and above on the console (stderr), also from other modules of the package
    err = capsys.readouterr().err
    assert "gruenbeck.cli - INFO - Data collection completed" in err
    assert f" rows to {files[0].name}\n" in err
    assert "gruenbeck.storage - INFO - writing " in err
    assert "gruenbeck.collector - INFO - stored " in err
    # the log file takes INFO and above as well: the same lines, once each
    assert log_file.read_text() == err


@pytest.mark.parametrize(
    "command",
    ["gruenbeck-collect", "gruenbeck-analyse", "gruenbeck-preview-mail", "gruenbeck-log-rollover"],
)
def test_help_names_the_variable_and_the_default_of_the_config_file(
    command: str, tmp_path: pathlib.Path
) -> None:
    result = run_command(command, tmp_path, "--help")

    assert result.returncode == 0
    assert "set config file" in result.stdout
    assert "GRUENBECK_CONFIG" in result.stdout
    assert "./src/config.json" in result.stdout


def test_collect_uses_the_variable_as_config_file(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    files: list[str] = []

    def main(config_file: str) -> int:
        files.append(config_file)
        return 0

    monkeypatch.setattr(cli, "main", main)
    monkeypatch.setattr(cli, "setup_logging", lambda *args, **kwargs: [])
    monkeypatch.setenv("GRUENBECK_CONFIG", "/etc/gruenbeck/config.json")

    assert cli.collect([]) == 0
    assert cli.collect(["-c", "other.json"]) == 0

    assert files == ["/etc/gruenbeck/config.json", "other.json"]


def test_analyse_uses_the_variable_as_config_file(monkeypatch: pytest.MonkeyPatch) -> None:
    files: list[str] = []
    monkeypatch.setattr(analysis, "main", lambda config_file, **options: files.append(config_file))
    monkeypatch.setenv("GRUENBECK_CONFIG", "/etc/gruenbeck/config.json")

    assert cli.analyse([]) == 0

    assert files == ["/etc/gruenbeck/config.json"]


def test_preview_and_rollover_use_the_variable_as_config_file(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("GRUENBECK_CONFIG", "/etc/gruenbeck/config.json")

    assert preview.parse_args([]).config_file == "/etc/gruenbeck/config.json"
    assert rollover.parse_args([]).config_file == "/etc/gruenbeck/config.json"
    assert preview.parse_args(["-c", "x.json"]).config_file == "x.json"
    assert rollover.parse_args(["-c", "x.json"]).config_file == "x.json"


def test_run_without_the_option_reads_the_file_of_the_variable(
    tmp_path: pathlib.Path,
    config_data: dict[str, typing.Any],
    write_config: collections.abc.Callable[..., pathlib.Path],
) -> None:
    """a real process: the variable replaces ./src/config.json, there is none in tmp_path"""
    (tmp_path / "log").mkdir()
    config_file = write_config(config_data, tmp_path / "elsewhere" / "config.json")
    del config_data["mail"]
    write_config(config_data, tmp_path / "other" / "config.json")

    result = subprocess.run(
        [str(BIN / "gruenbeck-collect"), "-l"],
        cwd=tmp_path,
        env={**os.environ, "GRUENBECK_CONFIG": str(tmp_path / "other" / "config.json")},
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )

    # the configuration of the variable is read (and found invalid: no mail section)
    assert result.returncode == 1
    assert "no config parameter: 'mail'" in result.stderr
    assert str(config_file) not in result.stderr
