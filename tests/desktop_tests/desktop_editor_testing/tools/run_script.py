# -*- coding: utf-8 -*-
from ...desktop_run_script_base import DesktopRunScriptBase


class RunScript(DesktopRunScriptBase):
    """
    Builds the script executed on the VM: clones desktop_editor_testing, makes its venv and runs ``invoke open-test``.

    With ``package_file``, the package the host downloaded and uploaded next to the script (DesktopTestData
    .host_packages), the script first installs it (community, enterprise: desktop_tests.install_commands, the
    output in ``install_log_name`` of the report folder; a failed install exits before open-test) or makes it
    executable (appimage, passed as ``--package-path``). Without it open-test installs the package itself when
    DesktopTestData.install says so (``--install``).
    """

    install_log_name: str = 'install.log'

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
        return self._join(commands)

    @staticmethod
    def get_change_dir_command(dir_path: str) ->str:
        return f"cd {dir_path}"

    def get_create_venv_command(self) -> str:
        return f"{self.get_python()} -m venv venv"

    def get_install_requirements_command(self) -> str:
        return f"{self.get_python()} {self._path.remote.python_requirements}"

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
        install = self.get_guarded_install_commands(f"{log_dir}/setup.log", log_file)
        if self.is_ps1:
            return [
                self.get_create_dir_command(log_dir),
                *self.get_logged_commands(log_file, install),
                "if (-not $installed) { exit 1 }",
            ]
        return [self.get_create_dir_command(log_dir), *install, '[ "${PIPESTATUS[0]}" -eq 0 ] || exit 1']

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
