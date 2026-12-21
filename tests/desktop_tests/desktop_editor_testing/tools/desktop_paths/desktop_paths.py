# -*- coding: utf-8 -*-
from ....desktop_paths_base import DesktopPathsBase

from .desktop_local_paths import DesktopLocalPaths
from .desktop_remote_paths import DesktopRemotePaths


class DesktopPaths(DesktopPathsBase):
    local_class = DesktopLocalPaths
    remote_class = DesktopRemotePaths
