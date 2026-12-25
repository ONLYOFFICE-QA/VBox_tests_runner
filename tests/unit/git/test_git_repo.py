import os
import shutil
import subprocess
from os.path import exists, isdir, join

import pytest
from rich.console import Console

from frameworks.DepTests import DepTests, DocBuilder
from frameworks.git import GitRepo, RepoBranch, branches_table


def git(*args: str) -> str:
    return subprocess.run(['git', *args], check=True, capture_output=True, text=True).stdout.strip()


@pytest.fixture
def remote(tmp_path) -> str:
    """Local repository standing in for office-js-api: master, release/v1.0.0 and tag v1.0.0."""
    path = str(tmp_path / 'office-js-api')
    git('init', '-q', '-b', 'master', path)
    git('-C', path, '-c', 'user.name=test', '-c', 'user.email=test@test', 'commit', '-q', '--allow-empty', '-m', 'init')
    git('-C', path, 'branch', 'release/v1.0.0')
    git('-C', path, 'tag', 'v1.0.0')
    return path


@pytest.mark.parametrize('url, name', [
    ('git@git.onlyoffice.com:ONLYOFFICE/office-js-api.git', 'office-js-api'),
    ('git@git.onlyoffice.com:ONLYOFFICE-QA/Dep.Tests.git', 'Dep.Tests'),
    ('https://github.com/ONLYOFFICE/build_tools/', 'build_tools'),
    ('C:\\repos\\document-builder-samples', 'document-builder-samples'),
])
def test_name_from_url(url, name):
    assert GitRepo.name_from_url(url) == name


@pytest.mark.parametrize('branch, exists', [
    ('master', True),
    ('release/v1.0.0', True),
    ('v1.0.0', True),
    ('release/v9.5.0', False),
    ('release', False),
    ('v1.0', False),
])
def test_branch_exists(remote, branch, exists):
    assert GitRepo(remote).branch_exists(branch) is exists


def test_branch_exists_unreachable_remote(tmp_path):
    assert GitRepo(str(tmp_path / 'no-such-repo')).branch_exists('master') is None


def test_clone_existing_branch(remote, tmp_path):
    path = str(tmp_path / 'clone')
    branch = GitRepo(remote).clone(path, 'release/v1.0.0')
    assert branch == RepoBranch(repo='office-js-api', used='release/v1.0.0', requested='release/v1.0.0')
    assert git('-C', path, 'rev-parse', '--abbrev-ref', 'HEAD') == 'release/v1.0.0'


def test_clone_missing_branch_falls_back_to_default(remote, tmp_path):
    path = str(tmp_path / 'clone')
    branch = GitRepo(remote).clone(path, 'release/v9.5.0')
    assert branch == RepoBranch(repo='office-js-api', used='master', requested='release/v9.5.0', missing=True)
    assert git('-C', path, 'rev-parse', '--abbrev-ref', 'HEAD') == 'master'
    assert branch.message == "Branch 'release/v9.5.0' does not exist in office-js-api, tests ran on 'master'"


@pytest.mark.parametrize('config_branch', [None, '', '  '])
def test_clone_without_branch(remote, tmp_path, config_branch):
    branch = GitRepo(remote).clone(str(tmp_path / 'clone'), config_branch)
    assert branch == RepoBranch(repo='office-js-api', used='master')


def test_clone_failure_raises(tmp_path):
    with pytest.raises(RuntimeError):
        GitRepo(str(tmp_path / 'no-such-repo')).clone(str(tmp_path / 'clone'), 'master')
    assert not isdir(join(str(tmp_path), 'clone'))


VERSION_BRANCHES = ['hotfix/v1.0.0', 'release/v1.0.0']


def test_clone_missing_branch_falls_back_to_version_branch(remote, tmp_path):
    path = str(tmp_path / 'clone')
    branch = GitRepo(remote).clone(path, 'release/v9.5.0', version_branches=VERSION_BRANCHES)
    assert branch == RepoBranch(
        repo='office-js-api', used='release/v1.0.0', requested='release/v9.5.0', missing=True, by_version=True
    )
    assert branch.source == 'version'
    assert git('-C', path, 'rev-parse', '--abbrev-ref', 'HEAD') == 'release/v1.0.0'
    assert branch.message == (
        "Branch 'release/v9.5.0' does not exist in office-js-api, tests ran on 'release/v1.0.0' (found by version)"
    )


def test_clone_empty_branch_takes_version_branch(remote, tmp_path):
    branch = GitRepo(remote).clone(str(tmp_path / 'clone'), '', version_branches=VERSION_BRANCHES)
    assert branch == RepoBranch(repo='office-js-api', used='release/v1.0.0', by_version=True)


def test_clone_existing_branch_ignores_version_branches(remote, tmp_path):
    branch = GitRepo(remote).clone(str(tmp_path / 'clone'), 'master', version_branches=VERSION_BRANCHES)
    assert branch == RepoBranch(repo='office-js-api', used='master', requested='master')
    assert branch.source == 'config'


def test_clone_without_version_branch_takes_default(remote, tmp_path):
    branch = GitRepo(remote).clone(str(tmp_path / 'clone'), 'release/v9.5.0', version_branches=['hotfix/v2.0.0'])
    assert branch == RepoBranch(repo='office-js-api', used='master', requested='release/v9.5.0', missing=True)
    assert branch.source == 'default'


def test_unchecked_missing_branch_falls_back_to_default(remote, tmp_path, monkeypatch):
    """ls-remote did not answer: the failed ``git clone -b`` is retried on the default branch."""
    repo = GitRepo(remote)
    monkeypatch.setattr(repo, 'remote_refs', lambda: None)
    branch = repo.clone(str(tmp_path / 'clone'), 'release/v9.5.0')
    assert branch == RepoBranch(repo='office-js-api', used='master', requested='release/v9.5.0', missing=True)


def test_non_ascii_branch_names(remote):
    """git output is UTF-8: the Windows code page (cp1251) can't decode every byte of it."""
    git('-C', remote, 'branch', 'feature/Иван')
    assert GitRepo(remote).branch_exists('feature/Иван') is True


def test_remote_is_asked_once(tmp_path, monkeypatch):
    repo = GitRepo(str(tmp_path / 'no-such-repo'))
    calls = []
    real_run = repo._run
    monkeypatch.setattr(repo, '_run', lambda *args: calls.append(args) or real_run(*args))
    assert [repo.branch_exists(name) for name in ('a', 'b', 'c')] == [None, None, None]
    assert len(calls) == 1


@pytest.mark.parametrize('version, branches', [
    ('10.0.5.12', ['hotfix/v10.0.5', 'release/v10.0.5']),
    ('10.1.0.3', ['release/v10.1.0', 'hotfix/v10.1.0']),
    ('99.99.99.1', ['develop']),
])
def test_doc_builder_version_branches(version, branches):
    assert DocBuilder(version=version).get_version_branches() == branches


def test_branches_table():
    console = Console(record=True, width=200)
    console.print(branches_table([
        RepoBranch(repo='Dep.Tests', used='master'),
        RepoBranch(repo='office-js-api', used='hotfix/v10.0.5', requested='release/v9.5.0', missing=True, by_version=True),
    ], title='Branches'))
    lines = [' '.join(line.replace('│', ' ').split()) for line in console.export_text().splitlines()]
    assert 'Dep.Tests master default' in lines
    assert 'office-js-api hotfix/v10.0.5 version config branch release/v9.5.0 not found' in lines


def test_dep_tests_keeps_one_branch_per_repo(remote, tmp_path):
    dep_tests = DepTests()
    dep_tests._clone(remote, str(tmp_path / 'first'), 'release/v9.5.0')
    dep_tests._clone(remote, str(tmp_path / 'second'), 'release/v1.0.0')
    assert dep_tests.branches == [RepoBranch(repo='office-js-api', used='release/v1.0.0', requested='release/v1.0.0')]


@pytest.fixture
def cloned(remote, tmp_path, monkeypatch) -> DocBuilder:
    """DocBuilder with its three clones, each in a temporary folder of its own as BuilderLocalPaths makes them."""
    builder = DocBuilder(version='1.0.0.1')
    for number, name in enumerate(('dep_test_path', 'build_tools_path', 'office_js_api_path')):
        monkeypatch.setattr(builder.local_path, name, str(tmp_path / f"tmp{number}" / 'clone'), raising=False)
        GitRepo(remote).clone(getattr(builder.local_path, name))
    return builder


def test_clones_are_deleted_with_read_only_files(cloned, tmp_path):
    assert git('-C', cloned.local_path.dep_test_path, 'count-objects').split()[0] != '0'
    cloned.delete_clones()
    assert not list(tmp_path.glob('tmp*'))


def test_delete_clones_without_clones(tmp_path, monkeypatch, capsys):
    builder = DocBuilder(version='1.0.0.1')
    for name in ('dep_test_path', 'build_tools_path', 'office_js_api_path'):
        monkeypatch.setattr(builder.local_path, name, str(tmp_path / 'missing' / name), raising=False)
    builder.delete_clones()
    assert 'WARNING' not in capsys.readouterr().out


def test_folder_that_cannot_be_opened_does_not_stop_the_run(cloned, monkeypatch, capsys):
    """On Linux and macOS rmtree reports it with ``os.open``, which can't be called again with the path alone."""
    monkeypatch.setattr(shutil, 'rmtree', lambda path, onexc: onexc(os.open, path, PermissionError('no access')))
    cloned.delete_clones()
    assert capsys.readouterr().out.count('no access') == 3


def test_clone_that_cannot_be_deleted_does_not_stop_the_run(cloned, monkeypatch, capsys):
    delete = GitRepo.delete_clone

    def locked(path):
        if path == cloned.local_path.dep_test_path:
            raise PermissionError(f"[locked] {path}")
        delete(path)

    monkeypatch.setattr(GitRepo, 'delete_clone', staticmethod(locked))
    cloned.delete_clones()
    assert exists(cloned.local_path.dep_test_path)
    assert not exists(cloned.local_path.build_tools_path) and not exists(cloned.local_path.office_js_api_path)
    assert f"Can't delete the clone {cloned.local_path.dep_test_path}: [locked]" in capsys.readouterr().out
