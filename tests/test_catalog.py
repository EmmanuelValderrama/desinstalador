"""Pruebas del catálogo unificado."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

PROJECT_DIR = Path(__file__).resolve().parent.parent
if str(PROJECT_DIR) not in sys.path:
    sys.path.insert(0, str(PROJECT_DIR))

from app import catalog  # noqa: E402
from app.models import AppItem, SOURCE_APT, SOURCE_FLATPAK, SOURCE_LOCAL, SOURCE_STEAM  # noqa: E402


def item(app_id: str, source: str, name: str) -> AppItem:
    return AppItem(id=app_id, source=source, name=name)


class CatalogTests(unittest.TestCase):
    def test_provider_failure_becomes_warning(self):
        def broken():
            raise RuntimeError("flatpak no responde")

        providers = [
            ("APT", lambda: [item("apt:b", SOURCE_APT, "Beta"), item("apt:a", SOURCE_APT, "alfa")]),
            ("Flatpak", broken),
            ("Locales", lambda: []),
        ]
        result = catalog.scan_installed_apps(providers)
        self.assertEqual([a.name for a in result.apps], ["alfa", "Beta"])
        self.assertEqual(result.warnings, ["Flatpak: flatpak no responde"])

    def test_sorted_by_source_then_name_and_deduplicated(self):
        providers = [
            ("APT", lambda: [item("apt:z", SOURCE_APT, "Zeta"), item("dup", SOURCE_APT, "Duplicada")]),
            ("Flatpak", lambda: [item("flatpak:u:x", SOURCE_FLATPAK, "app"), item("dup", SOURCE_FLATPAK, "Otra")]),
            ("Locales", lambda: [item("local:1", SOURCE_LOCAL, "Local")]),
        ]
        result = catalog.scan_installed_apps(providers)
        self.assertEqual([a.id for a in result.apps], ["dup", "apt:z", "flatpak:u:x", "local:1"])
        self.assertEqual(result.apps[0].source, SOURCE_APT)
        self.assertEqual(result.warnings, [])

    def test_removable_apps_excludes_locked_and_steam(self):
        apps = [
            item("apt:vlc", SOURCE_APT, "VLC"),
            AppItem(
                id="apt:nautilus",
                source=SOURCE_APT,
                name="Archivos",
                removable=False,
                not_removable_reason="Componente esencial del sistema",
            ),
            AppItem(
                id="steam:1",
                source=SOURCE_STEAM,
                name="Juego de Steam",
                removable=False,
                not_removable_reason="Los juegos de Steam se desinstalan desde Steam",
            ),
            item("flatpak:u:org.example.App", SOURCE_FLATPAK, "Ejemplo"),
            item("local:web:abc", SOURCE_LOCAL, "Web"),
        ]
        visible = catalog.removable_apps(apps)
        self.assertEqual([a.id for a in visible], ["apt:vlc", "flatpak:u:org.example.App", "local:web:abc"])
        self.assertTrue(all(a.removable for a in visible))
        # El catálogo original no se modifica.
        self.assertEqual(len(apps), 5)


if __name__ == "__main__":
    unittest.main()
