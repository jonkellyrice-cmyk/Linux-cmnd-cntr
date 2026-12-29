"""The built-in operation catalogue."""
from __future__ import annotations

from lcc.core.registry import Registry
from lcc.operations import advanced, app_update, gpu, hardware, maintenance, network, packages, processes, software, storage, system


def build_registry() -> Registry:
    reg = Registry()
    for module in (storage, hardware, gpu, processes, network, system, software, packages, maintenance, app_update, advanced):
        module.register(reg)
    return reg
