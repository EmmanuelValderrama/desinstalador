"""Pruebas de la interfaz de línea de comandos (sin abrir ventanas ni tocar el sistema)."""

from __future__ import annotations

import io
import json
import sys
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

PROJECT_DIR = Path(__file__).resolve().parent.parent
if str(PROJECT_DIR) not in sys.path:
    sys.path.insert(0, str(PROJECT_DIR))

import desinstalador  # noqa: E402
from app.catalog import Catalog  # noqa: E402
from app.models import AppItem, SOURCE_APT, SOURCE_FLATPAK, SOURCE_LOCAL, SOURCE_STEAM  # noqa: E402


def sample_catalog() -> Catalog:
    return Catalog(
        apps=[
            AppItem(id="apt:vlc", source=SOURCE_APT, name="VLC", identifier="vlc", summary="Reproductor", size_label="45 MB", version="3.0.21"),
            AppItem(id="apt:gnome-shell", source=SOURCE_APT, name="GNOME Shell", identifier="gnome-shell", removable=False, not_removable_reason="Componente esencial del sistema"),
            AppItem(id="flatpak:user:org.example.App", source=SOURCE_FLATPAK, name="Ejemplo", identifier="org.example.App", details={"installation": "user"}),
            AppItem(id="local:app:file:/home/x/App.AppImage", source=SOURCE_LOCAL, name="Local", identifier="~/App.AppImage"),
            AppItem(id="steam:1", source=SOURCE_STEAM, name="Juego", identifier="steam", removable=False, not_removable_reason="Se desinstala desde Steam"),
        ],
        warnings=["Flatpak no disponible"],
    )


class CliTests(unittest.TestCase):
    def test_version(self):
        out = io.StringIO()
        with redirect_stdout(out), self.assertRaises(SystemExit) as ctx:
            desinstalador.main(["--version"])
        self.assertEqual(ctx.exception.code, 0)
        self.assertIn("Desinstalador 1.0.0", out.getvalue())

    def test_json_requires_list(self):
        err = io.StringIO()
        with redirect_stderr(err), self.assertRaises(SystemExit) as ctx:
            desinstalador.main(["--json"])
        self.assertEqual(ctx.exception.code, 2)
        self.assertIn("--json solo se puede usar junto con --list", err.getvalue())

    def test_list_text(self):
        out = io.StringIO()
        with mock.patch("app.catalog.scan_installed_apps", return_value=sample_catalog()), redirect_stdout(out):
            code = desinstalador.main(["--list"])
        self.assertEqual(code, 0)
        text = out.getvalue()
        self.assertIn("5 aplicaciones detectadas", text)
        self.assertIn("APT: 2", text)
        self.assertIn("Aviso: Flatpak no disponible", text)
        self.assertIn("== Paquetes APT (2) ==", text)
        self.assertIn("VLC", text)
        self.assertIn("45 MB", text)
        self.assertIn("3.0.21", text)
        self.assertIn("no desinstalable desde aquí", text)
        self.assertIn("== Aplicaciones locales (1) ==", text)

    def test_list_json(self):
        out = io.StringIO()
        with mock.patch("app.catalog.scan_installed_apps", return_value=sample_catalog()), redirect_stdout(out):
            code = desinstalador.main(["--list", "--json"])
        self.assertEqual(code, 0)
        payload = json.loads(out.getvalue())
        self.assertEqual(payload["app"], "Desinstalador")
        self.assertEqual(payload["version"], "1.0.0")
        self.assertEqual(len(payload["apps"]), 5)
        self.assertEqual(payload["warnings"], ["Flatpak no disponible"])
        vlc = payload["apps"][0]
        self.assertEqual(vlc["id"], "apt:vlc")
        self.assertEqual(vlc["source"], "apt")
        self.assertEqual(vlc["identifier"], "vlc")
        self.assertFalse(payload["apps"][1]["removable"])
        self.assertIn("not_removable_reason", payload["apps"][1])

    def test_list_error_returns_1(self):
        err = io.StringIO()
        with mock.patch("app.catalog.scan_installed_apps", side_effect=RuntimeError("fallo total")), redirect_stderr(err):
            code = desinstalador.main(["--list"])
        self.assertEqual(code, 1)
        self.assertIn("No se pudo generar la lista", err.getvalue())
        self.assertIn("fallo total", err.getvalue())

    def test_format_empty_catalog(self):
        text = desinstalador.format_catalog_list(Catalog())
        self.assertIn("0 aplicaciones detectadas", text)


if __name__ == "__main__":
    unittest.main()
