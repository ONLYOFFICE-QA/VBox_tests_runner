# -*- coding: utf-8 -*-
from os.path import splitext
from tempfile import gettempdir
from typing import Optional

from host_tools import File

from .desktop_paths_base import DesktopPathsBase
from .install_commands import install_commands


class DesktopRunScriptBase:
    """
    The script run on a desktop test VM: its type, the package uploaded next to it and the guarded install block.
    Each suite builds its own command list in ``generate``.

    :param test_data: test data of the suite
    :param paths: paths of the suite
    :param package_file: file name of the installer uploaded next to the script, if any
    """

    def __init__(self, test_data, paths: DesktopPathsBase, package_file: Optional[str] = None):
        self.data = test_data
        self._path = paths
        self.package_file = package_file
        self.is_ps1 = self._path.remote.run_script_name.endswith('.ps1')
        self.is_bat = self._path.remote.run_script_name.endswith('.bat')
        self.is_windows = self.is_bat or self.is_ps1

    def get_shebang(self) -> str:
        return '' if self.is_windows else '#!/bin/bash'

    @property
    def package_path(self) -> Optional[str]:
        """The uploaded package on the VM."""
        return self._path.remote.package_path(self.package_file) if self.package_file else None

    @property
    def app_dir(self) -> Optional[str]:
        """Folder of the installed app on this VM (packages.<package>.app_dir of the config)."""
        return self.data.app_dir('windows' if self.is_ps1 else 'linux')

    def get_create_dir_command(self, dir_path: str) -> str:
        if self.is_ps1:
            return f"New-Item -ItemType Directory -Force -Path '{dir_path}' -ErrorAction Stop | Out-Null"
        return f"mkdir -p {dir_path}"

    @staticmethod
    def get_logged_commands(log_file: str, commands: list[str]) -> list[str]:
        """
        PowerShell: ``commands`` between the opening and the closing of ``log_file``, with ``Write-RunLog``, which
        writes a line to it and to the output. PowerShell 5.1 wraps each stderr line of a native command into an
        error record (``"$line"`` keeps the line only), and its Tee-Object writes UTF-16: the log is written with
        a StreamWriter.
        """
        return [
            f"$log = New-Object System.IO.StreamWriter('{log_file}', $false, (New-Object System.Text.UTF8Encoding($false)))",
            "function Write-RunLog($line) { $log.WriteLine(\"$line\"); $log.Flush(); \"$line\" }",
            *commands,
            "$log.Close()",
        ]

    def get_guarded_install_commands(self, setup_log: str, log_file: str) -> list[str]:
        """
        The install steps of desktop_tests.install_commands, which do not stop the script: PowerShell sets
        ``$installed`` (``Write-RunLog`` comes from get_logged_commands), bash runs them in a subshell piped to
        ``log_file`` (their exit code in ``${PIPESTATUS[0]}``). The caller decides what a failed install does.
        """
        commands = install_commands(
            is_ps1=self.is_ps1,
            installer=self.package_path,
            version=self.data.version,
            package=self.data.package,
            app_dir=self.app_dir,
            setup_log=setup_log,
        )
        if self.is_ps1:
            return [
                "$installed = $false",
                "try {",
                *commands,
                "$installed = $true",
                "} catch { Write-RunLog \"|ERROR| package install: $_\" }",
            ]
        return ["(", "set -e", *commands, f") 2>&1 | tee {log_file}"]

    def _join(self, commands: list) -> str:
        lines = [line.strip() for line in filter(None, commands)]
        return ' && '.join(lines) if self.is_bat else '\n'.join(lines)

    def get_save_path(self) -> str:
        return File.unique_name(gettempdir(), extension=splitext(self._path.remote.run_script_name)[1])

    def create(self) -> str:
        save_path = self.get_save_path()
        File.write(save_path, self.generate(), newline='')
        return save_path
