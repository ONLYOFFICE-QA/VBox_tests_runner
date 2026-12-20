import json
import os
import shutil
import subprocess
import sys
from io import BytesIO
from os.path import join
from pathlib import Path

import pytest

from frameworks.test_scheduler.config import SchedulerConfig
from frameworks.test_scheduler.scheduler import TestScheduler as Scheduler
from tests.desktop_puppeteer_tests.tools import PuppeteerPackages, PuppeteerTestData
from tests.desktop_puppeteer_tests.tools import puppeteer_packages
from tests.desktop_puppeteer_tests.tools.puppeteer_paths import PuppeteerLocalPaths, PuppeteerPaths
from tests.desktop_puppeteer_tests.tools.run_script import RunScript

REPO = Path(__file__).resolve().parents[3]
CONFIG = str(REPO / 'desktop_tests_config.json')
VERSION = '10.0.5.63'
BASH = shutil.which('bash')
# on Windows only Git Bash: another bash.exe on PATH is the WSL launcher, which does not see these paths
GIT_BASH = BASH and (sys.platform != 'win32' or 'git' in BASH.lower())


def _config(tmp_path, app_dir: str, drop_windows: bool = False) -> str:
    config = json.loads(Path(CONFIG).read_text(encoding='utf-8'))
    for package in config['packages'].values():
        package['app_dir']['linux'] = app_dir
        if drop_windows:
            del package['app_dir']['windows']
    path = tmp_path / 'desktop_tests_config.json'
    path.write_text(json.dumps(config), encoding='utf-8')
    return str(path)


class TestPuppeteerTestDataPackage:
    @pytest.mark.parametrize('package, category, folder', [
        (None, 'desktop_portable', VERSION),
        ('community', 'desktop', f'{VERSION}_community'),
        ('enterprise', 'desktop_enterprise', f'{VERSION}_enterprise'),
    ])
    def test_category_and_report_folder(self, package, category, folder):
        data = PuppeteerTestData(version=VERSION, config_path=CONFIG, package=package)
        assert data.package_category == category
        assert Path(data.report_dir).name == folder

    def test_app_dir_from_the_config(self):
        data = PuppeteerTestData(version=VERSION, config_path=CONFIG, package='enterprise')
        assert data.app_dir('linux') == '/opt/onlyoffice/desktopeditors'
        assert data.app_dir('windows') == 'C:/Program Files/ONLYOFFICE/DesktopEditors'

    def test_unknown_package(self):
        with pytest.raises(ValueError, match='Package snap is not one of community, enterprise'):
            PuppeteerTestData(version=VERSION, config_path=CONFIG, package='snap')

    def test_missing_app_dir_fails_before_any_vm(self, tmp_path):
        with pytest.raises(ValueError, match='packages.community.app_dir.windows is not set'):
            PuppeteerTestData(version=VERSION, config_path=_config(tmp_path, '/opt/x', drop_windows=True),
                              package='community')


class TestPackageOfVm:
    @pytest.mark.parametrize('os_name, key', [
        ('ubuntu', 'debian'), ('debian', 'debian'), ('fedora', 'rhel'), ('red hat', 'rhel'),
        ('opensuse', 'suse'), ('windows 10', 'win'), ('windows 8.1', 'win'), ('debian arm64', 'debian-arm64'),
        ('windows 11 on arm arm64', 'win-arm64'), ('opensuse leap arm64', 'suse-arm64'),
        ('other linux', None), ('debian 12 bookworm arm64', None),
    ])
    def test_key(self, os_name, key):
        assert PuppeteerPackages.key(os_name) == key

    @pytest.mark.parametrize('package, key, file', [
        ('enterprise', 'debian', 'onlyoffice-desktopeditors-enterprise_10.0.5-63_amd64.deb'),
        ('community', 'debian', 'onlyoffice-desktopeditors_10.0.5-63_amd64.deb'),
        ('community', 'rhel', 'onlyoffice-desktopeditors-10.0.5-63.el7.x86_64.rpm'),
        ('enterprise', 'suse', 'onlyoffice-desktopeditors-enterprise-10.0.5-63.suse12.x86_64.rpm'),
        ('enterprise', 'win', 'ONLYOFFICE-DesktopEditors-Enterprise-10.0.5.63-x64.exe'),
        ('community', 'win-arm64', 'ONLYOFFICE-DesktopEditors-10.0.5.63-arm64.exe'),
    ])
    def test_url(self, package, key, file):
        packages = PuppeteerPackages(PuppeteerTestData(version=VERSION, config_path=CONFIG, package=package))
        assert packages.url(key).rsplit('/', 1)[-1] == file

    def test_no_url_without_key(self):
        packages = PuppeteerPackages(PuppeteerTestData(version=VERSION, config_path=CONFIG, package='community'))
        assert packages.url(None) is None


class TestDownload:
    def test_download_is_whole(self, tmp_path):
        source = tmp_path / 'src.deb'
        source.write_bytes(b'x' * 3000)
        target = tmp_path / 'out' / 'pkg.deb'
        PuppeteerPackages._download(source.as_uri(), str(target))
        assert target.read_bytes() == source.read_bytes()

    def test_short_download_leaves_no_file(self, tmp_path, monkeypatch):
        class Short(BytesIO):
            headers = {'Content-Length': '10'}

        monkeypatch.setattr(puppeteer_packages, 'urlopen', lambda url, timeout: Short(b'12345'))
        target = tmp_path / 'pkg.deb'
        with pytest.raises(OSError, match='got 5 of 10 bytes'):
            PuppeteerPackages._download('https://example/pkg.deb', str(target))
        assert not target.exists()

    def test_one_download_per_installer(self, tmp_path, monkeypatch):
        monkeypatch.setattr(PuppeteerLocalPaths, 'packages_dir', str(tmp_path))
        (tmp_path / '10.0.5.62').mkdir()
        os_names = {'Ubuntu22': 'ubuntu', 'Debian12': 'debian', 'Fedora42': 'fedora', 'Other': 'other linux'}
        monkeypatch.setattr(puppeteer_packages, 'VboxMachine', lambda name: type('Vm', (), {'os_name': os_names[name]}))
        downloaded = []

        def fake_download(url, path):
            downloaded.append(url.rsplit('/', 1)[-1])
            Path(path).parent.mkdir(parents=True, exist_ok=True)
            Path(path).write_bytes(b'deb')

        monkeypatch.setattr(PuppeteerPackages, '_download', staticmethod(fake_download))
        packages = PuppeteerPackages(PuppeteerTestData(version=VERSION, config_path=CONFIG, package='community'))
        packages.download(os_names)
        packages.download(os_names)  # the second run of the build finds the files
        assert sorted(downloaded) == ['onlyoffice-desktopeditors-10.0.5-63.el7.x86_64.rpm',
                                      'onlyoffice-desktopeditors_10.0.5-63_amd64.deb']
        assert sorted(p.name for p in tmp_path.iterdir()) == [VERSION]


def _script(tmp_path, monkeypatch, package, os_type='linux', package_file=None) -> RunScript:
    app_dir = tmp_path / 'app'
    app_dir.mkdir(exist_ok=True)
    (app_dir / 'DesktopEditors').write_text('#!/bin/sh\n', encoding='utf-8')
    (app_dir / 'DesktopEditors').chmod(0o755)
    data = PuppeteerTestData(version=VERSION, config_path=_config(tmp_path, app_dir.as_posix()), package=package)
    paths = PuppeteerPaths(os_info={'type': os_type, 'name': 'ubuntu' if os_type == 'linux' else 'windows 10'},
                           remote_user_name='USER')
    if os_type == 'linux':
        paths.remote.out_dir = paths.remote.script_dir = tmp_path.as_posix()
        monkeypatch.setattr(RunScript, 'get_venv_python', lambda self: 'run_py_stub')
    return RunScript(test_data=data, paths=paths, package_file=package_file)


STUBS = """set -eo pipefail
sudo() { [ "$1" = -n ] && shift; "$@"; }
dpkg() { echo "dpkg $*"; return "${INSTALL_CODE:-0}"; }
dpkg-query() { echo "$PKG_VERSION"; }
rpm() { if [ "$1" = -q ]; then echo "$PKG_VERSION"; else echo "rpm $*"; return "${INSTALL_CODE:-0}"; fi; }
run_py_stub() { echo "run.py $*"; return "${RUN_CODE:-0}"; }
"""


def _run_bash(script: RunScript, tmp_path, **env) -> tuple[str, str]:
    body = STUBS + '\n'.join(script.get_run_tests_commands()) + '\necho "code=$code"\n'
    result = subprocess.run([BASH, '-c', body], capture_output=True, text=True, env={**os.environ, **env})
    log = (tmp_path / RunScript.run_log_name).read_text(encoding='utf-8')
    return result.stdout.strip().splitlines()[-1], log


@pytest.mark.skipif(not GIT_BASH, reason='needs bash')
class TestLinuxInstallBlock:
    DEB = 'onlyoffice-desktopeditors-enterprise_10.0.5-63_amd64.deb'
    RPM = 'onlyoffice-desktopeditors-10.0.5-63.el7.x86_64.rpm'

    def test_installed_build_runs_run_py_from_app_dir(self, tmp_path, monkeypatch):
        script = _script(tmp_path, monkeypatch, 'enterprise', package_file=self.DEB)
        code, log = _run_bash(script, tmp_path, PKG_VERSION='10.0.5-63')
        assert code == 'code=0'
        assert f'dpkg -i {tmp_path.as_posix()}/{self.DEB}' in log
        assert 'installed: onlyoffice-desktopeditors-enterprise 10.0.5-63' in log
        assert 'nativeOptions.version= nativeOptions.appDir=' in log  # run.py ran after the install, in the same log

    def test_rpm_release_suffix(self, tmp_path, monkeypatch):
        script = _script(tmp_path, monkeypatch, 'community', package_file=self.RPM)
        code, log = _run_bash(script, tmp_path, PKG_VERSION='10.0.5-63.el7', RUN_CODE='3')
        assert code == 'code=3'  # the exit code of run.py
        assert 'rpm -Uvh --replacepkgs' in log and 'run.py ' in log

    def test_failed_install_skips_run_py(self, tmp_path, monkeypatch):
        script = _script(tmp_path, monkeypatch, 'enterprise', package_file=self.DEB)
        code, log = _run_bash(script, tmp_path, PKG_VERSION='', INSTALL_CODE='1')
        assert code == 'code=1'
        assert 'run.py ' not in log
        assert log.strip().splitlines()[-1] == f'|ERROR| dpkg failed to install {self.DEB}'

    def test_other_build_skips_run_py(self, tmp_path, monkeypatch):
        script = _script(tmp_path, monkeypatch, 'enterprise', package_file=self.DEB)
        code, log = _run_bash(script, tmp_path, PKG_VERSION='10.0.5-62')
        assert code == 'code=1'
        assert 'run.py ' not in log
        assert log.strip().splitlines()[-1] == '|ERROR| onlyoffice-desktopeditors-enterprise 10.0.5-63 is not installed'


class TestRunScriptText:
    def test_portable_run_is_unchanged(self, tmp_path, monkeypatch):
        script = _script(tmp_path, monkeypatch, None).generate()
        assert '"nativeOptions.version=10.0.5.63"' in script
        assert 'appDir' not in script and 'dpkg' not in script

    def test_windows_installs_before_run_py(self, tmp_path, monkeypatch):
        exe = 'ONLYOFFICE-DesktopEditors-Enterprise-10.0.5.63-x64.exe'
        script = _script(tmp_path, monkeypatch, 'enterprise', os_type='windows', package_file=exe).generate()
        lines = script.splitlines()
        assert f"Start-Process -FilePath 'C:/Users/USER/scripts/{exe}'" in script
        assert "'/VERYSILENT', '/SUPPRESSMSGBOXES', '/NORESTART'" in script
        assert "$edition -ne 'Enterprise'" in script and "$fileVersion -ne '10.0.5.63'" in script
        run_py = next(i for i, line in enumerate(lines) if ' run.py ' in line)
        assert lines[run_py - 1] == 'if ($installed) {'
        assert '"nativeOptions.version=" "nativeOptions.appDir=C:/Program Files/ONLYOFFICE/DesktopEditors"' in lines[run_py]


class TestSchedulerPackageTypes:
    def test_package_types_run_after_core(self):
        config = SchedulerConfig._load_config(str(REPO / 'scheduler_config.json'))
        order = config.test_execution_order
        assert order[order.index('core') + 1:] == ['desktop_pp_community', 'desktop_pp_enterprise']
        assert '--package community' in config.commands.desktop_pp_community_run_cmd
        assert '--package enterprise' in config.commands.desktop_pp_enterprise_run_cmd

    def test_package_types_check_their_packages(self):
        assert Scheduler.package_categories['desktop_pp_community'] == 'desktop'
        assert Scheduler.package_categories['desktop_pp_enterprise'] == 'desktop_enterprise'
        assert Scheduler.min_versions['desktop_pp_enterprise'] == '10.0.3.15'
