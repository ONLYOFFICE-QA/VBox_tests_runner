# -*- coding: utf-8 -*-
import re
from os import remove
from os.path import isfile
from typing import Iterable, Optional

from .github_packages import GitHubPackages


class FlatpakPackages(GitHubPackages):
    """
    Flathub test build of the tested build for ``--package flatpak``. ONLYOFFICE commits every build to a pull request
    of flathub/org.onlyoffice.desktopeditors (``Update version to 10.0.5-65``), Flathub builds the commit, and its bot
    comments the link of the ``.flatpakref``. The host downloads that file, which is uploaded as the package; the VM
    installs the app from the repository it names. One file serves x86_64 and aarch64.
    """

    repo_api: str = 'https://api.github.com/repos/flathub/org.onlyoffice.desktopeditors'
    author: str = 'ONLYOFFICE'
    """Only pull requests from this account: anyone can open one with the same title and get a test build."""
    bot: str = 'flathubbot'
    ref_pattern = re.compile(r'https://dl\.flathub\.org/build-repo/\d+/org\.onlyoffice\.desktopeditors\.flatpakref')

    def url(self, key: Optional[str]) -> Optional[str]:
        """Name of the ``.flatpakref`` for a Linux package key; None for Windows or an OS with no package."""
        if not key or key.startswith('win'):
            return None
        return f"onlyoffice-desktopeditors-{self.data.version.without_build}-{self.data.version.build}.flatpakref"

    def find_ref(self) -> Optional[str]:
        """
        Link of the ``.flatpakref`` of the tested build; None when Flathub has not built it. The commit, the run that
        built it (its ``flathub/build`` status) and the comment naming that run lead to the link, not the comment order.
        """
        title = f"Update version to {self.data.version.without_build}"
        message = f"{title}-{self.data.version.build}"
        for pull in self._get('/pulls?state=all&per_page=100'):
            if pull['title'].strip() != title or pull['head']['user']['login'] != self.author:
                continue
            # newest first; the commits of the pull request come oldest first, 100 at most
            for commit in self._get(f"/commits?sha={pull['head']['sha']}&per_page=100"):
                if commit['commit']['message'].split('\n')[0].strip() == message:
                    ref = self._ref_of_commit(pull['number'], commit)
                    if ref:
                        return ref
        return None

    def _ref_of_commit(self, pull: int, commit: dict) -> Optional[str]:
        runs = [status['target_url'] for status in self._get(f"/commits/{commit['sha']}/statuses?per_page=100")
                if status['context'] == 'flathub/build' and status['state'] == 'success' and status['target_url']]
        since = commit['commit']['committer']['date']
        for comment in reversed(self._get(f"/issues/{pull}/comments?since={since}&per_page=100")):
            if comment['user']['login'] == self.bot and any(f"({run})" in comment['body'] for run in runs):
                ref = self.ref_pattern.search(comment['body'])
                if ref:
                    return ref.group()
        return None

    def download(self, vm_names: Iterable[str]) -> None:
        """The file is read anew in every run: Flathub deletes the repository it names after about a week."""
        path = self.local_path(self.url('debian'))
        if isfile(path):
            remove(path)
        super().download(vm_names)

    def _download(self, url: str, path: str) -> None:
        ref = self.find_ref()
        if not ref:
            raise FileNotFoundError(f"no Flathub test build {url} in {self.repo_api}")
        super()._download(ref, path)
