# -*- coding: utf-8 -*-
from os import getcwd
from typing import Dict, Optional, Union, List

from dataclasses import dataclass, field
from os.path import join, isfile
from host_tools import File, HostInfo

from frameworks.VersionHandler import VersionHandler
from frameworks.test_data.TestData import TestData

from ...appimage_packages import AppImagePackages
from ...desktop_packages import DesktopPackages

from .desktop_paths import DesktopLocalPaths
from .desktop_report import DesktopReport


@dataclass
class DesktopTestData(TestData):
    version: Union[str, VersionHandler]
    config_path: str
    status_bar: bool = True
    telegram: bool = False
    send_screenshots: bool = False
    custom_config_mode: Union[bool, str] = False
    update_from: Optional[str] = None
    package: str = 'community'
    open_retries: int = None
    retest: bool = False

    packages: tuple = field(default=('community', 'enterprise', 'snap', 'appimage', 'flatpak'), init=False)
    """Values of ``package``."""
    desktop_testing_url: str = field(init=False)
    branch: str = field(init=False)
    title: str = field(init=False)
    report_dir: str = field(init=False)
    full_report_path: str = field(init=False)
    local_paths: DesktopLocalPaths = field(init=False)
    __config: Optional[Dict] = None

    def __post_init__(self):
        if not isinstance(self.version, VersionHandler):
            self.version = VersionHandler(version=self.version)

        self.desktop_testing_url = self.config['desktop_script']
        self.branch = self.config['branch']
        self.title = self.config.get('title', 'Undefined_title')
        self.portal_project_name = self.config.get('report_portal').get('project_name')
        self.report_dir = self._get_report_dir()
        self.full_report_path = join(self.report_dir, f"{self.version}_{self.title}_desktop_tests_report.csv")
        self.local_paths = DesktopLocalPaths()
        self._check_package_options()
        self.__vm_names = None

    @property
    def config(self) -> dict:
        if self.__config is None:
            self.__config = self._read_config()

        return self.__config

    @property
    def vm_names(self) -> List[str]:
        if self.__vm_names is None:
            self.__vm_names = self.get_vm_names()
        return self.__vm_names

    @vm_names.setter
    def vm_names(self, value: List[str]):
        if not isinstance(value, list):
            raise ValueError("vm_names must be a list")
        self.__vm_names = value

    def get_vm_names(self) -> List[str]:
        if self.retest:
            return DesktopReport(self.full_report_path).get_error_vm_list()
        return self.config.get('hosts_arm64', []) if HostInfo().is_arm else self.config.get('hosts', [])

    @property
    def package_name(self) -> str:
        return {
            'snap': "Snap Packages",
            'appimage': "AppImages",
            'flatpak': "FlatPak",
            'enterprise': "Enterprise Packages",
        }.get(self.package, "Default Packages")

    @property
    def package_category(self) -> str:
        """Category of the package URL templates (package_checker/config/templates.json)."""
        return "desktop_enterprise" if self.package == 'enterprise' else "desktop"

    @property
    def install(self) -> bool:
        """
        open-test downloads and installs the package itself (``--install``): snap, flatpak and an update
        (``update_from``). Otherwise the host downloads the package before the VMs start and the run script installs
        it (community, enterprise) or makes it executable (appimage).
        """
        return bool(self.update_from) or self.package in ('snap', 'flatpak')

    @property
    def host_packages(self) -> Optional[DesktopPackages]:
        """The packages the host downloads for the VMs, None when open-test installs (``install``)."""
        if self.install:
            return None
        return AppImagePackages(self) if self.package == 'appimage' else DesktopPackages(self)

    def app_dir(self, os_family: str) -> Optional[str]:
        """
        Folder of the installed app on the VM, where the run script checks the installed build.

        :param os_family: ``linux`` or ``windows``
        """
        return self.config.get('packages', {}).get(self.package, {}).get('app_dir', {}).get(os_family) or None

    def _check_package_options(self):
        if self.package not in self.packages:
            raise ValueError(f"Package {self.package} is not one of {', '.join(self.packages)}")
        if self.package in ('community', 'enterprise') and not self.install:
            for os_family in ('linux', 'windows'):
                if not self.app_dir(os_family):
                    raise ValueError(f"packages.{self.package}.app_dir.{os_family} is not set in {self.config_path}")

    def _get_report_dir(self) -> str:
        dir_name = f"{self.version}{'' if self.package == 'community' else f'_{self.package}'}"
        return join(getcwd(), 'reports', f"{self.title}_desktop_tests", dir_name)

    def _read_config(self) -> Dict:
        if not isfile(self.config_path):
            raise FileNotFoundError(f"[red]|ERROR| Configuration file not found: {self.config_path}")
        return File.read_json(self.config_path)
