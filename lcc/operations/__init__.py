"""The built-in operation catalogue."""
from __future__ import annotations

from lcc.core.registry import Registry
from lcc.operations import gpu, hardware, maintenance, network, processes, software, storage, system


def build_registry() -> Registry:
    reg = Registry()
    for module in (storage, hardware, gpu, processes, network, system, software, maintenance):
        module.register(reg)
    return reg
