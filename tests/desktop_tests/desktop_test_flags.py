# -*- coding: utf-8 -*-
from typing import Optional

from invoke import Exit

from .desktop_editor_testing import DesktopTestData
from .desktop_packages import LINUX_ONLY_PACKAGES
from .puppeteer import PuppeteerTestData

PUPPETEER_PACKAGES: tuple = PuppeteerTestData.packages
"""--package values of the puppeteer tests: the deb, rpm or exe installed instead of the portable build."""
OLD_PACKAGES: tuple = DesktopTestData.packages
"""--package values of the desktop_editor_testing tests (--old); without --package they test community."""


def check_desktop_test_flags(old: bool, package: Optional[str], puppeteer_flags: dict, old_flags: dict) -> None:
    """
    Stop on a flag of the other kind of tests or a --package value these tests do not have.

    :raises Exit: with the reason
    """
    mode, packages = ('--old', OLD_PACKAGES) if old else ('puppeteer', PUPPETEER_PACKAGES)
    wrong = [f"--{flag.replace('_', '-')}" for flag, value in (puppeteer_flags if old else old_flags).items() if value]
    if wrong:
        raise Exit(
            f"{', '.join(wrong)}: not for the {mode} tests" + ("" if old else " (add --old for desktop_editor_testing)"),
            code=1,
        )
    if package is not None and package not in packages:
        raise Exit(f"--package {package}: the {mode} tests take {', '.join(packages) or 'no --package'}", code=1)
    if old and old_flags.get('update_from_version') and package in LINUX_ONLY_PACKAGES:
        raise Exit(f"--update-from-version: not with --package {package}, only community and enterprise", code=1)
