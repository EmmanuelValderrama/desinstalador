"""Catálogo unificado de aplicaciones instaladas."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable, Iterable

from . import apt_backend, flatpak_backend, local_backend
from .models import AppItem, SOURCE_ORDER


@dataclass
class Catalog:
    apps: list[AppItem] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


Provider = tuple[str, Callable[[], list[AppItem]]]


def _default_providers() -> list[Provider]:
    return [
        ("APT", apt_backend.scan_apps),
        ("Flatpak", flatpak_backend.scan_apps),
        ("Locales", local_backend.scan_local_apps),
    ]


def _source_rank(source: str) -> int:
    try:
        return SOURCE_ORDER.index(source)
    except ValueError:
        return len(SOURCE_ORDER)


def scan_installed_apps(providers: list[Provider] | None = None) -> Catalog:
    """Ejecuta todos los proveedores; un fallo en uno no oculta los demás."""
    catalog = Catalog()
    seen_ids: set[str] = set()
    for label, provider in providers if providers is not None else _default_providers():
        try:
            items = provider()
        except Exception as exc:  # noqa: BLE001 - se informa al usuario en la UI
            catalog.warnings.append(f"{label}: {exc}")
            continue
        for item in items:
            if item.id in seen_ids:
                continue
            seen_ids.add(item.id)
            catalog.apps.append(item)
    catalog.apps.sort(key=lambda item: (_source_rank(item.source), item.name.casefold(), item.name, item.id))
    return catalog


def removable_apps(apps: Iterable[AppItem]) -> list[AppItem]:
    """Apps que la interfaz puede ofrecer para desinstalar.

    Excluye las no desinstalables desde aquí (paquetes esenciales protegidos y
    accesos directos de Steam). El catálogo y `--list` sí las conservan como
    información, pero la lista gráfica solo muestra lo que se puede quitar.
    """
    return [app for app in apps if app.removable]
