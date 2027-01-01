import concurrent.futures
import shutil
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, call, patch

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
    """A powered off VM registered from vm_dir; unregister() makes it unknown to VirtualBox."""
    vm_dir.mkdir(parents=True, exist_ok=True)
    (vm_dir / f'{vm_dir.name}.vbox').write_text('old')
    vm = MagicMock()
    vm.name = vm_dir.name
    vm.power_status.return_value = False
    vm.info.config_path = str(vm_dir / f'{vm.name}.vbox')
    vm.info.default_vm_dir = str(default_dir)
    vm.get_group_name.return_value = vm_dir.parent.name
    state = {'registered': True}
    vm.is_registered.side_effect = lambda: state['registered']

    def unregister(_mode):
        state['registered'] = False
        return [vm.child_disk, vm.parent_disk]

    vm.machine.unregister.side_effect = unregister
    return vm


class FakeDisk:
    """A medium of the registry: as VirtualBox does, it refuses to close while it has children or a VM uses it."""

    def __init__(self, location: str, children: tuple = (), machine_ids: tuple = ()):
        self.location = location
        self.children = list(children)
        self.machineIds = list(machine_ids)
        self.parent = None
        self.closed = False
        for child in self.children:
            child.parent = self

    def close(self):
        if self.children or self.machineIds:
            raise RuntimeError(f'Cannot close medium {self.location}')
        self.closed = True
        if self.parent:
            self.parent.children.remove(self)


class FakeFiles:
    """File.delete and File.unpacking on a real folder, recording their order with unregister()."""

    def __init__(self, vm: MagicMock, fail_unpacking: bool = False):
        self.vm = vm
        self.fail_unpacking = fail_unpacking
        self.events = MagicMock()
        unregister = vm.machine.unregister.side_effect

        def record_unregister(mode):
            self.events.unregister()
            return unregister(mode)

        vm.machine.unregister.side_effect = record_unregister

    def delete(self, path, stdout=False, stderr=False):
        self.events.delete(path)
        shutil.rmtree(path, ignore_errors=True)
        if not self.vm.is_registered():
            # vboxwrapper reads the path again once the .vbox is gone, and an unregistered VM has none
            self.vm.info.config_path = None

    def unpacking(self, _archive, target, stdout=False):
        self.events.unpacking(target)
        Path(target).mkdir(parents=True)
        (Path(target) / f'{self.vm.name}.vbox').write_text('new')
        if self.fail_unpacking:
            raise OSError('No space left on device')

    def patches(self):
        return (
            patch.object(VmUpdater, 'is_needs_update_on_host', return_value=True),
            patch.object(vm_updater_module, 'VboxApi'),
            patch.object(vm_updater_module.File, 'delete', side_effect=self.delete),
            patch.object(vm_updater_module.File, 'unpacking', side_effect=self.unpacking),
            patch.object(vm_updater_module, 'VirtualMachine'),
        )


class TestUnpack:
    def test_registered_vm_is_unregistered_before_its_files_are_replaced(self, tmp_path):
        """VirtualBox would save the old settings over the unpacked .vbox, e.g. on the move to the group folder."""
        vm_dir = tmp_path / 'vbox' / 'DesktopTests' / 'AlmaLinux9.6'
        vm = registered_vm(vm_dir, tmp_path / 'vbox')
        updater = make_updater(tmp_path, vm)
        files = FakeFiles(vm)

        p1, p2, p3, p4, p5 = files.patches()
        with p1, p2, p3, p4, p5:
            updater.unpack()

        assert [name for name, *_ in files.events.mock_calls] == ['unregister', 'delete', 'unpacking']
        # the folder of the registered VM, not default_vm_dir/<name>
        assert files.events.delete.call_args == call(str(vm_dir))
        assert files.events.unpacking.call_args == call(str(vm_dir))
        assert vm.child_disk.close.called and vm.parent_disk.close.called
        vm.register.assert_called_once_with(str(vm_dir / 'AlmaLinux9.6.vbox'))
        vm.move_to.assert_not_called()

    def test_failed_unpacking_leaves_no_partial_folder(self, tmp_path):
        """Nothing records the folder of an unregistered VM, the next run unpacks into the default folder."""
        vm_dir = tmp_path / 'vbox' / 'DesktopTests' / 'Debian12'
        vm = registered_vm(vm_dir, tmp_path / 'vbox')
        updater = make_updater(tmp_path, vm)
        files = FakeFiles(vm, fail_unpacking=True)

        p1, p2, p3, p4, p5 = files.patches()
        with p1, p2, p3, p4, p5, pytest.raises(OSError):
            updater.unpack()

        assert not vm_dir.exists()
        vm.register.assert_not_called()

    def test_failed_registration_leaves_no_folder(self, tmp_path):
        vm_dir = tmp_path / 'vbox' / 'DesktopTests' / 'Debian12'
        vm = registered_vm(vm_dir, tmp_path / 'vbox')
        vm.register.side_effect = VirtualMachinException('already exists')
        updater = make_updater(tmp_path, vm)

        p1, p2, p3, p4, p5 = FakeFiles(vm).patches()
        with p1, p2, p3, p4, p5, pytest.raises(VirtualMachinException, match='already exists'):
            updater.unpack()

        assert not vm_dir.exists()

    @pytest.mark.parametrize('running', [True, False], ids=['running', 'unregister fails'])
    def test_files_of_a_refused_vm_are_kept(self, tmp_path, running):
        vm_dir = tmp_path / 'vbox' / 'DesktopTests' / 'Ubuntu22'
        vm = registered_vm(vm_dir, tmp_path / 'vbox')
        vm.power_status.return_value = running
        vm.machine.unregister.side_effect = RuntimeError('The machine is locked')
        updater = make_updater(tmp_path, vm)
        files = FakeFiles(vm)

        p1, p2, p3, p4, p5 = files.patches()
        with p1, p2, p3, p4, p5, pytest.raises(VirtualMachinException):
            updater.unpack()

        assert (vm_dir / 'Ubuntu22.vbox').read_text() == 'old'
        assert not files.events.delete.called and not files.events.unpacking.called
        assert vm.machine.unregister.called is not running

    def test_left_disks_of_an_unregistered_vm_are_closed(self, tmp_path):
        """VirtualBox refuses to register the VM from the default folder while it knows its disks in the group one."""
        group_dir = tmp_path / 'vbox' / 'DesktopTests'
        orphan = FakeDisk(str(group_dir / 'Windows10' / 'orphan.vdi'))
        left = FakeDisk(str(group_dir / 'Windows10' / 'base.vdi'), [orphan])
        others = [FakeDisk(str(group_dir / 'Windows10_x32' / 'base.vdi')),
                  FakeDisk(str(group_dir / 'Windows10' / 'attached.vdi'), machine_ids=('other-vm',))]
        vm = MagicMock()
        vm.name = 'Windows10'
        vm.is_registered.return_value = False

        self.unregister(tmp_path, [], vm=vm, registry=[left, *others])

        assert left.closed and orphan.closed
        assert not any(disk.closed for disk in others)
        vm.machine.unregister.assert_not_called()

    def test_a_disk_that_does_not_close_does_not_stop_the_update(self, tmp_path):
        vm = registered_vm(tmp_path / 'vbox' / 'DesktopTests' / 'Ubuntu22', tmp_path / 'vbox')
        vm.child_disk.close.side_effect = RuntimeError('in use')
        updater = make_updater(tmp_path, vm)

        with patch.object(vm_updater_module, 'VboxApi'):
            updater._unregister_vm()
        assert vm.parent_disk.close.called
        assert not vm.is_registered()

    def test_orphan_child_disks_are_closed_before_their_parent(self, tmp_path):
        """Earlier updates left the child disks of their archives in the registry, they kept the parents open."""
        old_current = FakeDisk('old_current.vdi')
        orphans = [FakeDisk('orphan1.vdi'), FakeDisk('orphan2.vdi'), FakeDisk('old_testing_ready.vdi', [old_current])]
        current = FakeDisk('current.vdi')
        testing_ready = FakeDisk('testing_ready.vdi', [current, *orphans[:2]])
        base = FakeDisk('base.vdi', [testing_ready, orphans[2]])

        output = self.unregister(tmp_path, [current, testing_ready, base])

        assert all(disk.closed for disk in (current, testing_ready, base, old_current, *orphans))
        assert 'Could not close' not in output

    def test_child_disk_of_another_vm_is_not_closed(self, tmp_path):
        clone = FakeDisk('linked_clone.vdi', machine_ids=('clone-uuid',))
        testing_ready = FakeDisk('testing_ready.vdi', [clone])
        orphan = FakeDisk('orphan.vdi')
        base = FakeDisk('base.vdi', [testing_ready, orphan])

        output = self.unregister(tmp_path, [testing_ready, base])

        assert orphan.closed
        assert not any(disk.closed for disk in (clone, testing_ready, base))
        assert 'Could not close the disk base.vdi' in output

    @staticmethod
    def unregister(tmp_path: Path, hard_disks: list, vm: MagicMock = None, registry: list = ()) -> str:
        """Unregister a VM with these disks and return what the updater printed."""
        if vm is None:
            vm = registered_vm(tmp_path / 'vbox' / 'DesktopTests' / 'Windows10_x32', tmp_path / 'vbox')
            vm.machine.unregister.side_effect = lambda _mode: hard_disks
        updater = make_updater(tmp_path, vm)
        with patch.object(vm_updater_module, 'VboxApi') as api, patch.object(vm_updater_module, 'print') as mock_print:
            api.vbox.return_value = SimpleNamespace(hardDisks=registry)
            api.array.side_effect = lambda obj, attribute: list(getattr(obj, attribute))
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
