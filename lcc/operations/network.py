"""Network: adapters, addresses, DNS and connectivity. Read-only."""
from __future__ import annotations

import ipaddress
import json

from lcc.backends.dbus import DBusUnavailable
from lcc.core.model import Effect, KeyValue, Result, RiskLevel, Status, Table, worst
from lcc.core.registry import Category, Operation, Registry
from lcc.operations._common import dbus_unavailable, run_program

IP_ARGS = ("-json", "address", "show")


def _kind(iface: dict) -> str:
    name = iface.get("ifname", "")
    lt = iface.get("link_type", "")
    if lt == "loopback":
        return "Loopback (this computer)"
    if name.startswith(("wl", "wlan")):
        return "Wi-Fi"
    if name.startswith(("en", "eth")):
        return "Wired (Ethernet)"
    if name.startswith(("docker", "br-", "virbr", "veth", "podman", "cni")):
        return "Virtual (containers/VMs)"
    if name.startswith(("tun", "tap", "wg", "tailscale", "proton", "nordlynx")):
        return "VPN / tunnel"
    return lt.capitalize() or "Other"


def _state(iface: dict) -> tuple[str, Status]:
    op = iface.get("operstate", "UNKNOWN")
    flags = iface.get("flags", [])
    if op == "UP" or (op == "UNKNOWN" and "LOWER_UP" in flags):
        return "Connected", Status.OK
    if "NO-CARRIER" in flags:
        return "Cable unplugged / not connected", Status.WARNING
    if op == "DOWN":
        return "Turned off", Status.OK
    return op.capitalize(), Status.UNKNOWN


def parse_ip_json(text: str, include_virtual: bool = False) -> tuple[list[dict], int]:
    data = json.loads(text)
    keep, hidden = [], 0
    for iface in data:
        kind = _kind(iface)
        if not include_virtual and kind in ("Loopback (this computer)", "Virtual (containers/VMs)"):
            hidden += 1
            continue
        keep.append(iface)
    return keep, hidden


def build_adapters(text: str) -> Result:
    ifaces, hidden = parse_ip_json(text)
    rows, statuses = [], []
    for i in ifaces:
        state, st = _state(i)
        statuses.append(st if _kind(i) in ("Wired (Ethernet)", "Wi-Fi") else Status.OK)
        rows.append((i.get("ifname", "?"), _kind(i), state, i.get("address", "—") or "—", str(i.get("mtu", "—"))))
    connected = sum(1 for i in ifaces if _state(i)[1] is Status.OK and _state(i)[0] == "Connected")
    summary = f"{len(rows)} network adapter{'s' if len(rows) != 1 else ''}, {connected} connected."
    if hidden:
        summary += f" {hidden} internal/virtual adapter(s) hidden."
    overall = Status.OK if connected else worst(*statuses) if statuses else Status.UNKNOWN
    return Result(overall, summary, (Table("Network adapters", ("Adapter", "Type", "Status", "Hardware address", "MTU"),
                                            tuple(rows), tuple(statuses)),))


_SHARED = ipaddress.ip_network("100.64.0.0/10")  # carrier-grade NAT; Tailscale uses it too


def _scope(addr: str) -> str:
    try:
        ip = ipaddress.ip_address(addr)
    except ValueError:
        return "—"
    if ip.is_loopback:
        return "This computer only"
    if ip.is_link_local:
        return "Local link only"
    if ip.version == 4 and ip in _SHARED:
        return "Provider or VPN network (e.g. Tailscale)"
    if ip.is_private:
        return "Home/office network"
    return "Internet (public)"


def build_ip(text: str) -> Result:
    ifaces, _ = parse_ip_json(text)
    rows = []
    for i in ifaces:
        for a in i.get("addr_info", []):
            fam = "IPv4" if a.get("family") == "inet" else "IPv6" if a.get("family") == "inet6" else a.get("family", "?")
            local = a.get("local", "")
            rows.append((i.get("ifname", "?"), fam, f"{local}/{a.get('prefixlen', '')}", _scope(local),
                         "Automatic" if a.get("dynamic") else "Fixed"))
    v4 = [r for r in rows if r[1] == "IPv4"]
    # Prefer the home/office address over a VPN or public one.
    v4.sort(key=lambda r: r[3] != "Home/office network")
    summary = f"Main address: {v4[0][2].split('/')[0]}" if v4 else "No IPv4 address is assigned."
    return Result(Status.OK if v4 else Status.WARNING, summary,
                  (Table("IP addresses", ("Adapter", "Kind", "Address", "Reachable from", "Assigned"), tuple(rows)),))


def run_adapters(_params, ctx) -> Result:
    return run_program(ctx, "ip", IP_ARGS, lambda r: build_adapters(r.stdout))


def run_ip(_params, ctx) -> Result:
    return run_program(ctx, "ip", IP_ARGS, lambda r: build_ip(r.stdout))


# ---------------------------------------------------------------- DNS

RESOLVED = "org.freedesktop.resolve1"


def parse_resolv_conf(text: str) -> tuple[list[str], list[str]]:
    servers, search = [], []
    for line in text.splitlines():
        parts = line.split("#", 1)[0].split()
        if len(parts) >= 2 and parts[0] == "nameserver":
            servers.append(parts[1])
        elif parts and parts[0] in ("search", "domain"):
            search.extend(parts[1:])
    return servers, search


def format_resolved_dns(entries) -> list[tuple[str, str]]:
    """resolve1 Manager.DNS is a(iiay): (ifindex, family, address-bytes)."""
    out = []
    for ifindex, family, addr in entries:
        try:
            ip = str(ipaddress.ip_address(bytes(addr)))
        except ValueError:
            continue
        out.append((ip, "All connections" if ifindex == 0 else f"Adapter #{ifindex}"))
    return out


def build_dns(resolv_text: str | None, resolved_entries, resolved_error: str | None) -> Result:
    servers, search = parse_resolv_conf(resolv_text or "")
    stub = servers and all(s.startswith("127.0.0.5") for s in servers)
    rows: list[tuple[str, str]] = []
    if stub:
        rows = format_resolved_dns(resolved_entries) if resolved_entries is not None else []
        source = "systemd-resolved"
    else:
        rows = [(s, "All connections") for s in servers]
        source = "/etc/resolv.conf"
    if not rows:
        msg = "No DNS servers are configured; websites cannot be found by name."
        if stub and resolved_error:
            msg = "DNS is handled by systemd-resolved, which could not be asked for its servers."
        return Result(Status.WARNING if not stub else Status.UNKNOWN, msg,
                      (KeyValue("Details", (("Source", source), ("Error", resolved_error or "—"))),))
    pairs = [("Managed by", "systemd-resolved" if stub else "Network settings (resolv.conf)")]
    if search:
        pairs.append(("Search domains", ", ".join(search)))
    return Result(Status.OK, f"{len(rows)} DNS server{'s' if len(rows) != 1 else ''} configured.",
                  (Table("DNS servers", ("Server", "Used for"), tuple(rows)), KeyValue("Details", tuple(pairs))))


def run_dns(_params, ctx) -> Result:
    resolv = ctx.files.read("etc/resolv.conf")
    entries, err = None, None
    try:
        entries = ctx.system_bus.get_property(RESOLVED, "/org/freedesktop/resolve1",
                                              "org.freedesktop.resolve1.Manager", "DNS")
    except DBusUnavailable as exc:
        err = str(exc)
    r = build_dns(resolv, entries, err)
    return Result(r.status, r.summary, r.sections,
                  technical="read /etc/resolv.conf; D-Bus org.freedesktop.resolve1 Manager.DNS")


# ---------------------------------------------------------------- connectivity

NM = "org.freedesktop.NetworkManager"
_CONNECTIVITY = {
    0: ("Unknown", Status.UNKNOWN, "Connection status is unknown (checking may be turned off)."),
    1: ("No connection", Status.FAILED, "This computer is not connected to any network."),
    2: ("Sign-in page", Status.WARNING, "A sign-in page (e.g. hotel or café Wi-Fi) is blocking the internet."),
    3: ("Limited", Status.WARNING, "Connected to a network, but the internet cannot be reached."),
    4: ("Connected", Status.OK, "Connected to the internet."),
}


def build_connectivity(value: int, check_enabled: bool | None, check_available: bool | None = True) -> Result:
    label, st, summary = _CONNECTIVITY.get(int(value), _CONNECTIVITY[0])
    if int(value) == 4 and (check_enabled is False or check_available is False):
        # With checks off, NetworkManager says "connected" whenever a network is up.
        label, st = "Not checked", Status.UNKNOWN
        summary = ("Connected to a network. Whether the internet can be reached was not checked: "
                   "NetworkManager's connection checks are off.")
    pairs = (("Internet", label),
             ("Automatic connection checks", {True: "On", False: "Off", None: "Unknown"}[check_enabled]))
    return Result(st, summary, (KeyValue("Connection", pairs),))


def run_connectivity(_params, ctx) -> Result:
    technical = ("D-Bus: org.freedesktop.NetworkManager properties Connectivity, ConnectivityCheckEnabled, "
                 "ConnectivityCheckAvailable")
    try:
        props = ctx.system_bus.get_all(NM, "/org/freedesktop/NetworkManager", NM)
    except DBusUnavailable as exc:
        return dbus_unavailable(exc, "NetworkManager", technical)
    r = build_connectivity(props.get("Connectivity", 0), props.get("ConnectivityCheckEnabled"),
                           props.get("ConnectivityCheckAvailable"))
    return Result(r.status, r.summary, r.sections, technical=technical)


def register(reg: Registry) -> None:
    reg.register(Operation(
        id="network.adapters", title="Show Network Adapters", category=Category.NETWORK,
        summary="Lists your wired, Wi-Fi and VPN network adapters and whether each one is connected.",
        risk=RiskLevel.READ_ONLY, effects=(Effect.READS_NETWORK_STATE,), run=run_adapters,
        technical="ip " + " ".join(IP_ARGS), keywords=("network", "ethernet", "wifi", "adapter", "nic")))
    reg.register(Operation(
        id="network.ip", title="Show IP Addresses", category=Category.NETWORK,
        summary="Shows the network (IP) addresses this computer has, and whether each is reachable from your "
                "home network or the internet.",
        risk=RiskLevel.READ_ONLY, effects=(Effect.READS_NETWORK_STATE,), run=run_ip,
        technical="ip " + " ".join(IP_ARGS), keywords=("ip", "address", "ipconfig", "ifconfig")))
    reg.register(Operation(
        id="network.dns", title="Show DNS Settings", category=Category.NETWORK,
        summary="Shows which DNS servers turn website names into addresses for this computer.",
        risk=RiskLevel.READ_ONLY, effects=(Effect.READS_NETWORK_STATE,), run=run_dns,
        technical="/etc/resolv.conf, systemd-resolved", keywords=("dns", "resolver", "nameserver")))
    reg.register(Operation(
        id="network.connectivity", title="Check Internet Connection", category=Category.NETWORK,
        summary="Shows whether this computer can reach the internet, using the result of NetworkManager's "
                "most recent check.",
        risk=RiskLevel.READ_ONLY, effects=(Effect.READS_NETWORK_STATE,), run=run_connectivity,
        technical="NetworkManager over D-Bus", keywords=("internet", "online", "connection", "ping", "offline")))
