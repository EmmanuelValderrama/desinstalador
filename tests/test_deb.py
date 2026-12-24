"""Pruebas del empaquetado .deb (usan dpkg-deb y no tocan el sistema real)."""

from __future__ import annotations

import hashlib
import importlib.util
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

PROJECT_DIR = Path(__file__).resolve().parent.parent
if str(PROJECT_DIR) not in sys.path:
    sys.path.insert(0, str(PROJECT_DIR))

from app import APP_ID, APP_NAME, APP_VERSION  # noqa: E402


def load_script(name: str):
    path = PROJECT_DIR / "scripts" / f"{name}.py"
    spec = importlib.util.spec_from_file_location(f"desinstalador_script_{name}", path)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


build_deb = load_script("build_deb")

DESKTOP_ID = f"{APP_ID}.desktop"
HAVE_DPKG_DEB = shutil.which("dpkg-deb") is not None


@unittest.skipUnless(HAVE_DPKG_DEB, "dpkg-deb no está instalado")
class BuildDebTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._tmp = tempfile.TemporaryDirectory(prefix="desinstalador-deb-test-")
        cls.base = Path(cls._tmp.name)
        cls.deb = build_deb.build_deb(cls.base / "dist", project_dir=PROJECT_DIR)
        listing = subprocess.run(
            ["dpkg-deb", "-c", str(cls.deb)],
            capture_output=True,
            text=True,
            check=False,
        )
        if listing.returncode != 0:
            raise RuntimeError(listing.stderr)
        cls.listing = listing.stdout
        cls.control = cls.base / "control"
        proc = subprocess.run(
            ["dpkg-deb", "-e", str(cls.deb), str(cls.control)],
            capture_output=True,
            text=True,
            check=False,
        )
        if proc.returncode != 0:
            raise RuntimeError(proc.stderr)
        cls.root = cls.base / "root"
        proc = subprocess.run(
            ["dpkg-deb", "-x", str(cls.deb), str(cls.root)],
            capture_output=True,
            text=True,
            check=False,
        )
        if proc.returncode != 0:
            raise RuntimeError(proc.stderr)

    @classmethod
    def tearDownClass(cls):
        cls._tmp.cleanup()

    def test_package_name_and_control_metadata(self):
        self.assertEqual(self.deb.name, f"desinstalador_{APP_VERSION}_all.deb")
        fields = {}
        for line in (self.control / "control").read_text(encoding="utf-8").splitlines():
            if ":" in line and not line.startswith(" "):
                key, value = line.split(":", 1)
                fields[key] = value.strip()
        self.assertEqual(fields["Package"], "desinstalador")
        self.assertEqual(fields["Version"], APP_VERSION)
        self.assertEqual(fields["Architecture"], "all")
        self.assertIn("Emmanuel Valderrama", fields["Maintainer"])
        self.assertEqual(fields["Homepage"], "https://github.com/EmmanuelValderrama/desinstalador")
        self.assertIn("python3-gi", fields["Depends"])
        self.assertIn("gir1.2-gtk-4.0", fields["Depends"])
        self.assertIn("gir1.2-adw-1 (>= 1.5)", fields["Depends"])
        self.assertIn("pkexec | policykit-1", fields["Depends"])
        self.assertIn("flatpak", fields["Recommends"])
        self.assertGreater(int(fields["Installed-Size"]), 0)
        self.assertIn(APP_NAME, fields["Description"])
        self.assertIn("Debian, Ubuntu, Mint", fields["Description"])

    def test_installed_layout_and_symlink(self):
        launcher = self.root / "usr/bin/desinstalador"
        self.assertTrue(launcher.is_symlink())
        self.assertEqual(os.readlink(launcher), "../lib/desinstalador/bin/desinstalador")
        for relative in (
            "usr/lib/desinstalador/desinstalador.py",
            "usr/lib/desinstalador/app/__init__.py",
            "usr/lib/desinstalador/app/ui.py",
            "usr/lib/desinstalador/app/local_backend.py",
            "usr/lib/desinstalador/bin/desinstalador",
            "usr/lib/desinstalador/scripts/pin_to_dock.py",
            f"usr/share/applications/{DESKTOP_ID}",
            "usr/share/doc/desinstalador/README.md",
            "usr/share/doc/desinstalador/copyright",
            "usr/share/doc/desinstalador/changelog.Debian.gz",
        ):
            self.assertTrue((self.root / relative).is_file(), relative)
        for size in build_deb.ICON_SIZES:
            icon = self.root / f"usr/share/icons/hicolor/{size}x{size}/apps/{APP_ID}.png"
            self.assertTrue(icon.is_file(), size)
            self.assertEqual(icon.read_bytes()[:8], b"\x89PNG\r\n\x1a\n")
        self.assertTrue(os.access(self.root / "usr/lib/desinstalador/bin/desinstalador", os.X_OK))
        self.assertTrue(os.access(self.root / "usr/lib/desinstalador/scripts/pin_to_dock.py", os.X_OK))

    def test_no_development_or_placeholder_files_inside(self):
        self.assertNotIn("__pycache__", self.listing)
        self.assertNotIn(".pyc", self.listing)
        self.assertNotIn("icon.svg", self.listing)
        self.assertNotIn("set_logo.py", self.listing)
        self.assertNotIn("build_deb.py", self.listing)
        self.assertNotIn("DEBIAN", self.listing)
        files = [str(p.relative_to(self.root)) for p in self.root.rglob("*")]
        self.assertFalse([f for f in files if "__pycache__" in f or f.endswith(".pyc")])
        self.assertFalse([f for f in files if f.endswith("icon.svg")])
        self.assertNotIn("usr/lib/desinstalador/scripts/set_logo.py", files)
        self.assertNotIn("usr/lib/desinstalador/scripts/build_deb.py", files)
        self.assertFalse((self.root / "DEBIAN").exists())

    def test_package_permissions_are_deterministic(self):
        # Nada debe salir con permisos de grupo/otros de escritura (p. ej. 0775 por umask 002).
        for line in self.listing.splitlines():
            mode = line.split()[0]
            if mode.startswith("-"):
                self.assertIn(mode, ("-rw-r--r--", "-rwxr-xr-x"), line)
            elif mode.startswith("d"):
                self.assertEqual(mode, "drwxr-xr-x", line)
            elif mode.startswith("l"):
                self.assertTrue(mode.startswith("lrwxrwxrwx"), line)
            self.assertIn("root/root", line)

    def test_desktop_entry_is_valid_and_points_to_system_launcher(self):
        desktop = self.root / f"usr/share/applications/{DESKTOP_ID}"
        text = desktop.read_text(encoding="utf-8")
        self.assertIn("Exec=/usr/bin/desinstalador\n", text)
        self.assertIn(f"Icon={APP_ID}\n", text)
        self.assertIn("X-Desinstalador-Self=true\n", text)
        self.assertIn("Categories=Settings;PackageManager;\n", text)
        validator = shutil.which("desktop-file-validate")
        if validator:
            proc = subprocess.run(
                [validator, str(desktop)], capture_output=True, text=True, check=False
            )
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            self.assertEqual((proc.stdout + proc.stderr).strip(), "")

    def test_control_scripts_have_valid_shell_syntax_and_md5sums_match(self):
        for name in ("postinst", "postrm"):
            script = self.control / name
            self.assertTrue(os.access(script, os.X_OK), name)
            proc = subprocess.run(["sh", "-n", str(script)], capture_output=True, text=True, check=False)
            self.assertEqual(proc.returncode, 0, proc.stderr)
        md5_path = self.control / "md5sums"
        entries = {}
        for line in md5_path.read_text(encoding="utf-8").splitlines():
            digest, relative = line.split("  ", 1)
            entries[relative] = digest
        self.assertIn("usr/lib/desinstalador/app/ui.py", entries)
        self.assertIn(f"usr/share/applications/{DESKTOP_ID}", entries)
        self.assertNotIn("usr/bin/desinstalador", entries)  # es un enlace simbólico
        for relative, digest in entries.items():
            self.assertEqual(hashlib.md5((self.root / relative).read_bytes()).hexdigest(), digest, relative)

    def test_extracted_launcher_reports_version(self):
        launcher = self.root / "usr/bin/desinstalador"
        env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")
        proc = subprocess.run(
            [str(launcher), "--version"], capture_output=True, text=True, check=False, env=env
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(proc.stdout.strip(), f"{APP_NAME} {APP_VERSION}")

    def test_missing_icons_raise_build_error(self):
        fake = self.base / "proyecto-incompleto"
        fake.mkdir()
        with self.assertRaises(build_deb.BuildError) as ctx:
            build_deb.build_deb(self.base / "otra-salida", project_dir=fake)
        self.assertIn("Faltan archivos", str(ctx.exception))


if __name__ == "__main__":
    unittest.main()
