# -*- coding: utf-8 -*-
from ..desktop_test_base import DesktopTestBase
from .tools import DesktopTestTools


class DesktopTest(DesktopTestBase):
    tools_class = DesktopTestTools
    max_attempts = 5
