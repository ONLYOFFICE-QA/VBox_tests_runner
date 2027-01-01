# -*- coding: utf-8 -*-
from os import getcwd
from os.path import join
from typing import List, Optional

from rich import print

from ..desktop_test_base import run_on_vms
from ..desktop_test_data_base import CONFIG_FILE
from .desktop_puppeteer_tests import DesktopPuppeteerTest
from .tools import PuppeteerRepo, PuppeteerReport, PuppeteerTestData


def run_puppeteer_tests(
    version: str,
    names: Optional[str | List[str]],
    num_processes: int,
    telegram: bool,
    headless: bool,
    package: Optional[str],
    suite: Optional[str],
    test_path: Optional[str],
    only_report: bool,
    restore_snapshot_after: bool = False,
) -> None:
    """The Dep.Tests/puppeteer tests on DesktopEditors (run.py --host native) on the VMs, and their report."""
    data = PuppeteerTestData(
        version=version,
        config_path=join(getcwd(), CONFIG_FILE),
        suite=suite,
        test_path=test_path,
        package=package,
        restore_snapshot_after=restore_snapshot_after,
    )
    data.use_vm_names(names)

    if not only_report:
        data.check_vm_names()
        PuppeteerRepo(
            dep_test_repo=data.dep_test_repo,
            pp_files_repo=data.pp_files_repo,
            document_formats_repo=data.document_formats_repo,
        ).prepare(
            dep_test_branch=data.dep_test_branch,
            pp_files_branch=data.pp_files_branch,
            document_formats_branch=data.document_formats_branch,
            suite=None if data.test_path else data.suite,
        )
        run_on_vms(DesktopPuppeteerTest, data, num_processes, headless)

    report = PuppeteerReport(data.full_report_path)
    if not report.get_full(str(data.version)):
        return

    print(f"[green]|INFO| Full report: [cyan]{report.path}[/]")
    if telegram:
        report.send_to_tg(data=data)

    report.print_summary(data.vm_names)
