# -*- coding: utf-8 -*-
from os.path import dirname, isfile
from typing import Optional

import pandas as pd
from host_tools import HostInfo
from host_tools.utils import Dir
from rich import print

from frameworks.test_data import PortalData


class DesktopReportBase:
    """
    Tab-separated report of a desktop test run that both suites share: the status rows of VMs that ran no tests,
    the VMs with errors or with no rows, and the common parts of the Telegram message. Each suite sets the class
    attributes below and defines ``read()`` and ``_send_to_tg(data)``.
    """

    status_column: str
    """Column with the result of a row."""
    ok_statuses: tuple
    """Values of ``status_column`` that are not errors."""
    vm_report_suffix: str
    """End of the file name of the report of one VM."""
    columns: list
    """Header of the report."""
    line_terminator: Optional[str] = None
    """Line ending of the rows written by ``_save``; None is os.linesep."""

    def __init__(self, report_path: str):
        self.path = report_path
        self.dir = dirname(self.path)
        self.portal_data = PortalData()
        Dir.create(self.dir, stdout=False)

    def exists(self) -> bool:
        return isfile(self.path)

    def get_error_vm_list(self) -> list[str]:
        """The VMs with an error row."""
        df = self._read_report()
        return list(df[~df[self.status_column].isin(self.ok_statuses)]['Vm_name'].unique())

    def get_missing_vm_names(self, expected_vm_names: list[str], df: Optional[pd.DataFrame] = None) -> list[str]:
        """The expected VMs that left no row in the report."""
        expected = list(dict.fromkeys(str(name).strip() for name in expected_vm_names or () if name))
        if not expected:
            return []
        df = self._read_report() if df is None else df
        if df.empty or 'Vm_name' not in df.columns:
            reported = set()
        else:
            reported = {name for name in df['Vm_name'].dropna().astype(str).str.strip() if name}
        return [name for name in expected if name not in reported]

    def print_summary(self, expected_vm_names: list[str]) -> None:
        """Print the VMs with errors and the VMs missing in the report; 'All tests passed!' only if there are none."""
        error_vms = self.get_error_vm_list()
        missing_vm_names = self.get_missing_vm_names(expected_vm_names)
        if missing_vm_names:
            print(f"[red]|ERROR| The following VMs are missing in the report: {missing_vm_names}")
        if error_vms:
            print(f"[red]|ERROR| Tests for the following VMs have errors: {error_vms}")
        elif not missing_vm_names:
            print("[green]All tests passed![/]")

    def vm_names_by_status(self, df: pd.DataFrame, status: str) -> list:
        return list(df[df[self.status_column] == status]['Vm_name'].unique())

    def write_status(self, os_name: str, vm_name: str, version: str, status: str) -> None:
        """Write one row for a VM whose tests did not run (e.g. FAILED_CREATE_VM)."""
        row = [os_name, vm_name, str(version), 'NONE', status, status] + [''] * (len(self.columns) - 6)
        self._save(pd.DataFrame([row], columns=self.columns), mode='a' if self.exists() else 'w')

    def send_to_tg(self, data) -> None:
        if not self.exists():
            return print(f"[red]|ERROR| Report for sending to telegram not exists: {self.path}")
        self._send_to_tg(data)

    @staticmethod
    def host_line() -> str:
        host = HostInfo()
        return f"Host: `{host.name(pretty=True)} {host.arch}`"

    def _read_report(self) -> pd.DataFrame:
        if not self.exists():
            raise FileNotFoundError(f"[red]|ERROR| Report not found: {self.path}")
        return self.read()

    def _tested_rows(self, df: pd.DataFrame) -> pd.DataFrame:
        return df[~df[self.status_column].isin(self.portal_data.test_status.skipped_tuple)]

    @staticmethod
    def _result_text(ok: bool) -> str:
        return 'All tests passed' if ok else 'Some tests have errors'

    def _save(self, df: pd.DataFrame, mode: str) -> None:
        df.to_csv(
            self.path, sep='\t', index=False, encoding='utf-8', mode=mode, header=mode == 'w',
            lineterminator=self.line_terminator
        )
