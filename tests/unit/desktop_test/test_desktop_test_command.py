from pathlib import Path

import pytest
from invoke import Exit

import tasks
from frameworks.test_scheduler.config import SchedulerConfig
from tests import DesktopTestData, PuppeteerTestData, check_desktop_test_flags

REPO = Path(__file__).resolve().parents[3]
CONFIG = str(REPO / 'desktop_tests_config.json')


def _check(old=False, package=None, **flags):
    puppeteer = {name: flags.get(name) for name in ('suite', 'test_path', 'only_report')}
    old_flags = {name: flags.get(name) for name in (
        'detailed_telegram', 'connect_portal', 'only_portal', 'update_from_version', 'custom_config', 'retest',
        'open_retries')}
    check_desktop_test_flags(old=old, package=package, puppeteer_flags=puppeteer, old_flags=old_flags)


class TestDesktopTestFlags:
    def test_short_flags_match_the_readme(self):
        """The README table and the scheduler rely on these letters; invoke assigns them by parameter order."""
        names = {arg.name: sorted(n for n in arg.names if len(n) == 1 and n.isalpha())
                 for arg in tasks.desktop_test.get_arguments()}
        assert {name: short for name, short in names.items() if short} == {
            'version': ['v'], 'name': ['n'], 'processes': ['p'], 'telegram': ['t'], 'headless': ['h'],
            'package': ['a'], 'suite': ['s'], 'test_path': ['e'], 'only_report': ['o'], 'old': ['l'],
            'detailed_telegram': ['d'], 'connect_portal': ['c'], 'only_portal': ['y'], 'update_from_version': ['u'],
            'custom_config': ['m'], 'retest': ['r'],
        }  # open_retries is left with no letter: long flag only

    def test_desktop_pp_test_is_an_alias(self):
        assert 'desktop-pp-test' in tasks.desktop_test.aliases

    def test_old_flag_without_old_stops(self):
        with pytest.raises(Exit, match='--detailed-telegram, --connect-portal: not for the puppeteer tests'):
            _check(detailed_telegram=True, connect_portal=True)

    def test_puppeteer_flag_with_old_stops(self):
        with pytest.raises(Exit, match='--test-path: not for the --old tests'):
            _check(old=True, test_path='tests/web/desktop')

    @pytest.mark.parametrize('package', ['community', 'enterprise', 'snap', 'appimage', 'flatpak'])
    def test_old_packages(self, package):
        _check(old=True, package=package, detailed_telegram=True, open_retries=1)

    @pytest.mark.parametrize('package', [None, 'community', 'enterprise', 'snap', 'appimage', 'flatpak'])
    def test_puppeteer_packages(self, package):
        _check(package=package, test_path='tests/web/desktop')

    @pytest.mark.parametrize('old, kind', [(True, '--old'), (False, 'puppeteer')])
    def test_unknown_package_stops(self, old, kind):
        with pytest.raises(Exit, match=f'--package deb: the {kind} tests take community, enterprise, snap'):
            _check(old=old, package='deb')

    @pytest.mark.parametrize('package', ['snap', 'appimage', 'flatpak'])
    def test_update_only_of_community_and_enterprise(self, package):
        with pytest.raises(Exit, match=f'--update-from-version: not with --package {package}'):
            _check(old=True, package=package, update_from_version='10.0.4.10')

    @pytest.mark.parametrize('package', [None, 'community', 'enterprise'])
    def test_update_of_community_and_enterprise(self, package):
        _check(old=True, package=package, update_from_version='10.0.4.10')

    def test_old_package_options(self):
        data = DesktopTestData(version='10.0.5.63', config_path=CONFIG, package='enterprise')
        assert data.package_category == 'desktop_enterprise'
        assert data.report_dir.endswith('10.0.5.63_enterprise')


class TestOneConfig:
    def test_both_kinds_read_desktop_tests_config(self):
        old = DesktopTestData(version='10.0.5.63', config_path=CONFIG)
        puppeteer = PuppeteerTestData(version='10.0.5.63', config_path=CONFIG)
        assert old.desktop_testing_url.endswith('desktop_editor_testing.git')
        assert puppeteer.dep_test_repo.endswith('Dep.Tests.git')
        assert puppeteer.suite == 'hourly'
        assert old.vm_names == puppeteer.vm_names and puppeteer.vm_names

    def test_scheduler_commands_use_desktop_test(self):
        commands = SchedulerConfig._load_config(str(REPO / 'scheduler_config.json')).commands
        assert commands.desktop_run_cmd.startswith('uv run inv desktop-test --old ')
        assert commands.desktop_pp_run_cmd.startswith('uv run inv desktop-test ')
        assert '--old' not in commands.desktop_pp_run_cmd
