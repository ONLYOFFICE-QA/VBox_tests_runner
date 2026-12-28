import csv
import json
import os
import shutil
import subprocess
import sys
import zipfile
from io import BytesIO
from pathlib import Path
from types import SimpleNamespace
from urllib.request import HTTPRedirectHandler

import pytest
from vboxwrapper import VboxException, VirtualMachinException

from tests.desktop_tests.desktop_editor_testing import desktop_run
from frameworks.test_data.paths import LocalPaths
from frameworks.test_scheduler.config import SchedulerConfig
from frameworks.test_scheduler.scheduler import TestScheduler as Scheduler
from tests import DesktopTest, DesktopTestData
from tests.desktop_tests import (
    AppImagePackages, DesktopPackages, FlatpakPackages, SnapPackages, desktop_packages, desktop_test_base,
    desktop_test_data_base, desktop_test_tools_base, snap_packages)
from tests.desktop_tests.puppeteer.tools import PuppeteerReport, PuppeteerTestData, PuppeteerTestTools
from tests.desktop_tests.puppeteer.tools.puppeteer_paths import PuppeteerPaths
from tests.desktop_tests.puppeteer.tools.run_script import RunScript
from tests.desktop_tests.desktop_editor_testing.tools import DesktopReport, DesktopTestTools
from tests.desktop_tests.desktop_editor_testing.tools.desktop_paths import DesktopPaths
from tests.desktop_tests.desktop_editor_testing.tools.run_script import RunScript as OldRunScript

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
        ('appimage', 'desktop', f'{VERSION}_appimage'),
        ('snap', 'desktop', f'{VERSION}_snap'),
        ('flatpak', 'desktop', f'{VERSION}_flatpak'),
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
        with pytest.raises(ValueError, match='Package deb is not one of community, enterprise, snap'):
            PuppeteerTestData(version=VERSION, config_path=CONFIG, package='deb')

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
        assert DesktopPackages.key(os_name) == key

    @pytest.mark.parametrize('package, key, file', [
        ('enterprise', 'debian', 'onlyoffice-desktopeditors-enterprise_10.0.5-63_amd64.deb'),
        ('community', 'debian', 'onlyoffice-desktopeditors_10.0.5-63_amd64.deb'),
        ('community', 'rhel', 'onlyoffice-desktopeditors-10.0.5-63.el7.x86_64.rpm'),
        ('enterprise', 'suse', 'onlyoffice-desktopeditors-enterprise-10.0.5-63.suse12.x86_64.rpm'),
        ('enterprise', 'win', 'ONLYOFFICE-DesktopEditors-Enterprise-10.0.5.63-x64.exe'),
        ('community', 'win-arm64', 'ONLYOFFICE-DesktopEditors-10.0.5.63-arm64.exe'),
    ])
    def test_url(self, package, key, file):
        packages = DesktopPackages(PuppeteerTestData(version=VERSION, config_path=CONFIG, package=package))
        assert packages.url(key).rsplit('/', 1)[-1] == file

    def test_no_url_without_key(self):
        packages = DesktopPackages(PuppeteerTestData(version=VERSION, config_path=CONFIG, package='community'))
        assert packages.url(None) is None


class TestDownload:
    def test_download_is_whole(self, tmp_path):
        source = tmp_path / 'src.deb'
        source.write_bytes(b'x' * 3000)
        target = tmp_path / 'out' / 'pkg.deb'
        DesktopPackages._download(source.as_uri(), str(target))
        assert target.read_bytes() == source.read_bytes()

    def test_short_download_leaves_no_file(self, tmp_path, monkeypatch):
        class Short(BytesIO):
            headers = {'Content-Length': '10'}

        monkeypatch.setattr(desktop_packages, 'urlopen', lambda url, timeout: Short(b'12345'))
        target = tmp_path / 'pkg.deb'
        with pytest.raises(OSError, match='got 5 of 10 bytes'):
            DesktopPackages._download('https://example/pkg.deb', str(target))
        assert not target.exists()

    def test_one_download_per_installer(self, tmp_path, monkeypatch):
        monkeypatch.setattr(DesktopPackages, 'packages_dir', str(tmp_path))
        (tmp_path / '10.0.5.62').mkdir()
        os_names = {'Ubuntu22': 'ubuntu', 'Debian12': 'debian', 'Fedora42': 'fedora', 'Other': 'other linux'}
        monkeypatch.setattr(desktop_packages, 'VboxMachine', lambda name: type('Vm', (), {'os_name': os_names[name]}))
        downloaded = []

        def fake_download(url, path):
            downloaded.append(url.rsplit('/', 1)[-1])
            Path(path).parent.mkdir(parents=True, exist_ok=True)
            Path(path).write_bytes(b'deb')

        monkeypatch.setattr(DesktopPackages, '_download', staticmethod(fake_download))
        packages = DesktopPackages(PuppeteerTestData(version=VERSION, config_path=CONFIG, package='community'))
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


@pytest.mark.skipif(not GIT_BASH, reason='needs bash')
class TestLinuxAppImageBlock:
    APPIMAGE = 'ONLYOFFICE_DesktopEditors-10.0.5-63-x86_64.AppImage'

    def _run(self, tmp_path, monkeypatch) -> tuple[str, str]:
        script = _script(tmp_path, monkeypatch, 'appimage', package_file=self.APPIMAGE)
        script._path.remote.app_dir = f'{tmp_path.as_posix()}/linked'
        return _run_bash(script, tmp_path)

    def test_run_py_starts_the_appimage(self, tmp_path, monkeypatch):
        self._appimage(tmp_path, VERSION)
        code, log = self._run(tmp_path, monkeypatch)
        assert code == 'code=0' and f'installed: appimage {VERSION}' in log
        assert f'nativeOptions.version= nativeOptions.appDir={tmp_path.as_posix()}/linked ' in log
        assert (tmp_path / 'linked' / 'DesktopEditors').exists()
        assert 'dpkg' not in log and 'rpm' not in log

    def _appimage(self, tmp_path, version) -> None:
        path = tmp_path / self.APPIMAGE
        path.write_text(f'#!/bin/sh\necho "ONLYOFFICE ver. {version}" >&2\n', encoding='utf-8', newline='')
        path.chmod(0o755)

    def test_other_build_skips_run_py(self, tmp_path, monkeypatch):
        self._appimage(tmp_path, '10.0.5.62')
        code, log = self._run(tmp_path, monkeypatch)
        assert code == 'code=1' and 'run.py ' not in log
        assert log.strip().splitlines()[-1] == f'|ERROR| appimage {VERSION} is not installed'

    def test_no_appimage_skips_run_py(self, tmp_path, monkeypatch):
        code, log = self._run(tmp_path, monkeypatch)
        assert code == 'code=1'
        assert 'run.py ' not in log


@pytest.mark.skipif(not GIT_BASH, reason='needs bash')
@pytest.mark.parametrize('package, file, install', [
    ('snap', 'onlyoffice-desktopeditors-10.0.5-63-amd64.snap-revision',
     'snap install onlyoffice-desktopeditors --channel=latest/beta --revision=1936'),
    ('flatpak', 'onlyoffice-desktopeditors-10.0.5-63.flatpakref', 'flatpak install --user -y --noninteractive '),
])
class TestLinuxSandboxBlock:
    def _run(self, tmp_path, monkeypatch, package, file, version=VERSION, install_code=0) -> tuple[str, str]:
        (tmp_path / file).write_text('1936', encoding='utf-8')
        bin_dir = tmp_path / 'bin'
        bin_dir.mkdir()
        # real files: the start script runs in a shell of its own, which does not see the functions of STUBS
        stub = bin_dir / package
        stub.write_text(f'#!/bin/sh\necho "{package} $*"\n'
                        f'case "$1" in install) exit {install_code};; run) echo "ONLYOFFICE ver. {version}" >&2;; esac\n',
                        encoding='utf-8', newline='')
        stub.chmod(0o755)
        script = _script(tmp_path, monkeypatch, package, package_file=file)
        script._path.remote.app_dir = f'{tmp_path.as_posix()}/linked'
        return _run_bash(script, tmp_path, PATH=f"{bin_dir}{os.pathsep}{os.environ['PATH']}")

    def test_run_py_starts_the_package(self, tmp_path, monkeypatch, package, file, install):
        code, log = self._run(tmp_path, monkeypatch, package, file)
        assert code == 'code=0'
        assert install in log and f'installed: {package} {VERSION}' in log
        assert f'nativeOptions.version= nativeOptions.appDir={tmp_path.as_posix()}/linked ' in log
        app = 'org.onlyoffice.desktopeditors' if package == 'flatpak' else 'onlyoffice-desktopeditors'
        start = (tmp_path / 'linked' / 'DesktopEditors').read_text(encoding='utf-8')
        assert start == f'#!/bin/sh\nexec {package} run {app} "$@"\n'

    def test_other_build_skips_run_py(self, tmp_path, monkeypatch, package, file, install):
        code, log = self._run(tmp_path, monkeypatch, package, file, version='10.0.5.62')
        assert code == 'code=1' and 'run.py ' not in log
        assert log.strip().splitlines()[-1] == f'|ERROR| {package} {VERSION} is not installed'

    def test_failed_install_skips_run_py(self, tmp_path, monkeypatch, package, file, install):
        code, log = self._run(tmp_path, monkeypatch, package, file, install_code=1)
        assert code == 'code=1' and 'run.py ' not in log
        assert log.strip().splitlines()[-1] == f'|ERROR| {package} failed to install {file}'


class TestSnapRevision:
    PAGE = ('<h3 id="linux-snap">Snapcraft</h3><p><strong>amd64:</strong></p><pre>sudo snap install x --revision=1945'
            '</pre><p><strong>arm64:</strong></p><pre>sudo snap install x --revision=1944</pre><h3 id="linux-appimage">')

    @pytest.mark.parametrize('page, arch, revision', [
        (PAGE, 'amd64', '1945'), (PAGE, 'arm64', '1944'),
        (PAGE.replace(' --revision=1945', ''), 'amd64', None),  # not the revision of the other architecture
        ('<h3 id="linux-appimage">', 'amd64', None),
    ])
    def test_find_revision(self, page, arch, revision):
        assert SnapPackages.find_revision(page, arch) == revision

    @pytest.mark.parametrize('version, folder', [
        ('10.0.5.65', 'hotfix/v10.0.5/65'), ('10.1.0.7', 'release/v10.1.0/7'), ('99.99.99.4911', 'develop/4911')])
    def test_page_url(self, version, folder):
        packages = SnapPackages(PuppeteerTestData(version=version, config_path=CONFIG, package='snap'))
        assert packages.page_url.endswith(f'/reports/{folder}/desktop.html')

    def test_download_writes_the_revision_of_the_arch(self, tmp_path, monkeypatch):
        monkeypatch.setattr(DesktopPackages, 'packages_dir', str(tmp_path))
        monkeypatch.setattr(snap_packages, 'urlopen', lambda url, timeout: BytesIO(self.PAGE.encode()))
        packages = SnapPackages(PuppeteerTestData(version=VERSION, config_path=CONFIG, package='snap'))
        path = Path(packages.local_path(packages.url('debian-arm64')))
        packages._download(packages.url('debian-arm64'), str(path))
        assert path.read_bytes() == b'1944'


class TestFlatpakRef:
    REF = 'https://dl.flathub.org/build-repo/{}/org.onlyoffice.desktopeditors.flatpakref'

    def _find(self, monkeypatch, author='ONLYOFFICE', state='success', bot='flathubbot') -> str | None:
        def commit(sha, build):
            return {'sha': sha, 'commit': {'message': f'Update version to 10.0.5-{build}\n\ntext',
                                           'committer': {'date': '2026-12-20T03:14:26Z'}}}

        def comment(run, number, user=bot):
            return {'user': {'login': user}, 'body': f'[Test build succeeded](https://ci/{run}) {self.REF.format(number)}'}

        answers = {
            '/pulls?': [{'number': 1, 'title': 'Update version to 10.0.5', 'head': {'user': {'login': author}, 'sha': 'b'}}],
            '/commits?sha=b&': [commit('b', 630), commit('a', 63)],
            '/commits/a/': [{'context': 'flathub/build', 'state': state, 'target_url': 'https://ci/11'}],
            # a comment of another run or user comes later, and does not win
            '/issues/1/comments?since=2026-12-20T03:14:26Z': [
                comment(11, 354508), comment(12, 355255), comment(11, 666, user='someone')],
        }
        monkeypatch.setattr(FlatpakPackages, '_get', lambda self, path: next(
            answer for start, answer in answers.items() if path.startswith(start)))
        return FlatpakPackages(PuppeteerTestData(version=VERSION, config_path=CONFIG, package='flatpak')).find_ref()

    def test_ref_of_the_run_that_built_the_commit(self, monkeypatch):
        assert self._find(monkeypatch) == self.REF.format(354508)

    @pytest.mark.parametrize('change', [{'author': 'other'}, {'state': 'failure'}, {'bot': 'other'}])
    def test_no_ref(self, monkeypatch, change):
        assert self._find(monkeypatch, **change) is None

    def test_ref_is_read_again_in_every_run(self, tmp_path, monkeypatch):
        monkeypatch.setattr(DesktopPackages, 'packages_dir', str(tmp_path))
        monkeypatch.setattr(desktop_packages, 'VboxMachine', lambda name: SimpleNamespace(os_name='ubuntu'))
        packages = FlatpakPackages(PuppeteerTestData(version=VERSION, config_path=CONFIG, package='flatpak'))
        ref = Path(packages.local_path(packages.url('debian')))
        for text in ('old', 'new'):
            source = tmp_path / f'{text}.ref'
            source.write_text(text, encoding='utf-8')
            monkeypatch.setattr(FlatpakPackages, 'find_ref', lambda self: source.as_uri())
            packages.download(['Ubuntu24'])
            assert ref.read_text(encoding='utf-8') == text


class TestPuppeteerLinuxPackageOfVm:
    @pytest.mark.parametrize('package, os_name, url', [
        ('appimage', 'ubuntu', 'ONLYOFFICE_DesktopEditors-10.0.5-63-x86_64'), ('appimage', 'windows 10', None),
        ('snap', 'fedora', 'onlyoffice-desktopeditors-10.0.5-63-amd64.snap-revision'), ('snap', 'windows 10', None),
        ('flatpak', 'debian arm64', 'onlyoffice-desktopeditors-10.0.5-63.flatpakref'), ('flatpak', 'windows 10', None),
    ])
    def test_windows_vm_gets_a_no_package_row(self, tmp_path, monkeypatch, package, os_name, url):
        monkeypatch.setattr(DesktopPackages, 'packages_dir', str(tmp_path / 'packages'))
        monkeypatch.setattr(desktop_test_tools_base, 'VboxMachine', lambda name: SimpleNamespace(
            name=name, os_name=os_name, os_type='windows' if 'windows' in os_name else 'linux'))
        monkeypatch.setattr(PuppeteerTestTools, '_get_test_tools', lambda self: None)
        data = PuppeteerTestData(version=VERSION, config_path=CONFIG, package=package)
        data.report_dir = str(tmp_path / 'report')
        tools = PuppeteerTestTools('Vm', data)
        assert tools.package_url == url
        # the deb or rpm of the build is not asked for
        monkeypatch.setattr(tools.package_checker, 'run', lambda **_: pytest.fail('checked the deb or rpm'))
        assert tools.check_package_exists()
        assert not tools.check_package_downloaded()
        row = tools.report.read().iloc[0]
        assert (row['Status'] == tools.portal_data.test_status.not_exists_package) == (url is None)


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


class TestOldPackagesData:
    @pytest.mark.parametrize('package, update_from, install, host_packages, folder', [
        ('community', None, False, DesktopPackages, VERSION),
        ('enterprise', None, False, DesktopPackages, f'{VERSION}_enterprise'),
        ('appimage', None, False, AppImagePackages, f'{VERSION}_appimage'),
        ('snap', None, True, type(None), f'{VERSION}_snap'),
        ('flatpak', None, True, type(None), f'{VERSION}_flatpak'),
        ('community', '10.0.4.10', True, type(None), VERSION),
    ])
    def test_who_installs(self, package, update_from, install, host_packages, folder):
        data = DesktopTestData(version=VERSION, config_path=CONFIG, package=package, update_from=update_from)
        assert data.install is install
        assert type(data.host_packages) is host_packages
        assert Path(data.report_dir).name == folder

    def test_unknown_package(self):
        with pytest.raises(ValueError, match='Package deb is not one of community, enterprise, snap'):
            DesktopTestData(version=VERSION, config_path=CONFIG, package='deb')

    def test_missing_app_dir_only_when_the_runner_installs(self, tmp_path):
        config = _config(tmp_path, '/opt/x', drop_windows=True)
        with pytest.raises(ValueError, match='packages.community.app_dir.windows is not set'):
            DesktopTestData(version=VERSION, config_path=config)
        DesktopTestData(version=VERSION, config_path=config, update_from='10.0.4.10')


def _old_script(package, os_name='ubuntu', package_file=None, update_from=None) -> list[str]:
    data = DesktopTestData(version=VERSION, config_path=CONFIG, package=package, update_from=update_from)
    paths = DesktopPaths(os_info={'type': 'windows' if 'windows' in os_name else 'linux', 'name': os_name},
                         remote_user_name='USER')
    return OldRunScript(test_data=data, paths=paths, package_file=package_file).generate().splitlines()


class TestOldRunScriptText:
    REPORT = f'desktop_testing/reports/ONLYOFFICE/{VERSION}'

    def test_deb_installs_before_open_test(self):
        deb = 'onlyoffice-desktopeditors_10.0.5-63_amd64.deb'
        lines = _old_script('community', package_file=deb)
        assert f'sudo -n dpkg -i /home/USER/scripts/{deb} || ' in '\n'.join(lines)
        assert lines[-3] == f') 2>&1 | tee /home/USER/scripts/{self.REPORT}/install.log'
        assert lines[-2] == '[ "${PIPESTATUS[0]}" -eq 0 ] || exit 1'
        assert lines[-1] == f'invoke open-test -d -v {VERSION} --package community'

    def test_rpm_installs_before_open_test(self):
        rpm = 'onlyoffice-desktopeditors-enterprise-10.0.5-63.el7.x86_64.rpm'
        lines = _old_script('enterprise', os_name='fedora', package_file=rpm)
        assert f'sudo -n rpm -Uvh --replacepkgs /home/USER/scripts/{rpm} || ' in '\n'.join(lines)
        assert lines[-2] == '[ "${PIPESTATUS[0]}" -eq 0 ] || exit 1'
        assert lines[-1] == f'invoke open-test -d -v {VERSION} --package enterprise'

    def test_windows_installs_before_open_test(self):
        exe = 'ONLYOFFICE-DesktopEditors-10.0.5.63-x64.exe'
        lines = _old_script('community', os_name='windows 10', package_file=exe)
        script = '\n'.join(lines)
        assert f"Start-Process -FilePath 'C:/Users/USER/scripts/{exe}'" in script
        assert f"/LOG={('C:/Users/USER/scripts/' + self.REPORT).replace('/', chr(92))}{chr(92)}setup.log'" in script
        assert f"StreamWriter('C:/Users/USER/scripts/{self.REPORT}/install.log'" in script
        assert lines[-2] == 'if (-not $installed) { exit 1 }'
        assert lines[-1] == f'invoke open-test -d -v {VERSION} --package community'

    def test_vista_chains_the_setup(self):
        exe = 'ONLYOFFICE-DesktopEditors-XP-10.0.5.63-x64.exe'
        (script,) = _old_script('community', os_name='windows vista', package_file=exe)
        assert script.endswith(
            f'install_requirements.py && "C:\\Users\\USER\\scripts\\{exe}" /VERYSILENT /SUPPRESSMSGBOXES /NORESTART '
            f'&& invoke open-test -d -v {VERSION} --package community'
        )

    def test_appimage_is_made_executable_and_passed(self):
        appimage = '/home/USER/scripts/ONLYOFFICE_DesktopEditors-10.0.5-63-x86_64.AppImage'
        lines = _old_script('appimage', package_file=appimage.rsplit('/', 1)[1])
        assert lines[-2] == f'chmod +x {appimage}'
        assert lines[-1] == f'invoke open-test -d -v {VERSION} --package appimage --package-path {appimage}'

    @pytest.mark.parametrize('package, update_from, command', [
        ('snap', None, f'invoke open-test -d -v {VERSION} --package snap --install'),
        ('flatpak', None, f'invoke open-test -d -v {VERSION} --package flatpak --install'),
        ('community', '10.0.4.10', f'invoke open-test -d -v {VERSION} -u 10.0.4.10 --package community --install'),
        ('enterprise', '10.0.4.10', f'invoke open-test -d -v {VERSION} -u 10.0.4.10 --package enterprise --install'),
    ])
    def test_open_test_installs(self, package, update_from, command):
        lines = _old_script(package, update_from=update_from)
        assert lines[-2].endswith('install_requirements.py')
        assert lines[-1] == command


@pytest.mark.skipif(not GIT_BASH, reason='needs bash')
class TestOldInstallGate:
    DEB = 'onlyoffice-desktopeditors_10.0.5-63_amd64.deb'

    def _run(self, tmp_path, **env) -> tuple[str, str]:
        app_dir = tmp_path / 'app'
        app_dir.mkdir()
        (app_dir / 'DesktopEditors').write_text('#!/bin/sh\n', encoding='utf-8')
        (app_dir / 'DesktopEditors').chmod(0o755)
        data = DesktopTestData(version=VERSION, config_path=_config(tmp_path, app_dir.as_posix()))
        paths = DesktopPaths(os_info={'type': 'linux', 'name': 'ubuntu'}, remote_user_name='USER')
        paths.remote.report_dir = paths.remote.script_dir = tmp_path.as_posix()
        commands = OldRunScript(test_data=data, paths=paths, package_file=self.DEB).get_install_package_commands()
        stubs = STUBS.split('\n', 1)[1]  # the old script has no set -e: its own check stops it
        body = stubs + '\n'.join(commands) + '\necho open-test runs\n'
        result = subprocess.run([BASH, '-c', body], capture_output=True, text=True, env={**os.environ, **env})
        log = tmp_path / data.title / VERSION / OldRunScript.install_log_name
        return result.stdout, log.read_text(encoding='utf-8')

    def test_installed_package_runs_open_test(self, tmp_path):
        out, log = self._run(tmp_path, PKG_VERSION='10.0.5-63')
        assert 'open-test runs' in out and 'installed: onlyoffice-desktopeditors 10.0.5-63' in log

    def test_failed_install_skips_open_test(self, tmp_path):
        out, log = self._run(tmp_path, PKG_VERSION='', INSTALL_CODE='1')
        assert 'open-test runs' not in out
        assert log.strip().splitlines()[-1] == f'|ERROR| dpkg failed to install {self.DEB}'


def _rows(report_path: str) -> list[dict]:
    with open(report_path, encoding='utf-8') as file:
        return list(csv.DictReader(file, delimiter='\t'))


def _old_tools(tmp_path, monkeypatch, package='community', os_name='ubuntu') -> DesktopTestTools:
    monkeypatch.setattr(desktop_test_tools_base, 'VboxMachine',
                        lambda name: SimpleNamespace(name=name, os_name=os_name, os_type='linux'))
    monkeypatch.setattr(DesktopPackages, 'packages_dir', str(tmp_path / 'packages'))
    data = DesktopTestData(version=VERSION, config_path=CONFIG, package=package)
    data.report_dir = str(tmp_path / 'reports')
    return DesktopTestTools(vm_name='Ubuntu24', test_data=data)


class TestOldPackageStatuses:
    def test_package_not_on_host_is_cant_get_package(self, tmp_path, monkeypatch):
        tools = _old_tools(tmp_path, monkeypatch)
        assert not tools.check_package_downloaded()
        assert _rows(tools.report.path)[-1]['Exit_code'] == 'CANT_GET_PACKAGE'

    @pytest.mark.parametrize('package', ['community', 'appimage'])
    def test_os_with_no_package_is_package_not_exists(self, tmp_path, monkeypatch, package):
        tools = _old_tools(tmp_path, monkeypatch, package=package, os_name='debian 12 bookworm arm64')
        assert not tools.check_package_downloaded()
        assert _rows(tools.report.path)[-1]['Exit_code'] == 'PACKAGE_NOT_EXISTS'

    def test_package_on_host(self, tmp_path, monkeypatch):
        tools = _old_tools(tmp_path, monkeypatch, package='appimage')
        path = Path(tools.packages.local_path(tools.package_url))
        assert path.name == 'ONLYOFFICE_DesktopEditors-10.0.5-63-x86_64.AppImage'
        path.parent.mkdir(parents=True)
        path.write_bytes(b'appimage')
        assert tools.check_package_downloaded()

    def test_vm_does_not_start_without_its_package(self, tmp_path, monkeypatch):
        tools = _old_tools(tmp_path, monkeypatch)
        test = DesktopTest('Ubuntu24', tools.data)
        monkeypatch.setattr(test.test_tools, 'check_package_exists', lambda: True)
        monkeypatch.setattr(test.test_tools, 'run_test', lambda headless: pytest.fail('the VM started'))
        test.run()
        assert _rows(test.test_tools.report.path)[-1]['Exit_code'] == 'CANT_GET_PACKAGE'

    def _run_test(self, tools, monkeypatch, install_log=None) -> None:
        def download_report(path_from, path_to):
            Path(path_to).mkdir(parents=True, exist_ok=True)
            if install_log:
                Path(path_to, OldRunScript.install_log_name).write_text(install_log, encoding='utf-8')

        tools.test_tools = SimpleNamespace(
            run_vm=lambda headless: None,
            run_test_on_vm=lambda upload_files, create_test_dir: None,
            download_report=download_report,
        )
        for name in ('initialize_libs', 'get_upload_files', 'get_test_dirs', '_get_remote_report_path'):
            monkeypatch.setattr(tools, name, lambda: [])
        tools.run_test(headless=True)

    def test_failed_install_is_not_installed(self, tmp_path, monkeypatch):
        tools = _old_tools(tmp_path, monkeypatch)
        self._run_test(tools, monkeypatch, '|INFO| package: x.deb\n|ERROR| dpkg failed to install x.deb\n')
        assert _rows(tools.report.path)[-1]['Exit_code'] == 'NOT_INSTALLED'

    def test_no_report_without_install_error_is_retried(self, tmp_path, monkeypatch):
        tools = _old_tools(tmp_path, monkeypatch)
        with pytest.raises(VirtualMachinException, match='produced no report'):
            self._run_test(tools, monkeypatch, '|INFO| installed: onlyoffice-desktopeditors 10.0.5-63\n')


class TestOldHostDownload:
    """
    desktop-test --old: --name is checked, then the host downloads the packages of the registered VMs once, before
    any VM starts. The config hosts are checked only by a serial run, after the download.
    """

    def _run(self, monkeypatch, package, update_from_version=None, names=('Ubuntu24', 'Windows10'), fail=(),
             num_processes=1, calls=None) -> list:
        calls = [] if calls is None else calls
        monkeypatch.chdir(REPO)

        def check_vm_names(vm_names):
            for name in vm_names:
                if name not in ('Ubuntu24', 'Windows10', 'Fedora43'):
                    raise VboxException(f"The Virtual Machine {name} not exists")
            return vm_names

        def run(vm, headless):
            calls.append(('run', vm))
            if vm in fail:
                raise VirtualMachinException(f"{vm} failed")

        for module in (desktop_test_data_base, desktop_test_base):
            monkeypatch.setattr(module, 'Vbox', lambda: SimpleNamespace(
                get_vm_names=lambda: ['Ubuntu24', 'Windows10', 'Fedora43'], check_vm_names=check_vm_names))
        monkeypatch.setattr(desktop_test_base.multiprocess, 'run', lambda test_class, data, *args: calls.append(
            ('parallel', list(data.vm_names))))
        monkeypatch.setattr(desktop_run, 'DesktopTest', lambda vm, data: SimpleNamespace(
            run=lambda headless: run(vm, headless)))
        monkeypatch.setattr(desktop_run, 'DesktopReport', lambda report_path: SimpleNamespace(
            get_full=lambda version: None, print_summary=lambda vm_names: calls.append(('summary', vm_names))))
        monkeypatch.setattr(DesktopPackages, 'download', lambda self, vm_names: calls.append(
            ('download', type(self).__name__, sorted(vm_names))))
        desktop_run.run_old_desktop_tests(
            version=VERSION, names=names and list(names), num_processes=num_processes, telegram=False,
            headless=True, package=package, detailed_telegram=False, connect_portal=False, only_portal=False,
            update_from_version=update_from_version, custom_config=False, retest=False, open_retries=None,
        )
        return calls

    @pytest.mark.parametrize('package, packages', [('community', 'DesktopPackages'), ('appimage', 'AppImagePackages')])
    def test_download_before_the_vms(self, monkeypatch, package, packages):
        assert self._run(monkeypatch, package) == [
            ('download', packages, ['Ubuntu24', 'Windows10']),
            ('run', 'Ubuntu24'), ('run', 'Windows10'), ('summary', ['Ubuntu24', 'Windows10']),
        ]

    @pytest.mark.parametrize('package, update_from_version', [('snap', None), ('flatpak', None), ('community', '10.0.4.10')])
    def test_no_download_when_open_test_installs(self, monkeypatch, package, update_from_version):
        assert [call[0] for call in self._run(monkeypatch, package, update_from_version)] == ['run', 'run', 'summary']

    @pytest.mark.parametrize('num_processes', [1, 2])
    def test_unknown_name_stops_before_the_download(self, monkeypatch, num_processes):
        calls = []
        with pytest.raises(VboxException, match='Unregistered'):
            self._run(monkeypatch, 'community', names=('Ubuntu24', 'Unregistered'), num_processes=num_processes,
                      calls=calls)
        assert calls == []

    def test_parallel_run_leaves_an_unknown_config_host_to_its_process(self, monkeypatch):
        # the scheduler's run (--processes 5, no --name): the other VMs run
        hosts = ['Ubuntu24', 'Windows10', 'Unregistered']
        monkeypatch.setattr(desktop_test_data_base.DesktopTestDataBase, 'get_vm_names', lambda self: hosts)
        assert self._run(monkeypatch, 'community', names=None, num_processes=2) == [
            ('download', 'DesktopPackages', ['Ubuntu24', 'Windows10']), ('parallel', hosts), ('summary', hosts)]

    def test_serial_run_stops_at_an_unknown_config_host(self, monkeypatch):
        calls = []
        monkeypatch.setattr(desktop_test_data_base.DesktopTestDataBase, 'get_vm_names',
                            lambda self: ['Ubuntu24', 'Unregistered'])
        with pytest.raises(VboxException, match='Unregistered'):
            self._run(monkeypatch, 'community', names=None, calls=calls)
        assert calls == [('download', 'DesktopPackages', ['Ubuntu24'])]

    def test_failing_vm_does_not_stop_the_others(self, monkeypatch):
        assert self._run(monkeypatch, 'snap', fail=('Ubuntu24',)) == [
            ('run', 'Ubuntu24'), ('run', 'Windows10'), ('summary', ['Ubuntu24', 'Windows10'])]


class TestPrintSummary:
    """Both suites: 'All tests passed!' only with no VM with errors and no VM missing in the report."""

    @pytest.mark.parametrize('errors, missing, lines', [
        ([], [], ['All tests passed!']),
        ([], ['Fedora43'], ["The following VMs are missing in the report: ['Fedora43']"]),
        (['Ubuntu24'], [], ["Tests for the following VMs have errors: ['Ubuntu24']"]),
        (['Ubuntu24'], ['Fedora43'], ["The following VMs are missing in the report: ['Fedora43']",
                                      "Tests for the following VMs have errors: ['Ubuntu24']"]),
    ])
    def test_summary(self, tmp_path, monkeypatch, capsys, errors, missing, lines):
        for report_class in (DesktopReport, PuppeteerReport):
            report = report_class(str(tmp_path / 'report.csv'))
            monkeypatch.setattr(report, 'get_error_vm_list', lambda: errors)
            monkeypatch.setattr(report, 'get_missing_vm_names', lambda names: missing)
            report.print_summary(['Ubuntu24', 'Fedora43'])
            out = [line.removeprefix('|ERROR| ').strip() for line in capsys.readouterr().out.splitlines()]
            assert out == lines


def _appimages() -> AppImagePackages:
    return AppImagePackages(DesktopTestData(version=VERSION, config_path=CONFIG, package='appimage'))


class TestAppImage:
    @pytest.mark.parametrize('key, name', [
        ('debian', 'ONLYOFFICE_DesktopEditors-10.0.5-63-x86_64'),
        ('suse', 'ONLYOFFICE_DesktopEditors-10.0.5-63-x86_64'),
        ('debian-arm64', 'ONLYOFFICE_DesktopEditors-10.0.5-63-arm64'),
        ('win', None), (None, None),
    ])
    def test_artifact_name(self, key, name):
        assert _appimages().url(key) == name

    def test_newest_unexpired_artifact_of_the_name(self, monkeypatch):
        # the API filters by the exact name, newest first (seen on the API on 2026-12-21)
        artifacts = {
            'ONLYOFFICE_DesktopEditors-10.0.5-63-x86_64': [{'id': 3, 'expired': True}, {'id': 2, 'expired': False}],
            'ONLYOFFICE_DesktopEditors-10.0.5-63-arm64': [{'id': 1, 'expired': True}],
        }
        asked = []

        def get(self, path):
            asked.append(path)
            return {'artifacts': artifacts[path.split('name=')[1].split('&')[0]]}

        monkeypatch.setattr(AppImagePackages, '_get', get)
        packages = _appimages()
        assert packages.find_artifact(packages.url('debian'))['id'] == 2
        assert packages.find_artifact(packages.url('debian-arm64')) is None
        assert asked[0] == '/actions/artifacts?name=ONLYOFFICE_DesktopEditors-10.0.5-63-x86_64&per_page=100'

    def test_one_download_for_all_x86_64_vms(self, tmp_path, monkeypatch):
        monkeypatch.setattr(DesktopPackages, 'packages_dir', str(tmp_path))
        os_names = {'Ubuntu24': 'ubuntu', 'Fedora43': 'fedora', 'OpenSUSE15': 'opensuse', 'Windows10': 'windows 10'}
        monkeypatch.setattr(desktop_packages, 'VboxMachine', lambda name: SimpleNamespace(os_name=os_names[name]))
        downloaded = []
        monkeypatch.setattr(AppImagePackages, '_download', lambda self, url, path: downloaded.append(url))
        _appimages().download(os_names)
        assert downloaded == ['ONLYOFFICE_DesktopEditors-10.0.5-63-x86_64']

    def _artifact(self, tmp_path, monkeypatch, members: dict, size_change: int = 0) -> tuple[AppImagePackages, str]:
        archive = tmp_path / 'artifact.zip'
        with zipfile.ZipFile(archive, 'w') as zip_file:
            for name, data in members.items():
                zip_file.writestr(name, data)
        monkeypatch.setattr(DesktopPackages, 'packages_dir', str(tmp_path / 'packages'))
        monkeypatch.setattr(AppImagePackages, '_request', staticmethod(lambda url: url))
        monkeypatch.setattr(AppImagePackages, 'find_artifact', lambda self, name: {
            'archive_download_url': archive.as_uri(), 'size_in_bytes': archive.stat().st_size + size_change,
        })
        return _appimages(), 'ONLYOFFICE_DesktopEditors-10.0.5-63-x86_64'

    def test_download_unpacks_the_appimage_of_the_build_and_arch(self, tmp_path, monkeypatch):
        packages, name = self._artifact(tmp_path, monkeypatch, {
            'ONLYOFFICE_Desktop_Editors-10.0.5-630.glibc2.17-x86_64.AppImage': b'other build',
            'ONLYOFFICE_Desktop_Editors-10.0.5-63.glibc2.17-aarch64.AppImage': b'arm64',
            # a member name is never a host path: even one with .. is written to the path of the runner
            '../../ONLYOFFICE_Desktop_Editors-10.0.5-63.glibc2.17-x86_64.AppImage': b'x86_64',
        })
        path = Path(packages.local_path(name))
        packages._download(name, str(path))
        assert path.read_bytes() == b'x86_64'
        assert [p.name for p in path.parent.iterdir()] == [path.name]  # the zip is deleted
        assert sorted(p.name for p in tmp_path.iterdir()) == ['artifact.zip', 'packages']

    def test_short_artifact_leaves_no_appimage(self, tmp_path, monkeypatch):
        packages, name = self._artifact(tmp_path, monkeypatch, {
            'ONLYOFFICE_Desktop_Editors-10.0.5-63.glibc2.17-x86_64.AppImage': b'x86_64',
        }, size_change=1)
        path = Path(packages.local_path(name))
        with pytest.raises(OSError, match='bytes of ONLYOFFICE_DesktopEditors-10.0.5-63-x86_64'):
            packages._download(name, str(path))
        assert list(path.parent.iterdir()) == []

    def test_token_is_not_sent_to_the_redirect(self, tmp_path, monkeypatch):
        token = tmp_path / 'token'
        token.write_text('secret\n', encoding='utf-8')
        monkeypatch.setattr(LocalPaths, 'github_token', str(token))
        request = AppImagePackages._request(f'{AppImagePackages.repo_api}/actions/artifacts/1/zip')
        assert request.get_header('Authorization') == 'Bearer secret'
        redirect = HTTPRedirectHandler().redirect_request(request, None, 302, 'Found', {}, 'https://storage.example/a.zip')
        assert redirect.get_header('Authorization') is None
