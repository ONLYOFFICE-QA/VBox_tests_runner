# -*- coding: utf-8 -*-
from pathlib import Path
from subprocess import CompletedProcess
from types import SimpleNamespace

import pytest

from frameworks.test_tools.vbox_utils import vbox_utils_vista, vbox_utils_windows
from frameworks.test_tools.vbox_utils.schtasks_command import SchtasksCommand


class GuestFiles:
    """FileUtils of a guest whose task is running at the first question about it and is ready at the second."""
    log: bytes | None = None

    def __init__(self, vm_id, username, password):
        self.vm = vm_id
        self.statuses = ['Running', 'Ready']

    def run_cmd(self, command, **_) -> CompletedProcess:
        stdout = f"Status:   {self.statuses.pop(0)}\n" if '/query' in command else ''
        return CompletedProcess(command, 0, stdout, '')

    def copy_from(self, _, local_path) -> CompletedProcess:
        if self.log is None:
            return CompletedProcess('', 1, '', 'No such file')
        Path(local_path).write_bytes(self.log)
        return CompletedProcess('', 0, '', '')


@pytest.fixture
def vista(monkeypatch, tmp_path) -> vbox_utils_vista.VboxUtilsVista:
    monkeypatch.setattr(vbox_utils_windows, 'FileUtils', GuestFiles)
    monkeypatch.setattr(vbox_utils_vista, 'gettempdir', lambda: str(tmp_path))
    monkeypatch.setattr(vbox_utils_vista.time, 'sleep', lambda _: None)
    return vbox_utils_vista.VboxUtilsVista(
        vm=SimpleNamespace(name='WindowsVista', network=SimpleNamespace(get_ip=lambda: 'ip')),
        user_name='user',
        password='',
        paths=SimpleNamespace(remote=SimpleNamespace(run_script_name='script.bat', script_path='C:/Users/user/script.bat')),
    )


def test_the_redirection_belongs_to_the_task_and_not_to_schtasks():
    command = SchtasksCommand('RunScript').create(r'C:/script.bat >> C:\log.txt 2>&1')
    assert r'/tr "cmd.exe /c \"C:/script.bat ^>^> C:\log.txt 2^>^&1\""' in command


@pytest.mark.parametrize('status_bar', [True, False])
def test_the_log_is_shown_as_the_guest_wrote_it(vista, monkeypatch, capsys, status_bar):
    # pip prints brackets, cmd writes in the OEM code page: rich took the first for its tags, UTF-8 failed on the second
    monkeypatch.setattr(GuestFiles, 'log', '[notice] a [/] b\r\nпривет\r\nthe end\r\n'.encode('cp866'))
    vista.run_script_on_vm(status_bar=status_bar)
    out = capsys.readouterr().out
    assert '[notice] a [/] b' in out
    assert 'the end' in out


def test_a_task_that_left_no_log_is_not_an_error_of_the_runner(vista):
    vista.run_script_on_vm(status_bar=True)
