"""
error paths of the data collector (characterization of P006-S1): handle_error, the
configuration and the data folder, the retries of the device request, send_data_mail and main

Since P006-S3 the configuration is checked when it is loaded (tests/test_config.py).
"""

import collections.abc
import copy
import datetime
import email.message
import logging
import pathlib
import smtplib
import sys
import typing

import pytest

import gruenbeck.config

# the fixture device is the fake device, so the module is used as gruenbeck.device
import gruenbeck.device
from gruenbeck import cli, collector, mail, storage, version
from gruenbeck import config as configuration

if typing.TYPE_CHECKING:
    from conftest import FakeSMTP

# the state of the device as it comes with the consumption: days of salt, days until
# maintenance, exchanger in operation (in the order of the request)
DEVICE_STATE = {"D_A_2_3": "99", "D_A_2_2": "118", "D_Y_13": "1"}
PREFIX = "p"
TODAY = datetime.date(2026, 11, 23)
MEMORY = [f"D_Y_2_{n}" for n in range(1, 15)]


@pytest.fixture
def mails(
    monkeypatch: pytest.MonkeyPatch,
) -> list[tuple[str, configuration.Mail, typing.Any]]:
    """records data and error mails instead of sending them"""
    sent: list[tuple[str, configuration.Mail, typing.Any]] = []

    def record(
        settings: configuration.Mail,
        subject: str,
        text: str,
        attachments: collections.abc.Iterable[pathlib.Path] = (),
        html: str | None = None,
    ) -> None:
        if subject == cli.ERROR_MAIL_SUBJECT:
            sent.append((subject, settings, text))
        else:
            # the data mail attaches the csv files of the data folder
            sent.append(("data", settings, next(iter(attachments)).parent))

    monkeypatch.setattr(mail, "send_mail", record)
    return sent


def mail_settings(config_data: dict[str, typing.Any]) -> configuration.Mail:
    """the mail section of config_data as the loaded configuration has it"""
    section = config_data["mail"]
    return configuration.Mail(
        smtp_server=section["smtpServer"],
        smtp_port=section["smtpPort"],
        smtp_security=None,
        sender_email=section["senderEmail"],
        sender_password=section["senderPassword"],
        recipients=tuple(section["recipients"]),
        subject=section["subject"],
        retries=3,
        retry_delay=5.0,
    )


@pytest.fixture
def logs(
    caplog: pytest.LogCaptureFixture,
) -> collections.abc.Callable[[], list[tuple[str, str]]]:
    """(level, message) of the records of the data collector, INFO and above"""
    caplog.set_level(logging.INFO, logger=cli.package_logger.name)

    def records() -> list[tuple[str, str]]:
        return [
            (record.levelname, record.getMessage())
            for record in caplog.records
            if record.name.startswith(f"{cli.package_logger.name}.")
        ]

    return records


# --- report_error: log and error mail ------------------------------------------------


def test_report_error_logs_and_sends_the_error_mail(
    mails: list[tuple[str, gruenbeck.config.Mail, typing.Any]],
    logs: collections.abc.Callable[[], list[tuple[str, str]]],
    loaded_config: gruenbeck.config.Configuration,
) -> None:
    # no exit (no SystemExit): since P006-S4 main() sets the exit code
    cli.report_error(loaded_config.mail, "something failed")

    assert mails == [
        (
            "gruenbeck data collector failure",
            loaded_config.mail,
            "something failed",
        )
    ]
    assert logs() == [
        ("ERROR", "something failed"),
        ("INFO", "Error notification email sent"),
    ]


def test_report_error_sends_a_text_mail_over_smtp(
    smtp: "FakeSMTP", sleeps: list[float], loaded_config: gruenbeck.config.Configuration
) -> None:
    cli.report_error(loaded_config.mail, "something failed")

    (message,) = smtp.messages()
    assert message["Subject"] == "gruenbeck data collector failure"
    assert message.get_content_type() == "text/plain"
    assert message.get_content() == "something failed\n"


def test_failed_error_mail_is_logged(
    smtp: "FakeSMTP",
    sleeps: list[float],
    logs: collections.abc.Callable[[], list[tuple[str, str]]],
    loaded_config: gruenbeck.config.Configuration,
) -> None:
    smtp.errors = [("login", smtplib.SMTPAuthenticationError(535, b"bad credentials"))]

    cli.report_error(loaded_config.mail, "something failed")

    assert logs() == [
        ("ERROR", "something failed"),
        (
            "ERROR",
            "Failed to send error notification email:"
            " Authentication failed: (535, b'bad credentials')",
        ),
    ]


def test_error_mail_without_mail_configuration_is_logged(
    smtp: "FakeSMTP", logs: collections.abc.Callable[[], list[tuple[str, str]]]
) -> None:
    # None: the mail section of the configuration is missing or invalid
    cli.report_error(None, "something failed")

    assert logs() == [
        ("ERROR", "something failed"),
        ("ERROR", "Failed to send error notification email: no valid mail configuration"),
    ]
    assert smtp.connections == []


def test_texts_with_percent_signs_are_logged_unchanged(
    mails: list[tuple[str, gruenbeck.config.Mail, typing.Any]],
    logs: collections.abc.Callable[[], list[tuple[str, str]]],
    loaded_config: gruenbeck.config.Configuration,
) -> None:
    cli.report_error(loaded_config.mail, "the date does not match '%d.%m.%Y'")

    assert logs()[0] == ("ERROR", "the date does not match '%d.%m.%Y'")


# --- configuration and data folder ---------------------------------------------------


def test_missing_configuration_exits_with_1_without_mail(
    mails: list[tuple[str, gruenbeck.config.Mail, typing.Any]],
    logs: collections.abc.Callable[[], list[tuple[str, str]]],
    tmp_path: pathlib.Path,
) -> None:
    config_file = tmp_path / "missing.json"

    assert cli.main(str(config_file)) == 1

    assert logs()[1:] == [
        (
            "ERROR",
            f"no configuration: {config_file} not found; use --config-file / -c or set"
            " GRUENBECK_CONFIG",
        )
    ]
    assert mails == []


def test_invalid_json_exits_with_1_without_mail(
    mails: list[tuple[str, gruenbeck.config.Mail, typing.Any]],
    logs: collections.abc.Callable[[], list[tuple[str, str]]],
    tmp_path: pathlib.Path,
) -> None:
    config_file = tmp_path / "config.json"
    config_file.write_text("{not json")

    assert cli.main(str(config_file)) == 1

    assert logs()[1:] == [
        (
            "ERROR",
            f"configuration file {config_file} is not valid JSON: Expecting property name"
            " enclosed in double quotes: line 1 column 2 (char 1)",
        ),
        ("ERROR", "Failed to send error notification email: no valid mail configuration"),
    ]
    assert mails == []


def test_invalid_configuration_sends_every_problem_by_mail(
    mails: list[tuple[str, gruenbeck.config.Mail, typing.Any]],
    logs: collections.abc.Callable[[], list[tuple[str, str]]],
    config_data: dict[str, typing.Any],
    write_config: collections.abc.Callable[..., pathlib.Path],
) -> None:
    del config_data["dataPath"]
    config_data["softWaterSystem"]["timeout"] = 0

    assert cli.main(str(write_config(config_data))) == 1

    message = (
        "invalid config parameter softWaterSystem.timeout 0: must be a number greater"
        " than 0; no config parameter: 'dataPath'"
    )
    assert logs()[1] == ("ERROR", message)
    assert mails == [("gruenbeck data collector failure", mail_settings(config_data), message)]


def test_invalid_mail_section_exits_with_1_without_mail(
    mails: list[tuple[str, gruenbeck.config.Mail, typing.Any]],
    logs: collections.abc.Callable[[], list[tuple[str, str]]],
    config_data: dict[str, typing.Any],
    write_config: collections.abc.Callable[..., pathlib.Path],
) -> None:
    config_data["mail"]["smtpPort"] = "smtp"

    assert cli.main(str(write_config(config_data))) == 1

    assert logs()[1:] == [
        (
            "ERROR",
            "invalid config parameter mail.smtpPort 'smtp': expected a port number 1 ... 65535",
        ),
        ("ERROR", "Failed to send error notification email: no valid mail configuration"),
    ]
    assert mails == []


def test_data_folder_is_created(
    tmp_path: pathlib.Path, loaded_config: gruenbeck.config.Configuration
) -> None:
    folder = tmp_path / "data"

    assert collector.get_data_folder(loaded_config) == folder
    assert folder.is_dir()


def test_data_folder_without_permission_is_an_error(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: pathlib.Path,
    loaded_config: gruenbeck.config.Configuration,
) -> None:
    def denied(data_folder: object) -> typing.NoReturn:
        raise PermissionError(13, "Permission denied", str(data_folder))

    monkeypatch.setattr(storage, "check_data_folder", denied)

    with pytest.raises(storage.StorageError) as err:
        collector.get_data_folder(loaded_config)

    assert str(err.value) == (
        f"creation data folder failed: [Errno 13] Permission denied: '{tmp_path / 'data'}'"
    )


def test_data_folder_in_a_missing_folder_is_an_error(
    tmp_path: pathlib.Path,
    config_data: dict[str, typing.Any],
    write_config: collections.abc.Callable[..., pathlib.Path],
) -> None:
    config_data["dataPath"] = str(tmp_path / "a" / "data")
    loaded = gruenbeck.config.load_configuration(write_config(config_data))

    # only the last folder is created; up to P006-S4 a traceback without error mail
    with pytest.raises(storage.StorageError) as err:
        collector.get_data_folder(loaded)

    assert str(err.value) == (
        "creation data folder failed: [Errno 2] No such file or directory:"
        f" '{tmp_path / 'a' / 'data'}'"
    )


# --- fake device ----------------------------------------------------------------------


class FakeDevice:
    """
    fake device: `errors` are raised by the next requests, then it answers `answer`;
    `calls` records (host, parameters, timeout)
    """

    def __init__(self) -> None:
        self.calls: list[tuple[str, list[str], float]] = []
        self.errors: list[BaseException] = []
        self.answer: dict[str, str | None] = {
            "D_C_4_2": "16:00",
            **dict.fromkeys(MEMORY, "1"),
            **DEVICE_STATE,
        }

    def fetch(
        self,
        host: str,
        parameters: collections.abc.Iterable[str],
        timeout: float,
        session: object = None,
    ) -> dict[str, str | None]:
        self.calls.append((host, list(parameters), timeout))
        if self.errors:
            raise self.errors.pop(0)
        return dict(self.answer)


@pytest.fixture
def device(monkeypatch: pytest.MonkeyPatch) -> FakeDevice:
    """fake device, see FakeDevice"""
    fake = FakeDevice()
    monkeypatch.setattr(gruenbeck.device, "get_data_from_mux_http", fake.fetch)
    return fake


# --- data mail: send_data_mail ---------------------------------------------------------


def attachments_of(
    message: email.message.EmailMessage,
) -> list[tuple[str, str | None, typing.Any]]:
    """(content type, filename, content) of every attachment of a multipart/mixed mail"""
    return [
        (part.get_content_type(), part.get_filename(), part.get_payload(decode=True))
        for part in list(message.iter_parts())[1:]
    ]


def test_send_data_mail_sends_the_csv_files_of_the_data_folder(
    smtp: "FakeSMTP",
    logs: collections.abc.Callable[[], list[tuple[str, str]]],
    tmp_path: pathlib.Path,
    loaded_config: gruenbeck.config.Configuration,
) -> None:
    (tmp_path / "gruenbeck_2026.csv").write_text("date,value\n2026-11-22,101\n")
    (tmp_path / "gruenbeck_2025.csv").write_bytes(b"date,value\r\n2025-12-31,3\r\n")
    (tmp_path / "notes.txt").write_text("not attached")
    (tmp_path / "sub").mkdir()
    (tmp_path / "sub" / "deeper.csv").write_text("not attached")

    collector.send_data_mail(loaded_config, tmp_path, TODAY)

    (message,) = smtp.messages()
    # the subject is the one of the mail section with the week; the files of this test do not
    # have the prefix of the configuration, so the statistics find no value
    assert message["Subject"] == "[data collector] - gruenbeck - week 47/2026: no values"
    assert message.get_content_type() == "multipart/mixed"
    # the first part is the text and the HTML next to each other (tests/test_data_mail.py): the
    # text starts with the summary of the week, the tables follow; attachments sorted by name
    body = next(message.iter_parts())
    assert body.get_content_type() == "multipart/alternative"
    text, html = body.iter_parts()
    assert (text.get_content_type(), html.get_content_type()) == ("text/plain", "text/html")
    assert text.get_content().startswith(
        "Week 47/2026 (2026-11-16 .. 2026-11-22): no values\n"
        "  incomplete: 7 days without data\n\n"
        "Run on 2026-11-23, all figures in liters.\n"
    )
    assert html.get_content().startswith("<!DOCTYPE html>")
    assert attachments_of(message) == [
        ("text/csv", "gruenbeck_2025.csv", b"date,value\r\n2025-12-31,3\r\n"),
        ("text/csv", "gruenbeck_2026.csv", b"date,value\n2026-11-22,101\n"),
    ]
    assert logs() == [("INFO", "mail sent successfully")]


def test_send_data_mail_without_csv_files_says_so(
    smtp: "FakeSMTP",
    logs: collections.abc.Callable[[], list[tuple[str, str]]],
    tmp_path: pathlib.Path,
    loaded_config: gruenbeck.config.Configuration,
) -> None:
    (tmp_path / "notes.txt").write_text("not attached")

    collector.send_data_mail(loaded_config, tmp_path, TODAY)

    (message,) = smtp.messages()
    # nothing to attach: the text and the HTML are the whole mail
    assert message.get_content_type() == "multipart/alternative"
    text, html = message.iter_parts()
    # the note comes below the summary
    assert text.get_content().startswith(
        "Week 47/2026 (2026-11-16 .. 2026-11-22): no values\n"
        "  incomplete: 7 days without data\n\n"
        "Run on 2026-11-23, all figures in liters.\n\n"
        "No data files found to attach.\n\n"
        "Last week: week 47/2026, 2026-11-16 .. 2026-11-22\n"
    )
    assert "No data files found to attach." in html.get_content()
    assert logs() == [("INFO", "mail sent successfully")]


def test_send_data_mail_without_data_folder_raises_storage_error(
    smtp: "FakeSMTP",
    logs: collections.abc.Callable[[], list[tuple[str, str]]],
    tmp_path: pathlib.Path,
    loaded_config: gruenbeck.config.Configuration,
) -> None:
    folder = tmp_path / "missing"

    with pytest.raises(
        storage.StorageError, match=r"^data folder does not exist or is not a directory: "
    ) as err:
        collector.send_data_mail(loaded_config, folder, TODAY)

    assert str(err.value) == f"data folder does not exist or is not a directory: {folder}"
    # cli.main logs the error (test_run_with_failed_data_mail_keeps_the_data_and_exits_with_1)
    assert logs() == []
    assert smtp.connections == []


@pytest.mark.parametrize(
    ("error", "message", "unexpected"),
    [
        (mail.MailError("Authentication failed: x"), "Authentication failed: x", False),
        (RuntimeError("boom"), "unexpected error: RuntimeError: boom", True),
        (
            mail.MailError("Unexpected error while sending email: OSError: x", unexpected=True),
            "Unexpected error while sending email: OSError: x",
            True,
        ),
    ],
    ids=["expected", "unexpected-in-collector", "unexpected-in-mail"],
)
def test_failed_data_mail_raises_mail_error(
    monkeypatch: pytest.MonkeyPatch,
    logs: collections.abc.Callable[[], list[tuple[str, str]]],
    tmp_path: pathlib.Path,
    loaded_config: gruenbeck.config.Configuration,
    error: Exception,
    message: str,
    unexpected: bool,
) -> None:
    def fail(
        settings: configuration.Mail,
        subject: str,
        text: str,
        attachments: collections.abc.Iterable[pathlib.Path] = (),
        html: str | None = None,
    ) -> typing.NoReturn:
        raise error

    monkeypatch.setattr(mail, "send_mail", fail)

    with pytest.raises(mail.MailError) as err:
        collector.send_data_mail(loaded_config, tmp_path, TODAY)

    assert str(err.value) == message
    # an unexpected error is the cause of the MailError, a MailError is raised as it is (and
    # keeps whether it is unexpected)
    assert err.value is error or err.value.__cause__ is error
    assert err.value.unexpected is unexpected
    assert logs() == []


def test_data_mail_over_smtp_with_rejected_login_raises_mail_error(
    smtp: "FakeSMTP",
    sleeps: list[float],
    logs: collections.abc.Callable[[], list[tuple[str, str]]],
    tmp_path: pathlib.Path,
    loaded_config: gruenbeck.config.Configuration,
) -> None:
    smtp.errors = [("login", smtplib.SMTPAuthenticationError(535, b"bad credentials"))]

    with pytest.raises(
        mail.MailError, match=r"^Authentication failed: \(535, b'bad credentials'\)$"
    ):
        collector.send_data_mail(loaded_config, tmp_path, TODAY)
    assert logs() == []


# --- complete run -------------------------------------------------------------------


@pytest.fixture
def run(
    device: FakeDevice,
    mails: list[tuple[str, configuration.Mail, typing.Any]],
    monkeypatch: pytest.MonkeyPatch,
    config_data: dict[str, typing.Any],
    write_config: collections.abc.Callable[..., pathlib.Path],
) -> collections.abc.Callable[..., int]:
    """
    run main() on TODAY 16:00 with the fake device
    :return: function(**changes); a change replaces a top-level key of the
        configuration, None removes it
    """
    now = datetime.datetime.combine(TODAY, datetime.time(16, 0))
    monkeypatch.setattr(collector, "local_now", lambda: now)

    def run_main(**changes: typing.Any) -> int:
        config = copy.deepcopy(config_data)
        config["dataFile"]["prefix"] = PREFIX
        config.update(changes)
        config_file = write_config(
            {key: value for key, value in config.items() if value is not None}
        )
        return cli.main(str(config_file))

    return run_main


def test_successful_run_logs_start_and_end(
    run: collections.abc.Callable[..., int],
    device: FakeDevice,
    mails: list[tuple[str, gruenbeck.config.Mail, typing.Any]],
    logs: collections.abc.Callable[[], list[tuple[str, str]]],
    tmp_path: pathlib.Path,
    config_data: dict[str, typing.Any],
) -> None:
    assert run() == 0

    assert logs()[0] == ("INFO", f"run script: {sys.argv[0]}, version {version.get_version()}")
    assert logs()[-2:] == [
        ("INFO", "mail sent successfully"),
        ("INFO", "Data collection completed"),
    ]
    assert mails == [("data", mail_settings(config_data), tmp_path / "data")]
    assert len((tmp_path / "data" / f"{PREFIX}_2026.csv").read_text().splitlines()) == 15


def test_run_with_failed_data_mail_keeps_the_data_and_exits_with_1(
    run: collections.abc.Callable[..., int],
    device: FakeDevice,
    monkeypatch: pytest.MonkeyPatch,
    logs: collections.abc.Callable[[], list[tuple[str, str]]],
    tmp_path: pathlib.Path,
) -> None:
    subjects = []

    def fail(
        settings: configuration.Mail,
        subject: str,
        text: str,
        attachments: collections.abc.Iterable[pathlib.Path] = (),
        html: str | None = None,
    ) -> typing.NoReturn:
        subjects.append(subject)
        raise mail.MailError("Authentication failed: refused")

    monkeypatch.setattr(mail, "send_mail", fail)

    assert run() == 1
    assert (tmp_path / "data" / f"{PREFIX}_2026.csv").exists()
    assert logs()[-2:] == [
        ("ERROR", "mail sending failed: Authentication failed: refused"),
        ("ERROR", "data was collected and stored, but email sending failed"),
    ]
    # no error mail in this case: the data mail was the only attempt
    assert subjects == ["[data collector] - gruenbeck - week 47/2026: 7 l"]


def test_run_without_consumption_values_is_an_error(
    run: collections.abc.Callable[..., int],
    device: FakeDevice,
    sleeps: list[float],
    mails: list[tuple[str, gruenbeck.config.Mail, typing.Any]],
    tmp_path: pathlib.Path,
) -> None:
    device.answer = {"D_C_4_2": "16:00"}

    assert run() == 1
    # the places are missing: asked again like an empty response, then an error
    assert [text for kind, _, text in mails] == [
        f"failed to get device data after 6 attempts: device response lacks {', '.join(MEMORY)}"
    ]
    assert len(device.calls) == 6
    assert list((tmp_path / "data").iterdir()) == []


def test_run_without_configuration_file_asks_nobody(
    device: FakeDevice,
    mails: list[tuple[str, gruenbeck.config.Mail, typing.Any]],
    tmp_path: pathlib.Path,
) -> None:
    assert cli.main(str(tmp_path / "missing.json")) == 1
    assert device.calls == []
    assert mails == []


@pytest.mark.parametrize(
    ("changes", "message"),
    [
        ({"dataPath": None}, "no config parameter: 'dataPath'"),
        ({"dataFile": None}, "no config parameter: 'dataFile'"),
        ({"softWaterSystem": None}, "no config parameter: 'softWaterSystem'"),
        ({"softWaterSystem": {}}, "no config parameter: 'softWaterSystem.host'"),
        (
            {"dataPath": None, "softWaterSystem": {"host": ""}},
            "invalid config parameter softWaterSystem.host '': expected a non-empty"
            " text; no config parameter: 'dataPath'",
        ),
    ],
    ids=lambda value: value if isinstance(value, str) else str(value),
)
def test_run_with_incomplete_configuration_fails_before_asking_the_device(
    run: collections.abc.Callable[..., int],
    device: FakeDevice,
    mails: list[tuple[str, gruenbeck.config.Mail, typing.Any]],
    tmp_path: pathlib.Path,
    changes: typing.Any,
    message: str,
) -> None:
    assert run(**changes) == 1
    assert device.calls == []
    assert [text for _, _, text in mails] == [message]
    assert not list(tmp_path.glob("data/*.csv"))


def test_run_without_valid_mail_section_fails_without_mail(
    run: collections.abc.Callable[..., int],
    device: FakeDevice,
    mails: list[tuple[str, gruenbeck.config.Mail, typing.Any]],
    logs: collections.abc.Callable[[], list[tuple[str, str]]],
    tmp_path: pathlib.Path,
) -> None:
    assert run(mail=None, dataPath=None) == 1
    assert device.calls == []
    assert mails == []
    assert logs()[1] == (
        "ERROR",
        "no config parameter: 'mail'; no config parameter: 'dataPath'",
    )
