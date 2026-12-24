"""Utilidades comunes: ejecución de comandos, tamaños y validaciones."""

from __future__ import annotations

import os
import re
import subprocess
from pathlib import Path
from typing import Iterable, Mapping

_DPKG_NAME_RE = re.compile(r"^[a-z0-9][a-z0-9+.\-]*(?::[a-z0-9\-]+)?$")
_FLATPAK_ID_RE = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9_.\-]*$")
_SIZE_RE = re.compile(r"^(\d+)(?:[.,](\d+))?\s*([A-Za-z]+)$")


def clean_env(extra: Mapping[str, str] | None = None) -> dict[str, str]:
    """Devuelve una copia del entorno con variables adicionales."""
    env = os.environ.copy()
    if extra:
        env.update(extra)
    return env


def run_capture(
    args: Iterable[str],
    *,
    timeout: float = 60,
    env: Mapping[str, str] | None = None,
    cwd: str | None = None,
) -> subprocess.CompletedProcess[str]:
    """Ejecuta un comando sin shell, capturando stdout y stderr como texto."""
    return subprocess.run(
        list(args),
        capture_output=True,
        text=True,
        errors="replace",
        timeout=timeout,
        env=dict(env) if env is not None else None,
        cwd=cwd,
        stdin=subprocess.DEVNULL,
        check=False,
    )


def combined_output(proc: subprocess.CompletedProcess[str]) -> str:
    stdout = (proc.stdout or "").strip()
    stderr = (proc.stderr or "").strip()
    if stdout and stderr:
        return f"{stdout}\n{stderr}"
    return stdout or stderr


def tail_lines(text: str, max_lines: int = 4, max_chars: int = 400) -> str:
    """Devuelve las últimas líneas no vacías de un texto, acotadas en longitud."""
    lines = [line.rstrip() for line in (text or "").splitlines() if line.strip()]
    if not lines:
        return ""
    result = "\n".join(lines[-max_lines:])
    if len(result) > max_chars:
        result = result[-max_chars:]
    return result.strip()


def strip_arch(package: str) -> str:
    """Quita el sufijo de arquitectura (:amd64, :i386...) de un nombre dpkg."""
    return package.split(":", 1)[0]


def valid_dpkg_name(package: str) -> bool:
    return bool(package and _DPKG_NAME_RE.match(package))


def valid_flatpak_id(app_id: str) -> bool:
    return bool(app_id and _FLATPAK_ID_RE.match(app_id) and not app_id.startswith("-"))


def human_size(num_bytes: float | int | None) -> str:
    """Formatea un tamaño en bytes con unidades legibles (base 1024)."""
    if not num_bytes or num_bytes <= 0:
        return ""
    value = float(num_bytes)
    for unit, factor in (("GB", 1024**3), ("MB", 1024**2), ("KB", 1024)):
        if value >= factor:
            amount = value / factor
            text = f"{amount:.1f}" if amount < 100 else f"{amount:.0f}"
            if text.endswith(".0"):
                text = text[:-2]
            return f"{text.replace('.', ',')} {unit}"
    return f"{int(value)} B"


def normalize_flatpak_size(raw: str) -> str:
    """Normaliza la columna «size» de `flatpak list` a un texto legible."""
    text = re.sub(r"\s+", " ", (raw or "").replace("\xa0", " ").replace("\u202f", " ")).strip()
    # Con LC_ALL=C, flatpak sustituye el espacio fino por «?».
    text = re.sub(r"(?<=\d)\?(?=[A-Za-z])", " ", text)
    if not text:
        return ""
    if text.isdigit():
        return human_size(int(text))
    match = _SIZE_RE.match(text)
    if not match:
        return text
    whole, decimals, unit = match.groups()
    upper = unit.upper()
    if upper in ("BYTES", "B") and decimals is None:
        return human_size(int(whole))
    canonical_unit = {"KB": "KB", "MB": "MB", "GB": "GB", "TB": "TB"}.get(upper, unit)
    if decimals is None:
        return f"{whole} {canonical_unit}"
    return f"{whole},{decimals} {canonical_unit}"


def is_within(path: Path, base: Path) -> bool:
    """True si `path` es igual a `base` o está dentro de `base` (rutas reales)."""
    try:
        path.relative_to(base)
    except ValueError:
        return False
    return True


def display_path(path: str | Path, home: Path | None = None) -> str:
    """Sustituye el prefijo del directorio personal por «~»."""
    home = home or Path.home()
    text = str(path)
    home_text = str(home)
    if text == home_text:
        return "~"
    if text.startswith(home_text + os.sep):
        return "~" + text[len(home_text):]
    return text
