# -*- coding: utf-8 -*-
from os.path import basename, isfile, join
from typing import Optional

from host_tools.utils import Dir
from rich import print

from frameworks.VboxMachine import VboxMachine
from frameworks.decorators import vm_data_created
from frameworks.package_checker.check_packages import PackageURLChecker
from frameworks.package_checker.report import CSVReport
from frameworks.test_data import PortalData
from frameworks.test_tools import TestTools, TestToolsWindows, TestToolsLinux

from .desktop_packages import LINUX_ONLY_PACKAGES, DesktopPackages
from .desktop_paths_base import DesktopPathsBase
from .desktop_report_base import DesktopReportBase
from .desktop_run_script_base import DesktopRunScriptBase


class DesktopTestToolsBase:
    """
    Test tools of one VM that both desktop suites share: the package of the VM and its checks, the status rows,
    the uploads and the start of the run on the VM. Each suite sets the class attributes below and defines
    is_supported_vm(), _handle_no_package_name(), handle_package_not_exists(url=None), _write_not_downloaded(reason),
    _get_remote_report_path(), _get_local_report_dir(), _process_results() and _upload_list(script_upload,
    package_upload).
    """

    paths_class: type[DesktopPathsBase]
    report_class: type[DesktopReportBase]
    run_script_class: type[DesktopRunScriptBase]
    checker_stdout: bool
    """Whether the package checker prints its results."""

    def __init__(self, vm_name: str, test_data):
        self.data = test_data
        self.portal_data = PortalData()
        self.vm = VboxMachine(vm_name)
        self.test_tools = self._get_test_tools()
        self.paths = None
        self._initialize_report()
        self.package_checker = PackageURLChecker()
        self.packages = self.data.host_packages
        self._package_name: Optional[str] = None
        self._package_report: Optional[CSVReport] = None

    @property
    def package_name(self) -> Optional[str]:
        if self._package_name is None:
            self._package_name = self._get_package_name()
        return self._package_name

    def _get_package_name(self) -> Optional[str]:
        return DesktopPackages.key(self.vm.os_name)

    @property
    def package_report(self) -> CSVReport:
        if self._package_report is None:
            self._package_report = self.package_checker.get_report(self.data.version.without_build)
        return self._package_report

    @property
    def package_url(self) -> Optional[str]:
        """What the host downloads for this VM (data.host_packages): the installer URL, the AppImage artifact."""
        return self.packages.url(self.package_name) if self.packages else None

    @property
    def host_package_path(self) -> Optional[str]:
        return self.packages.local_path(self.package_url) if self.packages else None

    def check_package_exists(self) -> bool:
        """
        Whether the package of this VM is published: the result of the package checker report, checked again on S3
        when the report has no result. A missing package gets a PACKAGE_NOT_EXISTS row. For an OS with no package
        name, _handle_no_package_name() decides (True runs the tests anyway). An AppImage, snap or flatpak the host
        finds itself does not depend on the deb or rpm: check_package_downloaded() checks it.
        """
        if not self.package_name:
            return self._handle_no_package_name()
        if self.packages and self.data.package in LINUX_ONLY_PACKAGES:
            return True

        version = str(self.data.version)
        category = self.data.package_category
        if self.package_report.get_result(version=version, name=self.package_name, category=category):
            return True

        result = self.package_checker.run(
            versions=self.data.version,
            names=[self.package_name],
            categories=[category],
            stdout=self.checker_stdout
        )
        # no template for this name (no Enterprise package for Windows Vista) also means no package
        package = result.get(version, {}).get(category, {}).get(self.package_name, {})
        if package.get('result'):
            return True

        self.handle_package_not_exists(url=package.get('url'))
        return False

    def check_package_downloaded(self) -> bool:
        """
        When the host downloads the package (data.host_packages): whether it has the one of this VM. If not, the VM
        does not start: an OS with no package gets a PACKAGE_NOT_EXISTS row, a failed download an error row.
        """
        if not self.packages:
            return True
        if not self.package_url:
            self.handle_package_not_exists()
            return False
        if isfile(self.host_package_path):
            return True
        reason = f"The package was not downloaded to the host: {self.package_url}"
        print(f"[bold red]|ERROR|{self.vm.name}| {reason}")
        self._write_not_downloaded(reason)
        return False

    def handle_vm_creation_failure(self) -> None:
        print(f"[bold red]|ERROR|{self.vm.name}| Failed to create a virtual machine")
        self._write_vm_status(self.portal_data.test_status.failed_create_vm)

    def _write_vm_status(self, status: str) -> None:
        self.report.write_status(
            os_name=self.vm.name, vm_name=self.vm.name, version=str(self.data.version), status=status
        )

    def run_test(self, headless: bool) -> None:
        self.test_tools.run_vm(headless=headless)
        self.initialize_libs()
        self.test_tools.run_test_on_vm(upload_files=self.get_upload_files(), create_test_dir=self.get_test_dirs())
        self.test_tools.download_report(path_from=self._get_remote_report_path(), path_to=self._get_local_report_dir())
        self._process_results()

    def get_upload_files(self) -> list:
        package = self.host_package_path
        package_file = basename(package) if package else None
        package_upload = (package, self.paths.remote.package_path(package_file) if package else None)
        script = self.run_script_class(test_data=self.data, paths=self.paths, package_file=package_file).create()
        files = self._upload_list((script, self.paths.remote.script_path), package_upload)
        return [file for file in files if all(file)]

    def get_test_dirs(self) -> list:
        return [self.paths.remote.script_dir]

    def initialize_libs(self) -> None:
        self.test_tools.initialize_libs(
            report=self._initialize_report(),
            paths=self._initialize_paths(),
        )

    def _initialize_report(self):
        self.report = self.report_class(join(
            self.data.report_dir,
            self.vm.name,
            f"{self.data.version}_{self.data.title}{self.report_class.vm_report_suffix}"
        ))
        Dir.delete(self.report.dir, clear_dir=True, stdout=False)
        return self.report

    @vm_data_created
    def _initialize_paths(self):
        self.paths = self.paths_class(os_info=self.vm.os_info, remote_user_name=self.vm.data.user)
        return self.paths

    def _get_test_tools(self) -> TestTools:
        if 'windows' in self.vm.os_type:
            return TestToolsWindows(vm=self.vm, test_data=self.data)
        return TestToolsLinux(vm=self.vm, test_data=self.data)
