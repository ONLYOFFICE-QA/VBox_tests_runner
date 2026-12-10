import json
import os
from os.path import isfile, join

import pandas as pd
import pytest

from frameworks import Report
from frameworks.DepTests import RepoBranch
from frameworks.test_data import LocalPaths
from tests.builder_tests.builder_report import BuilderReport
from tests.builder_tests.builder_report_sender import BuilderReportSender
from tests.builder_tests.builder_test_data import BuilderTestData

BRANCHES = [
    RepoBranch(repo='Dep.Tests', used='master'),
    RepoBranch(repo='build_tools', used='master'),
    RepoBranch(repo='office-js-api', used='master', requested='release/v9.5.0', missing=True),
]
BY_VERSION = RepoBranch(
    repo='office-js-api', used='hotfix/v10.0.5', requested='release/v9.5.0', missing=True, by_version=True
)


@pytest.fixture
def version_dir(tmp_path) -> str:
    path = str(tmp_path / '10.0.5.1')
    os.makedirs(join(path, 'Windows11'))
    BuilderReport(join(path, 'Windows11', 'builder_report_v10.0.5.1.csv')).write(
        version='10.0.5.1', vm_name='Windows11', exit_code=0, builder_samples='samples', test_name='test.js'
    )
    return path


def test_write_missing_branches_rows(version_dir):
    report = BuilderReport(join(version_dir, '10.0.5.1_missing_branches.csv'))
    report.write_missing_branches('10.0.5.1', BRANCHES)

    rows = Report().read(report.path, keep_default_na=False)
    assert rows.to_dict('records') == [{
        'Builder_samples': 'Branch_check',
        'Test_name': 'office-js-api',
        'Os': '',
        'Version': '10.0.5.1',
        'Exit_code': 0,
        'Stderr': "Branch 'release/v9.5.0' does not exist in office-js-api, tests ran on 'master'",
        'Stdout': 'BRANCH_NOT_EXISTS',
    }]


def test_non_ascii_branch_survives_merge(version_dir):
    typo = RepoBranch(repo='office-js-api', used='master', requested='\u0445otfix/v10.0.5', missing=True)
    BuilderReport(join(version_dir, '10.0.5.1_missing_branches.csv')).write_missing_branches('10.0.5.1', [typo])
    full = BuilderReport(join(version_dir, '10.0.5.1_full_report.csv'))
    full.get_full()

    df = Report().read(full.path)
    assert list(df.columns) == BuilderReport.titles
    row = df[df['Builder_samples'] == 'Branch_check'].iloc[0]
    assert row['Stderr'] == "Branch '\\u0445otfix/v10.0.5' does not exist in office-js-api, tests ran on 'master'"


def test_write_missing_branches_rewrites_and_removes(version_dir):
    report = BuilderReport(join(version_dir, '10.0.5.1_missing_branches.csv'))
    report.write_missing_branches('10.0.5.1', BRANCHES)
    report.write_missing_branches('10.0.5.1', BRANCHES)
    assert len(Report().read(report.path)) == 1

    report.write_missing_branches('10.0.5.1', BRANCHES[:2])
    assert not isfile(report.path)


def test_full_report_has_branch_rows(version_dir):
    BuilderReport(join(version_dir, '10.0.5.1_missing_branches.csv')).write_missing_branches('10.0.5.1', BRANCHES)
    full = BuilderReport(join(version_dir, '10.0.5.1_full_report.csv'))
    full.get_full()

    df = Report().read(full.path)
    assert sorted(df['Builder_samples']) == ['Branch_check', 'samples']


@pytest.fixture
def config_path(tmp_path):
    def write(config: dict) -> str:
        path = str(tmp_path / 'config.json')
        with open(path, 'w') as file:
            json.dump({'report_portal': {'project_name': 'test'}, **config}, file)
        return path
    return write


@pytest.mark.parametrize('config, branch', [
    ({'document_builder_samples': 'feature/a'}, 'feature/a'),
    ({'document_builder_samples_branch': 'feature/b'}, 'feature/b'),
    ({'document_builder_samples': ''}, None),
])
def test_document_builder_samples_branch_from_config(config_path, config, branch):
    data = BuilderTestData(version='1.0.0.0', config_path=config_path(config))
    assert (data.document_builder_samples_branch or None) == branch


@pytest.fixture
def sender(config_path, tmp_path, monkeypatch):
    telegram_dir = tmp_path / '.telegram'
    telegram_dir.mkdir()
    (telegram_dir / 'token').write_text('fake_token')
    (telegram_dir / 'chat').write_text('fake_chat_id')
    # token_file / chat_id_file are absolute paths under LocalPaths.tg_dir, so the real ~/.telegram is not read
    monkeypatch.setattr(LocalPaths, 'tg_dir', str(telegram_dir))
    return BuilderReportSender(BuilderTestData(version='1.0.0.0', config_path=config_path({})))


def report_df(*rows: dict) -> pd.DataFrame:
    base = {'Os': 'Windows11', 'Version': '10.0.5.1', 'Exit_code': 0, 'Stderr': None, 'Stdout': None}
    return pd.DataFrame([{**base, **row} for row in rows])


def test_caption_lists_branches(sender):
    sender.data.branches = BRANCHES
    sender._BuilderReportSender__df = report_df({'Builder_samples': 'samples', 'Test_name': 'test.js'})
    caption = sender.get_caption(sender.get_errors_only_df())

    assert (
        "Branches:\n"
        "`Dep.Tests`: `master`\n"
        "`build_tools`: `master`\n"
        "`office-js-api`: `master` ⚠️ config branch `release/v9.5.0` not found\n\n"
    ) in caption


def test_caption_marks_version_branch(sender):
    sender.data.branches = [BRANCHES[0], BY_VERSION]
    sender._BuilderReportSender__df = report_df({'Builder_samples': 'samples', 'Test_name': 'test.js'})
    caption = sender.get_caption(sender.get_errors_only_df())

    assert (
        "`office-js-api`: `hotfix/v10.0.5` (by version) ⚠️ config branch `release/v9.5.0` not found\n\n"
    ) in caption


def test_caption_without_branches(sender):
    sender._BuilderReportSender__df = report_df({'Builder_samples': 'samples', 'Test_name': 'test.js'})
    assert 'Branches' not in sender.get_caption(sender.get_errors_only_df())


def test_branch_rows_are_not_tests(sender):
    sender.data.branches = BRANCHES
    sender._BuilderReportSender__df = report_df(
        {'Builder_samples': 'samples', 'Test_name': 'test.js'},
        {
            'Builder_samples': 'Branch_check', 'Test_name': 'office-js-api', 'Os': None,
            'Stderr': BRANCHES[2].message, 'Stdout': 'BRANCH_NOT_EXISTS',
        },
    )
    errors_only_df = sender.get_errors_only_df()
    caption = sender.get_caption(errors_only_df)

    assert list(errors_only_df['Builder_samples']) == ['Branch_check']
    assert "Result: `All tests passed`" in caption
    assert caption.endswith("Total tests: `1`")
