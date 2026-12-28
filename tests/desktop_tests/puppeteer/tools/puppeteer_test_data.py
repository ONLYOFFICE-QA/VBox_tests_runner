# -*- coding: utf-8 -*-
from dataclasses import dataclass, field
from typing import List, Optional

from frameworks.VersionHandler import VersionHandler

from ...desktop_packages import INSTALLER_PACKAGES, LINUX_ONLY_PACKAGES
from ...desktop_test_data_base import DesktopTestDataBase

from .puppeteer_paths import PuppeteerLocalPaths


@dataclass
class PuppeteerTestData(DesktopTestDataBase):
    """
    Settings of a Dep.Tests/puppeteer run on the Desktop Editors app (``run.py --host native``).

    :param version: Desktop Editors build to test, e.g. ``10.0.3.15``; without ``package`` ``run.py`` downloads
        its portable build on the VM
    :param config_path: Path to ``desktop_tests_config.json``
    :param suite: Suite of ``test-suites/native/`` to run; overrides the config
    :param test_path: Test file or folder relative to ``puppeteer/tests``; replaces the suite when set
    :param package: ``community`` or ``enterprise``: the deb, rpm or exe of the build is installed on the VM and
        ``run.py`` runs the installed app from ``packages.<package>.app_dir`` of the config; ``appimage``,
        ``snap``, ``flatpak`` (Linux only): ``run.py`` runs that package of the build; None: the portable build
    """
    suite: Optional[str] = None
    test_path: Optional[str] = None

    packages: tuple = field(default=INSTALLER_PACKAGES + LINUX_ONLY_PACKAGES, init=False)
    min_version: str = field(default='10.0.3.15', init=False)
    """Oldest build the native host accepts (MIN_APP_VERSION in engine/script/js/native/nativeTester.js)."""

    default_title = 'ONLYOFFICE'
    report_file_suffix = '_puppeteer_report.csv'

    def __post_init__(self):
        super().__post_init__()
        if not self.version.build:
            raise ValueError(f"Desktop build number is required, e.g. 10.0.3.15, got: {self.version}")
        if self.version < VersionHandler(self.min_version):
            raise ValueError(
                f"The native host of Dep.Tests/puppeteer runs Desktop Editors {self.min_version} and later "
                f"(the first build that saves where the tests ask), got: {self.version}"
            )
        self._check_package_options()
        self._init_report_paths()
        self.suite = self.suite or self.config.get('suite') or 'daily'

    def _report_root(self) -> str:
        return PuppeteerLocalPaths.report_dir

    @property
    def dep_test_repo(self) -> str:
        return self.config.get('dep_test_repo') or 'git@git.onlyoffice.com:ONLYOFFICE-QA/Dep.Tests.git'

    @property
    def dep_test_branch(self) -> Optional[str]:
        return self.config.get('dep_test_branch') or None

    @property
    def pp_files_repo(self) -> str:
        return self.config.get('pp_files_repo') or 'git@github.com:ONLYOFFICE-data/pp-files.git'

    @property
    def pp_files_branch(self) -> Optional[str]:
        return self.config.get('pp_files_branch') or None

    @property
    def document_formats_repo(self) -> str:
        return self.config.get('document_formats_repo') or 'https://github.com/ONLYOFFICE/document-formats.git'

    @property
    def document_formats_branch(self) -> Optional[str]:
        return self.config.get('document_formats_branch') or None

    @property
    def run_options(self) -> List[str]:
        """Extra ``run.py`` options from the config, e.g. ``["--rerun-failed"]``."""
        return list(self.config.get('run_options', []))

    @property
    def config_params(self) -> List[str]:
        """Extra ``run.py --config_params`` values from the config, e.g. ``["testOptions.lang=en-US"]``."""
        return list(self.config.get('config_params', []))
