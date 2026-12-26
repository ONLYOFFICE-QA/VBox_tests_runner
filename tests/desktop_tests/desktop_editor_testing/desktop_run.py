# -*- coding: utf-8 -*-
from os import getcwd
from os.path import join
from typing import List, Optional

from ..desktop_test_base import run_on_vms
from ..desktop_test_data_base import CONFIG_FILE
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
    restore_snapshot_after: bool = False,
) -> None:
    """The desktop_editor_testing tests on the VMs (desktop-test --old)."""
    data = DesktopTestData(
        version=version,
        update_from=update_from_version,
        telegram=False, # Need run vm on vpn
        send_screenshots=detailed_telegram,
        config_path=join(getcwd(), "custom_config.json" if custom_config else CONFIG_FILE),
        custom_config_mode=custom_config,
        package=package or 'community',
        open_retries=open_retries or 0,
        retest=retest,
        restore_snapshot_after=restore_snapshot_after,
    )
    data.use_vm_names(names)
    report = DesktopReport(report_path=data.full_report_path)

    if not only_portal:
        if names:
            data.check_vm_names()
        run_on_vms(DesktopTest, data, num_processes, headless, vm_startup_delay=5)
        report.get_full(data.version)

    if only_portal and not report.exists():
        raise FileNotFoundError(f"Report file {data.full_report_path} not found")

    report.send_to_tg(data=data) if not names and not only_portal and telegram else None
    (
        report.send_to_report_portal(data.portal_project_name, data.package_name)
        if connect_portal or only_portal
        else None
    )
    report.print_summary(data.vm_names)
