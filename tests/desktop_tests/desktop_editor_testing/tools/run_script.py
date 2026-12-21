# -*- coding: utf-8 -*-
from os.path import splitext
from typing import Optional

from host_tools import File
from tempfile import gettempdir

from ...install_commands import install_commands

from .desktop_paths import DesktopPaths


class RunScript:
    """
    Builds the script executed on the VM: clones desktop_editor_testing, makes its venv and runs ``invoke open-test``.

    With ``package_file``, the package the host downloaded and uploaded next to the script (DesktopTestData
    .host_packages), the script first installs it (community, enterprise: desktop_tests.install_commands, the
    output in ``install_log_name`` of the report folder; a failed install exits before open-test) or makes it
    executable (appimage, passed as ``--package-path``). Without it open-test installs the package itself when
    DesktopTestData.install says so (``--install``).
    """

    install_log_name: str = 'install.log'

    def __init__(self, test_data, paths: DesktopPaths, package_file: Optional[str] = None):
        self.data = test_data
        self._path = paths
        self.package_file = package_file
        self.is_ps1 = self._path.remote.run_script_name.endswith('.ps1')
        self.is_bat = self._path.remote.run_script_name.endswith('.bat')
        self.is_windows = self.is_bat or self.is_ps1

    def generate(self) -> str:
        commands = [
            self.get_shebang(),
            self.clone_desktop_testing_repo(),
            self.get_change_dir_command(self._path.remote.desktop_testing_path),
            self.get_create_venv_command(),
            self.get_activate_venv_cmd(),
            self.get_install_requirements_command(),
            *self.get_install_package_commands(),
            self.generate_run_test_cmd()
        ]
        script_content = [line.strip() for line in filter(None, commands)]
        return ' && '.join(script_content) if self.is_bat else '\n'.join(script_content)

    @staticmethod
    def get_change_dir_command(dir_path: str) ->str:
        return f"cd {dir_path}"

    def get_create_venv_command(self) -> str:
        return f"{self.get_python()} -m venv venv"

    def get_install_requirements_command(self) -> str:
        return f"{self.get_python()} {self._path.remote.python_requirements}"

    def get_shebang(self) -> str:
        if self.is_windows:
            return ''
        return '#!/bin/bash'

    def get_python(self) -> str:
        if self.is_windows:
            return 'python.exe'
        return 'python3'

    def get_activate_venv_cmd(self) -> str:
        if self.is_bat:
            return ''

        if self.is_ps1:
            return './venv/Scripts/activate'

        return 'source ./venv/bin/activate'

    def clone_desktop_testing_repo(self) -> str:
        branch = f"{('-b ' + self.data.branch) if self.data.branch else ''}".strip()
        return f"git clone {branch} {self.data.desktop_testing_url} {self._path.remote.desktop_testing_path}"

    @property
    def package_path(self) -> Optional[str]:
        """The uploaded package on the VM."""
        return self._path.remote.package_path(self.package_file) if self.package_file else None

    def get_install_package_commands(self) -> list[str]:
        if not self.package_file:
            return []
        if self.data.package == 'appimage':
            return [f"chmod +x {self.package_path}"]
        if self.is_bat:
            # shortcut: on Vista a failed setup only stops the chain, so the host retries the VM and writes
            # FAILED_CREATE_VM, not NOT_INSTALLED; log an |ERROR| line from cmd when a Vista VM is back in hosts
            installer = self.package_path.replace('/', '\\')
            return [f'"{installer}" /VERYSILENT /SUPPRESSMSGBOXES /NORESTART']

        log_dir = self._path.remote.version_report_dir(self.data.title, self.data.version)
        log_file = f"{log_dir}/{self.install_log_name}"
        commands = install_commands(
            is_ps1=self.is_ps1,
            installer=self.package_path,
            version=self.data.version,
            package=self.data.package,
            app_dir=self.data.app_dir('windows' if self.is_ps1 else 'linux'),
            setup_log=f"{log_dir}/setup.log",
        )
        if self.is_ps1:
            return [
                f"New-Item -ItemType Directory -Force -Path '{log_dir}' -ErrorAction Stop | Out-Null",
                f"$log = New-Object System.IO.StreamWriter('{log_file}', $false, (New-Object System.Text.UTF8Encoding($false)))",
                "function Write-RunLog($line) { $log.WriteLine(\"$line\"); $log.Flush(); \"$line\" }",
                "$installed = $false",
                "try {",
                *commands,
                "$installed = $true",
                "} catch { Write-RunLog \"|ERROR| package install: $_\" }",
                "$log.Close()",
                "if (-not $installed) { exit 1 }",
            ]
        return [
            f"mkdir -p {log_dir}",
            "(",
            "set -e",
            *commands,
            f") 2>&1 | tee {log_file}",
            '[ "${PIPESTATUS[0]}" -eq 0 ] || exit 1',
        ]

    def generate_run_test_cmd(self) -> str:
        options = [
                "invoke open-test -d",
                f"-v {self.data.version}",
                f"-u {self.data.update_from}" if self.data.update_from else '',
                "-t" if self.data.telegram else '',
                f"-c {self.data.custom_config_mode}" if self.data.custom_config_mode else '',
                f"-l {self._path.remote.lic_file}" if self.data.custom_config_mode else '',
                f"--package {self.data.package}",
                "--install" if self.data.install else '',
                f"--package-path {self.package_path}" if self.data.package == 'appimage' and self.package_file else '',
                f"--open-retries {self.data.open_retries}" if self.data.open_retries else ''
            ]

        return ' '.join(filter(None, options))

    def get_save_path(self) -> str:
        return File.unique_name(gettempdir(), extension=splitext(self._path.remote.run_script_name)[1])

    def create(self) -> str:
        save_path = self.get_save_path()
        File.write(save_path, self.generate(), newline='')
        return save_path
