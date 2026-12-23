# -*- coding: utf-8 -*-
import re


class SchtasksCommand:

    def __init__(self, task_name: str):
        self.task_name = task_name

    def status(self) -> str:
        return self._build_command("query", "/v /fo LIST")

    def create(self, command: str) -> str:
        # The cmd that runs schtasks takes a bare `>>` or `&` for itself: the log got the answer of schtasks.
        command = re.sub(r'([&|<>^])', r'^\1', command)
        return fr'schtasks /create /tn "{self.task_name}" /tr "cmd.exe /c \"{command}\"" /sc onstart /rl highest'

    def run(self) -> str:
        return self._build_command("run")

    def _build_command(self, action: str, additional: str = "") -> str:
        return f'schtasks /{action} /tn "{self.task_name}" {additional}'.strip()
