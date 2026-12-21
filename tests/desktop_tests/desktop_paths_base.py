# -*- coding: utf-8 -*-
from typing import Optional

from frameworks.test_data.paths import LocalPaths, Paths, RemotePaths


class DesktopPathsBase(Paths):
    """
    Local and remote paths of a desktop test VM, each created on first access and then kept.

    :param os_info: OS of the VM, passed to the remote paths
    :param remote_user_name: user on the VM; without it ``remote`` is None
    """

    local_class: type[LocalPaths]
    remote_class: type[RemotePaths]

    def __init__(self, os_info: dict, remote_user_name: Optional[str] = None):
        self._local = None
        self._remote = None
        self._os_info = os_info
        self._remote_user_name = remote_user_name

    @property
    def local(self) -> LocalPaths:
        if self._local is None:
            self._local = self.local_class()

        return self._local

    @property
    def remote(self) -> Optional[RemotePaths]:
        if self._remote is None and self._remote_user_name:
            self._remote = self.remote_class(user_name=self._remote_user_name, os_info=self._os_info)

        return self._remote
