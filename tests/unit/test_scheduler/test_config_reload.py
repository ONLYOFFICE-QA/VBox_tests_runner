# -*- coding: utf-8 -*-
import json
from pathlib import Path

import pytest

from frameworks.test_scheduler.config import SchedulerConfig
from frameworks.test_scheduler.scheduler import TestScheduler as Scheduler

REPO = Path(__file__).resolve().parents[3]


@pytest.fixture
def config_file(tmp_path):
    path = tmp_path / 'scheduler_config.json'
    path.write_text((REPO / 'scheduler_config.json').read_text(encoding='utf-8'), encoding='utf-8')
    return path


@pytest.fixture
def scheduler(config_file, monkeypatch):
    """Scheduler without PackageURLChecker and Jenkins; __wrapped__: the config class itself, not its singleton."""
    scheduler = Scheduler.__new__(Scheduler)
    scheduler.config = SchedulerConfig.__wrapped__(str(config_file))
    scheduler._tested_versions_file = None
    scheduler.checked = []
    checker = type('Checker', (), {'check_versions': lambda self, **kw: scheduler.checked.append(kw['base_version'])})
    scheduler.checker = checker()
    monkeypatch.setattr(scheduler, '_get_new_versions_to_test', lambda base_version: {})
    return scheduler


def start(scheduler, **given):
    scheduler._initialize_scheduler(**given)
    scheduler.scheduler.start(paused=True)


def change(path, **values):
    path.write_text(json.dumps({**json.loads(path.read_text(encoding='utf-8')), **values}), encoding='utf-8')


def job(scheduler):
    return scheduler.scheduler.get_job(scheduler.job_id)


class TestConfigReload:
    def test_check_applies_changes(self, scheduler, config_file):
        start(scheduler)
        change(config_file, interval_minutes=7, start_hour=3, end_hour=9, base_version='11.0.0',
               test_execution_order=['core'], core_run_cmd='new {version}', tested_versions_file='other.json')
        job(scheduler).func()
        assert scheduler.checked == ['11.0.0']
        assert str(job(scheduler).trigger) == "cron[hour='3-9', minute='*/7']"
        assert scheduler.config.test_execution_order == ['core']
        assert scheduler.config.commands.core_run_cmd == 'new {version}'
        assert scheduler.tested_versions_file == 'other.json'

    def test_given_parameters_stay(self, scheduler, config_file):
        start(scheduler, start_hour=1, end_hour=5, interval_minutes=15, base_version='9.9.9')
        change(config_file, interval_minutes=7, start_hour=3, end_hour=9, base_version='11.0.0')
        job(scheduler).func()
        assert scheduler.checked == ['9.9.9']
        assert str(job(scheduler).trigger) == "cron[hour='1-5', minute='*/15']"

    @pytest.mark.parametrize('text', ['{"start_hour": 1,', '{"interval_minutes": 0}', None])
    def test_invalid_file_keeps_previous_config(self, scheduler, config_file, capsys, text):
        start(scheduler)
        before = scheduler.config.get_config_dict()
        config_file.unlink() if text is None else config_file.write_text(text, encoding='utf-8')
        job(scheduler).func()
        assert 'is not applied' in capsys.readouterr().out
        assert scheduler.config.get_config_dict() == before
        assert scheduler.checked == [before['versions']['base_version']]
