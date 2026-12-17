import collections.abc
import copy
import email
import email.message
import email.policy
import errno
import json
import logging
import os
import pathlib
import smtplib
import ssl
import time
import typing

import hypothesis
import pytest

from gruenbeck import config

REPO_ROOT = pathlib.Path(__file__).resolve().parents[1]

# the property tests (tests/test_properties.py): no time limit per example, because a slow or busy
# machine (CI) must not turn a correct property into a failure; the number of examples is the
# default (100) and the whole file takes about a second
hypothesis.settings.register_profile("project", deadline=None)
hypothesis.settings.load_profile("project")

# smtplib.SMTP.send_message, taken before a test replaces smtplib.SMTP by the fake server;
# Any: it is called with the fake server as self
REAL_SEND_MESSAGE: typing.Any = smtplib.SMTP.send_message


@pytest.fixture(scope="session")
def repo_root() -> pathlib.Path:
    return REPO_ROOT


@pytest.fixture(scope="session")
def config_example_file(repo_root: pathlib.Path) -> pathlib.Path:
    """example configuration; the real src/config.json is not versioned"""
    return repo_root / "src" / "config.example.json"


# mail section of the configurations of the tests (no mail leaves a test: the tests
# replace the functions of gruenbeck.mail or smtplib)
MAIL_SECTION = {
    "recipients": ["receiver@example.com"],
    "senderEmail": "sender@example.com",
    "senderPassword": "test-password",
    "smtpPort": 587,
    "smtpServer": "smtp.example.com",
    "subject": "[data collector] - gruenbeck",
}


@pytest.fixture
def config_data(tmp_path: pathlib.Path) -> dict[str, typing.Any]:
    """a complete and valid configuration as in the JSON file; data folder in tmp_path"""
    return {
        "dataFile": {
            "datePattern": "%Y-%m-%d",
            "fieldnames": {"date": "date", "value": "value"},
            "prefix": "gruenbeck_water_consumption",
        },
        "dataPath": str(tmp_path / "data"),
        "mail": copy.deepcopy(MAIL_SECTION),
        "softWaterSystem": {"host": "device.lan"},
    }


@pytest.fixture
def write_config(tmp_path: pathlib.Path) -> collections.abc.Callable[..., pathlib.Path]:
    """writes a configuration (dictionary) as JSON; returns the path of the file"""

    def write(
        data: dict[str, typing.Any], path: str | os.PathLike[str] | None = None
    ) -> pathlib.Path:
        path = pathlib.Path(path) if path is not None else tmp_path / "config.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data), encoding="utf-8")
        return path

    return write


@pytest.fixture
def loaded_config(
    config_data: dict[str, typing.Any], write_config: collections.abc.Callable[..., pathlib.Path]
) -> config.Configuration:
    """config_data, loaded and checked"""
    return config.load_configuration(write_config(config_data))


@pytest.fixture(params=["folder", "no-permission", "not-utf-8"])
def unreadable_config_file(
    request: pytest.FixtureRequest, tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> tuple[pathlib.Path, str]:
    """
    a configuration file that is there but cannot be read, one test for each reason
    :return: its path and the message of the ConfigurationError
    """
    path = tmp_path / "config.json"
    if request.param == "folder":
        path.mkdir()
        return path, f"cannot read the configuration file {path}: Is a directory"
    if request.param == "not-utf-8":
        # e.g. an editor that saves in Latin-1
        path.write_bytes('{"mail": {"subject": "Grünbeck"}}'.encode("latin-1"))
        return path, f"configuration file {path} is not valid UTF-8"

    path.write_text("{}")
    real_open = pathlib.Path.open

    # chmod 000 does not stop root, so the missing permission is simulated
    def refuse(self: pathlib.Path, *args: typing.Any, **kwargs: typing.Any) -> typing.Any:
        if self == path:
            raise PermissionError(errno.EACCES, os.strerror(errno.EACCES), str(self))
        return real_open(self, *args, **kwargs)

    monkeypatch.setattr(pathlib.Path, "open", refuse)
    return path, f"cannot read the configuration file {path}: Permission denied"


class FakeSMTP:
    """
    records connections and calls instead of talking to an SMTP server

    `errors` lists (step, exception) pairs; when a step (connect, starttls, login,
    sendmail, quit) is reached and the first pair names it, the exception is raised
    and the pair is used up.

    `refused` is what sendmail() returns for the recipients the server took no mail for
    (address -> (code, answer)), as smtplib does if the server refuses some of them.

    send_message() is the one of smtplib: it takes the envelope from the headers and
    serializes the mail, so the recorded sendmail() call is what a server would get.
    """

    def __init__(self) -> None:
        self.connections: list[dict[str, typing.Any]] = []
        self.errors: list[tuple[str, BaseException]] = []
        self.refused: dict[str, tuple[int, bytes]] = {}

    def step(self, name: str) -> None:
        if self.errors and self.errors[0][0] == name:
            raise self.errors.pop(0)[1]

    def factory(self, kind: str) -> type:
        fake = self

        class Server:
            def __init__(self, host: str, port: int, **kwargs: typing.Any) -> None:
                fake.step("connect")
                self.calls: list[tuple[typing.Any, ...]] = []
                fake.connections.append(
                    {
                        "kind": kind,
                        "host": host,
                        "port": port,
                        "kwargs": kwargs,
                        "calls": self.calls,
                    }
                )

            def __enter__(self) -> typing.Self:
                return self

            def __exit__(self, *exc_info: object) -> typing.Literal[False]:
                self.calls.append(("exit",))
                return False

            def starttls(self, context: ssl.SSLContext | None = None) -> None:
                fake.step("starttls")
                self.calls.append(("starttls", context))

            def login(self, user: str, password: str) -> None:
                fake.step("login")
                self.calls.append(("login", user, password))

            def send_message(
                self,
                msg: email.message.EmailMessage,
                from_addr: str | None = None,
                to_addrs: list[str] | None = None,
            ) -> typing.Any:
                self.calls.append(("send_message", msg))
                return REAL_SEND_MESSAGE(self, msg, from_addr, to_addrs)

            # used by smtplib.SMTP.send_message(): no EHLO, no SMTPUTF8 on the fake server
            def ehlo_or_helo_if_needed(self) -> None:
                pass

            def has_extn(self, opt: str) -> bool:
                return False

            def sendmail(
                self,
                from_addr: str,
                to_addrs: list[str],
                msg: bytes,
                mail_options: collections.abc.Sequence[str] = (),
                rcpt_options: collections.abc.Sequence[str] = (),
            ) -> dict[str, tuple[int, bytes]]:
                fake.step("sendmail")
                self.calls.append(("sendmail", from_addr, to_addrs, msg))
                return dict(fake.refused)

            def quit(self) -> None:
                fake.step("quit")
                self.calls.append(("quit",))

            def close(self) -> None:
                self.calls.append(("close",))

        return Server

    def raw_messages(self) -> list[bytes]:
        """sent mails as given to sendmail()"""
        return [
            call[3]
            for connection in self.connections
            for call in connection["calls"]
            if call[0] == "sendmail"
        ]

    def messages(self) -> list[email.message.EmailMessage]:
        """sent mails, parsed (the line ends CRLF of the transmission are read as LF)"""
        return [
            email.message_from_bytes(raw.replace(b"\r\n", b"\n"), policy=email.policy.default)
            for raw in self.raw_messages()
        ]


@pytest.fixture(autouse=True)
def restore_package_logger() -> collections.abc.Iterator[None]:
    """removes the handlers and the level that setup_logging() gives the package logger"""
    logger = logging.getLogger("gruenbeck")
    level, handlers = logger.level, list(logger.handlers)
    yield
    for handler in [h for h in logger.handlers if h not in handlers]:
        logger.removeHandler(handler)
        handler.close()
    logger.setLevel(level)


@pytest.fixture(autouse=True)
def no_environment_of_the_user(monkeypatch: pytest.MonkeyPatch) -> None:
    """the tests do not see the configuration file or the credentials of the machine"""
    monkeypatch.delenv(config.CONFIG_FILE_ENV, raising=False)
    monkeypatch.delenv(config.CREDENTIALS_DIRECTORY_ENV, raising=False)


@pytest.fixture
def smtp(monkeypatch: pytest.MonkeyPatch) -> FakeSMTP:
    """fake SMTP server in place of smtplib.SMTP and smtplib.SMTP_SSL"""
    fake = FakeSMTP()
    monkeypatch.setattr(smtplib, "SMTP", fake.factory("SMTP"))
    monkeypatch.setattr(smtplib, "SMTP_SSL", fake.factory("SMTP_SSL"))
    return fake


@pytest.fixture
def sleeps(monkeypatch: pytest.MonkeyPatch) -> list[float]:
    """records the waiting time between attempts (time.sleep) instead of waiting"""
    waited: list[float] = []
    monkeypatch.setattr(time, "sleep", waited.append)
    return waited
