"""Phase 6: which family of Linux this is, and what that means for the app. Pure.

Bazzite is the reference platform. The others share the same app; a profile only says
which system-update tool applies and how to describe the computer. Nothing here runs a
program or reads a file: `classify` takes the parsed /etc/os-release and whether
/run/ostree-booted exists.

Families with their update tool:
- Bazzite, Fedora Atomic (Silverblue, Kinoite, ...): rpm-ostree, image-based, can roll back.
- Fedora, Ubuntu, Debian: PackageKit (`pkcon`), packages updated in place, no rollback here.
- Anything else: no system-update operation; read-only operations and Flatpak still work.
"""
from __future__ import annotations

import enum
from dataclasses import dataclass

RPM_OSTREE = "rpm-ostree"
PACKAGEKIT = "packagekit"


class Family(enum.Enum):
    BAZZITE = "bazzite"
    FEDORA_ATOMIC = "fedora-atomic"
    FEDORA = "fedora"
    UBUNTU = "ubuntu"
    DEBIAN = "debian"
    OTHER = "other"


@dataclass(frozen=True)
class Profile:
    family: Family
    label: str
    system_updates: str | None  # RPM_OSTREE, PACKAGEKIT or None
    reference: bool = False

    @property
    def image_based(self) -> bool:
        return self.system_updates == RPM_OSTREE


PROFILES: dict[Family, Profile] = {
    Family.BAZZITE: Profile(Family.BAZZITE, "Bazzite", RPM_OSTREE, reference=True),
    Family.FEDORA_ATOMIC: Profile(Family.FEDORA_ATOMIC, "Fedora Atomic", RPM_OSTREE),
    Family.FEDORA: Profile(Family.FEDORA, "Fedora", PACKAGEKIT),
    Family.UBUNTU: Profile(Family.UBUNTU, "Ubuntu or a system based on it", PACKAGEKIT),
    Family.DEBIAN: Profile(Family.DEBIAN, "Debian or a system based on it", PACKAGEKIT),
    Family.OTHER: Profile(Family.OTHER, "Another Linux system", None),
}


def classify(os_release: dict[str, str], ostree_booted: bool) -> Family:
    os_id = os_release.get("ID", "").strip().lower()
    like = os_release.get("ID_LIKE", "").lower().split()
    ids = [os_id] + like
    if os_id == "bazzite" or "bazzite" in like:
        return Family.BAZZITE if ostree_booted else Family.OTHER
    if "fedora" in ids:
        return Family.FEDORA_ATOMIC if ostree_booted else Family.FEDORA
    if ostree_booted:
        return Family.OTHER  # an image-based system that is not Fedora: no assumptions
    if "ubuntu" in ids:
        return Family.UBUNTU
    if "debian" in ids:
        return Family.DEBIAN
    return Family.OTHER


def profile_for(family: Family) -> Profile:
    return PROFILES[family]


def not_image_based_message(profile: Profile) -> str:
    if profile.system_updates == PACKAGEKIT:
        return (f"This computer ({profile.label}) updates its packages in place, not as whole system "
                "versions. Use “Update System Packages” instead.")
    return f"This computer ({profile.label}) does not use image-based (rpm-ostree) updates."


def not_package_based_message(profile: Profile) -> str:
    if profile.image_based:
        return (f"This computer ({profile.label}) updates as whole system versions. "
                "Use “Update the System” instead.")
    return (f"System package updates are not supported on this computer ({profile.label}). "
            "Read-only operations and Flatpak apps still work.")
