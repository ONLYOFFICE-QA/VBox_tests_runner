# -*- coding: utf-8 -*-
import json
import re
import zipfile
from os import remove, replace
from os.path import getsize, isfile, join
from shutil import copyfileobj
from typing import Optional
from urllib.request import Request, urlopen

from host_tools import File

from frameworks.test_data.paths import LocalPaths

from .desktop_packages import DesktopPackages


class AppImagePackages(DesktopPackages):
    """
    AppImages of the tested build for ``--old --package appimage``: artifacts of the GitHub Actions workflow
    "Build APPIMAGE package" of ONLYOFFICE/appimage-desktopeditors (started by hand, kept 28 days), one per
    architecture: ``ONLYOFFICE_DesktopEditors-10.0.5-63-x86_64`` is a zip of
    ``ONLYOFFICE_Desktop_Editors-10.0.5-63.glibc2.17-x86_64.AppImage``. The host downloads each one once with its
    GitHub token (``~/.github/token``) into the folder of the installers, as ``<artifact>.AppImage``.
    """

    repo_api: str = 'https://api.github.com/repos/ONLYOFFICE/appimage-desktopeditors'
    appimage_arch: dict = {'x86_64': 'x86_64', 'arm64': 'aarch64'}
    """Architecture of the artifact name -> of the AppImage name."""

    @property
    def build_name(self) -> str:
        """The build as the artifacts name it: ``10.0.5-63``."""
        return f"{self.data.version.without_build}-{self.data.version.build}"

    def url(self, key: Optional[str]) -> Optional[str]:
        """
        Name of the artifact of the tested build for the architecture of a Linux package key (``debian``,
        ``rhel-arm64``...); None for Windows or an OS with no package.
        """
        if not key or key.startswith('win'):
            return None
        return f"ONLYOFFICE_DesktopEditors-{self.build_name}-{'arm64' if key.endswith('-arm64') else 'x86_64'}"

    def local_path(self, url: str) -> str:
        return join(self.version_dir, f"{url}.AppImage")

    def find_artifact(self, name: str) -> Optional[dict]:
        """
        The newest unexpired artifact ``name``; None if there is none. The API filters by the exact name, newest
        first; only the workflow makes names with the build and the architecture.
        """
        artifacts = self._get(f"/actions/artifacts?name={name}&per_page=100")['artifacts']
        return next((artifact for artifact in artifacts if not artifact['expired']), None)

    def _download(self, url: str, path: str) -> None:
        """Download the zip of the artifact ``url``, check its size and unpack its AppImage into ``path``."""
        artifact = self.find_artifact(url)
        if not artifact:
            raise FileNotFoundError(f"no unexpired artifact {url} in {self.repo_api}")
        archive = f"{path}.zip"
        try:
            super()._download(self._request(artifact['archive_download_url']), archive)
            if getsize(archive) != artifact['size_in_bytes']:
                raise OSError(f"got {getsize(archive)} of {artifact['size_in_bytes']} bytes of {url}")
            self._unpack(archive, path, arch=url.rsplit('-', 1)[1])
        finally:
            if isfile(archive):
                remove(archive)

    def _unpack(self, archive: str, path: str, arch: str) -> None:
        """
        Write the AppImage of the tested build and ``arch`` from the zip to ``path`` (through ``<path>.part``).
        Only that member is read, into a path made here: no name in the zip becomes a path on the host.
        """
        pattern = re.compile(rf"\b{re.escape(self.build_name)}\b.*-{self.appimage_arch[arch]}\.AppImage$")
        with zipfile.ZipFile(archive) as zip_file:
            member = next((name for name in zip_file.namelist() if pattern.search(name)), None)
            if not member:
                raise FileNotFoundError(f"no AppImage {self.build_name} {arch} in {archive}: {zip_file.namelist()}")
            with zip_file.open(member) as source, open(f"{path}.part", 'wb') as target:
                copyfileobj(source, target, 1024 * 1024)
        replace(f"{path}.part", path)

    def _get(self, path: str) -> dict:
        with urlopen(self._request(f"{self.repo_api}{path}"), timeout=60) as response:
            return json.load(response)

    @staticmethod
    def _request(url: str) -> Request:
        """
        A GitHub API request with the token of the host. The token is not sent on to a redirect: the API answers the
        download of an artifact with a redirect to its storage.
        """
        request = Request(url, headers={'Accept': 'application/vnd.github+json'})
        request.add_unredirected_header('Authorization', f"Bearer {File.read(LocalPaths.github_token).strip()}")
        return request
