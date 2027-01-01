# -*- coding: utf-8 -*-
from posixpath import basename

from frameworks.VersionHandler import VersionHandler


def install_commands(
        is_ps1: bool,
        installer: str,
        version: VersionHandler,
        package: str,
        app_dir: str,
        setup_log: str
) -> list[str]:
    """
    Install an uploaded installer (DesktopPackages) on the VM and check that the tested build is installed where the
    config says, so the tests never run another build. A failed step stops with an ``|ERROR|`` line (PowerShell:
    throws). PowerShell lines log with ``Write-RunLog`` of DesktopRunScriptBase.get_logged_commands, which writes a line
    to the script log and its output; bash lines echo, the calling script redirects them.
    Linux: dpkg or rpm, strict about dependencies: the VM snapshot must have them (since the 2026-12-20 merge every
    Linux snapshot has all Depends/Requires of the 10.0.5-63 package, an audit of all 32 VMs). The version is read
    from the package database, since starting the app here would leave it running.
    Snap, flatpak: the VM must have snapd or flatpak. ``app_dir`` gets a script ``DesktopEditors`` that starts the app
    as its users do, in its sandbox.
    AppImage: nothing to install, ``app_dir`` gets a link ``DesktopEditors`` to it. run.py starts that file, so the
    tests run the AppImage itself (its runtime, FUSE mount and AppRun), not an unpacked copy.
    All three: the build is what the app prints for ``--version``, which exits at once.
    Windows: the Inno setup in its silent mode that shows no message box (a box would hang the run), its exit
    code, the file version of DesktopEditors.exe and PackageEdition of the registry; an app it left running is
    stopped.

    :param is_ps1: a PowerShell script (Windows), otherwise bash (Linux)
    :param installer: path of the installer on the VM
    :param version: tested build
    :param package: ``community``, ``enterprise``, ``appimage``, ``snap`` or ``flatpak``
    :param app_dir: folder of the installed app on the VM (packages.<package>.app_dir of the config); AppImage,
        snap, flatpak: the folder to make
    :param setup_log: where the Windows setup writes its log on the VM
    """
    package_file = basename(installer)
    if is_ps1:
        edition = package.capitalize()
        install_log = setup_log.replace('/', '\\')
        return [
            f"Write-RunLog '|INFO| package: {package_file}'",
            f"$setup = Start-Process -FilePath '{installer}' -ArgumentList '/VERYSILENT', '/SUPPRESSMSGBOXES', "
            f"'/NORESTART', '/LOG={install_log}' -Wait -PassThru -ErrorAction Stop",
            "Get-Process DesktopEditors, editors -ErrorAction SilentlyContinue | "
            "Stop-Process -Force -ErrorAction SilentlyContinue",
            "$fileVersion = [regex]::Match(\"$((Get-Item "
            f"'{app_dir}/DesktopEditors.exe' -ErrorAction SilentlyContinue).VersionInfo.FileVersion)\", "
            "'\\d+\\.\\d+\\.\\d+\\.\\d+').Value",
            "$edition = (Get-ItemProperty 'HKLM:\\SOFTWARE\\ONLYOFFICE\\DesktopEditors' "
            "-ErrorAction SilentlyContinue).PackageEdition",
            "Write-RunLog \"|INFO| installer exit code $($setup.ExitCode), DesktopEditors.exe $fileVersion, "
            "PackageEdition $edition\"",
            f"if ($setup.ExitCode -or $fileVersion -ne '{version}' -or $edition -ne '{edition}') {{ "
            f"throw '{edition} {version} is not installed in {app_dir} "
            f"(packages.{package}.app_dir.windows of the config)' }}",
        ]
    version_check = [
        # the app prints its version to stderr
        f"out=$(timeout 60 {app_dir}/DesktopEditors --version 2>&1) || true",
        'echo "$out"',
        "v=$(echo \"$out\" | grep -oE '[0-9]+([.][0-9]+){3}' | tail -1) || true",
        f'echo "|INFO| installed: {package} $v"',
        f'[ "$v" = "{version}" ] || {{ echo "|ERROR| {package} {version} is not installed"; exit 1; }}',
    ]
    if package == 'appimage':
        return [
            f'echo "|INFO| package: {package_file}"',
            f"chmod +x {installer}",
            f"mkdir -p {app_dir}",
            f"ln -sfn {installer} {app_dir}/DesktopEditors",
            *version_check,
        ]
    if package in ('snap', 'flatpak'):
        install, start = {
            'snap': (
                f'sudo -n snap install onlyoffice-desktopeditors --channel=latest/beta --revision="$(cat {installer})"',
                'snap run onlyoffice-desktopeditors',
            ),
            'flatpak': (
                f'flatpak install --user -y --noninteractive {installer}',
                'flatpak run org.onlyoffice.desktopeditors',
            ),
        }[package]
        return [
            f'echo "|INFO| package: {package_file}"',
            f'command -v {package} || {{ echo "|ERROR| no {package} on the VM"; exit 1; }}',
            f'{install} || {{ echo "|ERROR| {package} failed to install {package_file}"; exit 1; }}',
            f"mkdir -p {app_dir}",
            f"printf '#!/bin/sh\\nexec {start} \"$@\"\\n' > {app_dir}/DesktopEditors",
            f"chmod +x {app_dir}/DesktopEditors",
            *version_check,
        ]
    name = 'onlyoffice-desktopeditors' + ('-enterprise' if package == 'enterprise' else '')
    expected = f"{version.without_build}-{version.build}"
    if package_file.endswith('.deb'):
        install = f"sudo -n dpkg -i {installer}"
        query = f"dpkg-query -W -f='${{Version}}' {name}"
    else:
        install = f"sudo -n rpm -Uvh --replacepkgs {installer}"
        query = f"rpm -q --qf '%{{VERSION}}-%{{RELEASE}}' {name}"
    return [
        f'echo "|INFO| package: {package_file}"',
        f'{install} || {{ echo "|ERROR| {install.split()[2]} failed to install {package_file}"; exit 1; }}',
        f"v=$({query} 2>&1) || true",
        f'echo "|INFO| installed: {name} $v"',
        f'case "$v" in {expected}|{expected}.*) ;; *) echo "|ERROR| {name} {expected} is not installed"; exit 1;; esac',
        f'test -x "{app_dir}/DesktopEditors" || {{ echo "|ERROR| no {app_dir}/DesktopEditors: '
        f'packages.{package}.app_dir.linux of the config"; exit 1; }}',
    ]
