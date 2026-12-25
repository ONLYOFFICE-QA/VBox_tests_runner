# -*- coding: utf-8 -*-
"""
Logs of the test runs in reports/logs: everything the runner prints, with the time and the level.
"""
import logging
import re
import sys
from collections import defaultdict
from contextlib import contextmanager, suppress
from datetime import datetime, timedelta
from os import makedirs
from os.path import join
from pathlib import Path

from rich import get_console
from rich.console import Console, RenderHook
from rich.text import Text
from telegram import set_log_handler

from .console import MyConsole, print
from .test_data.paths import LocalPaths

# How many last logs of one kind, e.g. of one test on one VM, are kept and for how long
KEEP_LOGS = 10
KEEP_DAYS = 14

_TIME_FORMAT = '%Y%m%d_%H%M%S'

logger = logging.getLogger('vbox_runner')
logger.setLevel(logging.INFO)
logger.propagate = False


class _PrintToLog(RenderHook):
    """
    Writes the text printed to a rich console to the log.
    """

    def process_renderables(self, renderables: list) -> list:
        for renderable in renderables:
            # without the lines of dashes that frame a message on the console
            printed = re.sub(r'^-{90}$', '', renderable.plain, flags=re.M) if isinstance(renderable, Text) else ''
            if printed.strip():
                level, text = re.match(r'\s*(?:\|?(INFO|WARNING|ERROR)\|)?\s*(.*)', printed, re.DOTALL).groups()
                level = getattr(logging, level or 'INFO')
                # a warning printed by an except block gets the traceback the console does not show
                logger.log(level, text.rstrip(), exc_info=level > logging.INFO and sys.exc_info()[0] is not None)
        return renderables


class _LogFormatter(logging.Formatter):
    """
    Hides the Telegram token: requests puts the URL with it into its errors.
    """

    def format(self, record: logging.LogRecord) -> str:
        return re.sub(r'/bot\d+:[^/\s]+', '/bot***', super().format(record))


@contextmanager
def run_log(name: str):
    """
    Write everything printed inside the block to a new log, a failure with its traceback.
    :param name: Name of the run, e.g. ConversionTests_KUbuntu.
    """
    try:
        path = new_log_path(name)
        handler = logging.FileHandler(path, encoding='utf-8', errors='backslashreplace')
        print(f"[green]|INFO| Log of the run: [cyan]{path}[/]")
    except OSError as error:
        print(f"[bold yellow]|WARNING| The log of the run is not written: {error}")
        handler = logging.NullHandler()

    handler.setFormatter(_LogFormatter('%(asctime)s | %(levelname)-7s | %(message)s'))
    logger.addHandler(handler)
    # vboxwrapper prints to consoles of its own, one in each module
    consoles = {get_console(), MyConsole().console} | {
        module.console for module in list(sys.modules.values())
        if isinstance(getattr(module, '__dict__', {}).get('console'), Console)
    }
    for console in consoles:
        console.push_render_hook(_PrintToLog())
    # telegram makes a new console for every line, a hook can't reach it
    set_log_handler(lambda line: print(Text(line)))
    try:
        yield
    except BaseException:
        logger.exception('The run failed')
        raise
    finally:
        set_log_handler(None)
        for console in consoles:
            console.pop_render_hook()
        logger.removeHandler(handler)
        # closing writes the rest of the log: a full disk must not fail the test
        with suppress(OSError):
            handler.close()


def new_log_path(name: str, suffix: str = '') -> str:
    """
    Get the path of a new log and delete the old logs.
    :param name: Name of the log, e.g. the name of a VM.
    :param suffix: Kind of the log added after the time, e.g. _guest.
    :return: Path of the log, the file is not created.
    """
    makedirs(LocalPaths.logs_dir, exist_ok=True)
    _delete_old_logs()
    return join(LocalPaths.logs_dir, f"{name}_{datetime.now():{_TIME_FORMAT}}{suffix}.log")


def _delete_old_logs() -> None:
    """
    Delete the logs older than KEEP_DAYS and leave room for a new one among the KEEP_LOGS logs of each kind.
    """
    oldest = f"{datetime.now() - timedelta(days=KEEP_DAYS):{_TIME_FORMAT}}"
    logs = defaultdict(list)
    for path in Path(LocalPaths.logs_dir).glob('*.log'):
        if match := re.fullmatch(r'(.+)_(\d{8}_\d{6})(.*)', path.stem):
            name, created, suffix = match.groups()
            logs[name, suffix].append((created, path))

    for same_kind in logs.values():
        for number, (created, path) in enumerate(sorted(same_kind, reverse=True), start=1):
            if number >= KEEP_LOGS or created < oldest:
                # another process has deleted the log already or still writes it
                with suppress(OSError):
                    path.unlink()
