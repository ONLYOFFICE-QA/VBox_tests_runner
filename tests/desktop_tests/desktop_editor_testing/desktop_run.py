# -*- coding: utf-8 -*-
from os import getcwd
from os.path import isfile, join
from typing import List, Optional

from rich import print
from vboxwrapper import Vbox

from ... import multiprocessing as multiprocess
from .desktop_tests import DesktopTest
from .tools import DesktopReport, DesktopTestData


def run_old_desktop_tests(
    version: str,
    names: Optional[str | List[str]],
    num_processes: int,
    telegram: bool,
    headless: bool,
    package: Optional[str],
    detailed_telegram: bool,
    connect_portal: bool,
    only_portal: bool,
    update_from_version: Optional[str],
    custom_config: bool,
    retest: bool,
    open_retries: Optional[int],
) -> None:
    """The desktop_editor_testing tests on the VMs (desktop-test --old)."""
    data = DesktopTestData(
        version=version,
        update_from=update_from_version,
        telegram=False, # Need run vm on vpn
        send_screenshots=detailed_telegram,
        config_path=join(
            getcwd(),
            "custom_config.json" if custom_config else "desktop_tests_config.json",
        ),
        custom_config_mode=custom_config,
        package=package or 'community',
        open_retries=open_retries or 0,
        retest=retest,
    )
    report = DesktopReport(report_path=data.full_report_path)

    if not only_portal:
        vm_names = names if isinstance(names, list) else [names] if names else data.vm_names
        packages = data.host_packages
        if packages:
            # once for all the VMs, before they start; an unregistered VM fails in its own run, as without packages
            packages.download(set(vm_names) & set(Vbox().get_vm_names()))
        if (
            (num_processes > 1 and not names and len(data.vm_names) > 1)
            or (num_processes > 1 and isinstance(names, list) and len(names) > 1)
            ):
            if isinstance(names, list):
                data.vm_names = names
            data.status_bar = False
            multiprocess.run(DesktopTest, data, num_processes, 10, headless)
        else:
            data.status_bar = True
            for vm in Vbox().check_vm_names(vm_names):
                DesktopTest(vm, data).run(headless=headless)

        report.get_full(data.version)

    if only_portal and not isfile(data.full_report_path):
        raise FileNotFoundError(f"Report file {data.full_report_path} not found")

    report.send_to_tg(data=data) if not names and not only_portal and telegram else None
    (
        report.send_to_report_portal(data.portal_project_name, data.package_name)
        if connect_portal or only_portal
        else None
    )

    error_vms = report.get_error_vm_list()
    missing_vm_names = report.get_missing_vm_names(data.vm_names)
    if missing_vm_names:
        print(f"[red]|ERROR| The following VMs are missing in the report: {missing_vm_names}")
    if len(error_vms) > 0:
        print(f"[red]|ERROR| Tests for the following VMs have errors: {error_vms}")
    else:
        print("[green]All tests passed![/]")
