"""the form of the messages of the commands on stderr (P017-S8)"""

import logging

import pytest

from gruenbeck import messages


def test_an_error_and_a_warning_name_the_command(capsys: pytest.CaptureFixture[str]) -> None:
    messages.print_error("gruenbeck-x", "cannot read")
    messages.print_warning("gruenbeck-x", ValueError("odd value"))

    output = capsys.readouterr()
    assert output.err == "gruenbeck-x: cannot read\ngruenbeck-x: warning: odd value\n"
    assert output.out == ""


def test_logged_warnings_and_errors_of_the_package_have_the_same_form(
    capsys: pytest.CaptureFixture[str],
) -> None:
    logger = logging.getLogger("gruenbeck.some_module")
    before = list(logging.getLogger("gruenbeck").handlers)

    with messages.log_to_stderr("gruenbeck-x"):
        logger.info("not shown")
        logger.warning("value %s is ignored", 7)
        logger.error("cannot go on")

    assert capsys.readouterr().err == (
        "gruenbeck-x: warning: value 7 is ignored\ngruenbeck-x: cannot go on\n"
    )
    assert logging.getLogger("gruenbeck").handlers == before


def test_a_logged_warning_keeps_its_traceback(capsys: pytest.CaptureFixture[str]) -> None:
    logger = logging.getLogger("gruenbeck.some_module")

    with messages.log_to_stderr("gruenbeck-x"):
        try:
            raise RuntimeError("boom")
        except RuntimeError:
            logger.warning("statistics failed", exc_info=True)

    err = capsys.readouterr().err
    assert err.startswith("gruenbeck-x: warning: statistics failed\nTraceback ")
    assert err.endswith("RuntimeError: boom\n")


def test_the_handler_is_removed_after_an_exception() -> None:
    before = list(logging.getLogger("gruenbeck").handlers)

    with pytest.raises(KeyboardInterrupt), messages.log_to_stderr("gruenbeck-x"):
        raise KeyboardInterrupt

    assert logging.getLogger("gruenbeck").handlers == before
