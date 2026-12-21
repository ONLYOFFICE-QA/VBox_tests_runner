# -*- coding: utf-8 -*-
from os import getcwd
from typing import Optional, Union, List

from dataclasses import dataclass, field
from os.path import join

from ...appimage_packages import AppImagePackages
from ...desktop_packages import INSTALLER_PACKAGES, LINUX_ONLY_PACKAGES, DesktopPackages
from ...desktop_test_data_base import DesktopTestDataBase

from .desktop_report import DesktopReport


@dataclass
class DesktopTestData(DesktopTestDataBase):
    telegram: bool = False
    send_screenshots: bool = False
    custom_config_mode: Union[bool, str] = False
    update_from: Optional[str] = None
    package: str = 'community'
    open_retries: int = None
    retest: bool = False

    packages: tuple = field(default=INSTALLER_PACKAGES + LINUX_ONLY_PACKAGES, init=False)
    desktop_testing_url: str = field(init=False)
    branch: str = field(init=False)

    default_package = 'community'
    default_title = 'Undefined_title'
    report_file_suffix = '_desktop_tests_report.csv'

    def __post_init__(self):
        super().__post_init__()
        self.desktop_testing_url = self.config['desktop_script']
        self.branch = self.config['branch']
        self.portal_project_name = self.config.get('report_portal').get('project_name')
        self._init_report_paths()
        self._check_package_options()

    def get_vm_names(self) -> List[str]:
        if self.retest:
            return DesktopReport(self.full_report_path).get_error_vm_list()
        return super().get_vm_names()

    @property
    def package_name(self) -> str:
        return {
            'snap': "Snap Packages",
            'appimage': "AppImages",
            'flatpak': "FlatPak",
            'enterprise': "Enterprise Packages",
        }.get(self.package, "Default Packages")

    @property
    def install(self) -> bool:
        """
        open-test downloads and installs the package itself (``--install``): snap, flatpak and an update
        (``update_from``). Otherwise the host downloads the package before the VMs start and the run script installs
        it (community, enterprise) or makes it executable (appimage).
        """
        return bool(self.update_from) or self.package in ('snap', 'flatpak')

    @property
    def script_installs(self) -> bool:
        return super().script_installs and not self.install

    @property
    def host_packages(self) -> Optional[DesktopPackages]:
        """The packages the host downloads for the VMs, None when open-test installs (``install``)."""
        return AppImagePackages(self) if self.package == 'appimage' and not self.install else super().host_packages

    def _report_root(self) -> str:
        # the working folder at call time, not LocalPaths.reports_dir (the one at import): it may change in between
        return join(getcwd(), 'reports', f"{self.title}_desktop_tests")
