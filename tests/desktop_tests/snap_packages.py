# -*- coding: utf-8 -*-
import re
from os.path import dirname
from typing import Optional
from urllib.request import urlopen

from host_tools import File
from host_tools.utils import Dir

from frameworks.package_checker.config import Config

from .desktop_packages import DesktopPackages


class SnapPackages(DesktopPackages):
    """
    Snap revisions of the tested build for ``--package snap``. The store keeps one revision per build and architecture,
    and only the page of the build says which. The host reads it once and saves the number to a small file, which is
    uploaded as the package; the VM installs that revision from the store.
    """

    build_page: str = f"{Config.host}/reports/{{build}}/desktop.html"

    def url(self, key: Optional[str]) -> Optional[str]:
        """Name of the revision file for a Linux package key; None for Windows or an OS with no package."""
        if not key or key.startswith('win'):
            return None
        version = self.data.version
        arch = 'arm64' if key.endswith('-arm64') else 'amd64'
        return f"onlyoffice-desktopeditors-{version.without_build}-{version.build}-{arch}.snap-revision"

    @property
    def page_url(self) -> str:
        """``.../hotfix/v10.0.5/65/desktop.html``, for develop ``.../develop/4911/desktop.html``."""
        version, branch = self.data.version, self.data.version.get_branch()
        folder = branch if branch == 'develop' else f"{branch}/v{version.without_build}"
        return self.build_page.format(build=f"{folder}/{version.build}")

    @staticmethod
    def find_revision(page: str, arch: str) -> Optional[str]:
        """The revision of ``arch`` (amd64, arm64) in the Snapcraft section of the build page."""
        section = page.partition('id="linux-snap"')[2].partition('<h3')[0]
        match = re.search(rf"<strong>{arch}:</strong>(?:(?!<strong>).)*?--revision=(\d+)", section, re.DOTALL)
        return match.group(1) if match else None

    def _download(self, url: str, path: str) -> None:
        with urlopen(self.page_url, timeout=60) as response:
            page = response.read().decode('utf-8')
        revision = self.find_revision(page, arch=url.removesuffix('.snap-revision').rsplit('-', 1)[1])
        if not revision:
            raise FileNotFoundError(f"no snap revision in {self.page_url}")
        Dir.create(dirname(path), stdout=False)
        File.write(path, revision, newline='')
