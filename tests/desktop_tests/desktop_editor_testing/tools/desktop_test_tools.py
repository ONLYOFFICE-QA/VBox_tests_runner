# -*- coding: utf-8 -*-
from os.path import join, isfile
from typing import Optional

from rich import print

from vboxwrapper import VirtualMachinException

from ...desktop_packages import LINUX_ONLY_PACKAGES
from ...desktop_test_tools_base import DesktopTestToolsBase

from .desktop_paths import DesktopPaths
from .desktop_report import DesktopReport
from .run_script import RunScript


class DesktopTestTools(DesktopTestToolsBase):
    paths_class = DesktopPaths
    report_class = DesktopReport
    run_script_class = RunScript
    checker_stdout = True

    def _process_results(self) -> None:
        if not self.report.exists() or self.report.column_is_empty("Os"):
            install_error = self._install_error()
            if install_error:
                # the package did not install and open-test did not start: another attempt ends the same way
                print(f"[bold red]|ERROR|{self.vm.name}| {install_error}")
                self._write_vm_status(self.portal_data.test_status.not_installed)
                return
            raise VirtualMachinException(f"|ERROR|{self.vm.name}| The test on the VM produced no report: {self.report.path}")
        self.report.insert_vm_name(self.vm.name)
        if self.data.send_screenshots:
            self.report.send_screenshots_to_tg(data=self.data)

    def _handle_no_package_name(self) -> bool:
        print(f"[bold red]|ERROR|{self.vm.name}| Package name {self.package_name} with OS name {self.vm.os_name} is not found in packages_config.json")
        return True

    def is_supported_vm(self) -> bool:
        """False for a Linux-only package (snap, appimage, flatpak) on a Windows VM."""
        if self.is_windows and self.data.package in LINUX_ONLY_PACKAGES:
            print(f"[cyan]|INFO|{self.vm.name}| Package {self.data.package} is not compatible with Windows")
            return False
        return True

    def handle_package_not_exists(self, url: Optional[str] = None) -> None:
        print(f"[bold red]|ERROR|{self.vm.name}| Package {self.package_name} is not exists")
        self._write_vm_status(self.portal_data.test_status.not_exists_package)

    def _write_not_downloaded(self, reason: str) -> None:
        self._write_vm_status(self.portal_data.test_status.cant_get_package)

    def _upload_list(self, script_upload: tuple, package_upload: tuple) -> list:
        files = [
            (self.data.token_file, self.paths.remote.tg_token_file),
            (self.data.chat_id_file, self.paths.remote.tg_chat_id_file),
            script_upload,
            # the config holds the VM password: it goes to the VMs only when asked for (--custom-config)
            (self.data.config_path if self.data.custom_config_mode else None, self.paths.remote.custom_config_path),
            package_upload
        ]
        optional_files = [
            (self.paths.local.proxy_config, self.paths.remote.proxy_config_file),
            (self.paths.local.lic_file, self.paths.remote.lic_file)
        ]
        files.extend((src, dst) for src, dst in optional_files if isfile(src))
        return files

    def get_test_dirs(self) -> list:
        return super().get_test_dirs() + [self.paths.remote.tg_dir]

    @property
    def is_windows(self) -> bool:
        return self.test_tools.is_windows

    def _get_remote_report_path(self) -> str:
        return self.paths.remote.version_report_dir(self.data.title, self.data.version)

    def _get_local_report_dir(self) -> str:
        return self.report.dir

    def _install_error(self) -> Optional[str]:
        """The last ``|ERROR|`` line of the install step of the run script (RunScript.install_log_name), if any."""
        install_log = join(self.report.dir, RunScript.install_log_name)
        if not isfile(install_log):
            return None
        with open(install_log, encoding='utf-8', errors='replace') as file:
            errors = [line.strip() for line in file if '|ERROR|' in line]
        return errors[-1] if errors else None
