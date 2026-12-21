# -*- coding: utf-8 -*-
from os import listdir, replace
from os.path import basename, dirname, getsize, isfile, isdir, join, realpath
from shutil import copyfileobj, rmtree
from typing import Iterable, Optional
from urllib.request import urlopen

from host_tools import File
from host_tools.utils import Dir
from rich import print

from frameworks.VboxMachine import VboxMachine
from frameworks.package_checker.check_packages import PackageURLChecker
from frameworks.test_data.paths import LocalPaths

INSTALLER_PACKAGES: tuple = ('community', 'enterprise')
"""--package values whose deb, rpm or exe the host downloads and the run script installs."""
LINUX_ONLY_PACKAGES: tuple = ('snap', 'appimage', 'flatpak')
"""--old --package values for Linux only, without --update-from-version."""


class DesktopPackages:
    """
    Installers (deb, rpm, exe) of a ``--package`` run of the desktop tests (puppeteer and ``--old``): the package of
    a VM by its OS type, its URL in the package checker templates, and one download per installer on the host before
    the VMs start. Each VM gets its installer uploaded with the run script.

    :param data: test data with ``version`` (VersionHandler) and ``package_category`` (category of the templates)
    """

    packages_config: str = join(dirname(realpath(__file__)), 'packages_config.json')
    packages_dir: str = join(LocalPaths.tmp_dir, 'packages')
    """Installers of ``--package`` runs, downloaded once per build into ``<packages_dir>/<build>``."""

    def __init__(self, data):
        self.data = data
        self.checker = PackageURLChecker()

    @property
    def version_dir(self) -> str:
        """Host folder of the installers of the tested build."""
        return join(self.packages_dir, str(self.data.version))

    @classmethod
    def key(cls, os_name: str) -> Optional[str]:
        """
        Package name of the templates (``debian``, ``rhel``, ``suse``, ``win``...) for the OS name of a VM
        (VboxMachine.os_name); None for an OS with no package.
        """
        for os_family, os_list in File.read_json(cls.packages_config).get('os_family', {}).items():
            if os_name in os_list:
                return os_family
        return None

    def url(self, key: Optional[str]) -> Optional[str]:
        """Installer URL of the tested build, built offline from the templates; None when there is no template."""
        if not key:
            return None
        params = self.checker.generate_urls(self.data.version, categories=[self.data.package_category], names=[key])
        return params[0].url if params else None

    def local_path(self, url: str) -> str:
        return join(self.version_dir, basename(url))

    def download(self, vm_names: Iterable[str]) -> None:
        """
        Download the installers of these VMs, each once. A file left by an earlier run of the build is used again,
        the folders of other builds are deleted. A failed download is printed and the run goes on: the VMs of that
        installer get an error row (check_package_downloaded of the test tools).
        """
        urls = sorted({url for url in (self.url(self.key(VboxMachine(name).os_name)) for name in vm_names) if url})
        # shortcut: runs of two builds at once would delete each other's installers; the scheduler runs one at a time
        if isdir(self.packages_dir):
            for name in listdir(self.packages_dir):
                if name != basename(self.version_dir):
                    rmtree(join(self.packages_dir, name), ignore_errors=True)

        for url in urls:
            path = self.local_path(url)
            if isfile(path):
                print(f"[green]|INFO| Package already downloaded: [cyan]{path}[/]")
                continue
            print(f"[green]|INFO| Downloading package [cyan]{url}[/]")
            try:
                self._download(url, path)
            except Exception as e:
                print(f"[bold red]|ERROR| Package not downloaded: {url}: {e}")

    @staticmethod
    def _download(url: str, path: str) -> None:
        """Download into ``<path>.part``, renamed when complete: a file at ``path`` is always a whole one."""
        part = f"{path}.part"
        Dir.create(dirname(path), stdout=False)
        with urlopen(url, timeout=60) as response, open(part, 'wb') as file:
            copyfileobj(response, file, 1024 * 1024)
            size = int(response.headers.get('Content-Length') or -1)
        if size >= 0 and getsize(part) != size:
            raise OSError(f"got {getsize(part)} of {size} bytes")
        replace(part, path)
