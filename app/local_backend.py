"""Proveedor de aplicaciones locales instaladas en el directorio del usuario.

Reconoce:
- Apps instaladas en ~/.local/opt/<app>, ~/.local/share/<app> (AppImage con
  recursos), ~/Applications/<app> y ejecutables/AppImage sueltos en el home.
- Accesos directos de aplicaciones web (Brave/Chrome con --app-id/--app).
- Accesos directos de juegos de Steam (solo informativos, no se eliminan).

Toda eliminación revalida las rutas y solo permite borrar dentro de raíces
conocidas del usuario, nunca directorios genéricos ni rutas fuera del home.
"""

from __future__ import annotations

import glob
import os
import shutil
import subprocess
from dataclasses import dataclass, field
from pathlib import Path

from . import desktop_entry
from .models import AppItem, SOURCE_LOCAL, SOURCE_STEAM
from .util import combined_output, display_path, human_size, is_within, run_capture

SELF_DESKTOP_ID = "com.emanuel.Desinstalador.desktop"

# Directorios de ~/.local/share que nunca deben tratarse como carpeta de una app.
RESERVED_SHARE_DIRS = frozenset(
    {
        "applications",
        "backgrounds",
        "dbus-1",
        "evolution",
        "flatpak",
        "folks",
        "fonts",
        "gvfs-metadata",
        "icons",
        "icc",
        "keyrings",
        "nautilus",
        "pki",
        "sounds",
        "Steam",
        "themes",
        "Trash",
        "uv",
        "vlc",
        "gnome-shell",
        "gnome-settings-daemon",
        "recently-used.xbel",
        "mimeinfo.cache",
    }
)

_BROWSER_HINTS = ("brave", "chrome", "chromium", "msedge", "microsoft-edge", "vivaldi", "opera")


class LocalUninstallError(RuntimeError):
    """Error de validación o de borrado de una aplicación local."""


@dataclass
class _Group:
    key: str
    kind: str  # "app" | "web" | "steam"
    root: Path | None = None
    root_kind: str | None = None  # "dir" | "file"
    web_key: str = ""
    steam_id: str = ""
    entries: list[desktop_entry.DesktopEntry] = field(default_factory=list)


def _home(home: str | Path | None) -> Path:
    return Path(home).expanduser().resolve() if home is not None else Path.home().resolve()


def _user_apps_dir(home: Path) -> Path:
    return home / ".local" / "share" / "applications"


def _user_bin_dir(home: Path) -> Path:
    return home / ".local" / "bin"


def _user_icons_dir(home: Path) -> Path:
    return home / ".local" / "share" / "icons"


def _path_env(home: Path) -> str:
    parts = [str(_user_bin_dir(home)), os.environ.get("PATH", ""), "/usr/local/bin", "/usr/bin", "/bin"]
    return os.pathsep.join(part for part in parts if part)


def _derive_root(real_exe: Path, home: Path) -> tuple[str, Path] | None:
    """Deduce (tipo, raíz) de instalación a partir del ejecutable real."""
    if not is_within(real_exe, home) or real_exe == home:
        return None
    rel = real_exe.relative_to(home)
    parts = rel.parts

    # ~/.local/opt/<app>/...
    if len(parts) >= 4 and parts[:2] == (".local", "opt"):
        candidate = home / ".local" / "opt" / parts[2]
        if not parts[2].startswith("."):
            return ("dir", candidate)

    # ~/.local/share/<app>/<archivo>.AppImage (instalación con recursos propios)
    if (
        len(parts) == 4
        and parts[:2] == (".local", "share")
        and parts[3].endswith(".AppImage")
        and parts[2] not in RESERVED_SHARE_DIRS
        and not parts[2].startswith(".")
    ):
        return ("dir", home / ".local" / "share" / parts[2])

    # ~/.local/bin/<binario>
    if len(parts) == 3 and parts[:2] == (".local", "bin"):
        return ("file", real_exe)

    # ~/Applications/<App>/... o ~/Applications/<archivo>.AppImage
    if len(parts) == 2 and parts[0] == "Applications" and parts[1].endswith(".AppImage"):
        return ("file", real_exe)
    if len(parts) >= 3 and parts[0] == "Applications":
        candidate = home / "Applications" / parts[1]
        if not parts[1].startswith("."):
            return ("dir", candidate)

    # AppImage suelto en cualquier otro lugar del home (p. ej. ~/LM_Studio.AppImage)
    if rel.name.endswith(".AppImage") and real_exe.is_file():
        return ("file", real_exe)

    return None


def _web_key(argv: list[str]) -> str:
    for token in argv[1:]:
        for prefix in ("--app-id=", "--app="):
            if token.startswith(prefix) and len(token) > len(prefix):
                return token[len(prefix):]
    return ""


def _classify_entry(
    entry: desktop_entry.DesktopEntry, home: Path, path_env: str
) -> tuple[str, dict] | None:
    """Clasifica una entrada de ~/.local/share/applications."""
    argv = entry.argv
    if not argv:
        return None
    exe_name = os.path.basename(argv[0]).lower()

    if exe_name == "steam":
        for token in argv[1:]:
            if token.startswith("steam://rungameid/"):
                game_id = token[len("steam://rungameid/"):].strip("/")
                if game_id:
                    return ("steam", {"steam_id": game_id})
        return None

    if any(hint in exe_name for hint in _BROWSER_HINTS):
        key = _web_key(argv)
        if key:
            return ("web", {"web_key": key})

    token = argv[0]
    if "/" in token:
        literal = Path(os.path.expanduser(token))
        if not literal.is_absolute():
            return None
    else:
        found = shutil.which(token, path=path_env)
        if not found:
            return None
        literal = Path(found)

    try:
        real = Path(os.path.realpath(literal))
    except OSError:
        return None
    if not is_within(real, home) or not real.exists():
        return None
    derived = _derive_root(real, home)
    if derived is None:
        return None
    root_kind, root = derived
    return ("app", {"root_kind": root_kind, "root": root})


def _local_primary_sort_key(entry: desktop_entry.DesktopEntry) -> tuple:
    score = 0
    if entry.icon:
        score += 2
    if entry.comment:
        score += 1
    if entry.startup_wm_class:
        score += 1
    return (-score, len(entry.desktop_id), entry.desktop_id)


def scan_local_apps(home: str | Path | None = None) -> list[AppItem]:
    """Escanea las apps locales del usuario y devuelve sus entradas visibles."""
    home_path = _home(home)
    apps_dir = _user_apps_dir(home_path)
    if not apps_dir.is_dir():
        return []
    path_env = _path_env(home_path)

    groups: dict[str, _Group] = {}
    for path in sorted(glob.glob(str(apps_dir / "*.desktop"))):
        entry = desktop_entry.parse_desktop_file(path)
        if entry is None:
            continue
        if entry.desktop_id == SELF_DESKTOP_ID:
            continue
        if entry.raw.get("X-Desinstalador-Self", "").strip().lower() == "true":
            continue
        classified = _classify_entry(entry, home_path, path_env)
        if classified is None:
            continue
        category, data = classified
        if category == "steam":
            key = f"steam:{data['steam_id']}"
            group = groups.setdefault(key, _Group(key=key, kind="steam", steam_id=data["steam_id"]))
        elif category == "web":
            key = f"web:{data['web_key']}"
            group = groups.setdefault(key, _Group(key=key, kind="web", web_key=data["web_key"]))
        else:
            root_kind = data["root_kind"]
            root = data["root"]
            key = f"app:{root_kind}:{root}"
            group = groups.setdefault(
                key, _Group(key=key, kind="app", root=root, root_kind=root_kind)
            )
        group.entries.append(entry)

    items: list[AppItem] = []
    for group in groups.values():
        visible = [e for e in group.entries if desktop_entry.is_visible_app(e, "GNOME")]
        if not visible:
            continue
        visible.sort(key=_local_primary_sort_key)
        primary = visible[0]
        entry_paths = [e.path for e in group.entries]
        icon = primary.icon or "application-x-executable"
        size_label = ""

        if group.kind == "steam":
            items.append(
                AppItem(
                    id=group.key,
                    source=SOURCE_STEAM,
                    name=primary.name,
                    identifier="steam",
                    summary="Juego de Steam · se desinstala desde Steam",
                    icon=icon,
                    removable=False,
                    not_removable_reason="Los juegos de Steam se desinstalan desde Steam",
                    details={"kind": "steam", "steam_id": group.steam_id, "entries": entry_paths},
                )
            )
            continue

        if group.kind == "web":
            items.append(
                AppItem(
                    id=f"local:{group.key}",
                    source=SOURCE_LOCAL,
                    name=primary.name,
                    identifier="Acceso directo web",
                    summary=primary.comment or "Acceso directo de aplicación web (solo se elimina el acceso directo)",
                    icon=icon,
                    removable=True,
                    details={"kind": "web", "web_key": group.web_key, "entries": entry_paths},
                )
            )
            continue

        assert group.root is not None and group.root_kind is not None
        if group.root_kind == "file":
            try:
                if group.root.is_file():
                    size_label = human_size(group.root.stat().st_size)
            except OSError:
                size_label = ""
        summary = primary.comment
        if not summary:
            if group.root_kind == "dir":
                summary = "Aplicación instalada en el directorio del usuario"
            else:
                summary = "Aplicación portable (AppImage o ejecutable local)"
        items.append(
            AppItem(
                id=f"local:{group.key}",
                source=SOURCE_LOCAL,
                name=primary.name,
                identifier=display_path(group.root, home_path),
                summary=summary,
                icon=icon,
                size_label=size_label,
                removable=True,
                details={
                    "kind": "app",
                    "root": str(group.root),
                    "root_kind": group.root_kind,
                    "entries": entry_paths,
                },
            )
        )
    return items


# ---------------------------------------------------------------------------
# Desinstalación segura
# ---------------------------------------------------------------------------


def _existing_entries(raw_entries: object, apps_dir: Path) -> list[Path]:
    """Valida la lista de lanzadores y devuelve los que aún existen."""
    if not isinstance(raw_entries, (list, tuple)):
        raise LocalUninstallError("Lista de lanzadores no válida.")
    result: list[Path] = []
    for raw in raw_entries:
        if not isinstance(raw, str):
            raise LocalUninstallError("Ruta de lanzador no válida.")
        path = Path(raw)
        if not path.is_absolute() or os.path.normpath(raw) != raw:
            raise LocalUninstallError(f"Ruta de lanzador no permitida: {raw}")
        if path.parent != apps_dir or not path.name.endswith(".desktop"):
            raise LocalUninstallError(f"Lanzador fuera de la carpeta de usuario: {raw}")
        if path.name == SELF_DESKTOP_ID:
            raise LocalUninstallError("No se puede eliminar el lanzador del propio Desinstalador.")
        if os.path.lexists(path):
            result.append(path)
    return result


def _validate_root(root: Path, root_kind: str, home: Path) -> None:
    """Comprueba que la raíz a borrar es una ruta de instalación permitida."""
    text = str(root)
    if not text or not os.path.isabs(text):
        raise LocalUninstallError("La ruta de instalación no es absoluta.")
    if os.path.normpath(text) != text:
        raise LocalUninstallError("La ruta de instalación no está normalizada.")
    if os.path.islink(text):
        raise LocalUninstallError("La ruta de instalación es un enlace simbólico; no se elimina por seguridad.")
    if os.path.realpath(text) != text:
        raise LocalUninstallError("La ruta atraviesa un enlace simbólico; no se elimina por seguridad.")
    if not is_within(root, home) or root == home:
        raise LocalUninstallError("La ruta de instalación está fuera del directorio personal.")
    if not os.path.lexists(text):
        return  # ya no existe; se permite limpiar lanzadores/enlaces restantes

    if root_kind == "dir":
        allowed_bases = {home / ".local" / "opt", home / ".local" / "share", home / "Applications"}
        if root.parent not in allowed_bases:
            raise LocalUninstallError("La carpeta de instalación no está en una ubicación permitida.")
        if root.name.startswith("."):
            raise LocalUninstallError("La carpeta de instalación tiene un nombre reservado.")
        if root.parent == home / ".local" / "share" and root.name in RESERVED_SHARE_DIRS:
            raise LocalUninstallError("La carpeta es un directorio compartido del usuario y no una app.")
        if not root.is_dir():
            raise LocalUninstallError("La carpeta de instalación ya no es un directorio.")
    elif root_kind == "file":
        in_bin = root.parent == home / ".local" / "bin"
        is_appimage = root.name.endswith(".AppImage")
        if not (in_bin or is_appimage):
            raise LocalUninstallError("El archivo de instalación no está en una ubicación permitida.")
        if not root.is_file():
            raise LocalUninstallError("El archivo de instalación ya no es un archivo regular.")
    else:
        raise LocalUninstallError("Tipo de instalación local desconocido.")


def _bin_links_into(root: Path, root_kind: str, home: Path) -> list[Path]:
    """Enlaces simbólicos de ~/.local/bin que apuntan a la instalación."""
    bin_dir = _user_bin_dir(home)
    if not bin_dir.is_dir():
        return []
    links: list[Path] = []
    try:
        children = sorted(bin_dir.iterdir())
    except OSError:
        return []
    for child in children:
        if not child.is_symlink():
            continue
        try:
            target = Path(os.path.realpath(child))
        except OSError:
            continue
        if root_kind == "dir" and is_within(target, root):
            links.append(child)
        elif root_kind == "file" and target == root:
            links.append(child)
    return links


def _is_icon_candidate(path: Path, icons_dir: Path) -> bool:
    if not path.is_file() or path.is_symlink():
        return False
    try:
        real = Path(os.path.realpath(path))
    except OSError:
        return False
    return is_within(real, icons_dir) and is_within(path, icons_dir)


def _icon_candidates(removed: list[desktop_entry.DesktopEntry], apps_dir: Path, home: Path) -> list[Path]:
    """Archivos de icono del usuario que quedarían huérfanos al borrar lanzadores."""
    icons_dir = _user_icons_dir(home)
    if not icons_dir.is_dir():
        return []
    removed_paths = {entry.path for entry in removed}
    remaining_icon_values: set[str] = set()
    if apps_dir.is_dir():
        for path in glob.glob(str(apps_dir / "*.desktop")):
            if path in removed_paths:
                continue
            other = desktop_entry.parse_desktop_file(path)
            if other is not None and other.icon:
                remaining_icon_values.add(other.icon.strip())
    remaining_basenames = {os.path.basename(value) for value in remaining_icon_values if os.path.isabs(value)}
    remaining_stems = {
        Path(os.path.basename(value)).stem for value in remaining_icon_values if not os.path.isabs(value)
    }

    candidates: set[Path] = set()
    for entry in removed:
        icon = entry.icon.strip()
        if not icon:
            continue
        if os.path.isabs(icon):
            icon_path = Path(icon)
            if not is_within(icon_path, icons_dir):
                continue
            if icon in remaining_icon_values or icon_path.name in remaining_basenames:
                continue
            pattern = str(icons_dir / "hicolor" / "*" / "apps" / glob.escape(icon_path.name))
            for match in glob.glob(pattern):
                candidate = Path(match)
                if candidate.stem in remaining_stems:
                    continue
                if _is_icon_candidate(candidate, icons_dir):
                    candidates.add(candidate)
        else:
            if "/" in icon or icon in remaining_icon_values:
                continue
            for pattern in (
                str(icons_dir / "hicolor" / "*" / "apps" / f"{glob.escape(icon)}.*"),
                str(icons_dir / "hicolor" / "*" / "apps" / glob.escape(icon)),
            ):
                for match in glob.glob(pattern):
                    candidate = Path(match)
                    if candidate.stem in remaining_stems:
                        continue
                    if _is_icon_candidate(candidate, icons_dir):
                        candidates.add(candidate)
    return sorted(candidates)


def _remove_entries_and_icons(
    entries: list[Path], apps_dir: Path, home: Path
) -> tuple[int, int]:
    parsed: list[desktop_entry.DesktopEntry] = []
    for path in entries:
        entry = desktop_entry.parse_desktop_file(str(path))
        if entry is not None:
            parsed.append(entry)
    candidates = _icon_candidates(parsed, apps_dir, home)

    removed_entries = 0
    for path in entries:
        try:
            path.unlink()
            removed_entries += 1
        except FileNotFoundError:
            continue
        except OSError as exc:
            raise LocalUninstallError(f"No se pudo eliminar el lanzador {path.name}: {exc}") from exc

    removed_icons = 0
    for candidate in candidates:
        try:
            candidate.unlink()
            removed_icons += 1
        except OSError:
            pass

    database_tool = shutil.which("update-desktop-database")
    if database_tool:
        try:
            run_capture([database_tool, str(apps_dir)], timeout=30)
        except (OSError, subprocess.SubprocessError):
            pass
    return removed_entries, removed_icons


def validate_local_item(item: AppItem, home: str | Path | None = None) -> None:
    """Valida un ítem local antes de mostrarlo en la confirmación."""
    home_path = _home(home)
    if item.source != SOURCE_LOCAL:
        raise LocalUninstallError("La aplicación no es de tipo local.")
    details = item.details or {}
    kind = details.get("kind")
    apps_dir = _user_apps_dir(home_path)
    entries = _existing_entries(details.get("entries", []), apps_dir)
    if kind == "web":
        if not entries:
            raise LocalUninstallError("El acceso directo ya no existe; recarga la lista.")
        return
    if kind != "app":
        raise LocalUninstallError("Tipo de aplicación local no soportado.")
    root_raw = details.get("root")
    root_kind = details.get("root_kind")
    if not isinstance(root_raw, str) or root_kind not in ("dir", "file"):
        raise LocalUninstallError("Datos de instalación local no válidos.")
    _validate_root(Path(root_raw), root_kind, home_path)


def uninstall_local_app(item: AppItem, home: str | Path | None = None) -> str:
    """Elimina una app local (programa + lanzadores + iconos y enlaces propios)."""
    home_path = _home(home)
    validate_local_item(item, home_path)
    details = item.details
    kind = details.get("kind")
    apps_dir = _user_apps_dir(home_path)
    entries = _existing_entries(details.get("entries", []), apps_dir)

    if kind == "web":
        removed_entries, removed_icons = _remove_entries_and_icons(entries, apps_dir, home_path)
        return f"Se eliminó el acceso directo web ({removed_entries} lanzador(es))."

    root = Path(details["root"])
    root_kind = details["root_kind"]
    links = _bin_links_into(root, root_kind, home_path)

    removed_root = False
    if os.path.lexists(root):
        try:
            if root_kind == "dir":
                shutil.rmtree(root)
            else:
                root.unlink()
            removed_root = True
        except OSError as exc:
            raise LocalUninstallError(f"No se pudo eliminar {display_path(root, home_path)}: {exc}") from exc

    removed_links = 0
    bin_dir = _user_bin_dir(home_path)
    for link in links:
        if link.is_symlink() and link.parent == bin_dir:
            try:
                link.unlink()
                removed_links += 1
            except OSError:
                pass

    removed_entries, removed_icons = _remove_entries_and_icons(entries, apps_dir, home_path)

    if not removed_root and removed_links == 0 and removed_entries == 0:
        return "La aplicación ya no estaba instalada; no se hizo nada."
    parts: list[str] = []
    if removed_root:
        parts.append(f"se eliminó {display_path(root, home_path)}")
    if removed_entries:
        parts.append(f"{removed_entries} lanzador(es)")
    if removed_links:
        parts.append(f"{removed_links} enlace(s)")
    return "Correcto: " + ", ".join(parts) + "."
