#!/usr/bin/env python3
"""Punto de entrada de «Desinstalador».

Sin argumentos abre la interfaz gráfica. Opciones de solo lectura:
  --list [--json]   muestra las aplicaciones detectadas y sale
  --version         muestra la versión
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from pathlib import Path

PROJECT_DIR = Path(__file__).resolve().parent
if str(PROJECT_DIR) not in sys.path:
    sys.path.insert(0, str(PROJECT_DIR))

from app import APP_NAME, APP_VERSION  # noqa: E402
from app.models import GROUP_TITLES, SOURCE_BADGES, SOURCE_ORDER  # noqa: E402


def format_catalog_list(catalog) -> str:
    """Representación de texto legible del catálogo."""
    counts = Counter(item.source for item in catalog.apps)
    breakdown = ", ".join(
        f"{SOURCE_BADGES.get(source, source)}: {counts.get(source, 0)}" for source in SOURCE_ORDER
    )
    lines = [f"{APP_NAME} {APP_VERSION}: {len(catalog.apps)} aplicaciones detectadas ({breakdown})"]
    for warning in catalog.warnings:
        lines.append(f"Aviso: {warning}")
    for source in SOURCE_ORDER:
        items = [item for item in catalog.apps if item.source == source]
        if not items:
            continue
        lines.append("")
        lines.append(f"== {GROUP_TITLES.get(source, source)} ({len(items)}) ==")
        for item in items:
            extra: list[str] = []
            if item.identifier:
                extra.append(item.identifier)
            if item.size_label:
                extra.append(item.size_label)
            if item.version:
                extra.append(f"v{item.version}")
            if not item.removable:
                extra.append("no desinstalable desde aquí")
            suffix = f"  [{'; '.join(extra)}]" if extra else ""
            lines.append(f"  - {item.name}{suffix}")
    return "\n".join(lines)


def _cmd_list(as_json: bool) -> int:
    from app.catalog import scan_installed_apps

    catalog = scan_installed_apps()
    if as_json:
        payload = {
            "app": APP_NAME,
            "version": APP_VERSION,
            "apps": [item.to_public_dict() for item in catalog.apps],
            "warnings": catalog.warnings,
        }
        json.dump(payload, sys.stdout, ensure_ascii=False, indent=2)
        sys.stdout.write("\n")
    else:
        print(format_catalog_list(catalog))
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="desinstalador",
        description=(
            "Revisa y desinstala las aplicaciones instaladas en tu equipo "
            "(APT, Flatpak y aplicaciones locales del usuario)."
        ),
    )
    parser.add_argument("--version", action="version", version=f"{APP_NAME} {APP_VERSION}")
    parser.add_argument(
        "--list",
        action="store_true",
        help="muestra las aplicaciones detectadas y sale, sin abrir la interfaz",
    )
    parser.add_argument(
        "--json", action="store_true", help="con --list, imprime el resultado en formato JSON"
    )
    args = parser.parse_args(argv)

    if args.list:
        try:
            return _cmd_list(args.json)
        except Exception as exc:  # noqa: BLE001 - mensaje para el usuario
            print(f"No se pudo generar la lista de aplicaciones: {exc}", file=sys.stderr)
            return 1
    if args.json:
        parser.error("--json solo se puede usar junto con --list")

    try:
        from app.ui import run_gui
    except Exception as exc:  # noqa: BLE001 - dependencias gráficas ausentes
        print(
            "No se pudo cargar la interfaz gráfica (¿faltan GTK 4 o libadwaita?): " f"{exc}",
            file=sys.stderr,
        )
        return 1
    return run_gui([sys.argv[0]])


if __name__ == "__main__":
    raise SystemExit(main())
