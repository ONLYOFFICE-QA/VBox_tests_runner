import concurrent.futures
import shutil
from contextlib import contextmanager
from pathlib import Path
from subprocess import CompletedProcess
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest
from vboxwrapper import VirtualMachinException

from frameworks.vm_manager import vm_manager as vm_manager_module
from frameworks.vm_manager import vm_updater as vm_updater_module
from frameworks.vm_manager.vm_manager import VmManager
from frameworks.vm_manager.vm_updater import VmUpdater


def make_updater(tmp_path: Path, vm: MagicMock) -> VmUpdater:
    s3 = SimpleNamespace(config=SimpleNamespace(download_dir=str(tmp_path / 'downloads')),
                         get_file_metadata=lambda key: {})
    with patch.object(vm_updater_module, 'VirtualMachine', return_value=vm):
        updater = VmUpdater(vm.name, s3)
    updater.archive_path.parent.mkdir(parents=True, exist_ok=True)
    updater.archive_path.write_text('archive')
    return updater


def registered_vm(vm_dir: Path, default_dir: Path) -> MagicMock:
    """A powered off VM registered from vm_dir."""
    vm_dir.mkdir(parents=True, exist_ok=True)
    (vm_dir / f'{vm_dir.name}.vbox').write_text('old')
    vm = MagicMock()
    vm.name = vm_dir.name
    vm.power_status.return_value = False
    vm.info.config_path = str(vm_dir / f'{vm.name}.vbox')
    vm.info.default_vm_dir = str(default_dir)
    vm.get_group_name.return_value = vm_dir.parent.name
    return vm


class FakeVBoxManage:
    """The VBoxManage commands of the updater on a registry of VMs and disks: {uuid: (parent uuid, location)}."""

    def __init__(self, vms: list, disks: dict = None, disks_in_use: tuple = (), fails: str = None):
        self.vms = list(vms)
        self.fails = fails
        self.disks = dict(disks or {})
        self.disks_in_use = disks_in_use
        self.events = []

    def __call__(self, command: str) -> CompletedProcess:
        self.events.append(command)
        stdout, error = '', ''
        if self.fails and command.startswith(self.fails):
            error = f'{self.fails} failed'
        elif command == 'list vms':
            stdout = '\n'.join(f'"{name}" {{{name}-uuid}}' for name in self.vms)
        elif command == 'list hdds':
            stdout = '\n\n'.join(
                f'UUID:           {uuid}\nParent UUID:    {parent}\nState:          created\n'
                f'Type:           normal (base)\nLocation:       {location}\nStorage format: VDI'
                for uuid, (parent, location) in self.disks.items()
            )
        elif command.startswith('unregistervm'):
            self.vms.remove(command.split('"')[1])
        elif command.startswith('registervm'):
            self.vms.append(Path(command.split('"')[1]).stem)
        elif command.startswith('closemedium disk'):
            uuid = command.split()[-1]
            if uuid in self.disks_in_use or any(parent == uuid for parent, _ in self.disks.values()):
                error = f'Cannot close medium {uuid}'
            else:
                del self.disks[uuid]
        return CompletedProcess(command, 1 if error else 0, stdout=stdout, stderr=error)

    def changes(self) -> list:
        return [event.split()[0] for event in self.events if not event.startswith('list')]


class FakeFiles:
    """File.delete and File.unpacking on a real folder, recorded among the VBoxManage commands."""

    def __init__(self, vm: MagicMock, vboxmanage: FakeVBoxManage, fail_unpacking: bool = False):
        self.vm = vm
        self.vboxmanage = vboxmanage
        self.fail_unpacking = fail_unpacking

    def delete(self, path, stdout=False, stderr=False):
        self.vboxmanage.events.append(f'delete {path}')
        shutil.rmtree(path, ignore_errors=True)
        if self.vm.name not in self.vboxmanage.vms:
            # an unregistered VM has no path once the .vbox is gone
            self.vm.info.config_path = None

    def unpacking(self, _archive, target, stdout=False):
        self.vboxmanage.events.append(f'unpacking {target}')
        Path(target).mkdir(parents=True)
        (Path(target) / f'{self.vm.name}.vbox').write_text('new')
        if self.fail_unpacking:
            raise OSError('No space left on device')

    @contextmanager
    def patched(self):
        with (
            patch.object(VmUpdater, 'is_needs_update_on_host', return_value=True),
            patch.object(VmUpdater, '_vboxmanage', side_effect=self.vboxmanage),
            patch.object(vm_updater_module.File, 'delete', side_effect=self.delete),
            patch.object(vm_updater_module.File, 'unpacking', side_effect=self.unpacking),
            patch.object(vm_updater_module, 'VirtualMachine'),
        ):
            yield


class TestUnpack:
    def test_registered_vm_is_unregistered_before_its_files_are_replaced(self, tmp_path):
        """VirtualBox would save the old settings over the unpacked .vbox, e.g. on the move to the group folder."""
        vm_dir = tmp_path / 'vbox' / 'DesktopTests' / 'AlmaLinux9.6'
        vm = registered_vm(vm_dir, tmp_path / 'vbox')
        updater = make_updater(tmp_path, vm)
        vboxmanage = FakeVBoxManage(['AlmaLinux9.6'])

        with FakeFiles(vm, vboxmanage).patched():
            updater.unpack()

        # the folder of the registered VM, not default_vm_dir/<name>
        assert [event for event in vboxmanage.events if not event.startswith('list')] == [
            'unregistervm "AlmaLinux9.6"',
            f'delete {vm_dir}',
            f'unpacking {vm_dir}',
            f'registervm "{vm_dir / "AlmaLinux9.6.vbox"}"',
        ]
        vm.move_to.assert_not_called()

    def test_vm_is_registered_again_next_to_a_vm_with_a_similar_name(self, tmp_path):
        """vboxwrapper finds Windows10 in the name Windows10_x32 and would leave Windows10 unregistered."""
        vm = registered_vm(tmp_path / 'vbox' / 'DesktopTests' / 'Windows10', tmp_path / 'vbox')
        updater = make_updater(tmp_path, vm)
        vboxmanage = FakeVBoxManage(['Windows10_x32', 'Windows10'])

        with FakeFiles(vm, vboxmanage).patched():
            updater.unpack()

        assert sorted(vboxmanage.vms) == ['Windows10', 'Windows10_x32']
        assert vboxmanage.changes() == ['unregistervm', 'delete', 'unpacking', 'registervm']

    def test_failed_unpacking_leaves_no_partial_folder(self, tmp_path):
        """Nothing records the folder of an unregistered VM, the next run unpacks into the default folder."""
        vm_dir = tmp_path / 'vbox' / 'DesktopTests' / 'Debian12'
        vm = registered_vm(vm_dir, tmp_path / 'vbox')
        updater = make_updater(tmp_path, vm)
        vboxmanage = FakeVBoxManage(['Debian12'])

        with FakeFiles(vm, vboxmanage, fail_unpacking=True).patched(), pytest.raises(OSError):
            updater.unpack()

        assert not vm_dir.exists()
        assert 'registervm' not in vboxmanage.changes()

    def test_failed_registration_leaves_no_folder(self, tmp_path):
        vm_dir = tmp_path / 'vbox' / 'DesktopTests' / 'Debian12'
        vm = registered_vm(vm_dir, tmp_path / 'vbox')
        updater = make_updater(tmp_path, vm)

        with (
            FakeFiles(vm, FakeVBoxManage(['Debian12'], fails='registervm')).patched(),
            pytest.raises(VirtualMachinException, match='registervm failed'),
        ):
            updater.unpack()

        assert not vm_dir.exists()

    @pytest.mark.parametrize('running, fails', [(True, None), (False, 'unregistervm'), (False, 'list vms')])
    def test_files_of_a_refused_vm_are_kept(self, tmp_path, running, fails):
        vm_dir = tmp_path / 'vbox' / 'DesktopTests' / 'Ubuntu22'
        vm = registered_vm(vm_dir, tmp_path / 'vbox')
        vm.power_status.return_value = running
        updater = make_updater(tmp_path, vm)
        vboxmanage = FakeVBoxManage(['Ubuntu22'], fails=fails)

        with FakeFiles(vm, vboxmanage).patched(), pytest.raises(VirtualMachinException):
            updater.unpack()

        assert (vm_dir / 'Ubuntu22.vbox').read_text() == 'old'
        assert vboxmanage.vms == ['Ubuntu22']
        assert not {'delete', 'unpacking'} & set(vboxmanage.changes())

    def test_left_disks_of_an_unregistered_vm_are_closed(self, tmp_path):
        """VirtualBox refuses to register the VM from the default folder while it knows its disks in the group one."""
        group_dir = tmp_path / 'vbox' / 'DesktopTests'
        x32_disk = ('base', str(group_dir / 'Windows10_x32' / 'base.vdi'))
        vm = MagicMock()
        vm.name = 'Windows10'
        vboxmanage = FakeVBoxManage(['Windows10_x32'], disks={
            'left': ('base', str(group_dir / 'Windows10' / 'base.vdi')),
            'orphan': ('left', str(group_dir / 'Windows10' / 'orphan.vdi')),
            'x32': x32_disk,
        })

        self.unregister(tmp_path, vm, vboxmanage)

        assert vboxmanage.disks == {'x32': x32_disk}
        assert vboxmanage.vms == ['Windows10_x32']

    def test_orphan_disks_are_closed_children_first(self, tmp_path):
        """VirtualBox keeps the disks that have children: here earlier updates left theirs in the registry."""
        vm_dir = tmp_path / 'vbox' / 'DesktopTests' / 'Windows10_x32'
        vm = registered_vm(vm_dir, tmp_path / 'vbox')
        other_disk = ('base', str(tmp_path / 'vbox' / 'DesktopTests' / 'Windows10' / 'Windows10.vdi'))
        vboxmanage = FakeVBoxManage(['Windows10_x32', 'Windows10'], disks={
            'base-disk': ('base', str(vm_dir / 'Windows_x32.vdi')),
            'testing-ready': ('base-disk', str(vm_dir / 'Snapshots' / '{testing-ready}.vdi')),
            'orphan-1': ('testing-ready', str(vm_dir / 'Snapshots' / '{orphan-1}.vdi')),
            # the VM was in the default folder then
            'orphan-2': ('testing-ready', str(tmp_path / 'vbox' / 'Windows10_x32' / '{orphan-2}.vdi')),
            'windows10': other_disk,
        })

        output = self.unregister(tmp_path, vm, vboxmanage)

        assert vboxmanage.disks == {'windows10': other_disk}
        assert 'Could not close' not in output

    def test_disk_of_another_vm_is_kept(self, tmp_path):
        vm_dir = tmp_path / 'vbox' / 'DesktopTests' / 'Ubuntu22'
        vm = registered_vm(vm_dir, tmp_path / 'vbox')
        vboxmanage = FakeVBoxManage(['Ubuntu22', 'Clone'], disks_in_use=('linked-clone',), disks={
            'base-disk': ('base', str(vm_dir / 'Ubuntu22.vdi')),
            'linked-clone': ('base-disk', str(tmp_path / 'vbox' / 'Clone' / 'clone.vdi')),
        })

        output = self.unregister(tmp_path, vm, vboxmanage)

        assert set(vboxmanage.disks) == {'base-disk', 'linked-clone'}
        assert 'Could not close the disk' in output
        assert 'Ubuntu22' not in vboxmanage.vms

    @staticmethod
    def unregister(tmp_path: Path, vm: MagicMock, vboxmanage: FakeVBoxManage) -> str:
        """Unregister the VM and return what the updater printed."""
        updater = make_updater(tmp_path, vm)
        with (
            patch.object(VmUpdater, '_vboxmanage', side_effect=vboxmanage),
            patch.object(vm_updater_module, 'print') as mock_print,
        ):
            updater._unregister_vm()
        return printed(mock_print)


def make_manager() -> VmManager:
    manager = VmManager.__new__(VmManager)
    manager.s3 = SimpleNamespace(cores=2)
    manager.testing_hosts = []
    return manager


def printed(mock_print: MagicMock) -> str:
    return ' '.join(str(item.args[0]) for item in mock_print.call_args_list)


class TestVmManager:
    def test_every_failure_is_reported_and_the_results_are_kept(self):
        def work(value):
            if value % 2:
                raise ValueError(f'failed {value}')
            return value

        with concurrent.futures.ThreadPoolExecutor(max_workers=2) as executor:
            futures = [executor.submit(work, value) for value in range(4)]
            with patch.object(vm_manager_module, 'print') as mock_print:
                results = make_manager()._process_result(futures)

        assert sorted(results) == [0, 2]
        assert 'failed 1' in printed(mock_print) and 'failed 3' in printed(mock_print)

    def test_update_on_host_names_the_vms_that_still_need_an_update(self):
        metadata = {'current_snapshot_uuid': 's2'}
        updated = SimpleNamespace(vm=SimpleNamespace(name='Debian12'), s3_object_metadata=metadata,
                                  is_needs_update_on_host=lambda: False)
        stale = SimpleNamespace(vm=SimpleNamespace(name='AlmaLinux9.6'), s3_object_metadata=metadata,
                                is_needs_update_on_host=lambda: True)
        broken = SimpleNamespace(vm=SimpleNamespace(name='CentOs9'), s3_object_metadata=metadata,
                                 is_needs_update_on_host=MagicMock(side_effect=ValueError('no snapshot')))
        no_s3 = SimpleNamespace(vm=SimpleNamespace(name='Fedora41'), s3_object_metadata={},
                                is_needs_update_on_host=lambda: False)
        after = [updated, stale, broken, no_s3]
        before = [SimpleNamespace(vm=vm.vm, is_needs_update_on_host=lambda: True) for vm in after]

        with patch.object(VmManager, '_get_vm_updaters', side_effect=[before, after]), \
                patch.object(VmManager, '_execute_parallel_methods', return_value=[]), \
                patch.object(vm_manager_module, 'print') as mock_print:
            result = make_manager().update_vm_on_host(vm_names=[vm.vm.name for vm in after])

        assert result == before
        assert "Failed to update 3 VM(s) on host: ['AlmaLinux9.6', 'CentOs9', 'Fedora41']" in printed(mock_print)
        assert 'Successfully updated 1 VM(s)' in printed(mock_print)
