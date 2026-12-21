# -*- coding: utf-8 -*-
from os.path import basename, join, isfile
from typing import Optional

from rich import print

from host_tools.utils import Dir

from frameworks.VboxMachine import VboxMachine
from frameworks.decorators import vm_data_created
from frameworks.package_checker.report import CSVReport
from frameworks.test_tools import TestTools, TestToolsWindows, TestToolsLinux
from frameworks.package_checker.check_packages import PackageURLChecker
from frameworks.test_data import PortalData

from vboxwrapper import VirtualMachinException

from ...desktop_packages import DesktopPackages

from .desktop_paths import DesktopPaths
from .desktop_report import DesktopReport
from .run_script import RunScript


class DesktopTestTools:

    def __init__(self, vm_name: str, test_data):
        self.data = test_data
        self.portal_data = PortalData()
        self.vm = VboxMachine(vm_name)
        self.test_tools = self._get_test_tools()
        self._initialize_report()
        self.package_checker = PackageURLChecker()
        self.__package_name: Optional[str] = None
        self.__package_report: Optional[CSVReport] = None
        self.packages = self.data.host_packages

    @property
    def package_name(self) -> str:
        if self.__package_name is None:
            self.__package_name = DesktopPackages.key(self.vm.os_name)
        return self.__package_name

    @property
    def package_report(self) ->  CSVReport:
        if self.__package_report is None:
            self.__package_report = self.package_checker.get_report(self.data.version.without_build)
        return self.__package_report

    @property
    def package_url(self) -> Optional[str]:
        """What the host downloads for this VM (DesktopTestData.host_packages): the installer URL, the AppImage artifact."""
        return self.packages.url(self.package_name)

    def run_test(self, headless: bool) -> None:
        self.test_tools.run_vm(headless=headless)
        self.initialize_libs()
        self.test_tools.run_test_on_vm(upload_files=self.get_upload_files(), create_test_dir=self.get_test_dirs())
        self.test_tools.download_report(path_from=self._get_remote_report_path(), path_to=self.report.dir)
        if not self.report.exists() or self.report.column_is_empty("Os"):
            install_error = self._install_error()
            if install_error:
                # the package did not install and open-test did not start: another attempt ends the same way
                print(f"[bold red]|ERROR|{self.vm.name}| {install_error}")
                self.report.write(
                    version=self.data.version,
                    vm_name=self.vm.name,
                    exit_code=self.portal_data.test_status.not_installed
                )
                return
            raise VirtualMachinException(f"|ERROR|{self.vm.name}| The test on the VM produced no report: {self.report.path}")
        self.report.insert_vm_name(self.vm.name)
        if self.data.send_screenshots:
            self.report.send_screenshots_to_tg(data=self.data)

    def check_package_exists(self) -> bool:
        """
        Check if package exists and handle if not
        :return: True if package exists, False otherwise
        """
        if not self.package_name:
            print(f"[bold red]|ERROR|{self.vm.name}| Package name {self.package_name} with OS name {self.vm.os_name} is not found in packages_config.json")
            return True

        category = self.data.package_category
        report_result = self.package_report.get_result(
            version=str(self.data.version),
            name=self.package_name,
            category=category
        )

        if not report_result:
            result = self.package_checker.run(versions=self.data.version, names=[self.package_name], categories=[category])
            # no template for this name (no Enterprise package for Windows Vista) also means no package
            if not result.get(str(self.data.version), {}).get(category, {}).get(self.package_name, {}).get('result'):
                self.handle_package_not_exists()
                return False
        return True

    def is_incompatible_package(self) -> bool:
        """
        Check if the package is incompatible with Windows (snap, appimage, flatpak)
        :return: True if the package is compatible with Windows, False otherwise
        """
        if self.is_windows and self.data.package in ('snap', 'appimage', 'flatpak'):
            print(f"[cyan]|INFO|{self.vm.name}| Package {self.data.package} is not compatible with Windows")
            return False
        return True

    def check_package_downloaded(self) -> bool:
        """
        When the host downloads the package (DesktopTestData.host_packages): whether it has the one of this VM.
        If not, the VM does not start: an OS with no package gets a PACKAGE_NOT_EXISTS row (as in the puppeteer
        tests), a failed download a CANT_GET_PACKAGE row.
        """
        if not self.packages:
            return True
        if not self.package_url:
            self.handle_package_not_exists()
            return False
        if isfile(self.packages.local_path(self.package_url)):
            return True
        print(f"[bold red]|ERROR|{self.vm.name}| The package was not downloaded to the host: {self.package_url}")
        self.report.write(
            version=self.data.version,
            vm_name=self.vm.name,
            exit_code=self.portal_data.test_status.cant_get_package
        )
        return False

    def handle_package_not_exists(self):
        print(f"[bold red]|ERROR|{self.vm.name}| Package {self.package_name} is not exists")
        self.report.write(
            version=self.data.version,
            vm_name=self.vm.name,
            exit_code=self.portal_data.test_status.not_exists_package
        )

    def handle_vm_creation_failure(self):
        print(f"[bold red]|ERROR|{self.vm.name}| Failed to create a virtual machine")
        self.report.write(
            version=self.data.version,
            vm_name=self.vm.name,
            exit_code=self.portal_data.test_status.failed_create_vm
        )

    def get_upload_files(self) -> list:
        package = self.packages.local_path(self.package_url) if self.packages else None
        package_file = basename(package) if package else None
        files = [
            (self.data.token_file, self.paths.remote.tg_token_file),
            (self.data.chat_id_file, self.paths.remote.tg_chat_id_file),
            (
                RunScript(test_data=self.data, paths=self.paths, package_file=package_file).create(),
                self.paths.remote.script_path
            ),
            # the config holds the VM password: it goes to the VMs only when asked for (--custom-config)
            (self.data.config_path if self.data.custom_config_mode else None, self.paths.remote.custom_config_path),
            (package, self.paths.remote.package_path(package_file) if package else None)
        ]
        optional_files = [
            (self.paths.local.proxy_config, self.paths.remote.proxy_config_file),
            (self.paths.local.lic_file, self.paths.remote.lic_file)
        ]
        files.extend((src, dst) for src, dst in optional_files if isfile(src))
        return [file for file in files if all(file)]

    def get_test_dirs(self) -> list:
        remote_test_dirs = [
            self.paths.remote.script_dir,
            self.paths.remote.tg_dir,
        ]
        if self.test_tools.is_windows:
            return remote_test_dirs
        return remote_test_dirs + [self.paths.remote.github_token_dir]

    @property
    def is_windows(self) -> bool:
        return self.test_tools.is_windows

    def initialize_libs(self):
        self.test_tools.initialize_libs(
            report=self._initialize_report(),
            paths=self._initialize_paths(),
        )

    def _get_remote_report_path(self) -> str:
        return self.paths.remote.version_report_dir(self.data.title, self.data.version)

    def _install_error(self) -> Optional[str]:
        """The last ``|ERROR|`` line of the install step of the run script (RunScript.install_log_name), if any."""
        install_log = join(self.report.dir, RunScript.install_log_name)
        if not isfile(install_log):
            return None
        with open(install_log, encoding='utf-8', errors='replace') as file:
            errors = [line.strip() for line in file if '|ERROR|' in line]
        return errors[-1] if errors else None

    def _initialize_report(self):
        report_file = join(self.data.report_dir, self.vm.name, f"{self.data.version}_{self.data.title}_report.csv")
        self.report = DesktopReport(report_file)
        Dir.delete(self.report.dir, clear_dir=True)
        return self.report

    @vm_data_created
    def _initialize_paths(self):
        self.paths = DesktopPaths(os_info=self.vm.os_info, remote_user_name=self.vm.data.user)
        return self.paths

    def _get_test_tools(self) -> TestTools:
        if 'windows' in self.vm.os_type:
            return TestToolsWindows(vm=self.vm, test_data=self.data)
        return TestToolsLinux(vm=self.vm, test_data=self.data)
