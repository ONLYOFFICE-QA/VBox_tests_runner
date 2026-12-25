# -*- coding: utf-8 -*-
from os import rmdir
from os.path import dirname, isdir, isfile, join
from host_tools import HostInfo
import subprocess

from host_tools.utils import File
from frameworks.VersionHandler import VersionHandler
from frameworks.git import GitRepo

from .dep_test import DepTests


class DocBuilder(DepTests):
    document_builder_samples_repo: str = 'git@git.onlyoffice.com:ONLYOFFICE/document-builder-samples.git'
    build_tools_repo: str = "git@git.onlyoffice.com:ONLYOFFICE/build_tools.git"
    office_js_api_repo: str = "git@git.onlyoffice.com:ONLYOFFICE/office-js-api.git"

    def __init__(self, version: str):
        super().__init__()
        self.version = VersionHandler(version=version)

    def get(
        self,
        dep_test_branch: str = None,
        builder_samples_branch: str = None,
        build_tools_branch: str = None,
        office_js_api_branch: str = None,
    ) -> None:
        """
        Clone all repositories required for builder tests and prepare config.
        A configured branch the repository does not have is replaced by the default branch, ``branches``
        lists what was cloned.

        :param dep_test_branch: Branch of the Dep.Tests repository
        :param builder_samples_branch: Branch of the document-builder-samples repository
        :param build_tools_branch: Branch of the build_tools repository
        :param office_js_api_branch: Branch of the office-js-api repository
        """
        self.clone_dep_tests(branch=dep_test_branch)
        self.clone_builder_samples(branch=builder_samples_branch)
        self.clone_build_tools(branch=build_tools_branch)
        self.clone_office_js_api(branch=office_js_api_branch)
        self.configure()

    def clone_builder_samples(self, branch: str = None) -> None:
        """
        Clone document-builder-samples repository.

        :param branch: Git branch to clone
        """
        self._clone(self.document_builder_samples_repo, self.local_path.document_builder_samples, branch)

    def clone_build_tools(self, branch: str = None) -> None:
        """
        Clone build_tools repository.

        :param branch: Git branch to clone
        """
        self._clone(self.build_tools_repo, self.local_path.build_tools_path, branch)
        if HostInfo().is_mac and HostInfo().is_arm:
            if self.get_chip_brand() == "Apple M4 Pro":
                self._patch_update_script_extract()

    def _patch_update_script_extract(self) -> None:
        update_script = join(self.local_path.docbuilder_path, 'update.py')
        if not isfile(update_script):
            print(f"[red]|WARNING| update.py not found: {update_script}")
            return

        content = File.read(update_script)
        old_call = 'base.extract("./builder.archive", "./")'
        # -snld20 is needed to avoid the error on macOS arm64 M4
        new_call = 'base.cmd_exe("7zz", ["x", "builder.archive", "-snld20", "-o./"])'
        if old_call not in content:
            print(f"[yellow]|WARNING| Extract call not found in: {update_script}")
            return

        File.write(update_script, content.replace(old_call, new_call))

    def get_chip_brand(self) -> str:
        """Return CPU brand string from sysctl.

        :param: none
        :return: brand string like "Apple M1", "Apple M4 Pro" or empty string on failure
        """
        # `machdep.cpu.brand_string` is the canonical source on macOS
        try:
            result = subprocess.run(
                ["sysctl", "-n", "machdep.cpu.brand_string"],
                capture_output=True,
                text=True,
                check=True,
            )
            return result.stdout.strip()
        except (subprocess.CalledProcessError, FileNotFoundError):
            return ""

    def clone_office_js_api(self, branch: str = None) -> None:
        """
        Clone office-js-api repository: on the configured branch if the repository has it, else on the branch
        of the tested version (``hotfix/v10.0.5``, then ``release/v10.0.5``), else on master.

        :param branch: Git branch from the config
        """
        self._clone(
            self.office_js_api_repo,
            self.local_path.office_js_api_path,
            branch,
            version_branches=self.get_version_branches(),
        )

    def get_version_branches(self) -> list[str]:
        """
        Branches named after the tested version, most likely first: for 10.0.5.x ``hotfix/v10.0.5`` and
        ``release/v10.0.5``, for 10.1.0.x ``release/v10.1.0`` and ``hotfix/v10.1.0``, for 99.99.99.x ``develop``.

        :return: Branch names
        """
        branch = self.version.get_branch()
        if branch not in ('hotfix', 'release'):
            return [branch]
        other = 'release' if branch == 'hotfix' else 'hotfix'
        return [f"{name}/v{self.version.without_build}" for name in (branch, other)]

    def compress_build_tools(self, delete: bool = True) -> None:
        """
        Compress the cloned build_tools directory into a zip archive.

        :param delete: Delete source directory after compression
        """
        self._compress(self.local_path.build_tools_path, self.local_path.build_tools_archive, delete=delete)

    def compress_office_js_api(self, delete: bool = True) -> None:
        """
        Compress the cloned office-js-api directory into a zip archive.

        :param delete: Delete source directory after compression
        """
        self._compress(self.local_path.office_js_api_path, self.local_path.office_js_api_archive, delete=delete)

    @staticmethod
    def _compress(src_dir: str, archive_path: str, delete: bool) -> None:
        """
        Pack ``src_dir`` into ``archive_path`` removing previous archive if present.

        :param src_dir: Source directory to compress
        :param archive_path: Destination archive path
        :param delete: Delete source directory after compression
        """
        print(f"[blue]|INFO| Compressing {src_dir} to {archive_path}")
        if isfile(archive_path):
            File.delete(archive_path, stdout=False)

        File.compress(src_dir, archive_path=archive_path, delete=delete, progress_bar=False)

    def delete_clones(self) -> None:
        """Delete the cloned repositories and their temporary folders; one that stays does not stop the run."""
        paths = self.local_path
        for path in (paths.dep_test_path, paths.build_tools_path, paths.office_js_api_path):
            try:
                GitRepo.delete_clone(path)
                if isdir(dirname(path)):
                    rmdir(dirname(path))
            except OSError as error:
                print(f"|WARNING| Can't delete the clone {path}: {error}")

    def configure(self):
        data = File.read_json(self.local_path.docbuilder_config)
        data['branch'] = self._get_branch()
        data['build'] = self._get_build()
        File.write_json(self.local_path.docbuilder_config, data=data, indent=2)

    def _get_branch(self):
        branch = self.version.get_branch()
        if branch in ['hotfix', 'release']:
            return f'{branch}/v{self.version.without_build}'
        return branch

    def _get_build(self) -> str:
        if self.version.build:
            return f"{self.version.build}"
        return 'latest'
