"""Pruebas de utilidades comunes."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

PROJECT_DIR = Path(__file__).resolve().parent.parent
if str(PROJECT_DIR) not in sys.path:
    sys.path.insert(0, str(PROJECT_DIR))

from app import util  # noqa: E402


class HumanSizeTests(unittest.TestCase):
    def test_empty_and_zero(self):
        self.assertEqual(util.human_size(None), "")
        self.assertEqual(util.human_size(0), "")
        self.assertEqual(util.human_size(-5), "")

    def test_units(self):
        self.assertEqual(util.human_size(512), "512 B")
        self.assertEqual(util.human_size(1536), "1,5 KB")
        self.assertEqual(util.human_size(3 * 1024**2), "3 MB")
        self.assertEqual(util.human_size(150 * 1024**2), "150 MB")
        self.assertEqual(util.human_size(2.5 * 1024**3), "2,5 GB")
        self.assertEqual(util.human_size(1024**4), "1024 GB")

    def test_rounding(self):
        self.assertEqual(util.human_size(1024 * 1024 * 99.96), "100 MB")


class NormalizeFlatpakSizeTests(unittest.TestCase):
    def test_question_mark_separator(self):
        # Con LC_ALL=C flatpak 1.16 imprime «556.9?MB» en lugar del espacio fino.
        self.assertEqual(util.normalize_flatpak_size("556.9?MB"), "556,9 MB")
        self.assertEqual(util.normalize_flatpak_size("86.0?MB"), "86,0 MB")

    def test_regular_values(self):
        self.assertEqual(util.normalize_flatpak_size("406,1 MB"), "406,1 MB")
        self.assertEqual(util.normalize_flatpak_size("1.2 GB"), "1,2 GB")
        self.assertEqual(util.normalize_flatpak_size("123 KB"), "123 KB")
        self.assertEqual(util.normalize_flatpak_size("  9.6\u00a0MB "), "9,6 MB")
        self.assertEqual(util.normalize_flatpak_size(""), "")
        self.assertEqual(util.normalize_flatpak_size("desconocido"), "desconocido")

    def test_bytes_and_integer(self):
        self.assertEqual(util.normalize_flatpak_size("512 bytes"), "512 B")
        self.assertEqual(util.normalize_flatpak_size("2048"), "2 KB")


class PackageNameTests(unittest.TestCase):
    def test_dpkg_names(self):
        for name in ("thunderbird", "libgtk-4-1", "libgtk-4-1:amd64", "g++", "python3.13", "7zip"):
            self.assertTrue(util.valid_dpkg_name(name), name)
        for name in ("", "Thunderbird", "-bad", "bad name", "a/b", "pkg;rm", "ñ"):
            self.assertFalse(util.valid_dpkg_name(name), name)

    def test_flatpak_ids(self):
        for app_id in ("com.bitwarden.desktop", "org.kde.kdenlive", "io.github.jeffshee.Hidamari", "a_b"):
            self.assertTrue(util.valid_flatpak_id(app_id), app_id)
        for app_id in ("", "-evil", "com.foo bar", "a/b", "app;rm"):
            self.assertFalse(util.valid_flatpak_id(app_id), app_id)

    def test_strip_arch(self):
        self.assertEqual(util.strip_arch("libgtk-4-1:amd64"), "libgtk-4-1")
        self.assertEqual(util.strip_arch("thunderbird"), "thunderbird")


class PathHelpersTests(unittest.TestCase):
    def test_is_within(self):
        base = Path("/home/u")
        self.assertTrue(util.is_within(Path("/home/u"), base))
        self.assertTrue(util.is_within(Path("/home/u/app"), base))
        self.assertFalse(util.is_within(Path("/home/user2"), base))
        self.assertFalse(util.is_within(Path("/etc"), base))

    def test_display_path(self):
        home = Path("/home/u")
        self.assertEqual(util.display_path("/home/u", home), "~")
        self.assertEqual(util.display_path("/home/u/.local/opt/x", home), "~/.local/opt/x")
        self.assertEqual(util.display_path("/usr/bin/x", home), "/usr/bin/x")


class TextHelpersTests(unittest.TestCase):
    def test_tail_lines(self):
        self.assertEqual(util.tail_lines(""), "")
        self.assertEqual(util.tail_lines("a\nb\nc\nd\ne\n", 2), "d\ne")
        self.assertEqual(len(util.tail_lines("x" * 100, 4, 10)), 10)

    def test_clean_env(self):
        env = util.clean_env({"LC_ALL": "C"})
        self.assertEqual(env["LC_ALL"], "C")
        self.assertIn("PATH", env)

    def test_combined_output(self):
        class P:
            stdout = "out\n"
            stderr = "err\n"

        self.assertEqual(util.combined_output(P()), "out\nerr")
        P.stderr = ""
        self.assertEqual(util.combined_output(P()), "out")
        P.stdout = ""
        P.stderr = "err\n"
        self.assertEqual(util.combined_output(P()), "err")


if __name__ == "__main__":
    unittest.main()
