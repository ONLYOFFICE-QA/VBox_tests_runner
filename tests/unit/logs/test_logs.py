from datetime import datetime, timedelta
from pathlib import Path

import pytest
import rich
from telegram import Telegram
from vboxwrapper.VirtualMachine import virtualmachine

from frameworks import logs
from frameworks.console import MyConsole
from tests.multiprocessing import run_test


@pytest.fixture
def logs_dir(tmp_path, monkeypatch) -> Path:
    monkeypatch.setattr(logs.LocalPaths, 'logs_dir', str(tmp_path / 'logs'))
    return tmp_path / 'logs'


def make_log(logs_dir: Path, name: str, age: timedelta, suffix: str = '') -> Path:
    logs_dir.mkdir(exist_ok=True)
    path = logs_dir / f"{name}_{datetime.now() - age:%Y%m%d_%H%M%S}{suffix}.log"
    path.touch()
    return path


def read_log(logs_dir: Path) -> str:
    path, = logs_dir.glob('*.log')
    return path.read_text(encoding='utf-8')


class TestOldLogs:

    def test_only_the_last_logs_of_each_kind_are_kept(self, logs_dir):
        kinds = [('DesktopTest_Windows10', ''), ('DesktopTest_Windows10_x32', ''), ('Windows10', '_guest'), ('Windows10', '_output')]
        made = {kind: [make_log(logs_dir, kind[0], timedelta(hours=hour), kind[1]) for hour in range(15)] for kind in kinds}

        logs.new_log_path('Windows8.1')

        # with the new log of the same kind there will be KEEP_LOGS of them
        kept = logs.KEEP_LOGS - 1
        for paths in made.values():
            assert [path.exists() for path in paths] == [True] * kept + [False] * (15 - kept)

    def test_logs_older_than_the_period_are_deleted(self, logs_dir):
        fresh = make_log(logs_dir, 'Windows8.1', timedelta(days=logs.KEEP_DAYS - 1), '_guest')
        old = make_log(logs_dir, 'Fedora41', timedelta(days=logs.KEEP_DAYS + 1), '_guest')
        other = [logs_dir / 'notes.log', logs_dir / 'report_20200101_000000.csv']
        for path in other:
            path.touch()

        logs.new_log_path('Windows10')

        assert fresh.exists() and not old.exists()
        assert all(path.exists() for path in other)

    def test_log_in_use_is_left(self, logs_dir, monkeypatch):
        make_log(logs_dir, 'Windows10', timedelta(days=100))

        def unlink(path: Path) -> None:
            raise PermissionError(f'{path} is used by another process')
        monkeypatch.setattr(Path, 'unlink', unlink)

        assert logs.new_log_path('Windows10').startswith(str(logs_dir / 'Windows10_'))


class TestRunLog:

    def test_failed_telegram_send_is_in_the_log(self, logs_dir, tmp_path):
        with logs.run_log('ConversionTests_KUbuntu'):
            Telegram(token='123456:AAfake-Token_1', chat_id='1', api_host='http://127.0.0.1:9',
                     max_request_attempts=1).send_document(str(tmp_path / 'no_such_file.log'))

        assert 'WARNING | File skipped:' in read_log(logs_dir)

    def test_everything_printed_is_in_the_log(self, logs_dir, capsys):
        with logs.run_log('DesktopTest_Windows10'):
            rich.print('[green]|INFO|Windows10| Upload file [cyan]script.ps1[/] ✅')
            MyConsole().console.print('[bold yellow]|WARNING|Windows10| Retrying')
            rich.print('[red]ERROR|Windows10| No such file')
            virtualmachine.print('[green]|INFO|Windows10| Starting VirtualMachine')
            rich.print(f"[blue]{'-' * 90}\n|INFO|Windows10| Service log:\n{'-' * 90}\nfirst line")
        rich.print('after the run')

        log = read_log(logs_dir)
        lines = [line.split(' | ', 1)[-1] for line in log.splitlines()]
        assert lines == [
            'INFO    | Windows10| Upload file script.ps1 ✅',
            'WARNING | Windows10| Retrying',
            'ERROR   | Windows10| No such file',
            'INFO    | Windows10| Starting VirtualMachine',
            'INFO    | Windows10| Service log:', '', 'first line',
        ]
        assert '|WARNING|Windows10| Retrying' in capsys.readouterr().out

    def test_handled_error_is_logged_with_its_traceback(self, logs_dir):
        with logs.run_log('run'):
            try:
                raise ValueError('the guest is not ready')
            except ValueError as error:
                rich.print('|INFO| Trying again')
                assert 'Traceback' not in read_log(logs_dir)
                rich.print(f'|WARNING| Attempt 1/5 failed: {error}')

        assert read_log(logs_dir).count('ValueError: the guest is not ready') == 1

    def test_failure_of_the_run_is_logged_and_raised(self, logs_dir):
        with pytest.raises(KeyError), logs.run_log('run'):
            raise KeyError('no such VM')
        rich.print('after the run')

        log = read_log(logs_dir)
        assert "KeyError: 'no such VM'" in log and 'after the run' not in log

    def test_each_vm_has_its_own_log(self, logs_dir):
        class SmokeTest:
            def __init__(self, vm_name, test_data):
                self.vm_name = vm_name

            def run(self, headless):
                virtualmachine.print(f'|INFO|{self.vm_name}| passed')

        for vm_name in ('Windows10', 'Ubuntu22'):
            run_test(SmokeTest, vm_name, None, True)

        for vm_name in ('Windows10', 'Ubuntu22'):
            path, = logs_dir.glob(f'SmokeTest_{vm_name}_*.log')
            assert path.read_text(encoding='utf-8').count('passed') == 1
            assert f'{vm_name}| passed' in path.read_text(encoding='utf-8')

    def test_telegram_token_is_not_in_the_log(self, logs_dir):
        with logs.run_log('run'):
            try:
                raise ConnectionError('Max retries exceeded with url: /bot123456:AAfake-Token_1/sendDocument')
            except ConnectionError:
                rich.print('|ERROR| Failed to send the report')

        log = read_log(logs_dir)
        assert 'AAfake' not in log and '/bot***/sendDocument' in log

    def test_full_disk_does_not_fail_the_run(self, logs_dir, monkeypatch):
        def close(handler) -> None:
            raise OSError(28, 'No space left on device')
        monkeypatch.setattr(logs.logging.FileHandler, 'close', close)

        with logs.run_log('run'):
            rich.print('|INFO| passed')

    def test_run_goes_on_without_a_log(self, logs_dir, capsys):
        logs_dir.write_text('a file instead of the folder')

        with logs.run_log('run'):
            rich.print('|INFO| The test is running')

        output = capsys.readouterr().out
        assert 'The log of the run is not written' in output and 'The test is running' in output
