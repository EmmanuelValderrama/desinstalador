"""Proveedor de aplicaciones instaladas mediante APT/dpkg."""

from __future__ import annotations

import glob
import os
import shutil
import subprocess
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field

from . import desktop_entry
from .models import AppItem, SOURCE_APT
from .util import (
    clean_env,
    combined_output,
    human_size,
    run_capture,
    strip_arch,
    tail_lines,
    valid_dpkg_name,
)

SYSTEM_APPS_DIR = "/usr/share/applications"
DPKG_QUERY = shutil.which("dpkg-query") or "/usr/bin/dpkg-query"
APT_GET = shutil.which("apt-get") or "/usr/bin/apt-get"

# Paquetes que nunca deben desinstalarse desde esta aplicación: escritorio,
# dock, runtime de la propia app (Python/GTK/libadwaita) y gestión del sistema.
PROTECTED_PACKAGES = frozenset(
    {
        # Escritorio GNOME, sesión y dock
        "gnome-shell",
        "gnome-shell-common",
        "gnome-session",
        "gnome-session-bin",
        "gnome-session-xsession",
        "gnome-core",
        "gnome",
        "task-desktop",
        "task-gnome-desktop",
        "gdm3",
        "gnome-shell-extension-dashtodock",
        "gnome-shell-extension-ubuntu-dock",
        "ubuntu-dock",
        "gnome-control-center",
        "nautilus",
        # Runtime necesario para que esta aplicación siga funcionando
        "python3",
        "python3-gi",
        "python3-gi-cairo",
        "gir1.2-gtk-4.0",
        "gir1.2-adw-1",
        "libadwaita-1-0",
        "libgtk-4-1",
        # Gestión del sistema y del escritorio
        "apt",
        "dpkg",
        "systemd",
        "systemd-sysv",
        "libc6",
        "bash",
        "coreutils",
        "sudo",
        "pkexec",
        "policykit-1",
        "polkitd",
        "dconf-gsettings-backend",
        "xdg-desktop-portal",
        "xdg-desktop-portal-gnome",
        "xdg-desktop-portal-gtk",
    }
)


def is_protected(package: str) -> bool:
    return strip_arch(package) in PROTECTED_PACKAGES


@dataclass
class AptSimulation:
    """Resultado de `apt-get -s remove`."""

    removed: list[str] = field(default_factory=list)
    installed: list[str] = field(default_factory=list)
    protected_hits: list[str] = field(default_factory=list)
    error: str | None = None


def _installed_packages() -> dict[str, dict[str, str]]:
    """Paquetes instalados: nombre -> metadatos (versión, tamaño, resumen)."""
    fmt = "${Package}\t${db:Status-Abbrev}\t${Installed-Size}\t${Version}\t${binary:Summary}\n"
    proc = run_capture([DPKG_QUERY, "-W", f"-f={fmt}"], env=clean_env({"LC_ALL": "C"}), timeout=60)
    if proc.returncode != 0:
        raise RuntimeError(tail_lines(combined_output(proc), 2, 300) or "dpkg-query falló")
    packages: dict[str, dict[str, str]] = {}
    for line in proc.stdout.splitlines():
        parts = line.split("\t")
        if len(parts) < 5:
            continue
        raw_name, status, size, version, summary = parts[0], parts[1], parts[2], parts[3], "\t".join(parts[4:])
        if len(status.strip()) < 2 or status.strip()[1] != "i":
            continue  # solo paquetes realmente instalados (ii, hi)
        name = strip_arch(raw_name.strip())
        if not valid_dpkg_name(name):
            continue
        try:
            size_kb = int(size.strip() or "0")
        except ValueError:
            size_kb = 0
        packages[name] = {
            "version": version.strip(),
            "size_kb": str(max(size_kb, 0)),
            "summary": summary.strip(),
        }
    return packages


def _desktop_owners(paths: list[str]) -> dict[str, list[str]]:
    """Asocia cada archivo .desktop del sistema con el paquete dpkg que lo posee."""
    if not paths:
        return {}
    try:
        proc = run_capture([DPKG_QUERY, "-S", *paths], env=clean_env({"LC_ALL": "C"}), timeout=120)
    except (OSError, subprocess.SubprocessError):
        return {}
    owners: dict[str, list[str]] = {}
    for line in proc.stdout.splitlines():
        if ": " not in line:
            continue
        left, path = line.rsplit(": ", 1)
        if "diversion" in left:
            continue
        for token in left.split(", "):
            package = strip_arch(token.strip())
            if valid_dpkg_name(package):
                owners.setdefault(path, []).append(package)
    return owners


def _primary_sort_key(entry: desktop_entry.DesktopEntry, package: str) -> tuple:
    raw = entry.raw
    score = 0
    if raw.get("X-GNOME-Settings-Panel", "").strip().lower() == "true":
        score -= 100
    if entry.terminal:
        score -= 3
    if entry.categories:
        score += 2
    if entry.icon:
        score += 2
    if entry.startup_wm_class:
        score += 1
    if entry.comment:
        score += 1
    stem = entry.desktop_id[:-8].lower() if entry.desktop_id.endswith(".desktop") else entry.desktop_id.lower()
    pkg = package.lower()
    if stem == pkg:
        score += 30
    elif stem.endswith("." + pkg):
        score += 12
    elif pkg in stem:
        score += 6
    return (-score, len(entry.desktop_id), entry.desktop_id)


def scan_apps(system_apps_dir: str = SYSTEM_APPS_DIR) -> list[AppItem]:
    """Devuelve una entrada por paquete APT que tenga una app visible."""
    packages = _installed_packages()
    desktop_files = sorted(glob.glob(os.path.join(system_apps_dir, "*.desktop")))
    owners = _desktop_owners(desktop_files)

    visible_by_package: dict[str, list[desktop_entry.DesktopEntry]] = {}
    for path in desktop_files:
        entry = desktop_entry.parse_desktop_file(path)
        if entry is None or not desktop_entry.is_visible_app(entry, "GNOME"):
            continue
        for package in owners.get(path, []):
            if package in packages:
                visible_by_package.setdefault(package, []).append(entry)

    items: list[AppItem] = []
    for package, entries in visible_by_package.items():
        entries.sort(key=lambda item: _primary_sort_key(item, package))
        primary = entries[0]
        info = packages[package]
        try:
            size_kb = int(info["size_kb"])
        except (TypeError, ValueError):
            size_kb = 0
        protected = is_protected(package)
        items.append(
            AppItem(
                id=f"apt:{package}",
                source=SOURCE_APT,
                name=primary.name,
                identifier=package,
                summary=primary.comment or info["summary"],
                icon=primary.icon or "application-x-executable",
                version=info["version"],
                size_label=human_size(size_kb * 1024) if size_kb else "",
                removable=not protected,
                not_removable_reason="Componente esencial del sistema" if protected else "",
                details={"package": package, "desktop_id": primary.desktop_id},
            )
        )
    return items


def _parse_simulation(output: str) -> tuple[list[str], list[str], list[str]]:
    """Extrae (paquetes a eliminar, paquetes nuevos, errores) de la salida de apt."""
    removed: list[str] = []
    installed: list[str] = []
    errors: list[str] = []
    for line in output.splitlines():
        if line.startswith(("Remv ", "Purg ")):
            tokens = line.split()
            if len(tokens) >= 2:
                name = strip_arch(tokens[1])
                if name not in removed:
                    removed.append(name)
        elif line.startswith("Inst "):
            tokens = line.split()
            if len(tokens) >= 2:
                name = strip_arch(tokens[1])
                if name not in installed:
                    installed.append(name)
        elif line.startswith("E: "):
            message = line[3:].strip()
            if message and message not in errors:
                errors.append(message)
    installed = [name for name in installed if name not in removed]
    return removed, installed, errors


def simulate_remove(packages: list[str], timeout: float = 120) -> AptSimulation:
    """Simula (sin tocar el sistema) qué haría `apt-get remove` con esos paquetes."""
    cleaned = list(dict.fromkeys(strip_arch(p) for p in packages if p))
    for package in cleaned:
        if not valid_dpkg_name(package):
            return AptSimulation(error=f"Nombre de paquete no válido: {package!r}")
    if not cleaned:
        return AptSimulation()
    proc = run_capture(
        [APT_GET, "-s", "remove", *cleaned],
        env=clean_env({"LC_ALL": "C", "DEBIAN_FRONTEND": "noninteractive"}),
        timeout=timeout,
    )
    output = combined_output(proc)
    removed, installed, errors = _parse_simulation(output)
    protected_hits = [name for name in removed if is_protected(name)]
    error: str | None = None
    if proc.returncode != 0:
        error = errors[0] if errors else (tail_lines(output, 2, 300) or f"apt-get falló (código {proc.returncode})")
    return AptSimulation(
        removed=removed,
        installed=installed,
        protected_hits=protected_hits,
        error=error,
    )


def find_blocked_packages(packages: list[str]) -> dict[str, list[str]]:
    """Para cada paquete, indica qué componentes críticos arrastraría (si alguno)."""
    unique = list(dict.fromkeys(strip_arch(p) for p in packages if valid_dpkg_name(p)))
    blocked: dict[str, list[str]] = {}
    if not unique:
        return blocked
    workers = min(8, len(unique))

    def check(package: str) -> tuple[str, list[str]]:
        try:
            simulation = simulate_remove([package])
        except Exception:
            return package, []
        return package, list(simulation.protected_hits)

    with ThreadPoolExecutor(max_workers=workers) as pool:
        for package, hits in pool.map(check, unique):
            if hits:
                blocked[package] = hits
    return blocked


def remove_packages(packages: list[str], timeout: float = 900) -> subprocess.CompletedProcess[str]:
    """Desinstala paquetes con APT solicitando permisos mediante pkexec."""
    cleaned = list(dict.fromkeys(strip_arch(p) for p in packages if p))
    for package in cleaned:
        if not valid_dpkg_name(package):
            raise ValueError(f"Nombre de paquete no válido: {package!r}")
    if not cleaned:
        raise ValueError("No hay paquetes que desinstalar")
    pkexec = shutil.which("pkexec") or "/usr/bin/pkexec"
    command = [
        pkexec,
        "/usr/bin/env",
        "DEBIAN_FRONTEND=noninteractive",
        "LC_ALL=C",
        APT_GET,
        "remove",
        "-y",
        *cleaned,
    ]
    return run_capture(command, timeout=timeout, env=clean_env())


def is_installed(package: str, timeout: float = 20) -> bool:
    """Comprueba si un paquete sigue instalado según dpkg."""
    package = strip_arch(package)
    if not valid_dpkg_name(package):
        return False
    try:
        proc = run_capture(
            [DPKG_QUERY, "-W", "-f=${Status}\n", package],
            env=clean_env({"LC_ALL": "C"}),
            timeout=timeout,
        )
    except (OSError, subprocess.SubprocessError):
        return True  # ante la duda, no dar por desinstalado
    return proc.returncode == 0 and "install ok installed" in proc.stdout
