"""Proveedor de aplicaciones Flatpak (instalaciones de usuario y de sistema)."""

from __future__ import annotations

import glob
import os
import shutil
import subprocess
from pathlib import Path

from . import desktop_entry
from .models import AppItem, SOURCE_FLATPAK
from .util import (
    clean_env,
    combined_output,
    normalize_flatpak_size,
    run_capture,
    tail_lines,
    valid_flatpak_id,
)

FLATPAK = shutil.which("flatpak") or "/usr/bin/flatpak"
SYSTEM_EXPORTS_DIR = Path("/var/lib/flatpak/exports/share")


def _flatpak_binary() -> str | None:
    return FLATPAK if os.path.exists(FLATPAK) else None


def _user_exports_dir(home: Path) -> Path:
    return home / ".local" / "share" / "flatpak" / "exports" / "share"


def _load_exported_entry(app_id: str, installation: str, home: Path) -> desktop_entry.DesktopEntry | None:
    exports = _user_exports_dir(home) if installation == "user" else SYSTEM_EXPORTS_DIR
    apps_dir = exports / "applications"
    direct = apps_dir / f"{app_id}.desktop"
    if direct.is_file():
        return desktop_entry.parse_desktop_file(str(direct))
    for path in sorted(glob.glob(str(apps_dir / "*.desktop"))):
        entry = desktop_entry.parse_desktop_file(path)
        if entry is not None and entry.raw.get("X-Flatpak") == app_id:
            return entry
    return None


def scan_apps(home: str | Path | None = None) -> list[AppItem]:
    """Lista las aplicaciones Flatpak instaladas (no runtimes)."""
    binary = _flatpak_binary()
    if binary is None:
        return []
    home_path = Path(home) if home is not None else Path.home()
    proc = run_capture(
        [binary, "list", "--app", "--columns=application,name,version,installation,size,origin"],
        timeout=60,
    )
    if proc.returncode != 0:
        raise RuntimeError(tail_lines(combined_output(proc), 2, 300) or "flatpak list falló")

    items: list[AppItem] = []
    for line in proc.stdout.splitlines():
        if not line.strip():
            continue
        columns = line.split("\t")
        columns += [""] * (6 - len(columns))
        app_id, fallback_name, version, installation, raw_size, origin = columns[:6]
        app_id = app_id.strip()
        installation = installation.strip()
        if not app_id or installation not in ("user", "system"):
            continue
        entry = _load_exported_entry(app_id, installation, home_path)
        name = entry.name if entry and entry.name else (fallback_name.strip() or app_id)
        summary = (entry.comment if entry and entry.comment else "") or "Aplicación Flatpak"
        icon = (entry.icon if entry and entry.icon else "") or app_id
        items.append(
            AppItem(
                id=f"flatpak:{installation}:{app_id}",
                source=SOURCE_FLATPAK,
                name=name,
                identifier=app_id,
                summary=summary,
                icon=icon,
                version=version.strip(),
                size_label=normalize_flatpak_size(raw_size),
                removable=True,
                details={"app_id": app_id, "installation": installation, "origin": origin.strip()},
            )
        )
    return items


def uninstall(app_ids: list[str], installation: str, timeout: float = 600) -> subprocess.CompletedProcess[str]:
    """Desinstala apps Flatpak de una instalación concreta."""
    cleaned = list(dict.fromkeys(a for a in app_ids if a))
    for app_id in cleaned:
        if not valid_flatpak_id(app_id):
            raise ValueError(f"Identificador Flatpak no válido: {app_id!r}")
    if installation not in ("user", "system"):
        raise ValueError("Instalación Flatpak desconocida")
    if not cleaned:
        raise ValueError("No hay aplicaciones que desinstalar")
    binary = _flatpak_binary()
    if binary is None:
        raise RuntimeError("Flatpak no está instalado")
    scope = "--user" if installation == "user" else "--system"
    if installation == "user":
        command = [binary, "uninstall", "--noninteractive", "-y", scope, *cleaned]
    else:
        pkexec = shutil.which("pkexec") or "/usr/bin/pkexec"
        command = [pkexec, "/usr/bin/env", "LC_ALL=C", binary, "uninstall", "--noninteractive", "-y", scope, *cleaned]
    return run_capture(command, timeout=timeout, env=clean_env())


def is_installed(app_id: str, installation: str, timeout: float = 30) -> bool:
    """Comprueba si la app sigue presente en la instalación indicada."""
    binary = _flatpak_binary()
    if binary is None or not valid_flatpak_id(app_id):
        return False
    scope = "--user" if installation == "user" else "--system"
    try:
        proc = run_capture(
            [binary, "info", scope, app_id],
            env=clean_env({"LC_ALL": "C"}),
            timeout=timeout,
        )
    except (OSError, subprocess.SubprocessError):
        return True  # ante la duda, no dar por desinstalado
    return proc.returncode == 0
