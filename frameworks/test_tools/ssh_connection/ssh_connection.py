# -*- coding: utf-8 -*-
import contextlib
import time

from tempfile import gettempdir
from typing import Callable, Optional
from rich.text import Text
from ssh_wrapper import Ssh, Sftp, SshException

from frameworks.console import MyConsole
from posixpath import join
from ..exceptions import VirtualMachinePoweredOff
from .linux_script_demon import LinuxScriptDemon

console = MyConsole().console
print = console.print


class SSHConnection:
    my_service_name = 'myscript.service'
    services_dir = join('/etc', 'systemd', 'system')
    my_service_path = join(services_dir, my_service_name)
    log_path = LinuxScriptDemon.log_path

    keepalive_interval: int = 15
    max_unanswered: int = 10

    def __init__(self, ssh: Ssh, sftp: Sftp):
        self.ssh = ssh
        self.sftp = sftp
        self.tmp_dir = gettempdir()
        transport = self.ssh.connection.client.get_transport()
        if transport is not None:
            transport.set_keepalive(self.keepalive_interval)

    def upload_test_files(self, upload_files: list[(str, str)]):
        for local, remote in upload_files:
            self.upload(local, remote)

    def upload(self, local_path: str, remote_path: str):
        self.sftp.upload_file(local=local_path, remote=remote_path, stdout=True)
        time.sleep(1)

    def create_test_dirs(self, create_dirs: list) -> None:
        for test_dir in create_dirs:
            self.exec_cmd(f"mkdir {test_dir}")

    def change_vm_service_dir_access(self, user_name: str):
        for cmd in [
            f'sudo chown {user_name}: {self.services_dir}',
            f'sudo chmod u+w {self.services_dir}'
        ]:
            self.exec_cmd(cmd)

    def start_my_service(self, start_service_cmd: list):
        self.clean_log()
        for cmd in start_service_cmd:
            self.exec_cmd(cmd)

    def clean_log(self):
        """Clean the script output log file before starting a new service run."""
        self.exec_cmd(f"sudo rm -f {self.log_path}")

    def wait_execute_service(
            self,
            timeout: int = None,
            status_bar: bool = False,
            interval: int = 1,
            vm_is_running: Optional[Callable[[], bool]] = None
    ):
        """
        Wait until the service of the test script ends.

        :param timeout: Seconds to wait at most, None to wait as long as the service runs
        :param status_bar: Show the tail of the script log in a status bar
        :param interval: Seconds between two checks of the service
        :param vm_is_running: Tells whether the VM still runs; when it does not - its VirtualBox process crashed,
            or it was powered off - the wait ends at once with VirtualMachinePoweredOff instead of the SSH errors
            of a host that is gone
        :raises VirtualMachinePoweredOff: If the VM stopped running
        :raises SshException: If the timeout expired, or systemctl gave no state max_unanswered times in a row
        """
        service_name = self.my_service_name
        server_info = f"{self.ssh.server.custom_name}|{self.ssh.server.ip}"
        msg = f"[cyan]|INFO|{server_info}| Waiting for execution of {service_name}"

        print(f"[bold cyan]{'-' * 90}\n|INFO|{server_info}| Waiting for script execution on VM with interval {interval} seconds\n{'-' * 90}")

        def ensure_vm_running(error: Optional[BaseException] = None) -> None:
            if vm_is_running is not None and not vm_is_running():
                raise VirtualMachinePoweredOff(
                    f"|ERROR|{server_info}| The VM stopped running while {service_name} was executing"
                ) from error

        with console.status(msg) if status_bar else contextlib.nullcontext() as status:
            print(msg) if not status_bar else None
            start_time = time.time()
            unanswered = 0
            while True:
                try:
                    state = self.get_service_state(service_name)
                    unanswered = 0 if state else unanswered + 1
                    if unanswered == self.max_unanswered:
                        raise SshException(f'[bold red]|ERROR|{server_info}| systemctl gives no state of {service_name}')
                    if state and state != 'active':
                        break
                    if status_bar:
                        log = self.get_my_service_log(stdout=False)
                        status.update(Text.from_markup(msg).append(f"\n{log}", style='cyan'))
                except Exception as error:
                    ensure_vm_running(error)
                    raise
                time.sleep(interval)
                ensure_vm_running()

                if isinstance(timeout, int) and (time.time() - start_time) >= timeout:
                    raise SshException(
                        f'[bold red]|WARNING|{server_info}| The service {service_name} waiting time has expired.'
                    )
        print(
            f"{'-' * 90}\n|INFO|{server_info}| Service {service_name} log:\n{'-' * 90}\n\n"
            f"{self.get_my_service_log(1000, stdout=False)}\n{'-' * 90}",
            style='blue', markup=False, emoji=False
        )

    def get_service_state(self, service_name: str) -> str:
        """
        :return: The state, e.g. active or inactive. Empty when systemctl itself failed, e.g. timed out on a busy
            guest: the service may still run.
        """
        return self.exec_cmd(f'systemctl is-active {service_name}', stderr=True).stdout.lower()

    def get_my_service_log(self, line_num: str | int = 20, stdout: bool = True, stderr: bool = True) -> str:
        """Read the last N lines from the script output log file.
        :param line_num: Number of lines to read from the end of the log.
        :param stdout: Whether to print stdout.
        :param stderr: Whether to print stderr.
        :return: The last N lines of the log.
        """
        command = f'tail -n {line_num} {self.log_path} 2>/dev/null'
        return self.exec_cmd(command, stdout=stdout, stderr=stderr).stdout

    def download_report(self, path_from: str, save_path: str):
        try:
            self.sftp.download_dir(path_from, save_path)
            return True
        except (FileExistsError, FileNotFoundError) as e:
            print(e)
            return False

    def exec_cmd(self,cmd, stderr=False, stdout=False):
        return self.ssh.exec_command(cmd, stderr=stderr, stdout=stdout)
