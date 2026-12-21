# -*- coding: utf-8 -*-
import concurrent.futures
import re
from os.path import basename
from typing import Optional

import pandas as pd
from rich import print
from rich.console import Console

from host_tools import File
from frameworks.report import Report
from telegram import Telegram

from frameworks.report_portal import PortalManager

from ...desktop_report_base import DesktopReportBase


class DesktopReport(DesktopReportBase):
    status_column = 'Exit_code'
    ok_statuses = ('Passed',)
    vm_report_suffix = '_report.csv'
    columns = ['Os', 'Vm_name', 'Version', 'Test_name', 'Package_name', 'Exit_code']
    line_terminator = '\r\n'  # as csv.writer writes on every host; pandas' default is os.linesep

    def __init__(self, report_path: str):
        super().__init__(report_path)
        self.report = Report()
        self.console = Console()

    def read(self) -> pd.DataFrame:
        return self.report.read(self.path)

    def get_total_count(self, column_name: str) -> int:
        return self.report.total_count(self.read(), column_name)

    def get_full(self, version: str) -> str:
        File.delete(self.path, stdout=False) if self.exists() else ...
        self.report.merge(
            File.get_paths(self.dir, name_include=f"{version}", extension='csv'),
            self.path
        )
        return self.path

    def insert_vm_name(self, vm_name: str) -> None:
        self.report.save_csv(
            self.report.insert_column(self.path, location='Version', column_name='Vm_name', value=vm_name),
            self.path
        )

    def column_is_empty(self, column_name: str) -> bool:
        return not self.read()[column_name].count()

    def _get_version(self, df):
        """
        Get version from DataFrame or fallback to filename.

        :param df: Report DataFrame
        :return: Version string
        """
        if df.empty:
            raise ValueError("Report is empty")

        # Filter only non-empty versions
        valid_versions = df['Version'].dropna()
        valid_versions = valid_versions[valid_versions.astype(str).str.strip() != '']

        if not valid_versions.empty:
            unique_versions = valid_versions.unique()
            if len(unique_versions) > 1:
                print("[red]|WARNING| Versions is not unique.")
            return str(unique_versions[-1])

        # Fallback: extract version from filename (e.g., "9.3.0.98_ONLYOFFICE_...")
        filename = basename(self.path)
        match = re.match(r'^(\d+\.\d+\.\d+\.\d+)', filename)
        if match:
            return match.group(1)

        raise ValueError(f"Version not found in report or filename: {self.path}")

    def send_to_report_portal(self, project_name: str, packege_name: str):
        df = self.read().dropna(how='all')
        version = self._get_version(df)

        if df.empty:
            raise ValueError(f"Report is empty: {self.path}")

        print(f"[green]|INFO| Starting sending to report portal for version: {version}...")
        with PortalManager(project_name=project_name, launch_name=version) as launch:
            self._create_suites(df, launch, packege_name)

            with self.console.status('') as status:
                with concurrent.futures.ThreadPoolExecutor(max_workers=5) as executor:
                    futures = [executor.submit(self._process_row, row, launch, packege_name) for _, row in df.iterrows()]
                    for future in concurrent.futures.as_completed(futures):
                        future.add_done_callback(lambda *_: status.update(self._get_thread_result(future)))

                    concurrent.futures.wait(futures)

    @staticmethod
    def is_passed(row: pd.Series) -> bool:
        return row['Exit_code'] == 'Passed'

    def _process_row(self, row: pd.Series, launch: PortalManager, package_name: str) -> Optional[str]:
        launch.set_test_result(
            test_name=row['Test_name'],
            return_code=0 if self.is_passed(row) else 1,
            log_message=row['Exit_code'] if not self.is_passed(row) else None,
            suite_uuid=self._create_suite(self._get_os_name(row), launch, package_name),
            status=self.portal_data.get_status(row['Exit_code'])
        )

        if not self.is_passed(row):
            self.console.print(
                f"[bold red]|ERROR| [cyan]{row['Test_name']}[/] failed. Exit_Code: {row['Exit_code']}"
            )
            return ''
        return f"[cyan][{'green'}][{row['Os']}] {row['Test_name']} finished with exit code {row['Exit_code']}"

    def _create_suites(self, df: pd.DataFrame, launch: PortalManager, packege_name: str):
        with self.console.status('') as status:
            for _, row in df.iterrows():
                os = self._get_os_name(row)
                status.update(f"[cyan]|INFO| Created suite {os} launchers for {row['Version']} test.")
                self._create_suite(os, launch, packege_name)

    @staticmethod
    def _create_suite(os_name: str, launch: PortalManager, packege_name: str) -> str:
        return launch.create_suite(os_name, parent_suite_uuid=launch.create_suite(packege_name))

    @staticmethod
    def _get_os_name(row: pd.Series) -> str:
        return f"{row['Os']} (VM: {row['Vm_name']})"

    def _send_to_tg(self, data) -> None:
        """
        Send report to Telegram.
        :param data: DesktopTestData instance.
        :return: None
        """
        update_info = f"{data.update_from} -> " if data.update_from else ""
        df = self.read()

        main_result_line = self._get_overall_result(df)
        package_not_exists_os = self.vm_names_by_status(df, self.portal_data.test_status.not_exists_package)
        failed_create_vm_os = self.vm_names_by_status(df, self.portal_data.test_status.failed_create_vm)
        missing_vm_names = self.get_missing_vm_names(data.vm_names, df=df)

        caption_parts = [
            f"{data.title} desktop editor tests completed on version: `{update_info}{data.version}`\n\n",
            f"Package: `{data.package_name}`\n",
            f"Result: `{main_result_line}`\n"
        ]
        if package_not_exists_os:
            caption_parts.append(f"Package not exists for OS: `{', '.join(package_not_exists_os)}`\n\n")

        if failed_create_vm_os:
            caption_parts.append(f"Failed to create VM for OS: `{', '.join(failed_create_vm_os)}`\n\n")

        if missing_vm_names:
            caption_parts.append(f"Missing VMs in report: `{', '.join(missing_vm_names)}`\n\n")

        caption_parts.append(f"Number of tested Os: `{self.get_total_count('Exit_code')}`\n")
        caption_parts.append(self.host_line())
        caption = ''.join(caption_parts)
        tg = Telegram(token=data.tg_token, chat_id=data.tg_chat_id)
        tg.send_document(self.path, caption=caption)

        report_chat_id = data.tg_report_chat_id
        if report_chat_id:
            Telegram(token=data.tg_token, chat_id=report_chat_id).send_document(self.path, caption=caption)

    def send_screenshots_to_tg(self, data) -> None:
        """
        Send test screenshot results to Telegram after a test completes on a specific OS.
        Reads vm_name and result from the report CSV in the same directory as the screenshots.

        :param data: DesktopTestData instance.
        """
        if not self.exists():
            return print(f"[red]|ERROR| Report not found for sending screenshots: {self.path}")

        screenshots = File.get_paths(self.dir, extension='.png')
        if not screenshots:
            print(f"[yellow]|WARNING| No screenshots to send in {self.dir}")
            return

        _df = self.read()
        vm_name = _df['Vm_name'].iloc[0] if not _df.empty else basename(self.dir)
        results = self._get_overall_result(_df)

        update_info = f"{data.update_from}-" if data.update_from else ""
        pkg_name = re.sub(r"[\s/_]", "", data.package_name)

        caption = (
            f"Os: `{vm_name}`\n"
            f"Version: `{update_info}{data.version}`\n"
            f"Package: `{pkg_name}`\n"
            f"Result: `{results}`"
        )

        Telegram(token=data.tg_token, chat_id=data.tg_chat_id).send_media_group(
            document_paths=screenshots,
            media_type='photo',
            caption=caption
        )

    def _get_overall_result(self, df: pd.DataFrame):
        """
        Returns overall test result status for all rows except PACKAGE_NOT_EXISTS and FAILED_CREATE_VM.
        :return: String with test result status.
        """
        results = self._tested_rows(df)
        return self._result_text(not results.empty and results['Exit_code'].eq('Passed').all())

    @staticmethod
    def _get_thread_result(future):
        """
        Gets the result of a thread execution.
        :param future: The future object representing the result of a thread.
        :return: The result of the thread execution.
        """
        try:
            return future.result()
        except (PermissionError, FileExistsError, NotADirectoryError, IsADirectoryError) as e:
            return f"[red]|ERROR| Exception when getting result {e}"
