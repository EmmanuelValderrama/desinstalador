#!/usr/bin/env python3
"""Ancla «Desinstalador» al dock de GNOME.

Añade «com.emanuel.Desinstalador.desktop» a la lista de favoritos de GNOME Shell
(que es la que usan el dock del escritorio y Dash to Dock), sin duplicarlo.
Es idempotente: si ya está anclado, no cambia nada.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

PROJECT_DIR = Path(__file__).resolve().parent.parent
if str(PROJECT_DIR) not in sys.path:
    sys.path.insert(0, str(PROJECT_DIR))

from app import APP_ID  # noqa: E402

DESKTOP_ID = f"{APP_ID}.desktop"
SCHEMA_ID = "org.gnome.shell"
KEY = "favorite-apps"


def with_pinned(favorites: list[str], desktop_id: str = DESKTOP_ID) -> list[str]:
    """Devuelve la lista de favoritos con `desktop_id`; si ya está, no la altera."""
    result = list(favorites)
    if desktop_id in result:
        return result
    result.append(desktop_id)
    return result


def desktop_file_candidates(
    home: Path, *, data_home: str | None = None, data_dirs: str | None = None
) -> list[Path]:
    """Rutas XDG donde puede estar el lanzador (instalación de usuario o .deb)."""
    data_home_path = Path(data_home) if data_home else home / ".local" / "share"
    candidates = [data_home_path / "applications" / DESKTOP_ID]
    dirs = data_dirs if data_dirs is not None else "/usr/local/share:/usr/share"
    for entry in dirs.split(":"):
        if entry:
            candidate = Path(entry) / "applications" / DESKTOP_ID
            if candidate not in candidates:
                candidates.append(candidate)
    return candidates


def find_desktop_file(
    home: Path | None = None, *, data_home: str | None = None, data_dirs: str | None = None
) -> Path | None:
    """Devuelve el primer lanzador instalado (prefiere el del usuario)."""
    home_path = Path.home() if home is None else Path(home)
    for candidate in desktop_file_candidates(home_path, data_home=data_home, data_dirs=data_dirs):
        if candidate.is_file():
            return candidate
    return None


def main() -> int:
    try:
        import gi

        gi.require_version("Gio", "2.0")
        from gi.repository import Gio
    except Exception as exc:  # noqa: BLE001
        print(f"Error: no se pudo cargar Gio ({exc}).", file=sys.stderr)
        return 1

    source = Gio.SettingsSchemaSource.get_default()
    schema = source.lookup(SCHEMA_ID, True) if source is not None else None
    if schema is None or KEY not in schema.list_keys():
        print(
            f"Error: no se encontró el esquema de configuración «{SCHEMA_ID}» con la clave «{KEY}».",
            file=sys.stderr,
        )
        return 1

    desktop_file = find_desktop_file(
        data_home=os.environ.get("XDG_DATA_HOME") or None,
        data_dirs=os.environ.get("XDG_DATA_DIRS") or None,
    )
    if desktop_file is None:
        print(
            f"Error: no se encontró {DESKTOP_ID} en las carpetas de aplicaciones del usuario ni del sistema. "
            "Ejecuta antes: python3 scripts/install_user.py (o instala el paquete .deb).",
            file=sys.stderr,
        )
        return 1

    settings = Gio.Settings.new(SCHEMA_ID)
    current = list(settings.get_strv(KEY))
    updated = with_pinned(current)
    if updated != current:
        settings.set_strv(KEY, updated)
        Gio.Settings.sync()

    # Releer desde una instancia nueva para verificar que el cambio se aplicó.
    verified = list(Gio.Settings.new(SCHEMA_ID).get_strv(KEY))
    if DESKTOP_ID not in verified:
        print("Error: no se pudo verificar el anclaje en el dock.", file=sys.stderr)
        return 1

    if updated == current:
        print(f"«{DESKTOP_ID}» ya estaba anclado en el dock; no se hicieron cambios.")
    else:
        print(f"«{DESKTOP_ID}» anclado en el dock.")
    print("Favoritos actuales: " + ", ".join(verified))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
