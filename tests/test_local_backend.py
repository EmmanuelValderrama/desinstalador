"""Pruebas del proveedor de aplicaciones locales con un HOME falso temporal.

Ninguna prueba toca el directorio personal real: todo se crea y se borra
dentro de un directorio temporal.
"""

from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path

PROJECT_DIR = Path(__file__).resolve().parent.parent
if str(PROJECT_DIR) not in sys.path:
    sys.path.insert(0, str(PROJECT_DIR))

from app import local_backend  # noqa: E402
from app.local_backend import LocalUninstallError  # noqa: E402
from app.models import AppItem, SOURCE_APT, SOURCE_LOCAL  # noqa: E402


def make_executable(path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    path.chmod(0o755)
    return path


def write_desktop(apps_dir: Path, name: str, lines: list[str]) -> Path:
    apps_dir.mkdir(parents=True, exist_ok=True)
    path = apps_dir / name
    path.write_text("[Desktop Entry]\nType=Application\n" + "\n".join(lines) + "\n", encoding="utf-8")
    return path


def local_item(details: dict, name: str = "App", **kwargs) -> AppItem:
    base = dict(
        id=f"local:{details.get('root') or details.get('kind')}",
        source=SOURCE_LOCAL,
        name=name,
        identifier="~",
        details=details,
    )
    base.update(kwargs)
    return AppItem(**base)


class FixtureCase(unittest.TestCase):
    """Crea un HOME falso con todos los tipos de aplicaciones locales."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(prefix="desinstalador-local-")
        self.home = Path(self._tmp.name).resolve()
        self.apps = self.home / ".local" / "share" / "applications"
        self.icons = self.home / ".local" / "share" / "icons" / "hicolor"
        self.bin = self.home / ".local" / "bin"
        self._build()

    def tearDown(self):
        self._tmp.cleanup()

    def _build(self) -> None:
        home = self.home
        apps = self.apps
        icons = self.icons

        # 1. App en ~/.local/opt con lanzador visible, oculto y otro oculto, iconos y enlace en bin.
        self.myapp_root = home / ".local" / "opt" / "myapp"
        self.myapp_exe = make_executable(self.myapp_root / "myapp")
        write_desktop(apps, "myapp.desktop", ["Name=My App", "Comment=Prueba local", f"Exec={self.myapp_exe} %U", "Icon=myapp"])
        write_desktop(apps, "org.example.MyApp.desktop", ["Name=My App", "NoDisplay=true", f"Exec={self.myapp_exe}", "Icon=myapp"])
        write_desktop(apps, "solo-oculto.desktop", ["Name=Oculto", "NoDisplay=true", f"Exec={self.myapp_exe}"])
        (icons / "64x64" / "apps").mkdir(parents=True, exist_ok=True)
        (icons / "128x128" / "apps").mkdir(parents=True, exist_ok=True)
        self.icon_64 = icons / "64x64" / "apps" / "myapp.png"
        self.icon_128 = icons / "128x128" / "apps" / "myapp.png"
        self.icon_other = icons / "64x64" / "apps" / "otra.png"
        for icon in (self.icon_64, self.icon_128, self.icon_other):
            icon.write_bytes(b"png")
        self.bin.mkdir(parents=True, exist_ok=True)
        self.myapp_link = self.bin / "myapp"
        self.myapp_link.symlink_to(self.myapp_exe)

        # 2. AppImage con carpeta propia en ~/.local/share.
        self.wispr_root = home / ".local" / "share" / "wispr-flow"
        self.wispr_exe = make_executable(self.wispr_root / "WisprFlow.AppImage")
        write_desktop(apps, "wispr.desktop", ["Name=Wispr Flow", f"Exec={self.wispr_exe}"])

        # 3. AppImage suelto en el home con dos lanzadores y un icono absoluto.
        self.lm_file = make_executable(home / "LM_Studio.AppImage")
        self.lm_icon = icons / "512x512" / "apps" / "lm-studio.png"
        self.lm_icon.parent.mkdir(parents=True, exist_ok=True)
        self.lm_icon.write_bytes(b"png")
        write_desktop(apps, "lm-studio.desktop", ["Name=LM Studio", f"Exec={self.lm_file}", f"Icon={self.lm_icon}"])
        write_desktop(apps, "ai.elementlabs.lmstudio.desktop", ["Name=LM Studio", f"Exec={self.lm_file}", f"Icon={self.lm_icon}"])

        # 4. Binario local resuelto por PATH (Exec relativo).
        self.noisetorch = make_executable(self.bin / "noisetorch")
        write_desktop(apps, "noisetorch.desktop", ["Name=NoiseTorch", "Exec=noisetorch", "Icon=noisetorch"])

        # 5. Acceso directo web (PWA de Brave).
        self.web_icon = icons / "512x512" / "apps" / "brave-abc-Default.png"
        self.web_icon.write_bytes(b"png")
        write_desktop(
            apps,
            "brave-abc-Default.desktop",
            [
                "Name=Apuntes",
                "Exec=/opt/brave.com/brave-origin/brave-origin --user-data-dir=/tmp/perfil --app-id=abc",
                f"Icon={self.web_icon}",
            ],
        )

        # 6. Juego de Steam (informativo, no desinstalable desde aquí).
        write_desktop(
            apps,
            "BLOODSTRIKE.desktop",
            ["Name=BLOODSTRIKE", "Exec=steam steam://rungameid/3199170", "Icon=steam_icon_3199170"],
        )

        # 7. Entradas que deben ignorarse.
        write_desktop(
            apps,
            "com.emanuel.Desinstalador.desktop",
            ["Name=Desinstalador", f"Exec={self.myapp_exe}", "X-Desinstalador-Self=true"],
        )
        write_desktop(
            apps,
            "otro-self.desktop",
            ["Name=Otro", f"Exec={self.myapp_exe}", "X-Desinstalador-Self=true"],
        )
        write_desktop(apps, "sistema.desktop", ["Name=Sistema", "Exec=/usr/bin/true", "Icon=system"])
        (home / "Documents").mkdir(exist_ok=True)
        (home / "Documents" / "notas.txt").write_text("x", encoding="utf-8")
        write_desktop(apps, "notas.desktop", ["Name=Notas", f"Exec={home / 'Documents' / 'notas.txt'}"])
        (apps / "roto.desktop").write_text("esto no es un .desktop válido\n", encoding="utf-8")

    def scan(self) -> dict[str, AppItem]:
        return {item.id: item for item in local_backend.scan_local_apps(self.home)}

    def item(self, app_id: str) -> AppItem:
        apps = self.scan()
        self.assertIn(app_id, apps, msg=f"ids detectados: {sorted(apps)}")
        return apps[app_id]


class ScanLocalTests(FixtureCase):
    def test_detects_only_user_apps(self):
        items = local_backend.scan_local_apps(self.home)
        names = sorted(item.name for item in items)
        self.assertEqual(names, ["Apuntes", "BLOODSTRIKE", "LM Studio", "My App", "NoiseTorch", "Wispr Flow"])
        self.assertNotIn("Otro", names)
        self.assertNotIn("Sistema", names)
        self.assertNotIn("Notas", names)
        self.assertNotIn("Desinstalador", names)

    def test_opt_app_details(self):
        item = self.item(f"local:app:dir:{self.myapp_root}")
        self.assertEqual(item.source, SOURCE_LOCAL)
        self.assertEqual(item.name, "My App")
        self.assertEqual(item.summary, "Prueba local")
        self.assertEqual(item.identifier, "~/.local/opt/myapp")
        self.assertEqual(item.icon, "myapp")
        self.assertTrue(item.removable)
        self.assertEqual(item.details["kind"], "app")
        self.assertEqual(item.details["root_kind"], "dir")
        self.assertEqual(item.details["root"], str(self.myapp_root))
        entries = sorted(Path(p).name for p in item.details["entries"])
        self.assertEqual(entries, ["myapp.desktop", "org.example.MyApp.desktop", "solo-oculto.desktop"])

    def test_share_appimage_dir(self):
        item = self.item(f"local:app:dir:{self.wispr_root}")
        self.assertEqual(item.name, "Wispr Flow")
        self.assertEqual(item.identifier, "~/.local/share/wispr-flow")
        self.assertEqual(item.details["root_kind"], "dir")

    def test_loose_appimage_grouped(self):
        item = self.item(f"local:app:file:{self.lm_file}")
        self.assertEqual(item.name, "LM Studio")
        self.assertEqual(item.identifier, "~/LM_Studio.AppImage")
        self.assertEqual(item.details["root_kind"], "file")
        self.assertEqual(item.details["root"], str(self.lm_file))
        self.assertEqual(len(item.details["entries"]), 2)
        self.assertEqual(item.icon, str(self.lm_icon))
        self.assertTrue(item.size_label)

    def test_path_binary(self):
        item = self.item(f"local:app:file:{self.noisetorch}")
        self.assertEqual(item.name, "NoiseTorch")
        self.assertEqual(item.identifier, "~/.local/bin/noisetorch")
        self.assertEqual(item.details["root"], str(self.noisetorch))
        self.assertEqual(item.details["root_kind"], "file")

    def test_web_shortcut(self):
        item = self.item("local:web:abc")
        self.assertEqual(item.name, "Apuntes")
        self.assertEqual(item.identifier, "Acceso directo web")
        self.assertEqual(item.details["kind"], "web")
        self.assertEqual(item.details["web_key"], "abc")
        self.assertTrue(item.removable)
        self.assertEqual(item.icon, str(self.web_icon))

    def test_steam_is_not_removable(self):
        item = self.item("steam:3199170")
        self.assertEqual(item.source, "steam")
        self.assertFalse(item.removable)
        self.assertTrue(item.not_removable_reason)
        self.assertEqual(item.details["steam_id"], "3199170")

    def test_missing_home_apps_dir_is_empty(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(local_backend.scan_local_apps(tmp), [])


class UninstallLocalTests(FixtureCase):
    def test_uninstall_opt_app_removes_everything_of_the_app(self):
        item = self.item(f"local:app:dir:{self.myapp_root}")
        message = local_backend.uninstall_local_app(item, home=self.home)
        self.assertIn("Correcto", message)
        self.assertIn("~/.local/opt/myapp", message)
        self.assertFalse(self.myapp_root.exists())
        for name in ("myapp.desktop", "org.example.MyApp.desktop", "solo-oculto.desktop"):
            self.assertFalse((self.apps / name).exists(), name)
        self.assertFalse(os.path.lexists(self.myapp_link))
        self.assertFalse(self.icon_64.exists())
        self.assertFalse(self.icon_128.exists())
        # No se toca lo ajeno
        self.assertTrue(self.icon_other.exists())
        self.assertTrue(self.lm_icon.exists())
        self.assertTrue(self.lm_file.exists())
        self.assertTrue((self.apps / "lm-studio.desktop").exists())
        self.assertTrue(self.bin.is_dir())

    def test_rmtree_does_not_follow_symlinks_inside_root(self):
        precious = self.home / "Documents" / "precioso.txt"
        precious.write_text("no borrar", encoding="utf-8")
        (self.myapp_root / "datos").symlink_to(self.home / "Documents")
        item = self.item(f"local:app:dir:{self.myapp_root}")
        local_backend.uninstall_local_app(item, home=self.home)
        self.assertFalse(self.myapp_root.exists())
        self.assertTrue(precious.is_file())
        self.assertEqual(precious.read_text(encoding="utf-8"), "no borrar")

    def test_uninstall_share_appimage_dir(self):
        item = self.item(f"local:app:dir:{self.wispr_root}")
        message = local_backend.uninstall_local_app(item, home=self.home)
        self.assertIn("Correcto", message)
        self.assertFalse(self.wispr_root.exists())
        self.assertFalse((self.apps / "wispr.desktop").exists())

    def test_uninstall_loose_appimage_with_two_entries_and_absolute_icon(self):
        item = self.item(f"local:app:file:{self.lm_file}")
        local_backend.uninstall_local_app(item, home=self.home)
        self.assertFalse(self.lm_file.exists())
        self.assertFalse((self.apps / "lm-studio.desktop").exists())
        self.assertFalse((self.apps / "ai.elementlabs.lmstudio.desktop").exists())
        self.assertFalse(self.lm_icon.exists())
        self.assertTrue(self.icon_64.exists())
        self.assertTrue(self.web_icon.exists())

    def test_uninstall_path_binary(self):
        item = self.item(f"local:app:file:{self.noisetorch}")
        message = local_backend.uninstall_local_app(item, home=self.home)
        self.assertIn("Correcto", message)
        self.assertFalse(self.noisetorch.exists())
        self.assertFalse((self.apps / "noisetorch.desktop").exists())
        # El otro enlace de ~/.local/bin no se toca
        self.assertTrue(self.myapp_link.is_symlink())

    def test_uninstall_web_only_removes_shortcut_and_its_icon(self):
        item = self.item("local:web:abc")
        message = local_backend.uninstall_local_app(item, home=self.home)
        self.assertIn("acceso directo web", message)
        self.assertFalse((self.apps / "brave-abc-Default.desktop").exists())
        self.assertFalse(self.web_icon.exists())
        self.assertTrue(self.icon_other.exists())
        self.assertTrue(self.lm_icon.exists())
        self.assertTrue(self.lm_file.exists())

    def test_web_shortcuts_with_same_app_id_are_grouped(self):
        write_desktop(
            self.apps,
            "brave-abc-Perfil2.desktop",
            ["Name=Apuntes", "Exec=/opt/brave.com/brave-origin/brave-origin --app-id=abc --profile-directory=2", f"Icon={self.web_icon}"],
        )
        scans = local_backend.scan_local_apps(self.home)
        web_items = [a for a in scans if a.details.get("kind") == "web"]
        self.assertEqual(len(web_items), 1)
        self.assertEqual(len(web_items[0].details["entries"]), 2)
        local_backend.uninstall_local_app(web_items[0], home=self.home)
        self.assertFalse((self.apps / "brave-abc-Default.desktop").exists())
        self.assertFalse((self.apps / "brave-abc-Perfil2.desktop").exists())
        self.assertFalse(self.web_icon.exists())

    def test_icon_shared_with_another_web_shortcut_is_kept(self):
        write_desktop(
            self.apps,
            "brave-xyz-Otra.desktop",
            ["Name=Otra Web", "Exec=/opt/brave.com/brave-origin/brave-origin --app-id=xyz", f"Icon={self.web_icon}"],
        )
        scans = {a.id: a for a in local_backend.scan_local_apps(self.home)}
        apuntes = scans["local:web:abc"]
        otra = scans["local:web:xyz"]
        local_backend.uninstall_local_app(apuntes, home=self.home)
        self.assertTrue(self.web_icon.exists(), "el icono lo sigue usando otra web")
        local_backend.uninstall_local_app(otra, home=self.home)
        self.assertFalse(self.web_icon.exists())

    def test_named_icon_shared_with_another_app_is_kept(self):
        otra_root = self.home / ".local" / "opt" / "otraapp"
        exe = make_executable(otra_root / "otraapp")
        write_desktop(self.apps, "otraapp.desktop", ["Name=Otra App", f"Exec={exe}", "Icon=myapp"])
        scans = {a.id: a for a in local_backend.scan_local_apps(self.home)}
        local_backend.uninstall_local_app(scans[f"local:app:dir:{self.myapp_root}"], home=self.home)
        self.assertTrue(self.icon_64.exists())
        self.assertTrue(self.icon_128.exists())
        local_backend.uninstall_local_app(scans[f"local:app:dir:{otra_root}"], home=self.home)
        self.assertFalse(self.icon_64.exists())
        self.assertFalse(self.icon_128.exists())

    def test_uninstall_twice_is_a_safe_noop(self):
        item = self.item(f"local:app:dir:{self.myapp_root}")
        local_backend.uninstall_local_app(item, home=self.home)
        message = local_backend.uninstall_local_app(item, home=self.home)
        self.assertIn("ya no estaba instalada", message)

    def test_uninstall_cleans_leftover_entries_when_root_already_missing(self):
        item = self.item(f"local:app:dir:{self.myapp_root}")
        self.myapp_root.rename(self.home / "Documents" / "myapp-movida")
        message = local_backend.uninstall_local_app(item, home=self.home)
        self.assertIn("Correcto", message)
        self.assertFalse((self.apps / "myapp.desktop").exists())
        self.assertFalse(os.path.lexists(self.myapp_link))
        self.assertTrue((self.home / "Documents" / "myapp-movida").is_dir())

    def test_validate_local_item_ok(self):
        for item in local_backend.scan_local_apps(self.home):
            if item.removable:
                local_backend.validate_local_item(item, home=self.home)


class LocalSafetyTests(FixtureCase):
    def assert_rejected(self, item: AppItem, fragment: str) -> None:
        with self.assertRaises(LocalUninstallError) as ctx:
            local_backend.uninstall_local_app(item, home=self.home)
        self.assertIn(fragment, str(ctx.exception))

    def test_rejects_symlink_root(self):
        outside = self.home / "Documents" / "realapp"
        make_executable(outside / "realapp")
        link = self.home / ".local" / "opt" / "enlace"
        link.symlink_to(outside)
        item = local_item({"kind": "app", "root": str(link), "root_kind": "dir", "entries": []})
        self.assert_rejected(item, "enlace simbólico")
        self.assertTrue((outside / "realapp").is_file())

    def test_rejects_root_outside_home(self):
        with tempfile.TemporaryDirectory() as other:
            root = make_executable(Path(other) / "malo.AppImage")
            item = local_item({"kind": "app", "root": str(root), "root_kind": "file", "entries": []})
            self.assert_rejected(item, "fuera del directorio personal")
            self.assertTrue(root.exists())

    def test_rejects_root_home_itself(self):
        item = local_item({"kind": "app", "root": str(self.home), "root_kind": "dir", "entries": []})
        self.assert_rejected(item, "fuera del directorio personal")
        self.assertTrue(self.home.is_dir())

    def test_rejects_shared_or_parent_directories(self):
        cases = [
            (self.home / ".local" / "share", "no está en una ubicación permitida"),
            (self.home / ".local" / "opt", "no está en una ubicación permitida"),
            (self.home / ".local", "no está en una ubicación permitida"),
            (self.home / ".local" / "share" / "Trash", "directorio compartido"),
            (self.home / ".local" / "share" / "flatpak", "directorio compartido"),
            (self.home / ".local" / "share" / "applications", "directorio compartido"),
        ]
        for root, fragment in cases:
            root.mkdir(parents=True, exist_ok=True)
            item = local_item({"kind": "app", "root": str(root), "root_kind": "dir", "entries": []})
            self.assert_rejected(item, fragment)
            self.assertTrue(root.is_dir(), f"no debe borrarse {root}")

    def test_rejects_dot_named_directory(self):
        root = self.home / ".local" / "opt" / ".oculta"
        root.mkdir(parents=True, exist_ok=True)
        item = local_item({"kind": "app", "root": str(root), "root_kind": "dir", "entries": []})
        self.assert_rejected(item, "nombre reservado")
        self.assertTrue(root.is_dir())

    def test_rejects_non_normalized_path(self):
        raw = str(self.home) + "/.local/opt/../opt/myapp"
        item = local_item({"kind": "app", "root": raw, "root_kind": "dir", "entries": []})
        self.assert_rejected(item, "no está normalizada")
        self.assertTrue(self.myapp_root.is_dir())

    def test_rejects_relative_root(self):
        item = local_item({"kind": "app", "root": ".local/opt/myapp", "root_kind": "dir", "entries": []})
        self.assert_rejected(item, "no es absoluta")

    def test_rejects_file_outside_allowed_locations(self):
        item = local_item({"kind": "app", "root": str(self.home / "Documents" / "notas.txt"), "root_kind": "file", "entries": []})
        self.assert_rejected(item, "no está en una ubicación permitida")
        self.assertTrue((self.home / "Documents" / "notas.txt").exists())

    def test_rejects_type_mismatch(self):
        item = local_item({"kind": "app", "root": str(self.myapp_exe), "root_kind": "file", "entries": []})
        self.assert_rejected(item, "no está en una ubicación permitida")
        # Un directorio en ~/.local/bin no se borra como si fuera un archivo.
        subdir = self.bin / "subdir"
        subdir.mkdir()
        item = local_item({"kind": "app", "root": str(subdir), "root_kind": "file", "entries": []})
        self.assert_rejected(item, "ya no es un archivo regular")
        self.assertTrue(subdir.is_dir())
        # Un archivo donde se esperaba una carpeta de ~/.local/opt.
        file_root = self.home / ".local" / "opt" / "archivo"
        file_root.parent.mkdir(parents=True, exist_ok=True)
        file_root.write_text("x", encoding="utf-8")
        item = local_item({"kind": "app", "root": str(file_root), "root_kind": "dir", "entries": []})
        self.assert_rejected(item, "ya no es un directorio")
        self.assertTrue(file_root.is_file())

    def test_rejects_tampered_entries(self):
        base = {"kind": "app", "root": str(self.myapp_root), "root_kind": "dir"}
        bad_cases = [
            (["/etc/passwd"], "fuera de la carpeta de usuario"),
            ([str(self.home / "Documents" / "evil.desktop")], "fuera de la carpeta de usuario"),
            ([str(self.apps / "evil.sh")], "fuera de la carpeta de usuario"),
            ([str(self.apps / "com.emanuel.Desinstalador.desktop")], "propio Desinstalador"),
            ("no-es-lista", "Lista de lanzadores no válida"),
            ([123], "Ruta de lanzador no válida"),
            ([str(self.apps) + "-vieja/x.desktop"], "fuera de la carpeta de usuario"),
        ]
        for entries, fragment in bad_cases:
            item = local_item({**base, "entries": entries})
            self.assert_rejected(item, fragment)
        self.assertTrue(self.myapp_root.is_dir())
        self.assertTrue((self.apps / "com.emanuel.Desinstalador.desktop").exists())

    def test_rejects_unknown_kind_and_foreign_source(self):
        item = local_item({"kind": "raro", "entries": []})
        self.assert_rejected(item, "no soportado")
        item = local_item({"kind": "web", "entries": []})
        self.assert_rejected(item, "ya no existe")
        foreign = local_item({"kind": "app", "root": str(self.myapp_root), "root_kind": "dir", "entries": []})
        foreign.source = SOURCE_APT
        self.assert_rejected(foreign, "no es de tipo local")
        self.assertTrue(self.myapp_root.is_dir())

    def test_rejects_missing_root_fields(self):
        item = local_item({"kind": "app", "entries": []})
        self.assert_rejected(item, "no válidos")
        item = local_item({"kind": "app", "root": 123, "root_kind": "dir", "entries": []})
        self.assert_rejected(item, "no válidos")


if __name__ == "__main__":
    unittest.main()
