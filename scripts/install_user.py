#!/usr/bin/env python3
"""Instala «Desinstalador» para el usuario actual.

No toca nada fuera del directorio personal ni del proyecto:
  - enlace ~/.local/bin/desinstalador -> <proyecto>/bin/desinstalador
  - lanzador ~/.local/share/applications/com.emanuel.Desinstalador.desktop
  - iconos del logo incluido en assets/icons/ (o el provisional SVG si no hay logo)
    solo si el usuario aún no tiene ningún icono PNG instalado
  - actualiza las cachés de escritorio e iconos del usuario (si es posible)
"""

from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
from pathlib import Path

PROJECT_DIR = Path(__file__).resolve().parent.parent
if str(PROJECT_DIR) not in sys.path:
    sys.path.insert(0, str(PROJECT_DIR))

from app import APP_ID, APP_NAME  # noqa: E402

DESKTOP_ID = f"{APP_ID}.desktop"
_SPECIAL_EXEC_CHARS = set(' \t\n"\'\\><~|&;$*?#()`')


class InstallError(RuntimeError):
    """Error al instalar el lanzador del usuario."""


def _run_best_effort(args: list[str]) -> None:
    try:
        subprocess.run(
            args,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            stdin=subprocess.DEVNULL,
            timeout=30,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        pass


def exec_quote(path: str) -> str:
    """Entrecomilla una ruta para la clave Exec de un .desktop según la especificación."""
    if not any(char in _SPECIAL_EXEC_CHARS for char in path):
        return path
    escaped = (
        path.replace("\\", "\\\\")
        .replace('"', '\\"')
        .replace("`", "\\`")
        .replace("$", "\\$")
    )
    return f'"{escaped}"'


def desktop_entry_text(exec_path: str) -> str:
    return (
        "[Desktop Entry]\n"
        "Type=Application\n"
        "Version=1.0\n"
        f"Name={APP_NAME}\n"
        "Comment=Revisa y desinstala las aplicaciones instaladas en tu equipo\n"
        f"Exec={exec_quote(exec_path)}\n"
        f"Icon={APP_ID}\n"
        "Terminal=false\n"
        "Categories=Settings;PackageManager;\n"
        "StartupNotify=true\n"
        f"StartupWMClass={APP_ID}\n"
        "X-Desinstalador-Self=true\n"
    )


def _has_installed_logo(icons_dir: Path) -> bool:
    return any(icons_dir.glob(f"hicolor/*/apps/{APP_ID}.png"))


def install(home: str | Path, *, project_dir: str | Path = PROJECT_DIR, force: bool = False) -> list[Path]:
    """Realiza la instalación de usuario y devuelve las rutas creadas o actualizadas."""
    home_path = Path(home).expanduser().resolve()
    project = Path(project_dir).resolve()
    launcher_src = project / "bin" / "desinstalador"
    placeholder = project / "assets" / "icon.svg"
    if not launcher_src.is_file() or not (project / "desinstalador.py").is_file():
        raise InstallError(f"No se encontró el proyecto completo en {project}.")
    launcher_src.chmod(launcher_src.stat().st_mode | 0o111)

    bin_dir = home_path / ".local" / "bin"
    apps_dir = home_path / ".local" / "share" / "applications"
    icons_dir = home_path / ".local" / "share" / "icons"
    for directory in (bin_dir, apps_dir, icons_dir / "hicolor" / "scalable" / "apps"):
        directory.mkdir(parents=True, exist_ok=True)

    created: list[Path] = []

    # 1. Enlace del lanzador
    bin_link = bin_dir / "desinstalador"
    if bin_link.is_symlink() or bin_link.exists():
        same_target = bin_link.is_symlink() and bin_link.resolve() == launcher_src.resolve()
        if not same_target:
            if not force:
                raise InstallError(
                    f"Ya existe {bin_link} y no apunta a este proyecto. Revísalo o usa --force para reemplazarlo."
                )
            if bin_link.is_dir() and not bin_link.is_symlink():
                raise InstallError(f"{bin_link} es un directorio; no se reemplaza.")
            bin_link.unlink()
    if not bin_link.is_symlink():
        bin_link.symlink_to(launcher_src)
    created.append(bin_link)

    # 2. Lanzador .desktop
    desktop_path = apps_dir / DESKTOP_ID
    desktop_path.write_text(desktop_entry_text(str(bin_link)), encoding="utf-8")
    desktop_path.chmod(0o644)
    created.append(desktop_path)

    # 3. Iconos: logo incluido en el proyecto o, si no hay, icono provisional.
    #    Nunca pisa un logo PNG ya instalado en el perfil del usuario.
    if not _has_installed_logo(icons_dir):
        bundled_icons = sorted(
            (project / "assets" / "icons" / "hicolor").glob(f"*/apps/{APP_ID}.png")
        )
        if bundled_icons:
            for source_icon in bundled_icons:
                relative = source_icon.relative_to(project / "assets" / "icons")
                icon_target = icons_dir / relative
                icon_target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(source_icon, icon_target)
                created.append(icon_target)
            old_placeholder = icons_dir / "hicolor" / "scalable" / "apps" / f"{APP_ID}.svg"
            if old_placeholder.is_file():
                old_placeholder.unlink()
        else:
            icon_target = icons_dir / "hicolor" / "scalable" / "apps" / f"{APP_ID}.svg"
            if placeholder.is_file():
                shutil.copyfile(placeholder, icon_target)
                created.append(icon_target)

    # 4. Cachés del usuario (sin efectos si las herramientas no están)
    db_tool = shutil.which("update-desktop-database")
    if db_tool:
        _run_best_effort([db_tool, str(apps_dir)])
    cache_tool = shutil.which("gtk-update-icon-cache")
    if cache_tool:
        _run_best_effort([cache_tool, "-f", "-t", str(icons_dir / "hicolor")])

    return created


def validate_desktop_file(path: Path) -> tuple[bool, str]:
    """Valida el .desktop con desktop-file-validate si está disponible."""
    tool = shutil.which("desktop-file-validate")
    if not tool:
        return True, "desktop-file-validate no está disponible; no se validó."
    try:
        proc = subprocess.run(
            [tool, str(path)],
            capture_output=True,
            text=True,
            errors="replace",
            timeout=30,
            check=False,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        return True, f"No se pudo ejecutar desktop-file-validate: {exc}"
    if proc.returncode == 0:
        return True, "desktop-file-validate: sin errores."
    return False, (proc.stdout + proc.stderr).strip()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Instala Desinstalador para el usuario actual (todo en $HOME).")
    parser.add_argument("--force", action="store_true", help="reemplaza un ~/.local/bin/desinstalador existente")
    args = parser.parse_args(argv)

    home = Path.home()
    try:
        created = install(home, force=args.force)
    except (InstallError, OSError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1

    print(f"«{APP_NAME}» instalado para el usuario {home.name}:")
    for path in created:
        shown = str(path).replace(str(home), "~", 1)
        print(f"  - {shown}")

    desktop_path = home / ".local" / "share" / "applications" / DESKTOP_ID
    ok, message = validate_desktop_file(desktop_path)
    print(message)
    if not ok:
        print("Aviso: el lanzador se escribió igualmente, pero la validación reportó problemas.", file=sys.stderr)
    print("Para anclarlo al dock: python3 scripts/pin_to_dock.py")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
