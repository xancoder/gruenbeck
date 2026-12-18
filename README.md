# data collector - soft water system - Grünbeck

[![CI](https://github.com/xancoder/gruenbeck/actions/workflows/ci.yml/badge.svg)](https://github.com/xancoder/gruenbeck/actions/workflows/ci.yml)

> This python package collects water consumption data from a "Grünbeck" soft water system and stores into csv file

## Quick start

From a clone to the weekly run, on a machine with git, [uv](https://docs.astral.sh/uv/) and systemd, such as the Raspberry Pi. Every step links to the details.

1. Get the code, install the data collector and create the folders it writes to ([install](#install-dependencies-into-a-virtual-environment)):

   ```shell script
   git clone https://github.com/xancoder/gruenbeck.git
   cd gruenbeck
   uv sync --no-dev --locked
   mkdir -p data log
   ```

2. Create the configuration ([config.json](#create-the-configjson)):

   ```shell script
   cp src/config.example.json src/config.json
   chmod 600 src/config.json
   ```

   Fill in the address of the soft water system, the mail server, the password and the recipients, and delete `dataFile.firstDate`, which a new installation usually does not need.

3. Ask the device without writing a file or sending a mail ([dry run](#dry-run)). The last line says what a run would store:

   ```shell script
   ./.venv/bin/gruenbeck-collect --dry-run
   ```

4. Send the data mail to your own address ([preview](#preview-of-the-data-mail)). Before the first run it has no values yet; that it arrives shows that the mail settings work:

   ```shell script
   ./.venv/bin/gruenbeck-preview-mail --send-to me@example.com
   ```

5. Generate the units for the current user and this repository, then run the `sudo` commands the script prints ([system service](deploy/systemd/README.md#system-service-recommended)):

   ```shell script
   ./deploy/systemd/setup_systemd.py
   ```

6. Run the collector once now and check the schedule. This run stores the values and sends the data mail to the recipients. Start it after the daily rollover of the device (here about 10:05), because the first run has no stored values to compare with ([Scheduling](#scheduling)):

   ```shell script
   sudo systemctl start gruenbeck-collector.service
   systemctl list-timers gruenbeck-collector.timer
   ```

If something fails, see [Troubleshooting](#troubleshooting).

## Getting Started

### install dependencies into a virtual environment

The project uses [uv](https://docs.astral.sh/uv/) and needs Python 3.12 or newer (uv installs it if missing). `.python-version` pins `3.15`, the version on the Raspberry Pi, for the virtual environment; CI tests 3.12 (the lowest supported version), 3.14 and 3.15. In the folder of the repository, `uv sync` creates the virtual environment `./.venv` from `pyproject.toml` and `uv.lock` and installs the package `gruenbeck` (from `src/gruenbeck/`) with the commands `gruenbeck-collect`, `gruenbeck-analyse`, `gruenbeck-preview-mail` and `gruenbeck-log-rollover` into `./.venv/bin`:

```shell script
uv sync --no-dev --locked  # data collector only (production, e.g. the Raspberry Pi)
uv sync                    # plus the dev tools (the group `dev` in pyproject.toml)
uv sync --extra analysis   # plus pandas and matplotlib for gruenbeck-analyse
uv sync --all-extras       # dev tools and the extra: what CI installs
```

`--locked` installs exactly the versions of `uv.lock` and stops with an error instead of writing a new `uv.lock` into the checkout. The dev tools are the group `dev` in `pyproject.toml` (pytest and its plugins, hypothesis, responses, ruff, mypy, pre-commit, just, git-cliff and more); production needs none of them.

Without the extra, the tests that need pandas and matplotlib are skipped; `uv sync --all-extras` runs all of them.

To update an installation such as the one on the Raspberry Pi, run `git pull` and then `uv sync --no-dev --locked` again in the repository. `./.venv/bin/gruenbeck-collect --version` shows the installed version; the first line of every run in the log file (`run script: …, version …`) shows its version.

On the Raspberry Pi, call the commands of the virtual environment (`./.venv/bin/gruenbeck-collect` and so on), as the scheduled runs do: they need no uv and change nothing. A plain `uv run <command>` syncs the virtual environment first and installs the dev tools, which production does not need.

How to work on the project (layout, tests, checks, continuous integration, release) is described in [CONTRIBUTING.md](CONTRIBUTING.md).

### create the config.json

The configuration file `./src/config.json` is not versioned because it contains the SMTP password. Create it from the example and modify it to your own needs and settings:

```shell script
cp src/config.example.json src/config.json
chmod 600 src/config.json
```

The file is read only by the service user, so restrict its permissions (`600`) and let that user own it. The SMTP password is in this file (`mail.senderPassword`) unless the service gets it as a systemd credential (see [mail settings](#mail-settings)).

All commands read `./src/config.json` (relative to the current directory) unless `--config-file` / `-c` names another file. If the environment variable `GRUENBECK_CONFIG` is set and not empty, it is the default of `--config-file` instead, so a service can read a configuration outside of the repository, e.g. `/etc/gruenbeck/config.json`; the option still wins over the variable.

The data collector and the analysis check the whole file when they start: every missing key and every invalid value is listed in one message, and the run ends with exit code 1 before the device is asked. If the `mail` section itself is valid, that message also goes out as error mail. Unknown keys (e.g. a typo in an optional key) are ignored with a warning in the log.

#### paths

| key | meaning |
|-----|---------|
| `dataPath` | folder of the yearly data files; created if it does not exist (its parent folder must exist) |

A relative path starts at the folder of the configuration file, not at the current directory: in `src/config.json`, `"../data"` is the folder `data/` of the repository. Only the default of `--config-file` (`./src/config.json` unless `GRUENBECK_CONFIG` is set) and of `--log-error` (`./log/gruenbeck_error.log`) are relative to the current directory. A command that does not find its configuration file says which path it looked for, the working directory if the path is relative, and how to name another file, e.g. `no configuration: src/config.json not found (relative to the working directory /home/pi); use --config-file / -c or set GRUENBECK_CONFIG`.

#### mail settings

The section `mail` configures the SMTP server used for the data mail and the error notifications:

| key | meaning |
|-----|---------|
| `smtpServer` | host name of the SMTP server |
| `smtpPort` | port of the SMTP server (number 1 ... 65535; a string like `"587"` is still accepted) |
| `smtpSecurity` | optional, `"ssl"` (implicit TLS, usually port 465) or `"starttls"` (usually port 587). If omitted, port 465 uses `ssl` and every other port uses `starttls` |
| `senderEmail`, `senderPassword` | login and sender address. `senderPassword` is optional if the SMTP password comes from a credential (see below) |
| `recipients` | list of recipient addresses |
| `subject` | subject of the data mail (may be empty) |
| `retries` | optional, how often a mail is sent again after a temporary error (whole number, 0 or greater, default `3`) |
| `retryDelay` | optional, seconds to wait before every repeated attempt (number, 0 or greater, default `5`) |

Temporary errors (connection lost, timeout, connection failed) are retried `retries` times, `retryDelay` seconds apart; permanent errors (wrong login, rejected sender, every recipient rejected) fail immediately. If the server refuses only some of the recipients and takes the mail for the others, the mail counts as sent and is not repeated: every refused address gets a warning in the log with the code and the answer of the server (for the data mail and for the error mail).

##### SMTP password as a systemd credential

The password need not be in `src/config.json`. If the environment variable `CREDENTIALS_DIRECTORY` is set (systemd does that for a service with `LoadCredential=`) and the folder holds a file `smtp-password`, its content is the SMTP password, without a final line break (`\n` or `\r\n`; every other character, spaces included, belongs to the password), and `senderPassword` is optional:

- Both there: the credential wins, and the log gets the warning `the credential 'smtp-password' is used as SMTP password; remove 'mail.senderPassword' from the configuration file`. Remove the key, the file does not need the password any more.
- Neither there: the configuration error names both ways (the key and the credential).
- A credential that is empty or cannot be read is a configuration error; it is not replaced by `senderPassword`. As the `mail` section is then unusable, no error mail is sent.

The password appears in no log entry and in no mail. How to create the file and let the service load it is in [deploy/systemd/README.md](deploy/systemd/README.md#smtp-password-as-credential). Commands that never log in to the SMTP server do not need the password: `gruenbeck-analyse` and `gruenbeck-preview-mail` without `--send-to` run without `senderPassword` and without a credential (a password that is there is still used and checked). `gruenbeck-collect` and `gruenbeck-preview-mail --send-to` stop with the error above if the password is missing, so start the collector through the service (`sudo systemctl start gruenbeck-collector.service`) once the key is removed.

#### device settings

The section `softWaterSystem` configures the connection to the soft water system:

| key | meaning |
|-----|---------|
| `host` | host name or IP address of the soft water system, optionally with `:<port>`, for example `softliq.lan`, `192.168.1.20` or `softliq.lan:8080` (an IPv6 address in brackets: `[fe80::1]:80`). Without `http://` and without a path: the program adds them itself, and a value such as `http://192.168.1.20` or `192.168.1.20/` is a problem of the configuration |
| `timeout` | optional, seconds to wait for the connection and for the response of the device, per attempt (number greater than 0, default `30`) |
| `retries` | optional, how often a failed request is repeated (whole number, 0 or greater, default `5`) |
| `retryDelay` | optional, backoff factor in seconds (number, 0 or greater, default `5`): the first repeat follows at once, the next ones after 2, 4, 8 ... times `retryDelay` (at most 2 minutes each) |

A request is repeated after a connection error, a timeout, an aborted connection and an HTTP server error (5xx). Other HTTP errors such as 404 fail at once. With the defaults the waits are 0, 10, 20, 40 and 80 seconds, so the device gets about 2.5 minutes to come back, for example when a run that was missed is made up right after the boot and the network is not ready yet. An answer that is no valid XML, has no values or lacks one of the 14 places `D_Y_2_1` ... `D_Y_2_14` is asked again after `retryDelay` seconds each time, up to `retries` times. If it still fails, the error is logged, an error mail is sent and the script ends with exit code 1. Every repeated request is logged as a warning. A run against a device that does not answer can take several minutes before it fails, because every attempt may wait up to `timeout` seconds.

Close the web interface of the device in the browser before a run: while it was open, the device broke off 4 of 6 requests in a test. The repeated requests often get through, but not reliably.

#### data file settings

The section `dataFile` sets the name and format of the yearly files `<prefix>_<year>.csv` in `dataPath`. Each run stores the 14-day memory of the device: the value of `D_Y_2_n` (consumption of n days ago) goes under the date of today minus n days, independent of the order of the device response.

| key | meaning |
|-----|---------|
| `prefix` | start of the file names, e.g. `"gruenbeck_water_consumption"` (no path separator) |
| `datePattern` | format of the dates in the files, with year, month and day, e.g. `"%Y-%m-%d"` or `"%d.%m.%Y"` ([format codes](https://docs.python.org/3/library/datetime.html#format-codes)). The rows are sorted by date |
| `fieldnames` | names of the two columns, `{"date": "date", "value": "value"}`; both are written as header, and existing files must have them |
| `firstDate` | optional, date `YYYY-MM-DD`, e.g. `"2026-11-20"`. Values of earlier days are not written (the log names their number), values already stored stay unchanged. Without the key every value is written. Use it while the device memory still holds values that would be stored under a wrong date, e.g. after setting the device clock. The key may stay afterwards. If all values of a run are before `firstDate`, the run fails |

#### values of the device

Every value of the response is checked before anything is written:

| value | result |
|-------|--------|
| a whole number of liters, 0 or greater (e.g. `93`; blanks around it are ignored) | stored |
| `-` (the device has no value for that place) | not written, a value already stored for that day stays; one warning per place in the log (parameter and date). If every value is `-`, the run fails |
| anything else (empty, text, a negative number, a decimal number, an element without text) | the run fails; the error mail names every such place |

In every failing case nothing is written, not even one of two yearly files, and an error mail is sent. The check includes days before `firstDate`.

#### state of the device

The same request asks for three values of the state of the device. They are not stored; the data mail shows the first two in its block ["Device"](#data-mail):

| parameter | meaning (parameter list in `assets/`) | use |
|-----------|---------------------------------------|-----|
| `D_A_2_3` | days the salt supply lasts | block "Device", warning at `14` days or less |
| `D_A_2_2` | days until the next maintenance | block "Device", warning at `14` days or less |
| `D_Y_13` | exchanger: `0` fault or regeneration, `1` in operation | log only |

A missing or invalid value never fails the run and is not asked again: the mail says `unknown` and the log gets a warning (a whole number of days is expected; blanks around it are ignored). `D_Y_13` is written to the log of every run as the device sends it and does not appear in the mail, because `0` also means that a regeneration is running, so it does not tell a fault.

#### exit codes

| exit code | meaning |
|-----------|---------|
| `0` | data collected, stored and sent by mail (also if only the [statistics in the data mail](#data-mail) failed) |
| `1` | any failure: configuration or data folder invalid, device not reachable or without values, new values that differ from the stored ones, e.g. a run before the daily rollover of the device (see the note under [Scheduling](#scheduling)), error while processing or writing data, or the data mail could not be sent (the collected data is stored anyway) |

Cron and systemd can therefore detect a failed run by its exit code.

Every failure is logged and, if the `mail` section of the configuration is valid, sent as error mail, also an unexpected one (with its traceback in the log file and in the mail). Exceptions: a configuration file that is missing, cannot be read (e.g. no permission, not UTF-8) or is not valid JSON is only logged, because the mail settings are in it, and a failed data mail is only logged (an error mail would most likely fail as well); an unexpected error of the data mail has its traceback in the log file only, an expected one (login refused, server unreachable after all attempts, mail rejected, mail cannot be built) is logged with its message only. If the log file cannot be opened (e.g. its folder `./log` is missing), the data collector only prints the reason to stderr, which the journal of a systemd service keeps.

Before it writes anything, the data collector reads every yearly file it needs. If a file lacks a column of `fieldnames`, a stored date is not exactly what `datePattern` writes (e.g. `2026-11-20` with `"%d.%m.%Y"`, or `1.12.2026` instead of `01.12.2026`), or a row ends before the value column (e.g. `2026-11-20` without a comma; an empty value after the comma is kept as it is), the run writes nothing and fails with an error mail; the message names the file and line. So changing `datePattern` or `fieldnames` later needs the existing files converted as well.

### manually running

```shell script
./.venv/bin/gruenbeck-collect -l
```

Scheduled runs call the same command of the virtual environment, so uv is not needed at run time.

`gruenbeck-collect` reports through its logging (the table below). The other commands, `gruenbeck-analyse`, `gruenbeck-preview-mail` and `gruenbeck-log-rollover`, write an error to stderr as `<command>: <message>` and a warning as `<command>: warning: <message>`. Without a log file the data collector does not start; if the path of the log file is relative, the message names the working directory, so run it from the repository root or pass `--log-error` / `-e`.

The data collector logs to two places:

| place | takes |
|-------|-------|
| stderr (the console; for a systemd service the journal) | warnings and errors, with `-l` / `--log-console` also info messages |
| the rotating file `./log/gruenbeck_error.log` (option `--log-error` / `-e`) | info messages, warnings and errors |

A scheduled run (`ExecStart` of the unit has no `-l`) therefore shows why it failed in `journalctl -u gruenbeck-collector.service`, and the log file tells for every run when it started, in which version, what it stored and whether the data mail went out:

```text
2026-12-14 16:00:01 - gruenbeck.cli - INFO - run script: ./.venv/bin/gruenbeck-collect, version 0.3.1
2026-12-14 16:00:04 - gruenbeck.storage - INFO - writing 348 rows to gruenbeck_water_consumption_2026.csv
2026-12-14 16:00:04 - gruenbeck.collector - INFO - stored 14 days (2026-11-30 to 2026-12-13) in /home/pi/gruenbeck-new/data/gruenbeck_water_consumption_2026.csv
2026-12-14 16:00:07 - gruenbeck.collector - INFO - mail sent successfully
2026-12-14 16:00:07 - gruenbeck.cli - INFO - Data collection completed
```

The rows of the second line are those of the whole yearly file, the third line counts the days of the device that the run stored (14 with the 14 day memory of the device, minus the days before `dataFile.firstDate`). A run that fails has no `stored` line.

#### dry run

`--dry-run` shows what a run would do, for example after a change of the configuration, or before a run by hand when it is unclear whether the device has passed its daily rollover:

```shell script
./.venv/bin/gruenbeck-collect --dry-run
```

It asks the device and goes the same way as a run up to the point where a run writes: the configuration (the SMTP password is not needed), the device clock, the values of the device, `dataFile.firstDate`, the yearly files and the [comparison with the stored values](#scheduling). Nothing is written (no data file, no data folder, no log file: `--log-error` has no effect) and no mail is sent, also no error mail. The table goes to stdout, one row per day of the device:

```text
Dry run on 2026-11-23: nothing is written, no mail is sent.
Data folder: /home/pi/gruenbeck-new/data

Date        Device  Stored  Result
2026-11-09     101     101  same
2026-11-10      87      87  same
...
2026-11-16      92          new
2026-11-17       -          no value
...

Salt supply for 99 days
Next maintenance in 118 days

A run would write 13 days (2026-11-09 to 2026-11-22), 6 of them new, into /home/pi/gruenbeck-new/data/gruenbeck_water_consumption_2026.csv.
```

| result | meaning |
|--------|---------|
| `new` | no value is stored for the day yet |
| `same` | the stored value is the one of the device |
| `differs` | the stored value is another one: a run would write nothing. A text in the file is shown in quotes, e.g. `'-'` |
| `before firstDate` | the day is before `dataFile.firstDate`: a run does not write it |
| `no value` | the device has no value (`-`): a run keeps what is stored |

Warnings and errors go to stderr (with `-l` also info messages). The exit code is `0` if a run could collect and store the data, else `1` with the reason as error; then the last line is `A run would write nothing.`, or there is no table if a run would already fail before it has values to compare (device, data folder or a yearly file). The mail is not tried; to check it, see the [preview of the data mail](#preview-of-the-data-mail) with `--send-to`.

### data mail

Every run ends with the data mail to the `recipients`: the subject is `mail.subject` with the last week and its total appended (see below), every CSV file directly in the data folder is attached (as `text/csv`, byte for byte as on disk, so a mail program can offer a spreadsheet app to open it; with all yearly files the mail is also a weekly backup outside of the machine), and the mail holds the statistics of the stored consumption as text and as HTML. They are calculated after the yearly files have been written, so they include the values of the run. All figures are whole liters.

The mail is `multipart/alternative` (text and HTML, the mail program shows the HTML) inside `multipart/mixed` with the CSV files. The **text** is plain ASCII with tables of a fixed column width (at most 78 characters per line). The **HTML** has the same tables, a table layout of at most 640 px with inline CSS that fits a phone. There is no configuration key for it: the data mail always has both parts.

The **subject** names the last week, so the mail list is a log of the weeks: `[data collector] - gruenbeck - week 47/2026: 707 l` (`<mail.subject> - week <ISO week>/<ISO year>: <total> l`). If `mail.subject` is empty, the subject is only the part after the hyphen (`week 47/2026: 707 l`); a week without a value has `no values` instead of the total. Salt and maintenance are added only when they are due within 14 days, e.g. `[data collector] - gruenbeck - week 47/2026: 707 l, salt for 9 days, maintenance in 3 days`. If the statistics cannot be calculated, there is no week in the subject (see "if a part cannot be made").

The mail starts with a **summary of the last week**, then the notes (e.g. that there is no data file to attach) and the tables:

```text
Week 47/2026 (2026-11-16 .. 2026-11-22): 707 l, 101 l per day
  -18 % against week 47/2025 (124 l per day)
  -4 % against the average of 5 earlier years (106 l per day)

Run on 2026-11-23, all figures in liters.
```

**Block "Device"** follows the summary and the notes and shows the [state of the device](#state-of-the-device) at the time of the run:

```text
Device

  Salt supply for 99 days
  Next maintenance in 118 days
```

If one of the two is `14` days or less, the summary has a line for it as well (`Warning: salt supply for 9 days only.`, `Warning: maintenance due in 3 days.`) and the subject names it (constants `SALT_WARNING_DAYS` and `MAINTENANCE_WARNING_DAYS` in `src/gruenbeck/report_sections.py`, not configuration keys). A value the device did not give is `unknown` and causes no warning.

The percentages are the deviation of the mean per day from the same week (same ISO week number) of the latest earlier year that is shown, and from the average of all the earlier years that are shown (only if there are several); `-18 %` means 18 % less per day than before. The mean is the one of the tables (liters per day with a value, interpolated days included), the average of several years is their total liters over their total number of days with a value, and the percent is rounded half up to a whole number. A statement that cannot be made is left out: there is none without an earlier year to compare with, and none from an earlier mean of 0 l per day. A week without a value says `no values` instead of the figures. A week with missing days or days without data has a line `incomplete: 2 days missing`, a week with interpolated days adds `1 day interpolated`.

The statistics cover, for the day of the run:

| part | period |
|------|--------|
| Last week | the last complete calendar week (Monday to Sunday) before the day of the run, with the value of every day. A run on another weekday (e.g. a missed run that the systemd timer makes up) reports the same week |
| Current month so far | the 1st up to yesterday; left out on the 1st of a month |
| Last month | the last complete month |
| Year so far | 1 January up to yesterday; left out on 1 January |
| Earlier years as a whole | the earlier years, each from 1 January to 31 December (with the limits below) |

Each of the first four parts is compared with the same period of the earlier years, latest year first: the calendar week with the same number (ISO week; week 53 only in years that have one), the same days of the month, the same days of the year (29 February counts only in leap years, so an earlier year ends at 28 February if the year of the run does not have the 29th), and for the last month the complete month. The table shows total, mean per day, the deviation (`Diff`), and the minimum and maximum with their day (`MM-DD`):

```text
Year  Period          Total    Mean     Diff          Min          Max
----  ------------  --------  -----  -------  -----------  -----------
2026  11-16..11-22     1100     157        -     90 11-21    300 11-20
2025  11-17..11-23      140      20   +686 %     20 11-17     20 11-17
```

`Diff` compares the mean per day of the period of the run with the mean per day of the year of the row, in whole percent rounded half up: `-18 %` says that 18 % less water was used per day now than in that year. The row of the run has `-`, and so does a row for which it cannot be calculated (a side without a value, or an earlier mean of 0 l per day). The table "Earlier years as a whole" has no such column.

The comparisons stay short with two limits (constants `MIN_COVERAGE` and `MAX_COMPARED_YEARS` in `src/gruenbeck/report.py`, not configuration keys):

- An earlier period is only shown if at least **half of its days have a value** (measured or interpolated): 4 of 7 days for a week, 183 of 365 or 366 days for a year. An earlier year with fewer values is left out, and so is an earlier year without any value in the period. The period of the run itself is always shown, however few values it has.
- Of the earlier years that remain, each table shows **at most the 5 latest**.

A note below the table says how many earlier years with values in the period are left out, e.g. `4 earlier years not shown.`; the legend below the tables says once why (older than the latest 5, or with values on less than half of the days). If no earlier year is left to show, the note is `No earlier year has enough values for this period.`

The legend explains `Mean`, `Min` and `Max`, the column `Diff`, and, only if they occur, the mark `*` and the years that are left out:

```text
Mean: liters per day with a value. Min and Max: measured days only.
Diff: -18 % means the mean per day is 18 % lower now than in that year.
Earlier years not shown: older than the latest 5, or with values on less than
  half of the days.
```

#### missing values and interpolation

A day is **missing** if no value is stored for it (no row, or a value that is not a number such as `-` from older runs), from the first stored day up to yesterday. Days before the first stored day and the day of the run itself are **without data**: the collector was not running yet, or the day is not over.

- A gap of up to 3 missing days with a measured day on both sides is **interpolated**: a straight line between the two values, in whole liters. The value counts for the total and the mean, is marked with `*` (in the list of days and at the total of the period) and is not used for the minimum and maximum, which are measured days only. Interpolated values exist for the statistics only; they are never written to the data files.
- Longer gaps and gaps at the edge of the data (for example no value for yesterday, which has no measured day after it) stay missing: total and mean cover the days with a value, and the period is marked below its row as `incomplete: 4 days missing` and, if it starts before the first stored day, `n days without data`.

#### if a part cannot be made

The data is stored before the mail is made, so the mail goes out whatever happens to its parts; the exit code stays `0` and the log file gets a warning with the traceback:

- the statistics cannot be calculated (e.g. a yearly file of an earlier year has no column of `fieldnames`): a note takes the place of the summary and the statistics in the text and in the HTML, and the subject is `mail.subject` without a week. The block "Device" and the warnings about salt and maintenance stay
- the HTML cannot be made: the mail has the text only

#### preview of the data mail

`gruenbeck-preview-mail` builds the data mail from the yearly files that are in the data folder already, without asking the device (so it has no block "Device" and no warning about salt or maintenance) and without changing a file in the data folder, so the mail can be looked at (and sent to your own address) between two runs. Like the data collector it takes the configuration relative to the current directory, so run it from the repository root or pass the configuration file:

```shell script
./.venv/bin/gruenbeck-preview-mail --output-dir ./log/preview
./.venv/bin/gruenbeck-preview-mail --send-to me@example.com
```

| option | meaning |
|--------|---------|
| `--config-file` / `-c` | configuration file (default: `$GRUENBECK_CONFIG` if set, else `./src/config.json`) |
| `--today YYYY-MM-DD` | the day of the run for the statistics (default: today), e.g. to see the mail of the next Monday |
| `--output-dir DIR` | write `data-mail.txt` and `data-mail.html` into `DIR` (created if missing); open the HTML in a browser. Without it nothing is written, the command only reports what it built (subject, lines of text, size of the HTML, attachments) |
| `--send-to ADDRESS` | send the mail like the data mail, with the CSV files, but to this address only and with the prefix `[preview] ` before the subject of the data mail (`[preview] [data collector] - gruenbeck - week 47/2026: 707 l`; sender and server from the `mail` section). Without it nothing is sent |

Warnings (e.g. of the statistics) go to stderr as `gruenbeck-preview-mail: warning: <message>`. An error in the configuration, the data folder, the output folder or the sending ends with `gruenbeck-preview-mail: <message>` on stderr and exit code `1`.

### analysis

`gruenbeck-analyse` prints monthly statistics per year and plots the mean consumption. It needs the extra `analysis` (pandas, matplotlib) and reads the yearly files `<prefix>_<year>.csv` from the `dataPath` of the configuration; other files in the data folder are ignored. Like the data collector it takes `--config-file` / `-c` (default `$GRUENBECK_CONFIG` if set, else `./src/config.json`, relative to the current directory) and uses `datePattern` and `fieldnames` of `dataFile`, so run it from the repository root or pass the configuration file:

```shell script
uv run --extra analysis gruenbeck-analyse
```

The table has a row per month and one for the whole year (`-` instead of the month), with `mean`, `min`, `max` and `std` of the liters per day and their `sum`. These figures are calculated from the stored values only, without the interpolation of the [data mail](#data-mail), so the two can differ.

The chart opens in a window after the table. Without a display, for example over SSH on the Raspberry Pi, no window appears, so write it into a file or leave it out:

| option | effect |
|--------|--------|
| `--chart FILE` | write the chart as PNG into `FILE` instead of showing it; needs no display. The folder of the file must exist, else the command ends with exit code `1` after the table |
| `--no-chart` | print the table only |

```shell script
uv run --extra analysis gruenbeck-analyse --chart ./log/consumption.png
```

Without the extra it ends with exit code `1` and the message `gruenbeck-analyse: the extra 'analysis' is not installed (needs matplotlib and pandas): uv sync --extra analysis`.

## Scheduling

The script should run once a week. Three ways are described in [deploy/systemd/README.md](deploy/systemd/README.md):

- **systemd service with timer** (recommended): generated by `./deploy/systemd/setup_systemd.py`, runs without a login and waits for the network, is hardened (it may only write to `data/` and `log/`) and ends after 30 minutes at the latest
- **systemd user service**: the alternative without root access
- **cron**: for machines without systemd; when switching to systemd, remove the cron entry, otherwise the data is collected twice

NOTE: The data collector stores the value of `D_Y_2_n` under today minus n days, so the run has to take place after the daily rollover of the soft water system, when `D_Y_2_1` is the consumption of the day before. The rollover does not follow the device clock: this device moves its values on every day at about 10:05, before and after its clock was set on 2026-11-19 (measured with `gruenbeck-log-rollover`). A value therefore covers the 24 hours from one rollover to the next and is stored under the day it starts. The weekly run (Monday 16:00) is well after the rollover and is based on the 14-day memory of the soft water system.

Before it writes anything, the data collector compares the new values with the days that are stored already (7 days for weekly runs); values of past days do not change on the device. If they differ, it writes nothing and fails with an error mail and exit code 1. If every new value equals the stored value of the day before, the run was probably before the rollover, for example a missed run that the systemd timer makes up (`Persistent=true`) in the morning; run it again later (`--dry-run` tells whether it would succeed now). A run before the rollover is not detected when there is no stored day to compare with (the first run, or after a pause of more than 14 days). The data collector also reads the device clock (`D_C_4_2`) and logs a warning in `log/gruenbeck_error.log` if it is missing, invalid or more than 15 minutes off; it is unknown whether the device switches to daylight saving time by itself.

## Troubleshooting

### no data mail on Monday

Look in this order, in the folder of the repository (with a [user service](deploy/systemd/README.md#user-service-alternative) add `--user` to `systemctl` and `journalctl`):

1. Did the run start, and did it fail?

   ```shell script
   systemctl list-timers gruenbeck-collector.timer
   systemctl status gruenbeck-collector.service
   ```

2. Why did it fail? The journal has the warnings and errors (add `sudo` if your user may not read it):

   ```shell script
   journalctl -u gruenbeck-collector.service
   ```

3. What did the run do? `log/gruenbeck_error.log` has every run with its start, the version, what it stored and whether the mail was sent.

If the run says `mail sent successfully` and there is still no mail, look into the spam folder and at `mail.recipients`; a refused recipient has a warning in the log. A failed run sends an error mail with the subject `gruenbeck data collector failure` (the exceptions are under [exit codes](#exit-codes)).

### messages and what to do

`…` stands for a path, a value or the reason. After a correction, `./.venv/bin/gruenbeck-collect --dry-run` shows whether a run would succeed; it does not try to send a mail.

| message | cause | what to do |
|---------|-------|------------|
| `no configuration: … not found` | the command looked at another place, usually because it was not started in the folder of the repository | start it there, or name the file with `--config-file` / `-c` or `GRUENBECK_CONFIG` |
| `cannot open the log file: …` | the folder `log/` is missing, or the command was not started in the folder of the repository | `mkdir -p log`, or name the file with `--log-error` / `-e` |
| `cannot read the configuration file …` | the user of the service may not read the file, or it is not a file | let that user own the file ([config.json](#create-the-configjson)) |
| `no config parameter: …`, `invalid config parameter …`, `configuration file … is not valid JSON: …` | a key is missing or wrong; one message lists all of them | correct the named keys |
| `no SMTP password: set …` | neither the key nor the credential is there; a command started by hand does not get the systemd credential | set the key, or start the collector through the service ([credential](#smtp-password-as-a-systemd-credential)) |
| `failed to get device data…` | the device is off or not reachable, `softWaterSystem.host` is wrong, or its web interface is open in a browser | check the address, close the web interface, try again |
| `one day late: the run was probably before the daily rollover of the device; run again later …` | the run was before the daily rollover, for example a missed run made up in the morning | start the service again later ([Scheduling](#scheduling)) |
| `the new values differ from the stored ones (…): nothing written; check the data files and the device` | a yearly file was changed, or the device reports other values for days that are stored | the dry run marks these days `differs`. Correct the yearly file (the last data mail has a copy), or keep it and set `dataFile.firstDate` to the day after the last such day |
| `… has no column …`, `… the date … does not match dataFile.datePattern …`, `… no value in the column …`, each with `nothing written` | a yearly file does not fit the section `dataFile` | correct the file named in the message (at the line it names), or `datePattern` / `fieldnames` |
| `no data was processed: all … values are before dataFile.firstDate …` | `dataFile.firstDate` is later than every day of the device | correct or delete the key |
| `creation data folder failed: …` (dry run: `data folder not usable: …`) | the data folder cannot be created or used, e.g. its parent folder is missing | create the parent folder or correct `dataPath` |
| `unexpected error: PermissionError: …`, `unexpected error: OSError: … Read-only file system …` | the data folder or a file in it belongs to another user, or the folder is not one the hardened service may write to | give it to the user of the service, or generate the units with `--write-path` ([Hardening](deploy/systemd/README.md#hardening)) |
| `mail sending failed: Authentication failed: …` | the SMTP server rejected the login | check `senderEmail` and the password (many providers want a password of their own for programs). The values are stored already; start the service again to send the mail |
| `mail sending failed: Failed to send email after … attempts: …` | the SMTP server is not reachable, or keeps answering with a temporary error | check `smtpServer`, `smtpPort`, `smtpSecurity` and the network, then start the service again |
| `status=226/NAMESPACE` (in the journal, from systemd) | a folder the service may write to does not exist | `mkdir -p data log`, or generate the units again with `--write-path` for your folders |
