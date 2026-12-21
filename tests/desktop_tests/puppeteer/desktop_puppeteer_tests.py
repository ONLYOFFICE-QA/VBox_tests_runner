# -*- coding: utf-8 -*-
from ..desktop_test_base import DesktopTestBase
from .tools import PuppeteerTestTools


class DesktopPuppeteerTest(DesktopTestBase):
    tools_class = PuppeteerTestTools
    max_attempts = 3
