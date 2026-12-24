#!/usr/bin/env python3
"""Construye el paquete Debian (.deb) de «Desinstalador» sin herramientas extra.

Uso:
    python3 scripts/build_deb.py [--output-dir CARPETA]

Genera `dist/desinstalador_<versión>_all.deb` usando solo `dpkg-deb` (no
necesita debhelper, fakeroot ni conexión a red). El paquete es
«Architecture: all» e instala:

  - /usr/lib/desinstalador/         código, lanzador y pin_to_dock.py
  - /usr/bin/desinstalador          enlace al lanzador
  - /usr/share/applications/…       lanzador .desktop
  - /usr/share/icons/hicolor/…      icono en 16, 24, 32, 48, 64, 128, 256 y 512 px
  - /usr/share/doc/desinstalador/   README, copyright y changelog

El código y los iconos se toman del proyecto; los iconos del paquete se
actualizan al ejecutar `scripts/set_logo.py`.
"""

from __future__ import annotations

import argparse
import gzip
import hashlib
import shutil
import subprocess
import sys
import tempfile
from email.utils import formatdate
from pathlib import Path

PROJECT_DIR = Path(__file__).resolve().parent.parent
if str(PROJECT_DIR) not in sys.path:
    sys.path.insert(0, str(PROJECT_DIR))

from app import APP_ID, APP_NAME, APP_VERSION  # noqa: E402

PACKAGE = "desinstalador"
DESKTOP_ID = f"{APP_ID}.desktop"
ARCHITECTURE = "all"
MAINTAINER = "Emmanuel Valderrama <emanuelvalderrama234@gmail.com>"
HOMEPAGE = "https://github.com/EmmanuelValderrama/desinstalador"
LAUNCHER_PATH = "/usr/bin/desinstalador"
ICON_SIZES = (16, 24, 32, 48, 64, 128, 256, 512)
DEPENDS = (
    "apt, dpkg, pkexec | policykit-1, python3 (>= 3.10), python3-gi, "
    "gir1.2-gtk-4.0, gir1.2-adw-1 (>= 1.5)"
)


class BuildError(RuntimeError):
    """Error al construir el paquete .deb."""


def package_filename() -> str:
    return f"{PACKAGE}_{APP_VERSION}_{ARCHITECTURE}.deb"


def desktop_entry_text(exec_path: str = LAUNCHER_PATH) -> str:
    return (
        "[Desktop Entry]\n"
        "Type=Application\n"
        "Version=1.0\n"
        f"Name={APP_NAME}\n"
        "Comment=Revisa y desinstala las aplicaciones instaladas en tu equipo\n"
        f"Exec={exec_path}\n"
        f"Icon={APP_ID}\n"
        "Terminal=false\n"
        "Categories=Settings;PackageManager;\n"
        "StartupNotify=true\n"
        f"StartupWMClass={APP_ID}\n"
        "X-Desinstalador-Self=true\n"
    )


def control_text(installed_size_kb: int) -> str:
    return (
        f"Package: {PACKAGE}\n"
        f"Version: {APP_VERSION}\n"
        f"Architecture: {ARCHITECTURE}\n"
        f"Maintainer: {MAINTAINER}\n"
        f"Installed-Size: {installed_size_kb}\n"
        f"Depends: {DEPENDS}\n"
        "Recommends: flatpak\n"
        "Section: admin\n"
        "Priority: optional\n"
        f"Homepage: {HOMEPAGE}\n"
        f"Description: {APP_NAME}: desinstala apps en Debian, Ubuntu, Mint y otros .deb\n"
        " Lista las aplicaciones instaladas de APT, Flatpak y las instalaciones\n"
        " locales del usuario, y permite seleccionar varias y desinstalarlas de\n"
        " una vez con confirmación previa y simulación de APT.\n"
        " .\n"
        " Interfaz GTK 4 + libadwaita en español, para Debian, Ubuntu, Linux Mint\n"
        " y otras distribuciones que soporten paquetes .deb. La aplicación no\n"
        " registra demonios, tareas programadas, hooks de APT ni autoarranque.\n"
    )


def postinst_text() -> str:
    return (
        "#!/bin/sh\n"
        "set -e\n"
        "\n"
        'case "$1" in\n'
        "    configure|abort-upgrade|abort-remove|abort-deconfigure)\n"
        "        if command -v update-desktop-database >/dev/null 2>&1; then\n"
        "            update-desktop-database -q /usr/share/applications || true\n"
        "        fi\n"
        "        if command -v gtk-update-icon-cache >/dev/null 2>&1; then\n"
        "            gtk-update-icon-cache -q -t -f /usr/share/icons/hicolor || true\n"
        "        fi\n"
        "        ;;\n"
        "esac\n"
        "\n"
        "exit 0\n"
    )


def postrm_text() -> str:
    return (
        "#!/bin/sh\n"
        "set -e\n"
        "\n"
        'case "$1" in\n'
        "    remove|purge|abort-install|abort-upgrade)\n"
        "        if command -v update-desktop-database >/dev/null 2>&1; then\n"
        "            update-desktop-database -q /usr/share/applications || true\n"
        "        fi\n"
        "        if command -v gtk-update-icon-cache >/dev/null 2>&1; then\n"
        "            gtk-update-icon-cache -q -t -f /usr/share/icons/hicolor || true\n"
        "        fi\n"
        "        ;;\n"
        "esac\n"
        "\n"
        "exit 0\n"
    )


def copyright_text() -> str:
    return (
        f"{APP_NAME} {APP_VERSION}\n"
        "\n"
        "Copyright (c) 2026 Emmanuel Valderrama\n"
        "Todos los derechos reservados.\n"
        "\n"
        f"Código fuente: {HOMEPAGE}\n"
        "\n"
        'Este programa se distribuye "tal cual", sin garantía de ningún tipo.\n'
    )


def changelog_text() -> str:
    stamp = formatdate(localtime=False)
    return (
        f"{PACKAGE} ({APP_VERSION}) unstable; urgency=medium\n"
        "\n"
        "  * Oculta de la interfaz las aplicaciones no desinstalables (paquetes\n"
        "    esenciales protegidos y accesos directos de Steam) y el filtro Steam.\n"
        "  * Compatibilidad con Debian, Ubuntu, Linux Mint y otras distribuciones\n"
        "    que soporten paquetes .deb.\n"
        "  * Dependencias: pkexec | policykit-1 y gir1.2-adw-1 (>= 1.5).\n"
        "\n"
        f" -- {MAINTAINER}  {stamp}\n"
    )


def _copy_file(src: Path, dst: Path, mode: int = 0o644) -> None:
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(src, dst)
    dst.chmod(mode)


def _check_sources(project: Path) -> None:
    required = [
        project / "desinstalador.py",
        project / "bin" / "desinstalador",
        project / "app" / "__init__.py",
        project / "scripts" / "pin_to_dock.py",
        project / "README.md",
    ]
    required.extend(
        project / "assets" / "icons" / "hicolor" / f"{size}x{size}" / "apps" / f"{APP_ID}.png"
        for size in ICON_SIZES
    )
    missing = [str(path.relative_to(project)) for path in required if not path.is_file()]
    if missing:
        raise BuildError(
            "Faltan archivos necesarios para el paquete: "
            + ", ".join(missing)
            + ". Si faltan los iconos, ejecuta antes: python3 scripts/set_logo.py <logo>"
        )


def _stage_tree(tree: Path, project: Path) -> None:
    _check_sources(project)

    app_dest = tree / "usr" / "lib" / "desinstalador" / "app"
    _copy_file(project / "desinstalador.py", tree / "usr" / "lib" / "desinstalador" / "desinstalador.py")
    for source in sorted((project / "app").glob("*.py")):
        _copy_file(source, app_dest / source.name)
    _copy_file(
        project / "bin" / "desinstalador",
        tree / "usr" / "lib" / "desinstalador" / "bin" / "desinstalador",
        mode=0o755,
    )
    _copy_file(
        project / "scripts" / "pin_to_dock.py",
        tree / "usr" / "lib" / "desinstalador" / "scripts" / "pin_to_dock.py",
        mode=0o755,
    )

    bin_dir = tree / "usr" / "bin"
    bin_dir.mkdir(parents=True, exist_ok=True)
    (bin_dir / "desinstalador").symlink_to("../lib/desinstalador/bin/desinstalador")

    desktop_path = tree / "usr" / "share" / "applications" / DESKTOP_ID
    desktop_path.parent.mkdir(parents=True, exist_ok=True)
    desktop_path.write_text(desktop_entry_text(), encoding="utf-8")
    desktop_path.chmod(0o644)

    for size in ICON_SIZES:
        src = project / "assets" / "icons" / "hicolor" / f"{size}x{size}" / "apps" / f"{APP_ID}.png"
        dst = tree / "usr" / "share" / "icons" / "hicolor" / f"{size}x{size}" / "apps" / f"{APP_ID}.png"
        _copy_file(src, dst)

    doc_dir = tree / "usr" / "share" / "doc" / PACKAGE
    _copy_file(project / "README.md", doc_dir / "README.md")
    (doc_dir / "copyright").write_text(copyright_text(), encoding="utf-8")
    (doc_dir / "copyright").chmod(0o644)
    (doc_dir / "changelog.Debian.gz").write_bytes(
        gzip.compress(changelog_text().encode("utf-8"), mtime=0)
    )
    (doc_dir / "changelog.Debian.gz").chmod(0o644)


def _regular_files(root: Path) -> list[Path]:
    files = []
    for path in sorted(root.rglob("*")):
        if not path.is_file() or path.is_symlink():
            continue
        if path.relative_to(root).parts[0] == "DEBIAN":
            continue
        files.append(path)
    return files


def _installed_size_kb(root: Path) -> int:
    total = sum(path.stat().st_size for path in _regular_files(root))
    return (total + 1023) // 1024


def _write_control(tree: Path, installed_size_kb: int) -> None:
    control_dir = tree / "DEBIAN"
    control_dir.mkdir(parents=True, exist_ok=True)
    control_path = control_dir / "control"
    control_path.write_text(control_text(installed_size_kb), encoding="utf-8")
    control_path.chmod(0o644)
    for name, content in (("postinst", postinst_text()), ("postrm", postrm_text())):
        path = control_dir / name
        path.write_text(content, encoding="utf-8")
        path.chmod(0o755)


def _write_md5sums(tree: Path, control_dir: Path) -> None:
    lines = []
    for path in _regular_files(tree):
        digest = hashlib.md5(path.read_bytes()).hexdigest()
        relative = path.relative_to(tree).as_posix()
        lines.append(f"{digest}  {relative}\n")
    md5_path = control_dir / "md5sums"
    md5_path.write_text("".join(lines), encoding="utf-8")
    md5_path.chmod(0o644)


def _normalize_permissions(tree: Path) -> None:
    """Fija permisos deterministas (0755 dirs/ejecutables, 0644 resto) antes de empaquetar."""
    for path in [tree, *tree.rglob("*")]:
        if path.is_symlink():
            continue
        if path.is_dir():
            path.chmod(0o755)
        elif path.is_file():
            executable = path.stat().st_mode & 0o111
            path.chmod(0o755 if executable else 0o644)


def build_deb(
    output_dir: str | Path | None = None, *, project_dir: str | Path = PROJECT_DIR
) -> Path:
    """Construye el .deb y devuelve su ruta."""
    project = Path(project_dir).resolve()
    out_dir = Path(output_dir).resolve() if output_dir is not None else project / "dist"
    dpkg_deb = shutil.which("dpkg-deb")
    if not dpkg_deb:
        raise BuildError("No se encontró dpkg-deb. Instala el paquete dpkg.")

    _check_sources(project)
    out_dir.mkdir(parents=True, exist_ok=True)
    output = out_dir / package_filename()

    with tempfile.TemporaryDirectory(prefix="desinstalador-deb-") as tmp:
        tree = Path(tmp) / "tree"
        tree.mkdir()
        _stage_tree(tree, project)
        control_dir = tree / "DEBIAN"
        control_dir.mkdir()
        _write_control(tree, _installed_size_kb(tree))
        _write_md5sums(tree, control_dir)
        _normalize_permissions(tree)

        if output.exists():
            output.unlink()
        cmd = [dpkg_deb, "--root-owner-group", "--build", str(tree), str(output)]
        try:
            proc = subprocess.run(cmd, capture_output=True, text=True, errors="replace")
        except OSError as exc:
            raise BuildError(f"No se pudo ejecutar dpkg-deb: {exc}") from exc
        if proc.returncode != 0:
            raise BuildError(f"dpkg-deb falló: {(proc.stderr or proc.stdout).strip()}")
    return output


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Construye el paquete .deb de Desinstalador usando solo dpkg-deb."
    )
    parser.add_argument(
        "--output-dir",
        default=None,
        help="carpeta de salida del .deb (por defecto: dist/ dentro del proyecto)",
    )
    args = parser.parse_args(argv)

    try:
        deb = build_deb(args.output_dir)
    except (BuildError, OSError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1

    print(f"Paquete .deb creado: {deb}")
    print(f"Instalar con: sudo apt install {deb}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
