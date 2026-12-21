# -*- coding: utf-8 -*-
from ....desktop_paths_base import DesktopPathsBase

from .puppeteer_local_paths import PuppeteerLocalPaths
from .puppeteer_remote_paths import PuppeteerRemotePaths


class PuppeteerPaths(DesktopPathsBase):
    local_class = PuppeteerLocalPaths
    remote_class = PuppeteerRemotePaths
