# -*- coding: utf-8 -*-
import json
from urllib.request import Request, urlopen

from host_tools import File

from frameworks.test_data.paths import LocalPaths

from .desktop_packages import DesktopPackages


class GitHubPackages(DesktopPackages):
    """Packages that the host finds through the GitHub API of ``repo_api`` with its token (``~/.github/token``)."""

    repo_api: str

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
