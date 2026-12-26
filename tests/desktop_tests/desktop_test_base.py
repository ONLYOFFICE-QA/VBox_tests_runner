# -*- coding: utf-8 -*-
import time

from rich import print
from vboxwrapper import Vbox

from .. import multiprocessing as multiprocess
from .desktop_test_tools_base import DesktopTestToolsBase


class DesktopTestBase:
    """
    One VM of a desktop test suite: the package pre-checks, then the run with retries.
    Each suite sets tools_class and max_attempts.
    """

    tools_class: type[DesktopTestToolsBase]
    max_attempts: int

    def __init__(self, vm_name: str, test_data):
        """
        :param vm_name: Name of the virtual machine
        :param test_data: Test data object
        """
        self.data = test_data
        self.test_tools = self.tools_class(vm_name=vm_name, test_data=self.data)
        self.vm = self.test_tools.vm

    def run(self, headless: bool = False, interval: int = 5) -> None:
        """
        Run the tests on the VM with retry mechanism
        :param headless: Run in headless mode
        :param interval: Delay between retries in seconds
        """
        tools = self.test_tools
        if not (tools.is_supported_vm() and tools.check_package_exists() and tools.check_package_downloaded()):
            return

        for attempt in range(1, self.max_attempts + 1):
            try:
                tools.run_test(headless=headless)
                break
            except KeyboardInterrupt:
                print("[bold red]|WARNING| Interruption by the user")
                raise
            except Exception as e:
                if attempt == self.max_attempts:
                    print(f"[bold red]|ERROR|{self.vm.name}| Max attempts reached. Exiting.")
                    tools.handle_vm_creation_failure()
                    raise
                print(f"[bold yellow]|WARNING|{self.vm.name}| Attempt {attempt}/{self.max_attempts} failed: {e}")
                time.sleep(interval)
            finally:
                tools.test_tools.stop_vm()


def run_on_vms(
    test_class: type[DesktopTestBase], data, num_processes: int, headless: bool, vm_startup_delay: int = 10
) -> None:
    """
    Download the packages of data.vm_names (data.host_packages) to the host once, then run the tests on these VMs: in
    parallel processes, or one VM after another, where a failing VM does not stop the others. Puppeteer checks every
    name before, --old only --name: an unregistered config host of --old gets no download and fails in its own
    process, and a serial run stops at the name check before any VM starts.
    """
    packages = data.host_packages
    if packages:
        packages.download(set(data.vm_names) & set(Vbox().get_vm_names()))

    if num_processes > 1 and len(data.vm_names) > 1:
        data.status_bar = False
        multiprocess.run(test_class, data, num_processes, vm_startup_delay, headless)
        return

    data.status_bar = True
    for vm in Vbox().check_vm_names(data.vm_names):
        try:
            multiprocess.run_test(test_class, vm, data, headless)
        except Exception as e:
            print(f"[red]|ERROR|{vm}| {e}")
