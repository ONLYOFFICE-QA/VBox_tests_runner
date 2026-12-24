# -*- coding: utf-8 -*-
import os
import re
import shutil
import stat
import subprocess
from dataclasses import dataclass
from os.path import isdir
from typing import Iterable, Optional

from rich import print
from rich.markup import escape
from rich.table import Table


@dataclass(frozen=True)
class RepoBranch:
    """
    Branch a test repository was cloned from.

    :param repo: Repository name, e.g. ``office-js-api``
    :param used: Branch the clone is on
    :param requested: Branch set in the config, None when the config leaves it empty
    :param missing: The requested branch does not exist, another branch was cloned instead
    :param by_version: The branch was found by the tested version (``hotfix/v10.0.5``)
    """
    repo: str
    used: str
    requested: Optional[str] = None
    missing: bool = False
    by_version: bool = False

    @property
    def source(self) -> str:
        """Where the branch comes from: ``config``, ``version`` or ``default`` (default branch of the repository)."""
        if self.by_version:
            return 'version'
        return 'config' if self.requested and not self.missing else 'default'

    @property
    def message(self) -> str:
        """One line for the report: the branch the tests ran on and, if it was replaced, the one asked for."""
        found = ' (found by version)' if self.by_version else ''
        if self.missing:
            return f"Branch '{self.requested}' does not exist in {self.repo}, tests ran on '{self.used}'{found}"
        return f"{self.repo}: {self.used}{found}"


def branches_table(branches: Iterable[RepoBranch], title: str = 'Repository branches') -> Table:
    """
    Table of the branches the repositories were cloned from, for the console.

    :param branches: RepoBranch of every cloned repository
    :param title: Table title
    """
    table = Table(title=title)
    for column in ('Repository', 'Branch', 'Source', 'Note'):
        table.add_column(column)
    for branch in branches:
        note = f"[red]config branch {escape(branch.requested)} not found[/]" if branch.missing else ''
        table.add_row(escape(branch.repo), f"[cyan]{escape(branch.used)}[/]", branch.source, note)
    return table


class GitRepo:
    """
    Clones a test repository after choosing a branch it really has.

    ``git clone -b`` with a branch the repository does not have fails, and the tests then ran without
    the repository. The branch is chosen in this order: the configured one if it exists, else the first
    existing one of ``version_branches`` (e.g. ``hotfix/v10.0.5``), else the default branch (master).
    """

    def __init__(self, url: str, timeout: int = 120):
        """
        :param url: Repository URL
        :param timeout: Seconds for asking the remote for its branches
        """
        self.url = url
        self.name = self.name_from_url(url)
        self.timeout = timeout
        self.__refs: Optional[set[str]] = None
        self.__refs_asked = False

    @staticmethod
    def name_from_url(url: str) -> str:
        """``git@host:ORG/office-js-api.git`` -> ``office-js-api``."""
        name = re.split(r'[/\\:]', url.rstrip('/\\'))[-1]
        return name[:-len('.git')] if name.endswith('.git') else name

    def remote_refs(self) -> Optional[set[str]]:
        """
        Branches and tags of the remote (``git ls-remote --heads --tags``), asked once.

        :return: Ref names like ``refs/heads/master``, None when the remote could not be asked
        """
        if not self.__refs_asked:
            self.__refs_asked = True
            result = self._run('ls-remote', '--heads', '--tags', self.url)
            if result is None or result.returncode != 0:
                error = result.stderr.strip() if result is not None else 'timeout'
                print(f"[bold yellow]|WARNING| Can't get branches of [cyan]{escape(self.url)}[/]: {escape(error)}")
            else:
                self.__refs = {
                    line.split('\t', 1)[1].strip() for line in result.stdout.splitlines() if '\t' in line
                }
        return self.__refs

    def branch_exists(self, branch: str) -> Optional[bool]:
        """
        A tag of that name also counts: ``git clone -b`` takes tags too.

        :param branch: Branch name
        :return: True or False, None when the remote could not be asked
        """
        refs = self.remote_refs()
        if refs is None:
            return None
        return bool(branch) and (f"refs/heads/{branch}" in refs or f"refs/tags/{branch}" in refs)

    def clone(self, path: str, branch: Optional[str] = None, version_branches: Iterable[str] = ()) -> RepoBranch:
        """
        Clone the repository on the configured branch, or on a branch of the tested version when the configured
        one is empty or does not exist, or on the default branch.

        :param path: Folder to clone into
        :param branch: Branch from the config
        :param version_branches: Branches of the tested version to try, most likely first
        :return: Branch the clone is on
        :raises RuntimeError: ``git clone`` failed
        """
        requested = (branch or '').strip() or None
        exists = self.branch_exists(requested) if requested else False
        missing = requested is not None and exists is False
        if missing:
            print(f"[bold red]|WARNING| Branch [cyan]{escape(requested)}[/] does not exist in [cyan]{escape(self.url)}")

        if requested and not missing:
            clone_branch, by_version = requested, False
        else:
            clone_branch = next((name for name in version_branches if self.branch_exists(name)), None)
            by_version = clone_branch is not None

        try:
            self._clone(path, clone_branch)
        except RuntimeError:
            if not (requested and exists is None):
                raise
            # The remote did not tell its branches, so a configured branch it does not have is only found out
            # by the failed clone: take the default branch (a network failure fails this clone too).
            print(f"[bold red]|WARNING| Can't clone branch [cyan]{escape(requested)}[/], cloning the default branch")
            clone_branch, missing = None, True
            self._clone(path, clone_branch)

        return RepoBranch(
            repo=self.name,
            used=clone_branch or self.current_branch(path),
            requested=requested,
            missing=missing,
            by_version=by_version,
        )

    @staticmethod
    def delete_clone(path: str) -> None:
        """Delete a folder, read-only files included (git objects are read-only on Windows)."""
        def make_writable(func, failed_path, error):
            if func not in (os.unlink, os.rmdir):
                raise error
            os.chmod(failed_path, stat.S_IWRITE)
            func(failed_path)

        if isdir(path):
            shutil.rmtree(path, onexc=make_writable)

    def current_branch(self, path: str) -> str:
        """
        :param path: Folder of a clone
        :return: Branch the clone is on, ``default`` when git can't tell
        """
        result = self._run('-C', path, 'rev-parse', '--abbrev-ref', 'HEAD')
        branch = result.stdout.strip() if result is not None and result.returncode == 0 else ''
        return branch or 'default'

    def _clone(self, path: str, branch: Optional[str]) -> None:
        """``git clone``, the default branch when ``branch`` is None; raises RuntimeError when it fails."""
        print(
            f"[green]|INFO| Cloning [cyan]{escape(self.url)}[/] branch [cyan]{escape(branch or 'default')}[/] "
            f"to [cyan]{escape(path)}"
        )
        if subprocess.run(['git', 'clone', *(['-b', branch] if branch else []), self.url, path]).returncode:
            raise RuntimeError(f"[red]|ERROR| git clone failed: {self.url} branch {branch or 'default'} to {path}")

    def _run(self, *args: str) -> Optional[subprocess.CompletedProcess]:
        """Run a git command without prompts; None when it did not finish in time."""
        try:
            return subprocess.run(
                ['git', *args],
                capture_output=True,
                encoding='utf-8',
                errors='replace',
                timeout=self.timeout,
                env={**os.environ, 'GIT_TERMINAL_PROMPT': '0'},
            )
        except subprocess.TimeoutExpired:
            return None
