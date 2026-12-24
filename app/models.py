"""Modelos de datos compartidos por los proveedores y la interfaz."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

SOURCE_APT = "apt"
SOURCE_FLATPAK = "flatpak"
SOURCE_LOCAL = "local"
SOURCE_STEAM = "steam"

# Orden en el que se muestran las fuentes en la interfaz.
SOURCE_ORDER = (SOURCE_APT, SOURCE_FLATPAK, SOURCE_LOCAL, SOURCE_STEAM)

SOURCE_BADGES = {
    SOURCE_APT: "APT",
    SOURCE_FLATPAK: "Flatpak",
    SOURCE_LOCAL: "Local",
    SOURCE_STEAM: "Steam",
}

GROUP_TITLES = {
    SOURCE_APT: "Paquetes APT",
    SOURCE_FLATPAK: "Aplicaciones Flatpak",
    SOURCE_LOCAL: "Aplicaciones locales",
    SOURCE_STEAM: "Accesos directos de Steam",
}


@dataclass
class AppItem:
    """Una aplicación instalada que puede mostrarse en el catálogo."""

    id: str
    source: str
    name: str
    identifier: str = ""
    summary: str = ""
    icon: str | None = None
    version: str = ""
    size_label: str = ""
    removable: bool = True
    not_removable_reason: str = ""
    details: dict[str, Any] = field(default_factory=dict)

    def to_public_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "source": self.source,
            "name": self.name,
            "identifier": self.identifier,
            "summary": self.summary,
            "icon": self.icon,
            "version": self.version,
            "size_label": self.size_label,
            "removable": self.removable,
            "not_removable_reason": self.not_removable_reason,
            "details": self.details,
        }
