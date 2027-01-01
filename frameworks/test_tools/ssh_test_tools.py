# -*- coding: utf-8 -*-
import os
import shutil
from pathlib import Path

from vboxwrapper import VirtualMachinException
from ssh_wrapper import Ssh, Sftp, ServerData

from frameworks.decorators import retry, vm_data_created

from .exceptions import VirtualMachinePoweredOff
from .test_tools import TestTools, VboxMachine
from .ssh_connection import SSHConnection, LinuxScriptDemon
from frameworks.test_data import TestData


class SshTestTools(TestTools):
    """
    Run tests on a guest via SSH/SFTP and a systemd helper service.
    """

    def __init__(self, vm: VboxMachine, test_data: TestData):
        super().__init__(vm=vm, test_data=test_data)
        self.server = None
        self.remote_report_path = None
        self.paths = None
        self.report = None
        self.connect = None

    @retry(max_attempts=2, exception_type=VirtualMachinException)
    def run_vm(self, headless: bool = True) -> None:
        self.vm.run(
            headless=headless,
            status_bar=self.data.status_bar,
            restore_snapshot=self.data.restore_snapshot,
            snapshot_name=self.data.snapshot_name,
            configurate=self.data.configurate
        )
        self.server = self._get_server()

    def initialize_libs(self, report, paths) -> None:
        self.report = report
        self.paths = paths
        self._initialize_linux_demon()

    # A VM that stopped running (VirtualMachinePoweredOff) ends the retries at once: every SSH attempt to it would
    # wait out the connection timeout of ssh_wrapper (300 s) in vain; the test's attempt loop starts it again.
    @retry(max_attempts=3, interval=10, abort_on=(VirtualMachinePoweredOff,))
    def run_test_on_vm(self, upload_files: list, create_test_dir: list):
        self.ensure_vm_running()
        self._clean_known_hosts(self.vm.data.ip)

        with Ssh(self.server) as ssh, Sftp(self.server, ssh.connection) as sftp:
            connect = SSHConnection(ssh=ssh, sftp=sftp)
            connect.change_vm_service_dir_access(self.vm.data.user)
            connect.create_test_dirs(self._get_create_dir(create_test_dir))
            connect.upload_test_files(self._get_linux_upload_files(upload_files))
            connect.start_my_service(self.linux_demon.start_demon_commands())
            connect.wait_execute_service(
                status_bar=self.data.status_bar,
                interval=60 if not self.data.status_bar else 1,
                vm_is_running=self.is_vm_running
            )

    @retry(max_attempts=3, interval=10, abort_on=(VirtualMachinePoweredOff,))
    def download_report(self, path_from: str, path_to: str) -> bool:
        self.ensure_vm_running()
        with Ssh(self.server) as ssh, Sftp(self.server, ssh.connection) as sftp:
            return SSHConnection(ssh=ssh, sftp=sftp).download_report(path_from, path_to)

    def _get_server(self) -> ServerData:
        return ServerData(
            ip=self.vm.data.ip,
            username=self.vm.data.user,
            password=self._get_password(self.vm.data.local_dir),
            custom_name=self.vm.data.name
        )

    @vm_data_created
    def _initialize_linux_demon(self):
        self.linux_demon = LinuxScriptDemon(
            exec_script_path=self.paths.remote.script_path,
            user=self.vm.data.user,
            name=SSHConnection.my_service_name
        )

    @retry(max_attempts=10, interval=0.2, exception_type=PermissionError)  # Windows: another process reads the file
    def _clean_known_hosts(self, ip: str):
        known_hosts = Path(self.paths.local.known_hosts).resolve()
        if not known_hosts.is_file():
            return

        lines = known_hosts.read_bytes().splitlines(keepends=True)
        filtered_lines = [line for line in lines if ip.encode() not in line.split(b' ')[0].split(b',')]
        if filtered_lines == lines:
            return

        # Replaced as a whole: a parallel process must not read a half-written file and save it back
        new_file = known_hosts.with_name(f'{known_hosts.name}.{os.getpid()}')
        try:
            new_file.write_bytes(b''.join(filtered_lines))
            shutil.copymode(known_hosts, new_file)
            os.replace(new_file, known_hosts)
        finally:
            new_file.unlink(missing_ok=True)

    def _get_linux_upload_files(self, upload_files: list) -> list:
        return upload_files + [
            (self.linux_demon.create(), SSHConnection.my_service_path),
            (self.paths.local.github_token, self.paths.remote.github_token_path)
        ]

    def _get_create_dir(self, create_dirs: list) -> list:
        return create_dirs + [
            self.paths.remote.github_token_dir
        ]
