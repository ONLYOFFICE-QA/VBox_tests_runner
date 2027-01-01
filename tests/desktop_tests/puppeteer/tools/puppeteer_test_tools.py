# -*- coding: utf-8 -*-
import zipfile
from os.path import join, isfile
from typing import Optional

from rich import print
from vboxwrapper import VirtualMachinException

from ...desktop_test_tools_base import DesktopTestToolsBase

from .puppeteer_paths import PuppeteerPaths, PuppeteerLocalPaths
from .puppeteer_report import PuppeteerReport
from .run_script import RunScript


class PuppeteerTestTools(DesktopTestToolsBase):
    """
    Runs the Dep.Tests/puppeteer tests on the Desktop Editors app on one VM: uploads the Dep.Tests archive
    prepared on the host (PuppeteerRepo) with the run script (and, with a package, its installer downloaded on the
    host by DesktopPackages), runs ``run.py --host native`` there, downloads
    ``puppeteer/out`` packed on the VM and unpacks it into ``reports/Desktop_puppeteer_tests/<version>/<vm>/out``,
    converted into a CSV report.
    """

    paths_class = PuppeteerPaths
    report_class = PuppeteerReport
    run_script_class = RunScript
    checker_stdout = False

    unsupported_os = ('vista',)
    """Windows Vista runs .bat scripts and no Node.js 20."""
    run_log_tail_lines = 15

    def _get_package_name(self) -> Optional[str]:
        """
        With a package: the installer name of the templates for the OS of this VM (DesktopPackages.key), None for
        an OS with no installer.

        Without one: name of the portable build this VM downloads in the ``desktop_portable`` templates: ``win-``, ``mac-`` or
        ``linux-<arch>``. Taken from the guest OS type of the VM settings (VboxMachine.os_name), not from os_type:
        that one is a guest property left by the last boot and is ``unknown`` on a VM that has not reported it
        (CentOS10). Arch as run.py takes it from the machine: ``arm64`` for a VM whose name says arm64 (os_name ends
        with it), ``x86`` for a 32-bit guest type, ``x64`` otherwise.
        """
        if self.data.package:
            return super()._get_package_name()
        os_name = self.vm.os_name
        os_family = 'win' if 'windows' in os_name else 'mac' if 'mac os' in os_name else 'linux'
        if 'arm64' in os_name:
            arch = 'arm64'
        elif '32-bit' in (self.vm.vm.get_parameter('ostype') or ''):
            arch = 'x86'
        else:
            arch = 'x64'
        return f"{os_family}-{arch}"

    def _handle_no_package_name(self) -> bool:
        self.handle_package_not_exists(url=f"no {self.data.package_category} package for OS '{self.vm.os_name}'")
        return False

    def _write_run_error(self, reason: str) -> None:
        self.report.write_run_error(
            os_name=self.vm.os_name,
            vm_name=self.vm.name,
            version=str(self.data.version),
            reason=reason
        )

    _write_not_downloaded = _write_run_error

    def handle_package_not_exists(self, url: Optional[str] = None) -> None:
        print(
            f"[bold red]|ERROR|{self.vm.name}| Package {self.data.package or self.data.package_category} "
            f"{self.package_name} is not exists"
            f"{f': {url}' if url else ''}"
        )
        self.report.write_status(
            os_name=self.vm.os_name,
            vm_name=self.vm.name,
            version=str(self.data.version),
            status=self.portal_data.test_status.not_exists_package
        )

    @property
    def out_dir(self) -> str:
        """Local copy of ``puppeteer/out`` of this VM."""
        return join(self.report.dir, 'out')

    @property
    def out_archive_dir(self) -> str:
        """Local folder the packed ``puppeteer/out`` is downloaded into."""
        return join(self.report.dir, 'out_archive')

    def is_supported_vm(self) -> bool:
        if any(name in self.vm.os_name for name in self.unsupported_os):
            print(f"[cyan]|INFO|{self.vm.name}| {self.vm.os_name} is not supported by the puppeteer tests (Node.js 20+)")
            return False
        return True

    def _get_remote_report_path(self) -> str:
        return self.paths.remote.out_archive_dir

    def _get_local_report_dir(self) -> str:
        return self.out_archive_dir

    def _process_results(self) -> None:
        out_archive = join(self.out_archive_dir, PuppeteerLocalPaths.out_archive_name)
        if not isfile(out_archive):
            # the VM or the setup steps of the script failed: worth another attempt
            raise VirtualMachinException(f"Results of run.py were not packed on the VM: {out_archive} not found")
        self._unpack_out(out_archive)

        launch_record = PuppeteerReport.find_launch_record(self.out_dir)
        if launch_record:
            count = self.report.write_from_launch(
                launch_record=launch_record,
                os_name=self.vm.os_name,
                vm_name=self.vm.name,
                version=str(self.data.version)
            )
            print(f"[green]|INFO|{self.vm.name}| {count} test results saved to [cyan]{self.report.path}[/]")
            return

        # run.py ran and stopped before it recorded a launch (no Node.js, the build not published, ...):
        # another attempt ends the same way, the reason is in its log
        reason = self._run_log_tail()
        self._write_run_error(reason)
        print(f"[bold red]|ERROR|{self.vm.name}| run.py recorded no launch: {reason}")

    def _upload_list(self, script_upload: tuple, package_upload: tuple) -> list:
        return [
            script_upload,
            (self.paths.local.dep_test_archive, self.paths.remote.dep_test_archive),
            package_upload
        ]

    def _unpack_out(self, out_archive: str) -> None:
        """
        Unpack ``out/`` next to the VM report. A file whose path is too long for this host is skipped with a
        warning: the launch record and the run log, which the report is built from, have short paths.
        """
        skipped = []
        with zipfile.ZipFile(out_archive) as archive:
            for member in archive.infolist():
                try:
                    archive.extract(member, self.report.dir)
                except OSError:
                    skipped.append(member.filename)
        if skipped:
            print(f"[yellow]|WARNING|{self.vm.name}| {len(skipped)} files of {out_archive} not unpacked, e.g. {skipped[0]}")

    def _run_log_tail(self) -> str:
        run_log = join(self.out_dir, RunScript.run_log_name)
        if not isfile(run_log):
            return f"run.py recorded no launch and left no {RunScript.run_log_name}"
        with open(run_log, encoding='utf-8', errors='replace') as file:
            lines = [line.strip() for line in file if line.strip()]
        if not lines:
            return f"run.py recorded no launch, {RunScript.run_log_name} is empty"
        return ' | '.join(lines[-self.run_log_tail_lines:])
