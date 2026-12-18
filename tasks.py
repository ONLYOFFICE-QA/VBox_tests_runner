# -*- coding: utf-8 -*-
"""
VBox Tests Runner - Automated testing framework for VirtualBox environments.

This module provides invoke tasks for running automated tests on VirtualBox VMs,
including desktop tests, builder tests, and scheduled test execution.

"""
from os import getcwd, system, cpu_count
from os.path import isfile, join
from typing import Optional, Union, List
import ast

from elevate import elevate
from host_tools import Process, Service
from host_tools.utils import Dir
from invoke import Exit, task
from rich import print
from rich.prompt import Confirm, Prompt
from vboxwrapper import Vbox, VboxApi, VirtualMachine

import tests.multiprocessing as multiprocess
from frameworks import PackageURLChecker, VmManager, TestScheduler
from frameworks.VboxMachine import GuestIp, VmConfig
from frameworks.DepTests import DocBuilder
from frameworks.git import branches_table
from tests import (
    BuilderReportSender,
    BuilderTestData,
    BuilderTests,
    DesktopReport,
    DesktopTest,
    DesktopTestData,
    ConversionTestData,
    ConversionTests,
    DesktopPuppeteerTest,
    PuppeteerTestData,
    PuppeteerRepo,
    PuppeteerReport,
)

@task
def conversion_test(
    c,
    version: str,
    cores: Optional[int] = None,
    direction: Optional[str] = None,
    name: Optional[str] = None,
    telegram: bool = False,
    t_format: bool = False,
    env_off: bool = False,
    quick_check: bool = False,
    x2t_limits: Optional[int] = None,
    headless: bool = False,
    errors_only: bool = True,
    ):
    """
    Run conversion tests.

    :param c: Context (invoke requirement)
    :param version: Version string to test
    :param cores: Number of CPU cores to use
    :param direction: Conversion direction
    :param name: VM name (optional)
    :param telegram: Send results to Telegram
    :param t_format: Target format for conversion
    :param env_off: Disable environment setup
    :param quick_check: Run quick check mode
    :param x2t_limits: X2T process limits
    :param errors_only: x2ttester reports only failed conversions;
        --no-errors-only reports every conversion and sends the full report zipped
    """
    test_data = ConversionTestData(
        version=version,
        config_path=join(getcwd(), "conversions_tests_config.json"),
        cores=cores or cpu_count(),
        direction=direction,
        telegram=telegram,
        t_format=t_format,
        env_off=env_off,
        quick_check=quick_check,
        x2t_limits=x2t_limits,
        check_error=True,
        out_x2ttester_param=True,
        errors_only=errors_only,
    )
    test_data.status_bar = True

    for vm_name in test_data.vm_names if not name else [name]:
        multiprocess.run_test(ConversionTests, vm_name, test_data, headless)


@task
def scheduled_tests(
    c,
    start_hour: int = None,
    end_hour: int = None,
    interval_minutes: int = None,
    base_version: str = None,
    max_builds: int = None,
):
    """
    Run scheduled version checking and testing every 30 minutes between 2 AM and 3 PM.

    This task sets up a scheduler that:
    - Checks for new versions every 30 minutes
    - Only runs between 2 AM and 3 PM
    - Automatically runs the tests of test_execution_order (desktop, desktop_pp - the puppeteer desktop tests,
      builder, core) for new versions; each VM runs only when its package (for desktop_pp - the portable build)
      exists on S3
    - Sends results to report portal

    :param c: Context (invoke requirement)
    :param start_hour: Start hour for checking (default: 2 AM)
    :param end_hour: End hour for checking (default: 3 PM)
    :param interval_minutes: Check interval in minutes (default: 30)
    """
    scheduler = TestScheduler()
    scheduler.start_scheduled_tests(
        start_hour=start_hour,
        end_hour=end_hour,
        interval_minutes=interval_minutes,
        base_version=base_version,
        max_builds=max_builds,
    )


@task
def tested_versions_status(c):
    """
    Show the status of tested versions and scheduler configuration.

    :param c: Context (invoke requirement)
    """
    scheduler = TestScheduler()
    status = scheduler.get_tested_versions_status()
    print(status)


@task
def clear_tested_versions(c, confirm: bool = False):
    """
    Clear the cache of tested versions.

    :param c: Context (invoke requirement)
    :param confirm: Skip confirmation prompt if True
    """
    if not confirm:
        response = Prompt.ask(
            "[red]Are you sure you want to clear all tested versions cache? "
            "This will cause all versions to be retested on next schedule run.[/] (yes/no)",
            default="no",
        )
        if response.lower() not in ["yes", "y"]:
            print("[yellow]Operation cancelled[/]")
            return

    scheduler = TestScheduler()
    if scheduler.clear_tested_versions():
        print("[green]|SUCCESS| Tested versions cache cleared[/]")


@task
def desktop_test(
    c,
    version: Optional[str] = None,
    update_from_version: Optional[str] = None,
    name: Optional[str | List[str]] = None,
    processes: Optional[int] = None,
    telegram: bool = False,
    detailed_telegram: bool = False,
    connect_portal: bool = False,
    custom_config: bool = False,
    headless: bool = False,
    snap: bool = False,
    appimage: bool = False,
    flatpak: bool = False,
    only_portal: bool = False,
    open_retries: Optional[int] = None,
    retest: bool = False,
    restore_snapshot_after: bool = False,
    enterprise: bool = False,
):
    """
    Run desktop tests and send reports.

    :param c: Context (invoke requirement)
    :param version: Version string to test
    :param update_from_version: Version to update from
    :param name: VM name (optional)
    :param processes: Number of parallel processes
    :param telegram: Send results to Telegram
    :param detailed_telegram: Send detailed results to Telegram
    :param connect_portal: Send results to report portal
    :param custom_config: Use custom configuration file
    :param headless: Run in headless mode
    :param snap: Test snap package
    :param appimage: Test AppImage package
    :param flatpak: Test Flatpak package
    :param open_retries: Number of retries for opening application
    :param retest: Retest failed VMs
    :param only_portal: Only send to portal, do not run tests
    :param restore_snapshot_after: Restore the VM snapshot after the tests too, as before them (frees the host disk)
    :param enterprise: Test the Enterprise packages (deb, rpm, exe) instead of the Community ones
    """
    num_processes = int(processes) if processes else 1
    names = _parse_names(name)

    data = DesktopTestData(
        version=version or Prompt.ask("[red]Please enter version"),
        update_from=update_from_version,
        telegram=False, # Need run vm on vpn
        send_screenshots=detailed_telegram,
        config_path=join(
            getcwd(),
            "custom_config.json" if custom_config else "desktop_tests_config.json",
        ),
        custom_config_mode=custom_config,
        snap=snap,
        appimage=appimage,
        flatpak=flatpak,
        open_retries=open_retries or 0,
        retest=retest,
        restore_snapshot_after=restore_snapshot_after,
        enterprise=enterprise,
    )

    report = DesktopReport(report_path=data.full_report_path)

    if not only_portal:
        if (
            (num_processes > 1 and not names and len(data.vm_names) > 1)
            or (num_processes > 1 and isinstance(names, list) and len(names) > 1)
            ):
            if isinstance(names, list):
                data.vm_names = names
            data.status_bar = False
            multiprocess.run(DesktopTest, data, num_processes, 5, headless)
        else:
            data.status_bar = True
            for vm in Vbox().check_vm_names(names if isinstance(names, list) else [names] if names else data.vm_names):
                multiprocess.run_test(DesktopTest, vm, data, headless)

        report.get_full(data.version)

    if only_portal and not isfile(data.full_report_path):
        raise FileNotFoundError(f"Report file {data.full_report_path} not found")

    report.send_to_tg(data=data) if not name and not only_portal and telegram else None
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


@task
def desktop_pp_test(
    c,
    version: Optional[str] = None,
    name: Optional[str | List[str]] = None,
    processes: Optional[int] = None,
    suite: Optional[str] = None,
    test_path: Optional[str] = None,
    headless: bool = False,
    telegram: bool = False,
    only_report: bool = False,
    restore_snapshot_after: bool = False,
):
    """
    Run Dep.Tests/puppeteer tests on DesktopEditors (run.py --host native) on VMs and collect the report.

    :param c: Context (invoke requirement)
    :param version: Desktop Editors build to test, e.g. 10.0.3.15 (downloaded by run.py on each VM)
    :param name: VM name or a list of names like "['Windows10','Ubuntu22']" (optional)
    :param processes: Number of parallel processes
    :param suite: Suite of test-suites/native/ (daily, hourly): run.py --host native --suite <suite>; default from config
    :param test_path: Test file or folder relative to puppeteer/tests, instead of a suite
    :param headless: Run Linux VMs without a VirtualBox window (Windows VMs always show one)
    :param telegram: Send the report to Telegram
    :param only_report: Do not run tests, only merge the VM reports and send them
    :param restore_snapshot_after: Restore the VM snapshot after the tests too, as before them (frees the host disk)
    """
    num_processes = int(processes) if processes else 1
    names = _parse_names(name)

    data = PuppeteerTestData(
        version=version or Prompt.ask("[red]Please enter version"),
        config_path=join(getcwd(), "desktop_puppeteer_tests_config.json"),
        suite=suite,
        test_path=test_path,
        telegram=telegram,
        restore_snapshot_after=restore_snapshot_after,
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

        if num_processes > 1 and len(data.vm_names) > 1:
            data.status_bar = False
            multiprocess.run(DesktopPuppeteerTest, data, num_processes, 10, headless)
        else:
            data.status_bar = True
            for vm in data.vm_names:
                try:
                    multiprocess.run_test(DesktopPuppeteerTest, vm, data, headless)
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


@task
def builder_test(
    c,
    version: Optional[str] = None,
    processes: Optional[int] = None,
    name: Optional[str] = None,
    headless: bool = False,
    connect_portal: bool = False,
    telegram: bool = False,
    only_portal: bool = False,
    restore_snapshot_after: bool = False,
):
    """
    Run builder tests and send reports.

    :param c: Context (invoke requirement)
    :param version: Version string
    :param processes: Number of parallel processes
    :param name: VM name (optional)
    :param headless: Run in headless mode
    :param connect_portal: Send results to report portal
    :param telegram: Send results to Telegram
    :param only_portal: Only send to portal, do not run tests
    :param restore_snapshot_after: Restore the VM snapshot after the tests too, as before them (frees the host disk)
    """
    num_processes = int(processes) if processes else 1
    data = BuilderTestData(
        version=version or Prompt.ask("[red]Please enter version"),
        config_path=join(getcwd(), "builder_tests_config.json"),
        restore_snapshot_after=restore_snapshot_after,
    )
    report_path = data.full_report_path

    if not only_portal:
        builder = DocBuilder(version=data.version)
        builder.get(
            dep_test_branch=data.dep_test_branch,
            builder_samples_branch=data.document_builder_samples_branch,
            build_tools_branch=data.build_tools_branch,
            office_js_api_branch=data.office_js_api_branch,
        )
        data.set_branches(builder.branches)
        print(branches_table(data.branches, title=f"Builder tests {data.version}: repository branches"))
        builder.compress_dep_tests(delete=False)
        builder.compress_build_tools(delete=False)
        builder.compress_office_js_api(delete=False)
        Dir.delete(builder.local_path.dep_test_path)
        Dir.delete(builder.local_path.build_tools_path)
        Dir.delete(builder.local_path.office_js_api_path)

        vms = [name] if name else data.vm_names
        try:
            if num_processes > 1 and not name and len(vms) > 1:
                data.status_bar = False
                multiprocess.run(BuilderTests, data, num_processes, 10, headless)
            else:
                data.status_bar = True
                for vm in vms:
                    multiprocess.run_test(BuilderTests, vm, data, headless)
        finally:
            print(branches_table(data.branches, title=f"Builder tests {data.version} ran on branches"))

    data.report.get_full()

    if only_portal and not isfile(report_path):
        raise FileNotFoundError(f"Report file {report_path} not found")

    report_sender = BuilderReportSender(test_data=data)

    if telegram and not only_portal:
        report_sender.to_telegram()

    if connect_portal or only_portal:
        report_sender.to_report_portal(project_name=data.portal_project_name)


@task
def run_vm(c, name: str = "", headless=False):
    """
    Run a virtual machine and wait for it to be ready.

    :param c: Context (invoke requirement)
    :param name: VM name
    :param headless: Run in headless mode
    """
    vm = VirtualMachine(Vbox().check_vm_names(name))
    vm.run(headless=headless)
    vm.network.wait_up(status_bar=True)
    vm.wait_logged_user(status_bar=True)
    # Net/0 of a NAT + host-only VM is NAT 10.0.2.15, the host reaches it on the host-only address
    guest_ip = GuestIp(vm=vm, vm_config=VmConfig(vm_name=vm.name))
    ip = guest_ip.wait_reachable() if guest_ip.hostonly else guest_ip.get()
    return print(
        f"[green]ip: [red]{ip}[/]\nuser: [red]{vm.get_logged_user()}[/]"
    )


@task
def stop_vm(c, name: Optional[str] = None, group_name: Optional[str] = None):
    """
    Stop a virtual machine or a group of virtual machines.

    :param c: Context (invoke requirement)
    :param name: VM name
    :param group_name: Group name
    """
    vms = (
        [VirtualMachine(Vbox().check_vm_names(name))]
        if name
        else [
            VirtualMachine(vm_info[1])
            for vm_info in Vbox().vm_list(group_name=group_name)
        ]
    )

    if not name:
        Prompt.ask(
            f"[red]|WARNING| All running virtual machines "
            f"{('in group ' + group_name) if group_name else ''} will be stopped. Press Enter to continue."
        )

    for vm in vms:
        if vm.power_status():
            print(f"[green]|INFO| Shutting down the virtual machine: [red]{vm.name}[/]")
            vm.stop()


@task
def vm_list(c, group_name: Optional[str] = None):
    """
    List virtual machines or virtual machines in a group.

    :param c: Context (invoke requirement)
    :param group_name: Group name (optional)
    """
    vm_names = Vbox().vm_list(group_name)
    print(vm_names)
    return vm_names


@task
def out_info(c, name: str = "", full: bool = False):
    """
    Output information about a virtual machine.

    :param c: Context (invoke requirement)
    :param name: VM name (optional)
    :param full: Output full information if True
    """
    print(VirtualMachine(Vbox().check_vm_names(name)).get_info(machine_readable=full))


@task
def group_list(c):
    """
    List all VM groups.

    :param c: Context (invoke requirement)
    """
    group_names = list(filter(None, Vbox().get_group_list()))
    print(group_names)
    return group_names


@task
def reset_vbox(c, soft: bool = False):
    """
    Restart all VirtualBox processes and services.

    :param c: Context (invoke requirement)
    """
    processes = [
        "VBoxSDS.exe",
        "VBoxSVC.exe",
        "VBoxHeadless.exe",
        "VirtualBox.exe",
        "VBoxManage.exe",
        "VirtualBoxVM",
    ]

    Process.terminate(processes)
    if not soft:
        elevate(show_console=False)

        for process in processes:
            system(f"taskkill /F /IM {process}")

        for service in ["VBoxSDS", "vboxdrv"]:
            Service.restart(service)
        Service.start("VBoxSDS")


@task(
    iterable=['names'],
    help={
        'names': "VMs of the group (default: all): a name, a list \"['Windows10','Ubuntu22']\", "
                 "Windows10,Ubuntu22 or -n Windows10 -n Ubuntu22",
        'group_name': "VirtualBox group (default: DesktopTests); None: all VMs of VirtualBox (asks first)",
        'stop': "Power off running VMs first, as the tests do (asks first)",
        'dry_run': "Only show which snapshot each VM would be restored to",
    }
)
def reset_last_snapshot(
        c,
        group_name: Optional[str] = "DesktopTests",
        names: Optional[List[str]] = None,
        stop: bool = False,
        dry_run: bool = False
):
    """
    Restore the VMs of a group to their current snapshot, the same rollback the tests do before a run.

    A running VM is skipped: a test run or a person may be using it.
    With group_name None (-g None) these are all VMs of VirtualBox, the ones outside the test group too:
    asks before restoring all of them.

    :param c: Context (invoke requirement)
    :param group_name: VirtualBox group name (default: DesktopTests, the group of the test VMs; None: all VMs)
    :param names: Only these VMs of the group: a name, a list like "['Windows10','Ubuntu22']",
        Windows10,Ubuntu22 or the flag repeated (optional)
    :param stop: Power off running VMs before the rollback, as the tests do (asks first)
    :param dry_run: Only show what would be done
    """
    if group_name and group_name.strip().lower() != 'none':
        group_name = group_name.strip().strip('/')
        groups = list(filter(None, Vbox().get_group_list()))
        if group_name not in groups:
            raise ValueError(f"|ERROR| Can't found group name: {group_name}. Groups: {groups}")
        source = f"the group {group_name}"
    else:
        group_name = None
        source = "VirtualBox"

    vm_names = []
    for vm_name, vm_uuid in Vbox().vm_list(group_name):
        if VirtualMachine(vm_uuid).info.is_inaccessible():
            print(f"[yellow]|WARNING| The VM {vm_uuid} is inaccessible, skipped")
        else:
            vm_names.append(vm_name)
    selected = []
    for value in names or []:
        parsed = _parse_names(value)
        selected += [str(vm_name).strip() for vm_name in (parsed if isinstance(parsed, list) else parsed.split(','))]
    selected = [vm_name for vm_name in selected if vm_name]
    if names and not selected:
        raise ValueError(f"|ERROR| No VM names in --names: {names}")
    if selected:
        unknown = [vm_name for vm_name in selected if vm_name not in vm_names]
        if unknown:
            raise ValueError(f"|ERROR| Not in {source}: {unknown}")
        vm_names = list(dict.fromkeys(selected))

    vms = [VirtualMachine(vm_name) for vm_name in vm_names]
    no_snapshot = [vm.name for vm in vms if vm.machine.currentSnapshot is None]
    for vm_name in no_snapshot:
        print(f"[yellow]|WARNING|{vm_name}| The VM has no snapshot, skipped")
    vms = [vm for vm in vms if vm.name not in no_snapshot]
    running = [vm for vm in vms if VboxApi.is_online(vm.machine.state)]

    skipped = []
    if not stop:
        for vm in running:
            print(
                f"[yellow]|WARNING|{vm.name}| The VM is {VboxApi.state_name(vm.machine.state)}, skipped "
                f"(--stop powers it off first)"
            )
        skipped = [vm.name for vm in running]
        vms = [vm for vm in vms if vm not in running]
        running = []

    if dry_run:
        for vm in vms:
            snapshot = vm.snapshot.get_current_snapshot_info().get('name')
            action = 'Power off and restore' if vm in running else 'Restore'
            print(f"[cyan]|DRY RUN|{vm.name}| {action} snapshot: [green]{snapshot}[/]")
        return

    warnings = []
    if group_name is None and not selected and vms:
        warnings.append(f"No group given, all VMs of VirtualBox will be restored: {[vm.name for vm in vms]}")
    if running:
        warnings.append(f"These running VMs will be powered off: {[vm.name for vm in running]}")
    if warnings and not Confirm.ask(f"[red]|WARNING| {'. '.join(warnings)}. Continue?", default=False):
        print("[yellow]|INFO| Cancelled, nothing was restored")
        return

    failed = []
    for vm in vms:
        try:
            if vm in running:
                vm.stop()
            vm.snapshot.restore()
        except Exception as error:
            print(f"[red]|ERROR|{vm.name}| Not restored: {error}")
            failed.append(vm.name)

    print(f"[green]|INFO| Restored {len(vms) - len(failed)} of {len(vm_names)} VMs of {source}")
    if skipped:
        print(f"[yellow]|WARNING| Running, not restored: {skipped}")
    if no_snapshot:
        print(f"[yellow]|WARNING| No snapshot, not restored: {no_snapshot}")
    if failed:
        raise Exit(f"|ERROR| Not restored: {failed}", code=1)


@task
def download_os(c, cores: Optional[int] = None, all_vm: bool = False):
    """
    Download VM images.

    :param c: Context (invoke requirement)
    :param cores: Number of CPU cores to use (optional)
    :param all_vm: Download all VM images (optional)
    """
    VmManager().download_vm_images(cores=cores, all_vm=all_vm)


@task
def check_package(c, version: str, name: Optional[str] = None):
    """
    Check package URLs for a given version and category.

    :param c: Context (invoke requirement)
    :param version: Version string
    :param name: Category name (optional)
    """
    PackageURLChecker().run(
        versions=version, categories=[name] if name else None, stdout=True
    )


@task
def get_versions(
    c,
    version_base: str,
    name: Optional[str] = None,
    max_builds: int = 200
):
    """
    Get the latest available version and check its package.

    :param c: Context (invoke requirement)
    :param version_base: Base version string
    :param name: Category name (optional)
    :param max_builds: Maximum number of builds to check
    """
    checker = PackageURLChecker()
    checker.check_versions(base_version=version_base, max_builds=max_builds)
    last_version = checker.get_report(base_version=version_base).get_last_exists_version(category=name)
    check_package(c, version=last_version, name=name)
    return last_version


@task
def update_vm_on_host(c, names: Union[str, List[str]] = None, cores: Optional[int] = None):
    """
    Update VM on host.
    :param c: Context (invoke requirement)
    :param names: VM names
    :param cores: Number of CPU cores to use
    """
    VmManager().update_vm_on_host(vm_names=_parse_names(names), cores=cores)


@task
def update_vm_on_s3(c, names: Union[str, List[str]] = None, cores: Optional[int] = None, ignore_date: bool = False):
    """
    Update VM on S3.

    :param c: Context (invoke requirement)
    :param vm_names: VM names
    :param cores: Number of CPU cores to use
    :param ignore_date: Ignore date comparison
    """
    # # Parse names if it's a string representation of a list
    # if isinstance(names, str) and names.startswith('[') and names.endswith(']'):
    VmManager().update_vm_on_s3(vm_names=_parse_names(names), cores=cores, ignore_date=ignore_date)


def _parse_names(names: str) -> Optional[List[str]]:
    """
    Parse names if it's a string representation of a list.
    :param names: Names string
    :return: List of names
    """
    if isinstance(names, str) and names.startswith('[') and names.endswith(']'):
        try:
            return ast.literal_eval(names)
        except (ValueError, SyntaxError):
            raise ValueError(f"Invalid names: {names}")
    return names
