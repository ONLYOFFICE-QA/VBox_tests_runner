# -*- coding: utf-8 -*-
from os import getcwd
from os.path import join
from typing import List, Optional

from rich import print
from vboxwrapper import Vbox

from ... import multiprocessing as multiprocess
from ..desktop_packages import DesktopPackages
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
) -> None:
    """The Dep.Tests/puppeteer tests on DesktopEditors (run.py --host native) on the VMs, and their report."""
    data = PuppeteerTestData(
        version=version,
        config_path=join(getcwd(), "desktop_tests_config.json"),
        suite=suite,
        test_path=test_path,
        telegram=telegram,
        package=package,
    )
    if names:
        data.vm_names = names if isinstance(names, list) else [names]

    if not only_report:
        data.vm_names = list(Vbox().check_vm_names(data.vm_names))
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
        if data.package:
            DesktopPackages(data).download(data.vm_names)

        if num_processes > 1 and len(data.vm_names) > 1:
            data.status_bar = False
            multiprocess.run(DesktopPuppeteerTest, data, num_processes, 10, headless)
        else:
            data.status_bar = True
            for vm in data.vm_names:
                try:
                    DesktopPuppeteerTest(vm, data).run(headless=headless)
                except Exception as e:
                    print(f"[red]|ERROR|{vm}| {e}")

    report = PuppeteerReport(data.full_report_path)
    if not report.get_full(str(data.version)):
        return

    print(f"[green]|INFO| Full report: [cyan]{report.path}[/]")
    if telegram:
        report.send_to_tg(data=data)

    error_vms = report.get_error_vm_list()
    missing_vm_names = report.get_missing_vm_names(data.vm_names)
    if missing_vm_names:
        print(f"[red]|ERROR| The following VMs are missing in the report: {missing_vm_names}")
    if error_vms:
        print(f"[red]|ERROR| Tests for the following VMs have errors: {error_vms}")
    elif not missing_vm_names:
        print("[green]All tests passed![/]")
