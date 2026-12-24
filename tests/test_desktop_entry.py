"""Pruebas del lector de archivos .desktop."""

from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

PROJECT_DIR = Path(__file__).resolve().parent.parent
if str(PROJECT_DIR) not in sys.path:
    sys.path.insert(0, str(PROJECT_DIR))

from app import desktop_entry  # noqa: E402


def write_desktop(directory: Path, name: str, content: str) -> Path:
    path = directory / name
    path.write_text(content, encoding="utf-8")
    return path


class DesktopEntryTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self._tmp.name)

    def tearDown(self):
        self._tmp.cleanup()

    def test_parse_basic_entry(self):
        path = write_desktop(
            self.dir,
            "demo.desktop",
            "[Desktop Entry]\n"
            "Type=Application\n"
            "Name=Demo\n"
            "Comment=Una demo\n"
            "Exec=/usr/bin/demo --flag %U\n"
            "Icon=demo-icon\n"
            "Terminal=true\n"
            "Categories=Utility;Development;\n"
            "StartupWMClass=Demo\n",
        )
        entry = desktop_entry.parse_desktop_file(str(path))
        self.assertIsNotNone(entry)
        self.assertEqual(entry.desktop_id, "demo.desktop")
        self.assertEqual(entry.name, "Demo")
        self.assertEqual(entry.comment, "Una demo")
        self.assertEqual(entry.argv, ["/usr/bin/demo", "--flag"])
        self.assertEqual(entry.icon, "demo-icon")
        self.assertTrue(entry.terminal)
        self.assertFalse(entry.no_display)
        self.assertEqual(entry.categories, ("Utility", "Development"))
        self.assertEqual(entry.startup_wm_class, "Demo")

    def test_localized_name_prefers_language(self):
        path = write_desktop(
            self.dir,
            "loc.desktop",
            "[Desktop Entry]\nType=Application\nName=Files\nName[es]=Archivos\n"
            "Name[es_CO]=Archivos CO\nExec=/usr/bin/files\n",
        )
        env = {"LANGUAGE": "es_CO:es", "LC_ALL": "", "LANG": "C"}
        with mock.patch.dict(os.environ, env, clear=False):
            entry = desktop_entry.parse_desktop_file(str(path))
        self.assertEqual(entry.name, "Archivos CO")

    def test_localized_name_falls_back(self):
        path = write_desktop(
            self.dir,
            "loc2.desktop",
            "[Desktop Entry]\nType=Application\nName=Files\nName[fr]=Fichiers\nExec=/usr/bin/files\n",
        )
        with mock.patch.dict(os.environ, {"LANGUAGE": "es_CO:es", "LC_ALL": "", "LANG": "C"}):
            entry = desktop_entry.parse_desktop_file(str(path))
        self.assertEqual(entry.name, "Files")

    def test_exec_env_prefix_and_field_codes(self):
        self.assertEqual(
            desktop_entry.parse_exec_argv(
                "env BAMF_DESKTOP_FILE_HINT=/var/lib/snapd/desktop/applications/foo.desktop /snap/bin/foo %U"
            ),
            ["/snap/bin/foo"],
        )
        self.assertEqual(
            desktop_entry.parse_exec_argv("env -u FOO BAR=1 /opt/app %u %F"),
            ["/opt/app"],
        )
        self.assertEqual(
            desktop_entry.parse_exec_argv('"/opt/My App/run" --name "hola mundo" %i'),
            ["/opt/My App/run", "--name", "hola mundo"],
        )
        self.assertEqual(desktop_entry.parse_exec_argv(""), [])
        # Un %U dentro de una cadena entrecomillada no es un código de campo aislado.
        self.assertEqual(
            desktop_entry.parse_exec_argv('sh -c "echo %U"'),
            ["sh", "-c", "echo %U"],
        )

    def test_invalid_entries(self):
        self.assertIsNone(desktop_entry.parse_desktop_file(str(self.dir / "noexiste.desktop")))
        bad = write_desktop(self.dir, "bad.desktop", "esto no es ini\n")
        self.assertIsNone(desktop_entry.parse_desktop_file(str(bad)))
        link = write_desktop(
            self.dir, "link.desktop", "[Desktop Entry]\nType=Link\nName=Enlace\nExec=/usr/bin/x\n"
        )
        self.assertIsNone(desktop_entry.parse_desktop_file(str(link)))
        noname = write_desktop(self.dir, "noname.desktop", "[Desktop Entry]\nType=Application\nExec=/usr/bin/x\n")
        self.assertIsNone(desktop_entry.parse_desktop_file(str(noname)))
        noexec = write_desktop(self.dir, "noexec.desktop", "[Desktop Entry]\nType=Application\nName=X\n")
        self.assertIsNone(desktop_entry.parse_desktop_file(str(noexec)))

    def test_visibility(self):
        def entry_with(extra: str) -> desktop_entry.DesktopEntry:
            path = write_desktop(
                self.dir,
                "vis.desktop",
                "[Desktop Entry]\nType=Application\nName=Vis\nExec=/usr/bin/vis\n" + extra,
            )
            return desktop_entry.parse_desktop_file(str(path))

        self.assertTrue(desktop_entry.is_visible_app(entry_with("")))
        self.assertFalse(desktop_entry.is_visible_app(entry_with("NoDisplay=true\n")))
        self.assertFalse(desktop_entry.is_visible_app(entry_with("Hidden=true\n")))
        self.assertFalse(desktop_entry.is_visible_app(entry_with("OnlyShowIn=KDE;\n")))
        self.assertTrue(desktop_entry.is_visible_app(entry_with("OnlyShowIn=GNOME;KDE;\n")))
        self.assertFalse(desktop_entry.is_visible_app(entry_with("NotShowIn=GNOME;\n")))
        self.assertTrue(desktop_entry.is_visible_app(entry_with("NotShowIn=KDE;\n")))
        self.assertTrue(desktop_entry.is_visible_app(entry_with("Terminal=true\n")))

    def test_language_candidates(self):
        with mock.patch.dict(os.environ, {"LANGUAGE": "es_CO:es", "LC_ALL": "", "LANG": "C"}):
            self.assertEqual(desktop_entry.language_candidates(), ["es_CO", "es"])
        with mock.patch.dict(os.environ, {"LANGUAGE": "", "LC_ALL": "", "LANG": "C.UTF-8"}):
            self.assertEqual(desktop_entry.language_candidates(), [])


if __name__ == "__main__":
    unittest.main()
