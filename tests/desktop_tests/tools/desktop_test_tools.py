# -*- coding: utf-8 -*-
from os.path import join, isfile, dirname, realpath
from typing import Optional

from rich import print

from host_tools import File
from host_tools.utils import Dir

from frameworks.VboxMachine import VboxMachine
from frameworks.decorators import vm_data_created
from frameworks.package_checker.report import CSVReport
from frameworks.test_tools import TestTools, TestToolsWindows, TestToolsLinux
from frameworks.package_checker.check_packages import PackageURLChecker
from frameworks.test_data import PortalData

from vboxwrapper import VirtualMachinException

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
        self.__packages_config: Optional[dict] = None

    @property
    def packages_config(self) -> dict:
        if self.__packages_config is None:
            self.__packages_config = self._load_packages_config()
        return self.__packages_config

    @property
    def package_name(self) -> str:
        if self.__package_name is None:
            self.__package_name = self._get_package_name(os_name=self.vm.os_name)
        return self.__package_name

    @property
    def package_report(self) ->  CSVReport:
        if self.__package_report is None:
            self.__package_report = self.package_checker.get_report(self.data.version.without_build)
        return self.__package_report

    def run_test(self, headless: bool) -> None:
        self.test_tools.run_vm(headless=headless)
        self.initialize_libs()
        self.test_tools.run_test_on_vm(upload_files=self.get_upload_files(), create_test_dir=self.get_test_dirs())
        self.test_tools.download_report(path_from=self._get_remote_report_path(), path_to=self.report.dir)
        if not self.report.exists() or self.report.column_is_empty("Os"):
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
        incompatible_packages = {
            'snap': self.data.snap,
            'appimage': self.data.appimage,
            'flatpak': self.data.flatpak
        }
        for package, is_enabled in incompatible_packages.items():
            if self.is_windows and is_enabled:
                print(f"[cyan]|INFO|{self.vm.name}| Package {package} is not compatible with Windows")
                return False
        return True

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
        files = [
            (self.data.token_file, self.paths.remote.tg_token_file),
            (self.data.chat_id_file, self.paths.remote.tg_chat_id_file),
            (RunScript(test_data=self.data, paths=self.paths).create(), self.paths.remote.script_path),
            # the config holds the VM password: it goes to the VMs only when asked for (--custom-config)
            (self.data.config_path if self.data.custom_config_mode else None, self.paths.remote.custom_config_path)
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
        return f"{self.paths.remote.report_dir}/{self.data.title}/{self.data.version}"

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

    def _load_packages_config(self) -> dict:
        """
        Load packages configuration from JSON file
        :param self: DesktopTestTools instance
        :return: Packages configuration dictionary
        """
        config_path = join(dirname(realpath(__file__)), './packages_config.json')
        return File.read_json(config_path)

    def _get_package_name(self, os_name: str) -> Optional[str]:
        """
        Get the package name for the current OS
        :param packages_config: Packages configuration dictionary
        :param os_name: Name of the OS
        :return: Package name string
        """
        for os_family, os_list in self.packages_config.get('os_family', {}).items():
            if os_name in os_list:
                return os_family
        return None
