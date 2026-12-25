from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
from host_tools import File
from vboxwrapper import VirtualMachinException

from frameworks.test_data import PortalData
from tests.builder_tests.builder_report import BuilderReport
from tests.builder_tests import builder_tests
from tests.builder_tests.builder_tests import BuilderTests

VERSION = '10.0.5.1'


def write_report(path: Path, test_name: str) -> None:
    BuilderReport(str(path)).write(version=VERSION, vm_name='Debian12', exit_code=0, test_name=test_name)


@pytest.fixture
def builder(tmp_path, monkeypatch) -> BuilderTests:
    """Builder tests on a VM that already has the report of an earlier run of this version."""
    vm_dir = tmp_path / VERSION / 'Debian12'
    write_report(vm_dir / 'earlier.csv', 'earlier.js')
    write_report(vm_dir / f'builder_report_v{VERSION}.csv', 'earlier.js')

    for name, result in dict(
            check_package_exists=True, is_host_tests=False, _initialize_libs=None, get_upload_files=[], get_test_dirs=[]
    ).items():
        monkeypatch.setattr(BuilderTests, name, MagicMock(return_value=result))
    builder = BuilderTests.__new__(BuilderTests)
    builder.data = SimpleNamespace(version=VERSION)
    builder.vm = SimpleNamespace(name='Debian12')
    builder.portal_data = PortalData()
    builder.paths = MagicMock()
    builder.test_tools = MagicMock()
    builder.report = BuilderReport(str(vm_dir / f'builder_report_v{VERSION}.csv'))
    return builder


def full_report(tmp_path) -> list[dict]:
    report = BuilderReport(str(tmp_path / VERSION / f'{VERSION}_full_report.csv'))
    report.get_full()
    return report.base_report.read(report.path)[['Test_name', 'Stdout']].fillna('').to_dict('records')


def test_report_of_an_earlier_run_is_not_a_result(builder, tmp_path):
    builder.test_tools.download_report.return_value = False
    with pytest.raises(VirtualMachinException):
        builder.run(max_attempts=2, interval=0)
    assert builder.test_tools.run_test_on_vm.call_count == 2
    assert full_report(tmp_path) == [{'Test_name': 'Not_tested', 'Stdout': PortalData().test_status.failed_create_vm}]


def test_full_report_has_only_the_downloaded_results(builder, tmp_path):
    builder.test_tools.download_report.side_effect = lambda path_from, path_to: write_report(
        Path(path_to) / 'new.csv', 'new.js'
    )
    builder.run(max_attempts=1, interval=0)
    assert Path(builder.report.path).name == 'new.csv'
    assert full_report(tmp_path) == [{'Test_name': 'new.js', 'Stdout': ''}]


def test_earlier_report_that_cannot_be_deleted(builder, monkeypatch):
    monkeypatch.setattr(builder_tests, 'Dir', MagicMock())
    with pytest.raises(PermissionError):
        builder.run(max_attempts=1, interval=0)
    builder.test_tools.run_vm.assert_not_called()


def test_missing_package_is_reported_once(builder, tmp_path, monkeypatch):
    monkeypatch.setattr(BuilderTests, 'package_name', 'builder')
    for _ in range(2):
        builder.handle_package_not_exists()
    status = PortalData().test_status.not_exists_package
    assert full_report(tmp_path) == [{'Test_name': 'Not_tested', 'Stdout': status}]


@pytest.fixture
def host_builder(builder, tmp_path, monkeypatch) -> BuilderTests:
    remote = tmp_path / 'host'
    paths = SimpleNamespace(remote=MagicMock(builder_report_dir=str(remote / 'reports')), local=MagicMock())
    paths.remote.dep_test_archive = str(remote / 'dep_test.zip')
    monkeypatch.setattr(BuilderTests, 'is_host_tests', lambda _: True)
    monkeypatch.setattr(builder_tests, 'BuilderPaths', lambda **_: paths)
    monkeypatch.setattr(builder_tests, 'RunScript', MagicMock())
    monkeypatch.setattr(builder_tests, 'Shell', MagicMock())
    monkeypatch.setattr(File, 'delete', MagicMock())
    copy = File.copy
    monkeypatch.setattr(File, 'copy', lambda source, *args, **kwargs: copy(source, *args, **kwargs) if isinstance(
        source, str) else None)
    builder.host = MagicMock()
    return builder


def test_host_run_replaces_the_earlier_report(host_builder, tmp_path):
    write_report(tmp_path / 'host' / 'reports' / 'new.csv', 'new.js')
    for _ in range(2):
        host_builder.run(max_attempts=1, interval=0)
    assert full_report(tmp_path) == [{'Test_name': 'new.js', 'Stdout': ''}]


def test_host_run_without_a_report_is_a_failure(host_builder, tmp_path):
    with pytest.raises(VirtualMachinException):
        host_builder.run(max_attempts=1, interval=0)
    assert full_report(tmp_path) == [{'Test_name': 'Not_tested', 'Stdout': PortalData().test_status.failed_create_vm}]
