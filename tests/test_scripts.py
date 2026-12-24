"""Pruebas de los scripts de instalación de usuario, logo y anclaje al dock."""

from __future__ import annotations

import importlib.util
import sys
import tempfile
import unittest
from pathlib import Path

PROJECT_DIR = Path(__file__).resolve().parent.parent
if str(PROJECT_DIR) not in sys.path:
    sys.path.insert(0, str(PROJECT_DIR))

from app import APP_ID, APP_NAME  # noqa: E402


def load_script(name: str):
    path = PROJECT_DIR / "scripts" / f"{name}.py"
    spec = importlib.util.spec_from_file_location(f"desinstalador_script_{name}", path)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


install_user = load_script("install_user")
set_logo = load_script("set_logo")
pin_to_dock = load_script("pin_to_dock")

DESKTOP_ID = f"{APP_ID}.desktop"


class InstallUserTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(prefix="desinstalador-install-")
        self.home = Path(self._tmp.name).resolve()

    def tearDown(self):
        self._tmp.cleanup()

    def test_exec_quote(self):
        self.assertEqual(install_user.exec_quote("/home/u/.local/bin/desinstalador"), "/home/u/.local/bin/desinstalador")
        self.assertEqual(install_user.exec_quote("/home/a b/app"), '"/home/a b/app"')
        self.assertEqual(install_user.exec_quote("/home/a/$x"), '"/home/a/\\$x"')

    def test_desktop_entry_text(self):
        text = install_user.desktop_entry_text("/home/u/.local/bin/desinstalador")
        self.assertIn("[Desktop Entry]", text)
        self.assertIn("Type=Application", text)
        self.assertIn(f"Name={APP_NAME}", text)
        self.assertIn("Exec=/home/u/.local/bin/desinstalador\n", text)
        self.assertIn(f"Icon={APP_ID}\n", text)
        self.assertIn("Terminal=false\n", text)
        self.assertIn("X-Desinstalador-Self=true\n", text)

    def test_install_creates_launcher_desktop_file_and_bundled_icons(self):
        created = install_user.install(self.home)
        paths = {str(p) for p in created}
        bin_link = self.home / ".local/bin/desinstalador"
        desktop = self.home / ".local/share/applications" / DESKTOP_ID
        icons_root = self.home / ".local/share/icons/hicolor"
        placeholder = icons_root / "scalable/apps" / f"{APP_ID}.svg"
        self.assertTrue(bin_link.is_symlink())
        self.assertEqual(bin_link.resolve(), (PROJECT_DIR / "bin" / "desinstalador").resolve())
        self.assertTrue(desktop.is_file())
        self.assertFalse(placeholder.exists())
        expected_icons = {
            icons_root / f"{size}x{size}" / "apps" / f"{APP_ID}.png"
            for size in (16, 24, 32, 48, 64, 128, 256, 512)
        }
        self.assertEqual({p for p in map(Path, paths) if p not in (bin_link, desktop)}, expected_icons)
        for icon in expected_icons:
            self.assertTrue(icon.is_file(), icon)
        self.assertEqual(paths, {str(bin_link), str(desktop)} | {str(p) for p in expected_icons})
        content = desktop.read_text(encoding="utf-8")
        self.assertIn(f"Exec={bin_link}\n", content)
        ok, message = install_user.validate_desktop_file(desktop)
        self.assertTrue(ok, message)

    def test_install_is_idempotent(self):
        install_user.install(self.home)
        created_again = install_user.install(self.home)
        # Los iconos ya están instalados: no se vuelven a copiar ni se pisa el logo.
        self.assertEqual(len(created_again), 2)
        icons = list((self.home / ".local/share/icons/hicolor").glob(f"*/apps/{APP_ID}.png"))
        self.assertEqual(len(icons), 8)
        desktop = self.home / ".local/share/applications" / DESKTOP_ID
        ok, message = install_user.validate_desktop_file(desktop)
        self.assertTrue(ok, message)

    def test_install_falls_back_to_placeholder_without_bundled_logo(self):
        project = self.home / "proyecto-sin-logo"
        (project / "bin").mkdir(parents=True)
        (project / "assets").mkdir()
        (project / "desinstalador.py").write_text("# entrada\n", encoding="utf-8")
        (project / "bin" / "desinstalador").write_text("#!/bin/sh\n", encoding="utf-8")
        (project / "assets" / "icon.svg").write_text("<svg/>", encoding="utf-8")
        profile = self.home / "perfil"
        created = install_user.install(profile, project_dir=project)
        placeholder = profile / ".local/share/icons/hicolor/scalable/apps" / f"{APP_ID}.svg"
        self.assertEqual(len(created), 3)
        self.assertTrue(placeholder.is_file())
        self.assertFalse(list((profile / ".local/share/icons/hicolor").glob("*/apps/*.png")))

    def test_install_refuses_foreign_launcher_unless_forced(self):
        bin_link = self.home / ".local/bin/desinstalador"
        bin_link.parent.mkdir(parents=True)
        bin_link.write_text("#!/bin/sh\necho ajeno\n", encoding="utf-8")
        with self.assertRaises(install_user.InstallError):
            install_user.install(self.home)
        self.assertFalse(bin_link.is_symlink())
        self.assertEqual(bin_link.read_text(encoding="utf-8"), "#!/bin/sh\necho ajeno\n")

        install_user.install(self.home, force=True)
        self.assertTrue(bin_link.is_symlink())
        self.assertEqual(bin_link.resolve(), (PROJECT_DIR / "bin" / "desinstalador").resolve())

    def test_install_does_not_replace_existing_png_logo_with_placeholder(self):
        png = self.home / ".local/share/icons/hicolor/256x256/apps" / f"{APP_ID}.png"
        png.parent.mkdir(parents=True)
        png.write_bytes(b"png")
        install_user.install(self.home)
        placeholder = self.home / ".local/share/icons/hicolor/scalable/apps" / f"{APP_ID}.svg"
        self.assertFalse(placeholder.exists())
        self.assertTrue(png.exists())


class SetLogoTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(prefix="desinstalador-logo-")
        self.base = Path(self._tmp.name).resolve()
        self.home = self.base / "home"
        self.home.mkdir()
        self.project = self.base / "project"
        self.project.mkdir()

    def tearDown(self):
        self._tmp.cleanup()

    def _make_png(self, name: str, size: tuple[int, int], color: tuple[int, int, int, int] = (200, 30, 30, 255)) -> Path:
        from PIL import Image

        path = self.base / name
        Image.new("RGBA", size, color).save(path, format="PNG")
        return path

    def _install_placeholder(self) -> Path:
        placeholder = self.home / ".local/share/icons/hicolor/scalable/apps" / f"{APP_ID}.svg"
        placeholder.parent.mkdir(parents=True)
        placeholder.write_text("<svg xmlns='http://www.w3.org/2000/svg'/>", encoding="utf-8")
        return placeholder

    def test_install_logo_generates_all_sizes_and_removes_placeholder(self):
        from PIL import Image

        placeholder = self._install_placeholder()
        source = self._make_png("logo.png", (300, 150))  # no cuadrada: se centra sin deformar
        written, master_path = set_logo.install_logo(source, self.home, project_dir=self.project)

        self.assertEqual(master_path, self.project / "assets" / "logo.png")
        self.assertTrue(master_path.is_file())
        self.assertEqual(len(written), len(set_logo.ICON_SIZES))
        self.assertFalse(placeholder.exists())

        for size, icon_path in zip(set_logo.ICON_SIZES, written):
            self.assertTrue(icon_path.is_file(), icon_path)
            self.assertEqual(icon_path.parent, self.home / ".local/share/icons" / "hicolor" / f"{size}x{size}" / "apps")
            self.assertEqual(icon_path.name, f"{APP_ID}.png")
            packaged = (
                self.project / "assets/icons/hicolor" / f"{size}x{size}" / "apps" / f"{APP_ID}.png"
            )
            self.assertTrue(packaged.is_file(), packaged)
            with Image.open(icon_path) as img:
                self.assertEqual(img.size, (size, size))
                self.assertEqual(img.mode, "RGBA")

        with Image.open(master_path) as master:
            self.assertEqual(master.size, (512, 512))
            master = master.convert("RGBA")
            self.assertEqual(master.getpixel((256, 256)), (200, 30, 30, 255))
            self.assertEqual(master.getpixel((2, 2))[3], 0)
            self.assertEqual(master.getpixel((256, 160)), (200, 30, 30, 255))
            self.assertEqual(master.getpixel((256, 10))[3], 0)

    def test_square_logo_has_no_transparent_padding(self):
        from PIL import Image

        source = self._make_png("cuadrado.png", (256, 256), (10, 200, 90, 255))
        written, _ = set_logo.install_logo(source, self.home, project_dir=self.project)
        with Image.open(written[-1]) as img:
            rgba = img.convert("RGBA")
            self.assertEqual(rgba.getpixel((0, 0)), (10, 200, 90, 255))
            self.assertEqual(rgba.getpixel((511, 511)), (10, 200, 90, 255))

    def test_svg_logo_is_supported(self):
        from PIL import Image

        placeholder = self._install_placeholder()
        written, master_path = set_logo.install_logo(
            PROJECT_DIR / "assets" / "icon.svg", self.home, project_dir=self.project
        )
        self.assertFalse(placeholder.exists())
        self.assertEqual(len(written), len(set_logo.ICON_SIZES))
        with Image.open(master_path) as img:
            self.assertEqual(img.size, (512, 512))
            rgba = img.convert("RGBA")
            # El icono provisional tiene fondo azul opaco en el centro.
            center = rgba.getpixel((256, 256))
            self.assertEqual(center[3], 255)
            self.assertGreater(center[2], center[0])

    def test_invalid_inputs_raise_logo_error(self):
        with self.assertRaises(set_logo.LogoError):
            set_logo.load_image(self.base / "no-existe.png")
        bad = self.base / "roto.png"
        bad.write_bytes(b"esto no es una imagen")
        with self.assertRaises(set_logo.LogoError):
            set_logo.load_image(bad)
        with self.assertRaises(set_logo.LogoError):
            set_logo._download("file:///etc/passwd", self.base)
        with self.assertRaises(set_logo.LogoError):
            set_logo._download("ftp://ejemplo.com/logo.png", self.base)

    def test_small_image_warns_but_works(self):
        source = self._make_png("pequeno.png", (32, 32))
        written, _ = set_logo.install_logo(source, self.home, project_dir=self.project)
        self.assertEqual(len(written), len(set_logo.ICON_SIZES))


class PinToDockTests(unittest.TestCase):
    def test_with_pinned(self):
        self.assertEqual(pin_to_dock.DESKTOP_ID, DESKTOP_ID)
        self.assertEqual(pin_to_dock.with_pinned([]), [DESKTOP_ID])
        self.assertEqual(
            pin_to_dock.with_pinned(["firefox.desktop"]), ["firefox.desktop", DESKTOP_ID]
        )
        already = ["firefox.desktop", DESKTOP_ID, "code.desktop"]
        self.assertEqual(pin_to_dock.with_pinned(already), already)
        original = ["a.desktop"]
        result = pin_to_dock.with_pinned(original)
        self.assertEqual(original, ["a.desktop"])
        self.assertIsNot(result, original)

    def test_find_desktop_file_user_and_system_locations(self):
        with tempfile.TemporaryDirectory(prefix="desinstalador-pin-") as tmp:
            base = Path(tmp)
            home = base / "home"
            home.mkdir()
            system_data = base / "usr/share"
            system_file = system_data / "applications" / DESKTOP_ID
            system_file.parent.mkdir(parents=True)
            system_file.write_text("[Desktop Entry]\n", encoding="utf-8")

            self.assertIsNone(pin_to_dock.find_desktop_file(home, data_dirs=str(base / "nada")))
            self.assertEqual(
                pin_to_dock.find_desktop_file(home, data_dirs=f"{base / 'nada'}:{system_data}"),
                system_file,
            )
            user_file = home / ".local/share/applications" / DESKTOP_ID
            user_file.parent.mkdir(parents=True)
            user_file.write_text("[Desktop Entry]\n", encoding="utf-8")
            self.assertEqual(
                pin_to_dock.find_desktop_file(home, data_dirs=f"{base / 'nada'}:{system_data}"),
                user_file,
            )
            custom_home = base / "xdg"
            self.assertEqual(
                pin_to_dock.find_desktop_file(
                    home, data_home=str(custom_home), data_dirs=str(base / "nada")
                ),
                None,
            )


if __name__ == "__main__":
    unittest.main()
