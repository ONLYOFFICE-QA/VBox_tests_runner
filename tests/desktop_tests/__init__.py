# -*- coding: utf-8 -*-
"""
Desktop Editors tests on the VMs: ``puppeteer`` (Dep.Tests/puppeteer, the default of desktop-test) and
``desktop_editor_testing`` (ONLYOFFICE-QA/desktop_editor_testing, desktop-test --old), and the code both share.
"""
from .desktop_packages import DesktopPackages
from .appimage_packages import AppImagePackages
from .flatpak_packages import FlatpakPackages
from .snap_packages import SnapPackages
from .install_commands import install_commands
from .desktop_editor_testing import DesktopReport, DesktopTest, DesktopTestData, run_old_desktop_tests
from .puppeteer import DesktopPuppeteerTest, PuppeteerRepo, PuppeteerReport, PuppeteerTestData, run_puppeteer_tests
from .desktop_test_flags import check_desktop_test_flags

__all__ = [
    "DesktopPackages",
    "AppImagePackages",
    "FlatpakPackages",
    "SnapPackages",
    "install_commands",
    "DesktopReport",
    "DesktopTest",
    "DesktopTestData",
    "DesktopPuppeteerTest",
    "PuppeteerRepo",
    "PuppeteerReport",
    "PuppeteerTestData",
    "run_old_desktop_tests",
    "run_puppeteer_tests",
    "check_desktop_test_flags",
]
