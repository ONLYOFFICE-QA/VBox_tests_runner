# -*- coding: utf-8 -*-
from dataclasses import dataclass, field
from os.path import isfile, join
from typing import ClassVar, List, Optional, Union

from host_tools import File, HostInfo
from vboxwrapper import Vbox

from frameworks.VersionHandler import VersionHandler
from frameworks.test_data import TestData

from .appimage_packages import AppImagePackages
from .desktop_packages import INSTALLER_PACKAGES, DesktopPackages
from .flatpak_packages import FlatpakPackages
from .snap_packages import SnapPackages

CONFIG_FILE = 'desktop_tests_config.json'
"""Config of the desktop tests, in the working folder."""


@dataclass
class DesktopTestDataBase(TestData):
    """
    Settings of a desktop test run that both suites share: the config, the VMs, the package and the report paths.
    Each suite sets the class attributes below, redeclares ``packages``, defines ``_report_root()``, the folder of
    its reports, and calls ``_init_report_paths()`` and ``_check_package_options()`` in its ``__post_init__``.
    """
    version: Union[str, VersionHandler]
    config_path: str
    status_bar: bool = True
    package: Optional[str] = None

    packages: tuple = field(init=False)
    """Values of ``package``."""
    title: str = field(init=False)
    report_dir: str = field(init=False)
    full_report_path: str = field(init=False)

    default_package: ClassVar[Optional[str]] = None
    """The package whose report folder has no ``_<package>`` suffix; it is not checked against ``packages``."""
    default_title: ClassVar[str]
    """Title of the reports when the config has none."""
    report_file_suffix: ClassVar[str]
    """End of the full report file name, after ``<version>_<title>``."""

    def __post_init__(self):
        super().__post_init__()
        self._config: Optional[dict] = None
        self._vm_names: Optional[List[str]] = None
        if not isinstance(self.version, VersionHandler):
            self.version = VersionHandler(version=self.version)

    @property
    def config(self) -> dict:
        if self._config is None:
            if not isfile(self.config_path):
                raise FileNotFoundError(f"[red]|ERROR| Configuration file not found: {self.config_path}")
            self._config = File.read_json(self.config_path)
        return self._config

    @property
    def vm_names(self) -> List[str]:
        if self._vm_names is None:
            self._vm_names = self.get_vm_names()
        return self._vm_names

    @vm_names.setter
    def vm_names(self, value: List[str]):
        if not isinstance(value, list):
            raise ValueError("vm_names must be a list")
        self._vm_names = value

    def get_vm_names(self) -> List[str]:
        return self.config.get('hosts_arm64', []) if HostInfo().is_arm else self.config.get('hosts', [])

    def use_vm_names(self, names: Optional[str | List[str]]) -> None:
        """--name: one VM or a list of VMs instead of the default VMs (get_vm_names)."""
        if names:
            self.vm_names = names if isinstance(names, list) else [names]

    def check_vm_names(self) -> None:
        """Stop the run before anything starts if VirtualBox has no VM of one of the names."""
        self.vm_names = Vbox().check_vm_names(self.vm_names)

    @property
    def package_category(self) -> str:
        """
        Category of the package checker templates (package_checker/config/templates.json) of the tested files:
        without a package, the portable builds run.py downloads (Dep.Tests puppeteer/engine/script/python/install.py,
        DESKTOP_PACKAGES) - the Windows zip and the Linux tar.xz.
        """
        if not self.package:
            return 'desktop_portable'
        return 'desktop_enterprise' if self.package == 'enterprise' else 'desktop'

    def app_dir(self, os_family: str) -> Optional[str]:
        """
        Folder of the installed app on the VM, from ``packages.<package>.app_dir`` of the config.

        :param os_family: ``linux`` or ``windows``
        """
        return self.config.get('packages', {}).get(self.package, {}).get('app_dir', {}).get(os_family) or None

    @property
    def script_installs(self) -> bool:
        """
        The run script installs the deb, rpm or exe the host downloads and checks the build in ``app_dir`` of
        the config.
        """
        return self.package in INSTALLER_PACKAGES

    @property
    def host_packages(self) -> Optional[DesktopPackages]:
        """The packages the host downloads for the VMs before they start, None when it downloads none."""
        if self.script_installs:
            return DesktopPackages(self)
        packages = {'appimage': AppImagePackages, 'snap': SnapPackages, 'flatpak': FlatpakPackages}.get(self.package)
        return packages(self) if packages else None

    def _check_package_options(self):
        if self.package != self.default_package and self.package not in self.packages:
            raise ValueError(f"Package {self.package} is not one of {', '.join(self.packages)}")
        if self.script_installs:
            for os_family in ('linux', 'windows'):
                if not self.app_dir(os_family):
                    raise ValueError(f"packages.{self.package}.app_dir.{os_family} is not set in {self.config_path}")

    def _init_report_paths(self):
        self.title = self.config.get('title', self.default_title)
        version_dir = str(self.version) if self.package == self.default_package else f"{self.version}_{self.package}"
        self.report_dir = join(self._report_root(), version_dir)
        self.full_report_path = join(self.report_dir, f"{self.version}_{self.title}{self.report_file_suffix}")
