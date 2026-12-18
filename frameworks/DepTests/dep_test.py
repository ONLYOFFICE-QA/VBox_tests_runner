# -*- coding: utf-8 -*-
import subprocess
from os.path import isfile
from typing import Iterable, List, Optional

from host_tools import File

from tests.builder_tests.builder_paths import BuilderLocalPaths

from frameworks.git import GitRepo, RepoBranch


class DepTests:
    repo = "git@git.onlyoffice.com:ONLYOFFICE-QA/Dep.Tests.git"

    def __init__(self):
        self.local_path = BuilderLocalPaths()
        self._branches: dict[str, RepoBranch] = {}

    @property
    def branches(self) -> List[RepoBranch]:
        """Branches the repositories were cloned from, in clone order."""
        return list(self._branches.values())

    def get(self) -> None:
        self.clone_dep_tests()

    def clone_dep_tests(self, branch: str = None) -> None:
        self._clone(self.repo, self.local_path.dep_test_path, branch)

    def _clone(
            self,
            repo: str,
            path: str,
            branch: Optional[str] = None,
            version_branches: Iterable[str] = (),
    ) -> RepoBranch:
        """
        Clone a repository and remember its branch: the configured one if the repository has it, else the first
        existing one of ``version_branches``, else the default branch (see GitRepo.clone).

        :param repo: Repository URL
        :param path: Folder to clone into
        :param branch: Branch from the config
        :param version_branches: Branches of the tested version to try when the configured one is empty or missing
        :return: Branch the clone is on
        """
        repo_branch = GitRepo(repo).clone(path=path, branch=branch, version_branches=version_branches)
        self._branches[repo_branch.repo] = repo_branch
        return repo_branch

    def compress_dep_tests(self, delete: bool = True) -> None:
        if isfile(self.local_path.dep_test_archive):
            File.delete(self.local_path.dep_test_archive, stdout=False)

        File.compress(
            self.local_path.dep_test_path,
            archive_path=self.local_path.dep_test_archive,
            delete=delete,
            progress_bar=False
        )

    @staticmethod
    def _run_cmd(cmd: str) -> int:
        return subprocess.call(cmd, shell=True)
