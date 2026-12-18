"""
the form of the messages of the commands on stderr: "<command>: <message>", a warning as
"<command>: warning: <message>"

gruenbeck-analyse, gruenbeck-preview-mail and gruenbeck-log-rollover write their errors and
warnings in this form, also the warnings the modules log (log_to_stderr()).
gruenbeck-collect logs its run instead (gruenbeck.cli.setup_logging()) and uses this form
only before the logging is set up.
"""

import collections.abc
import contextlib
import logging
import sys
import typing


def print_error(command: str, message: object) -> None:
    """an error of the command on stderr"""
    print(f"{command}: {message}", file=sys.stderr)


def print_warning(command: str, message: object) -> None:
    """a warning of the command on stderr"""
    print(f"{command}: warning: {message}", file=sys.stderr)


class _CommandFormatter(logging.Formatter):
    """a log record as message of the command, with its traceback if it has one"""

    def __init__(self, command: str) -> None:
        super().__init__()
        self.command = command

    @typing.override
    def format(self, record: logging.LogRecord) -> str:
        kind = "warning: " if record.levelno < logging.ERROR else ""
        return f"{self.command}: {kind}{super().format(record)}"


@contextlib.contextmanager
def log_to_stderr(command: str) -> collections.abc.Iterator[None]:
    """
    while inside: write the warnings and errors that the modules of the package log as
    messages of the command to stderr (without this, Python writes the bare message)
    """
    handler = logging.StreamHandler()
    handler.setLevel(logging.WARNING)
    handler.setFormatter(_CommandFormatter(command))
    package_logger = logging.getLogger("gruenbeck")
    package_logger.addHandler(handler)
    try:
        yield
    finally:
        package_logger.removeHandler(handler)
