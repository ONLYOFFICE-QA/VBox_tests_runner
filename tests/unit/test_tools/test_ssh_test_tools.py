import os
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from ssh_wrapper import SshException

from frameworks.test_tools import test_tools_linux
from frameworks.test_tools.exceptions import VirtualMachinePoweredOff
from frameworks.test_tools.ssh_connection import LinuxScriptDemon, SSHConnection

KNOWN_HOSTS = (
    b'10.0.0.1 ssh-ed25519 AAAA1\n'
    b'10.0.0.10 ssh-ed25519 AAAA10\n'
    b'10.0.0.1,vm ssh-rsa AAAA1\n'
    b'\n'
    b'# caf\xe9\r\n'
    b'github.com ssh-ed25519 AAAA'
)


def connection(states: list, log: str = '') -> SSHConnection:
    """A connection to a guest whose `systemctl is-active` gives these answers one after another."""
    def exec_command(command, **_):
        return SimpleNamespace(stdout=states.pop(0) if 'is-active' in command else log)

    return SSHConnection(ssh=MagicMock(exec_command=exec_command), sftp=MagicMock())


@pytest.mark.parametrize('status_bar', [False, True])
def test_script_log_is_printed_as_is(capsys, monkeypatch, status_bar):
    updates = []
    monkeypatch.setattr('rich.status.Status.update', lambda _, text: updates.append(str(text)))
    log = r'mount [/dev/sda1] [bold]ok file.js:100:5 \[0-9] C:\dir' + '\\'
    connection(['active', 'inactive'], log).wait_execute_service(status_bar=status_bar, interval=0)
    assert log in capsys.readouterr().out
    assert [log in update for update in updates] == [True] * status_bar


def test_wait_goes_on_when_systemctl_gives_no_answer():
    pause = [''] * (SSHConnection.max_unanswered - 1)
    states = ['active', *pause, 'active', *pause, 'inactive']
    connection(states).wait_execute_service(interval=0)
    assert not states


def test_wait_without_an_answer_ends_with_the_vm():
    with pytest.raises(VirtualMachinePoweredOff):
        connection(['']).wait_execute_service(interval=0, vm_is_running=lambda: False)


def test_wait_ends_when_systemctl_never_answers():
    with pytest.raises(SshException):
        connection([''] * SSHConnection.max_unanswered).wait_execute_service(interval=0, vm_is_running=lambda: True)


def clean_known_hosts(path, ip: str) -> None:
    tools = SimpleNamespace(paths=SimpleNamespace(local=SimpleNamespace(known_hosts=str(path))))
    test_tools_linux.TestToolsLinux._clean_known_hosts(tools, ip)


def test_only_the_keys_of_the_ip_are_removed(tmp_path):
    known_hosts = tmp_path / 'known_hosts'
    known_hosts.write_bytes(KNOWN_HOSTS)
    clean_known_hosts(known_hosts, '10.0.0.1')
    assert known_hosts.read_bytes() == (
        b'10.0.0.10 ssh-ed25519 AAAA10\n\n# caf\xe9\r\ngithub.com ssh-ed25519 AAAA'
    )
    assert os.listdir(tmp_path) == ['known_hosts']


def test_known_hosts_without_the_ip_is_not_rewritten(tmp_path):
    known_hosts = tmp_path / 'known_hosts'
    known_hosts.write_bytes(KNOWN_HOSTS)
    os.utime(known_hosts, (0, 0))
    clean_known_hosts(known_hosts, '10.0.0.2')
    assert known_hosts.stat().st_mtime == 0


def test_missing_known_hosts(tmp_path):
    clean_known_hosts(tmp_path / '.ssh' / 'known_hosts', '10.0.0.1')
    assert os.listdir(tmp_path) == []


@pytest.mark.skipif(os.name == 'nt', reason='links and file modes of a POSIX system')
def test_known_hosts_link_and_mode_are_kept(tmp_path):
    known_hosts, link = tmp_path / 'dotfiles', tmp_path / 'known_hosts'
    known_hosts.write_bytes(KNOWN_HOSTS)
    known_hosts.chmod(0o600)
    link.symlink_to(known_hosts)
    clean_known_hosts(link, '10.0.0.1')
    assert link.is_symlink()
    assert known_hosts.read_bytes() != KNOWN_HOSTS
    assert known_hosts.stat().st_mode & 0o777 == 0o600


def test_known_hosts_is_replaced_when_its_reader_has_closed_it(tmp_path, monkeypatch):
    known_hosts = tmp_path / 'known_hosts'
    known_hosts.write_bytes(KNOWN_HOSTS)
    replace, errors = os.replace, [PermissionError, PermissionError]

    def busy(*args):
        if errors:
            raise errors.pop()
        replace(*args)

    monkeypatch.setattr('os.replace', busy)
    clean_known_hosts(known_hosts, '10.0.0.1')
    assert b'10.0.0.1 ' not in known_hosts.read_bytes()


def test_known_hosts_is_never_cut(tmp_path, monkeypatch):
    """A parallel process that reads the file at any moment must see all of it."""
    known_hosts = tmp_path / 'known_hosts'
    known_hosts.write_bytes(KNOWN_HOSTS)
    monkeypatch.setattr('os.replace', MagicMock(side_effect=PermissionError))
    with pytest.raises(PermissionError):
        clean_known_hosts(known_hosts, '10.0.0.1')
    assert known_hosts.read_bytes() == KNOWN_HOSTS
    assert os.listdir(tmp_path) == ['known_hosts']


def test_service_file_on_a_host_with_systemd(tmp_path, monkeypatch):
    services_dir = tmp_path / 'system'
    services_dir.mkdir()
    monkeypatch.setattr(LinuxScriptDemon, 'services_dir', str(services_dir))
    monkeypatch.setattr('tempfile.tempdir', str(tmp_path))
    paths = [LinuxScriptDemon(f'/home/{user}/script.sh', user).create() for user in ('one', 'two')]
    # VMs run in parallel: the file of one must not be replaced by another before it is uploaded
    assert ['User=one' in open(paths[0]).read(), 'User=two' in open(paths[1]).read()] == [True, True]
    assert os.listdir(services_dir) == []
