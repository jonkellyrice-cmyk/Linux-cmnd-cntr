"""The built-in operation catalogue."""
from __future__ import annotations

from lcc.core.registry import Registry
from lcc.operations import advanced, gpu, hardware, maintenance, network, packages, processes, software, storage, system


def build_registry() -> Registry:
    reg = Registry()
    for module in (storage, hardware, gpu, processes, network, system, software, packages, maintenance, advanced):
        module.register(reg)
    return reg
