"""Lectura de archivos .desktop (especificación freedesktop)."""

from __future__ import annotations

import configparser
import os
import shlex
from dataclasses import dataclass, field

_FIELD_CODES = frozenset("fFuUdDnNickvm")


def language_candidates() -> list[str]:
    """Idiomas preferidos según el entorno (p. ej. es_CO, es)."""
    raw = os.environ.get("LANGUAGE") or os.environ.get("LC_ALL") or os.environ.get("LANG") or ""
    result: list[str] = []
    for chunk in raw.split(":"):
        chunk = chunk.strip()
        if not chunk or chunk in ("C", "POSIX", "C.UTF-8"):
            continue
        base = chunk.split(".", 1)[0].split("@", 1)[0]
        for candidate in (base, base.split("_", 1)[0]):
            if candidate and candidate not in result and candidate not in ("C", "POSIX"):
                result.append(candidate)
    return result


def localized(raw: dict[str, str], key: str, languages: list[str] | None = None) -> str:
    """Obtiene `key` teniendo en cuenta las variantes `key[idioma]`."""
    langs = language_candidates() if languages is None else languages
    for lang in langs:
        value = raw.get(f"{key}[{lang}]", "").strip()
        if value:
            return value
    return raw.get(key, "").strip()


def parse_exec_argv(exec_line: str) -> list[str]:
    """Convierte la clave Exec en una lista de argumentos razonable."""
    text = (exec_line or "").strip()
    if not text:
        return []
    try:
        tokens = shlex.split(text, posix=True)
    except ValueError:
        tokens = text.split()
    cleaned = [t for t in tokens if not (len(t) == 2 and t[0] == "%" and t[1] in _FIELD_CODES)]
    if cleaned and os.path.basename(cleaned[0]) == "env":
        rest = cleaned[1:]
        index = 0
        while index < len(rest):
            token = rest[index]
            if token in ("-u", "-C", "--unset", "--chdir") and index + 1 < len(rest):
                index += 2
                continue
            if token.startswith("-"):
                index += 1
                continue
            if "=" in token and not token.startswith("="):
                index += 1
                continue
            break
        cleaned = rest[index:]
    return cleaned


@dataclass
class DesktopEntry:
    path: str
    desktop_id: str
    entry_type: str = "Application"
    name: str = ""
    generic_name: str = ""
    comment: str = ""
    icon: str = ""
    exec_line: str = ""
    argv: list[str] = field(default_factory=list)
    terminal: bool = False
    no_display: bool = False
    hidden: bool = False
    categories: tuple[str, ...] = ()
    startup_wm_class: str = ""
    only_show_in: tuple[str, ...] = ()
    not_show_in: tuple[str, ...] = ()
    raw: dict[str, str] = field(default_factory=dict)


def _split_list(value: str) -> tuple[str, ...]:
    return tuple(item.strip() for item in value.split(";") if item.strip())


def parse_desktop_file(path: str) -> DesktopEntry | None:
    """Lee un archivo .desktop; devuelve None si no es válido o no es una app."""
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as handle:
            content = handle.read()
    except OSError:
        return None

    parser = configparser.ConfigParser(
        interpolation=None,
        strict=False,
        delimiters=("=",),
        comment_prefixes=("#",),
        allow_no_value=True,
    )
    parser.optionxform = str  # conservar mayúsculas/minúsculas de las claves
    try:
        parser.read_string(content)
    except (configparser.Error, UnicodeError):
        return None
    if not parser.has_section("Desktop Entry"):
        return None
    raw = {key: (value or "") for key, value in parser.items("Desktop Entry")}
    entry_type = raw.get("Type", "").strip()
    if entry_type != "Application":
        return None
    name = localized(raw, "Name")
    exec_line = raw.get("Exec", "").strip()
    if not name or not exec_line:
        return None

    def as_bool(key: str) -> bool:
        return raw.get(key, "").strip().lower() == "true"

    desktop_id = os.path.basename(path)
    return DesktopEntry(
        path=path,
        desktop_id=desktop_id,
        entry_type=entry_type,
        name=name,
        generic_name=localized(raw, "GenericName"),
        comment=localized(raw, "Comment"),
        icon=raw.get("Icon", "").strip(),
        exec_line=exec_line,
        argv=parse_exec_argv(exec_line),
        terminal=as_bool("Terminal"),
        no_display=as_bool("NoDisplay"),
        hidden=as_bool("Hidden"),
        categories=_split_list(raw.get("Categories", "")),
        startup_wm_class=raw.get("StartupWMClass", "").strip(),
        only_show_in=_split_list(raw.get("OnlyShowIn", "")),
        not_show_in=_split_list(raw.get("NotShowIn", "")),
        raw=raw,
    )


def is_visible_app(entry: DesktopEntry, desktop: str = "GNOME") -> bool:
    """Determina si la entrada aparecería como aplicación en el escritorio."""
    if entry.entry_type != "Application":
        return False
    if entry.no_display or entry.hidden:
        return False
    if not entry.name or not entry.argv:
        return False
    if entry.only_show_in and desktop not in entry.only_show_in:
        return False
    if desktop in entry.not_show_in:
        return False
    return True
