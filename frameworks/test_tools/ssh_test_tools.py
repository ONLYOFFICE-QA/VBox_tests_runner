# -*- coding: utf-8 -*-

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

    def _clean_known_hosts(self, ip: str):
        with open(self.paths.local.known_hosts, 'r') as file:
            filtered_lines = [line for line in file if not line.startswith(ip)]

        with open(self.paths.local.known_hosts, 'w') as file:
            file.writelines(filtered_lines)

    def _get_linux_upload_files(self, upload_files: list) -> list:
        return upload_files + [
            (self.linux_demon.create(), SSHConnection.my_service_path),
            (self.paths.local.github_token, self.paths.remote.github_token_path)
        ]

    def _get_create_dir(self, create_dirs: list) -> list:
        return create_dirs + [
            self.paths.remote.github_token_dir
        ]
