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
from rich.prompt import Prompt
from vboxwrapper import Vbox, VirtualMachine

import tests.multiprocessing as multiprocess
from frameworks import PackageURLChecker, VmManager, TestScheduler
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
    DesktopPackages,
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
        ConversionTests(vm_name=vm_name, test_data=test_data).run(headless=headless)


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
      builder, core, desktop_pp_community and desktop_pp_enterprise - the puppeteer tests on the installed
      packages) for new versions; each VM runs only when its package (for desktop_pp - the portable build)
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


PUPPETEER_PACKAGES: tuple = PuppeteerTestData.packages
"""--package values of the puppeteer tests: the deb, rpm or exe installed instead of the portable build."""
OLD_PACKAGES: tuple = DesktopTestData.packages
"""--package values of the desktop_editor_testing tests (--old); without --package they test community."""


@task(aliases=['desktop-pp-test'])
def desktop_test(
    c,
    version: Optional[str] = None,
    name: Optional[str | List[str]] = None,
    processes: Optional[int] = None,
    telegram: bool = False,
    headless: bool = False,
    package: Optional[str] = None,
    suite: Optional[str] = None,
    test_path: Optional[str] = None,
    only_report: bool = False,
    old: bool = False,
    detailed_telegram: bool = False,
    connect_portal: bool = False,
    only_portal: bool = False,
    update_from_version: Optional[str] = None,
    custom_config: bool = False,
    retest: bool = False,
    open_retries: Optional[int] = None,
):
    """
    Run the desktop tests: the Dep.Tests/puppeteer tests by default, the desktop_editor_testing tests with --old.
    Both read desktop_tests_config.json.

    :param c: Context (invoke requirement)
    :param version: Desktop Editors build to test, e.g. 10.0.5.63
    :param name: VM name or a list of names like "['Windows10','Ubuntu22']" (optional)
    :param processes: Number of parallel processes
    :param telegram: Send the report to Telegram (--old: not with --name)
    :param headless: Run Linux VMs without a VirtualBox window (Windows VMs always show one)
    :param package: Package to test. Puppeteer: community or enterprise (the deb, rpm or exe is installed on the VM);
        without it the portable build. --old: community (default), enterprise, snap, appimage or flatpak
    :param suite: Puppeteer: suite of test-suites/native/ (daily, hourly); default from config
    :param test_path: Puppeteer: test file or folder relative to puppeteer/tests, instead of a suite
    :param only_report: Puppeteer: do not run tests, only merge the VM reports and send them
    :param old: Run the desktop_editor_testing tests instead of the puppeteer tests
    :param detailed_telegram: --old: send detailed results to Telegram
    :param connect_portal: --old: send results to report portal
    :param only_portal: --old: only send to portal, do not run tests
    :param update_from_version: --old: version to update from (community, enterprise); desktop_editor_testing
        installs both on the VM
    :param custom_config: --old: read custom_config.json instead of desktop_tests_config.json and upload it to the VMs
    :param retest: --old: retest the VMs with errors in the report
    :param open_retries: --old: number of retries for opening the application
    """
    _check_desktop_test_flags(
        old=old,
        package=package,
        puppeteer_flags={'suite': suite, 'test_path': test_path, 'only_report': only_report},
        old_flags={
            'detailed_telegram': detailed_telegram,
            'connect_portal': connect_portal,
            'only_portal': only_portal,
            'update_from_version': update_from_version,
            'custom_config': custom_config,
            'retest': retest,
            'open_retries': open_retries,
        },
    )
    if old:
        _run_old_desktop_tests(
            version=version,
            name=name,
            processes=processes,
            telegram=telegram,
            headless=headless,
            package=package,
            detailed_telegram=detailed_telegram,
            connect_portal=connect_portal,
            only_portal=only_portal,
            update_from_version=update_from_version,
            custom_config=custom_config,
            retest=retest,
            open_retries=open_retries,
        )
    else:
        _run_puppeteer_tests(
            version=version,
            name=name,
            processes=processes,
            telegram=telegram,
            headless=headless,
            package=package,
            suite=suite,
            test_path=test_path,
            only_report=only_report,
        )


def _check_desktop_test_flags(old: bool, package: Optional[str], puppeteer_flags: dict, old_flags: dict) -> None:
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
    if old and old_flags.get('update_from_version') and package in ('snap', 'appimage', 'flatpak'):
        raise Exit(f"--update-from-version: not with --package {package}, only community and enterprise", code=1)


def _run_old_desktop_tests(
    version: Optional[str],
    name: Optional[str | List[str]],
    processes: Optional[int],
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


def _run_puppeteer_tests(
    version: Optional[str],
    name: Optional[str | List[str]],
    processes: Optional[int],
    telegram: bool,
    headless: bool,
    package: Optional[str],
    suite: Optional[str],
    test_path: Optional[str],
    only_report: bool,
) -> None:
    """The Dep.Tests/puppeteer tests on DesktopEditors (run.py --host native) on the VMs, and their report."""
    num_processes = int(processes) if processes else 1
    names = _parse_names(name)

    data = PuppeteerTestData(
        version=version or Prompt.ask("[red]Please enter version"),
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
    """
    num_processes = int(processes) if processes else 1
    data = BuilderTestData(
        version=version or Prompt.ask("[red]Please enter version"),
        config_path=join(getcwd(), "builder_tests_config.json"),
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
                    BuilderTests(vm, data).run(headless=headless)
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
    return print(
        f"[green]ip: [red]{vm.network.get_ip()}[/]\nuser: [red]{vm.get_logged_user()}[/]"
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


@task
def reset_last_snapshot(c, group_name: Optional[str] = None):
    """
    Restore the last snapshot for all VMs in a group.

    :param c: Context (invoke requirement)
    :param group_name: Group name
    """
    if not group_name:
        raise ValueError("Needed specified group name")

    if group_name not in group_list(c):
        raise ValueError(f"Can't found group name: {group_name}")

    for vm_name in vm_list(c, group_name=group_name):
        VirtualMachine(vm_id=vm_name[0]).snapshot.restore()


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
