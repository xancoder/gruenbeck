"""
Preview the data mail without asking the device.

Read-only tool: it builds the data mail (text, HTML, CSV files) from the yearly files in the
data folder, exactly as the data collector does after a run, but does not request the device
and does not change a file in the data folder. By default it only reports what was built
(lines "[*] ..." on stdout). Errors go to stderr as "gruenbeck-preview-mail: <message>",
warnings (e.g. of the statistics) as "gruenbeck-preview-mail: warning: <message>".

Options:

    --config-file FILE   configuration file (default $GRUENBECK_CONFIG, else ./src/config.json)
    --today YYYY-MM-DD   the day of the run (default: today); a Monday and a Thursday
                         report the same week, the day before a month ends does not
    --output-dir DIR     write data-mail.txt and data-mail.html into DIR (created if
                         missing), to open the HTML in a browser
    --send-to ADDRESS    send the mail, with the CSV files, to this address only (not to
                         the recipients of the configuration) and with the prefix
                         "[preview] " in the subject; without it nothing is sent

Usage from the repository root (same place as the data collector), with the command of the
virtual environment (a plain "uv run" would install the dev tools on the Raspberry Pi):

    .venv/bin/gruenbeck-preview-mail --output-dir ./log/preview
    .venv/bin/gruenbeck-preview-mail --send-to me@example.com

Exit code 0 if the mail was built (and written or sent as asked), 1 on an error in the
configuration, the data folder, the output folder or the sending.
"""

import argparse
import dataclasses
import datetime
import functools
import pathlib

import gruenbeck.collector
import gruenbeck.config
import gruenbeck.errors
import gruenbeck.mail
import gruenbeck.messages
import gruenbeck.version

PROG = "gruenbeck-preview-mail"
TEXT_FILE = "data-mail.txt"
HTML_FILE = "data-mail.html"
SUBJECT_PREFIX = "[preview] "


def local_today() -> datetime.date:
    """the current local day"""
    return datetime.date.today()


def day_of(text: str) -> datetime.date:
    """argparse type: a day as YYYY-MM-DD"""
    try:
        return datetime.date.fromisoformat(text)
    except ValueError as err:
        raise argparse.ArgumentTypeError(f"not a day (YYYY-MM-DD): {text}") from err


def address_of(text: str) -> str:
    """argparse type: a mail address (the mail program checks the rest)"""
    address = text.strip()
    if not address:
        raise argparse.ArgumentTypeError("must not be empty")
    return address


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog=PROG, description="build the data mail from the stored data without asking the device"
    )
    gruenbeck.config.add_config_file_option(parser)
    gruenbeck.version.add_version_option(parser)
    parser.add_argument(
        "--today",
        type=day_of,
        default=None,
        help="day of the run as YYYY-MM-DD (default: today)",
    )
    parser.add_argument(
        "--output-dir",
        type=pathlib.Path,
        default=None,
        help=f"write {TEXT_FILE} and {HTML_FILE} into this folder (default: write nothing)",
    )
    parser.add_argument(
        "--send-to",
        type=address_of,
        default=None,
        metavar="ADDRESS",
        help="send the mail to this address only, with the subject prefix"
        f" {SUBJECT_PREFIX.strip()!r} (default: send nothing)",
    )
    return parser.parse_args(argv)


def describe(
    data_mail: gruenbeck.collector.DataMail, today: datetime.date, data_path: pathlib.Path
) -> list[str]:
    """the lines that tell what was built"""
    html = (
        f"{len(data_mail.html)} characters"
        if data_mail.html is not None
        else "none (the data mail would have the text only)"
    )
    files = ", ".join(path.name for path in data_mail.files) or "none"
    return [
        f"[*] data mail for the run on {today} from {data_path}",
        f"[*] subject: {data_mail.subject}",
        f"[*] text: {len(data_mail.text.splitlines())} lines",
        f"[*] html: {html}",
        f"[*] attachments: {files}",
    ]


def write_output(
    output_dir: pathlib.Path, data_mail: gruenbeck.collector.DataMail
) -> list[pathlib.Path]:
    """
    write the text and, if it was made, the HTML of the mail
    :return: the files written
    :raises OSError: the folder or a file cannot be written
    """
    output_dir.mkdir(parents=True, exist_ok=True)
    written = []
    text_file = output_dir / TEXT_FILE
    # a mail program ends the text with a line break as well
    text_file.write_text(data_mail.text.rstrip("\n") + "\n", encoding="utf-8")
    written.append(text_file)
    if data_mail.html is not None:
        html_file = output_dir / HTML_FILE
        html_file.write_text(data_mail.html, encoding="utf-8")
        written.append(html_file)
    return written


def send_preview(
    settings: gruenbeck.config.Mail, data_mail: gruenbeck.collector.DataMail, address: str
) -> str:
    """
    send the mail to the address only
    :return: the subject of the mail
    :raises gruenbeck.mail.MailError: the mail cannot be built or sent
    """
    # the sender and the server stay the ones of the configuration
    preview = dataclasses.replace(settings, recipients=(address,))
    subject = SUBJECT_PREFIX + data_mail.subject
    gruenbeck.mail.send_mail(preview, subject, data_mail.text, data_mail.files, html=data_mail.html)
    return subject


def main(argv: list[str] | None = None) -> int:
    """
    command gruenbeck-preview-mail
    :return: exit code (the console script passes it to sys.exit)
    """
    args = parse_args(argv)
    with gruenbeck.messages.log_to_stderr(PROG):
        return preview(args)


def preview(args: argparse.Namespace) -> int:
    """build the mail, then write and send it as the options ask; the exit code"""
    error = functools.partial(gruenbeck.messages.print_error, PROG)
    today = args.today or local_today()

    try:
        # only sending the mail needs the SMTP password
        config = gruenbeck.config.load_configuration(
            args.config_file, password_required=args.send_to is not None
        )
    except FileNotFoundError:
        error(gruenbeck.config.missing_config_file_text(args.config_file))
        return 1
    except gruenbeck.config.ConfigurationError as err:
        error(f"invalid configuration: {err}")
        return 1

    try:
        data_mail = gruenbeck.collector.compose_data_mail(config, config.data_path, today)
    except gruenbeck.errors.GruenbeckError as err:
        error(err)
        return 1
    for line in describe(data_mail, today, config.data_path):
        print(line, flush=True)

    if args.output_dir is not None:
        if data_mail.html is None:
            gruenbeck.messages.print_warning(
                PROG, f"no HTML part was made: {HTML_FILE} is not written"
            )
        try:
            for path in write_output(args.output_dir, data_mail):
                print(f"[*] wrote {path}", flush=True)
        except OSError as err:
            error(f"cannot write the mail into {args.output_dir}: {err}")
            return 1

    if args.send_to is not None:
        try:
            subject = send_preview(config.mail, data_mail, args.send_to)
        except gruenbeck.errors.GruenbeckError as err:
            error(f"sending the mail failed: {err}")
            return 1
        print(f"[*] sent to {args.send_to}: {subject}", flush=True)
    return 0
