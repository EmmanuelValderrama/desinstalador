"""Pruebas de la previsualización y ejecución de desinstalaciones (con backends simulados)."""

from __future__ import annotations

import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

PROJECT_DIR = Path(__file__).resolve().parent.parent
if str(PROJECT_DIR) not in sys.path:
    sys.path.insert(0, str(PROJECT_DIR))

from app import operations  # noqa: E402
from app.apt_backend import AptSimulation  # noqa: E402
from app.models import AppItem, SOURCE_APT, SOURCE_FLATPAK, SOURCE_LOCAL, SOURCE_STEAM  # noqa: E402
from app.operations import classify_privileged_error, execute_uninstall, preview_uninstall  # noqa: E402


def completed(returncode: int = 0, stdout: str = "", stderr: str = "") -> subprocess.CompletedProcess[str]:
    return subprocess.CompletedProcess(args=["x"], returncode=returncode, stdout=stdout, stderr=stderr)


def apt_item(package: str, name: str | None = None, removable: bool = True) -> AppItem:
    return AppItem(
        id=f"apt:{package}",
        source=SOURCE_APT,
        name=name or package,
        identifier=package,
        removable=removable,
        details={"package": package},
    )


def flatpak_item(app_id: str, installation: str = "user") -> AppItem:
    return AppItem(
        id=f"flatpak:{installation}:{app_id}",
        source=SOURCE_FLATPAK,
        name=app_id,
        identifier=app_id,
        details={"app_id": app_id, "installation": installation},
    )


def web_item(entries: list[str], kind: str = "web", root: str = "", root_kind: str = "dir", name: str = "Web") -> AppItem:
    details: dict = {"kind": kind, "entries": entries}
    if kind == "app":
        details.update({"root": root, "root_kind": root_kind})
    return AppItem(
        id=f"local:{name}",
        source=SOURCE_LOCAL,
        name=name,
        details=details,
    )


class PreviewTests(unittest.TestCase):
    def test_apt_preview_ok_with_extra_removed_and_new_packages(self):
        items = [apt_item("evince", "Documentos"), apt_item("vlc")]
        simulation = AptSimulation(
            removed=["evince", "papers", "vlc"],
            installed=["libppsdocument-4.0-5"],
        )
        with mock.patch.object(operations.apt_backend, "simulate_remove", return_value=simulation) as sim:
            preview = preview_uninstall(items)
        sim.assert_called_once_with(["evince", "vlc"])
        self.assertTrue(preview.ok)
        self.assertEqual(preview.errors, [])
        self.assertEqual(preview.blocked, [])
        self.assertEqual(preview.extra_removed, ["papers"])
        self.assertEqual(preview.new_installed, ["libppsdocument-4.0-5"])
        self.assertIs(preview.apt_plan, simulation)

    def test_apt_blocked_by_protected_cascade(self):
        items = [apt_item("gnome-control-center", "Centro de control"), apt_item("thunderbird")]
        simulation = AptSimulation(
            removed=["gnome-control-center", "gnome-shell", "thunderbird"],
            protected_hits=["gnome-shell"],
        )
        with mock.patch.object(operations.apt_backend, "simulate_remove", return_value=simulation), mock.patch.object(
            operations.apt_backend,
            "find_blocked_packages",
            return_value={"gnome-control-center": ["gnome-shell"]},
        ):
            preview = preview_uninstall(items)
        self.assertFalse(preview.ok)
        self.assertEqual(len(preview.blocked), 1)
        self.assertEqual(preview.blocked[0].item.identifier, "gnome-control-center")
        self.assertEqual(preview.blocked[0].critical, ["gnome-shell"])
        self.assertEqual(preview.errors, [])
        self.assertIsNone(preview.apt_plan)

    def test_apt_blocked_fallback_marks_all_when_per_package_check_inconclusive(self):
        items = [apt_item("a"), apt_item("b")]
        simulation = AptSimulation(removed=["a", "gnome-session"], protected_hits=["gnome-session"])
        with mock.patch.object(operations.apt_backend, "simulate_remove", return_value=simulation), mock.patch.object(
            operations.apt_backend, "find_blocked_packages", return_value={}
        ):
            preview = preview_uninstall(items)
        self.assertFalse(preview.ok)
        self.assertEqual([b.item.identifier for b in preview.blocked], ["a", "b"])
        self.assertEqual(preview.blocked[0].critical, ["gnome-session"])

    def test_apt_simulation_error(self):
        with mock.patch.object(
            operations.apt_backend, "simulate_remove", return_value=AptSimulation(error="Unable to locate package foo")
        ):
            preview = preview_uninstall([apt_item("foo")])
        self.assertFalse(preview.ok)
        self.assertEqual(preview.errors, ["APT: Unable to locate package foo"])

    def test_apt_simulation_timeout(self):
        with mock.patch.object(
            operations.apt_backend, "simulate_remove", side_effect=subprocess.TimeoutExpired("apt-get", 120)
        ):
            preview = preview_uninstall([apt_item("foo")])
        self.assertFalse(preview.ok)
        self.assertIn("tardó demasiado", preview.errors[0])

    def test_apt_package_no_longer_installed(self):
        with mock.patch.object(
            operations.apt_backend, "simulate_remove", return_value=AptSimulation(removed=["vlc"])
        ):
            preview = preview_uninstall([apt_item("thunderbird"), apt_item("vlc")])
        self.assertFalse(preview.ok)
        self.assertIn("thunderbird", preview.errors[0])
        self.assertIn("ya no están instalados", preview.errors[0])
        self.assertIsNone(preview.apt_plan)

    def test_protected_items_are_not_even_simulated(self):
        with mock.patch.object(operations.apt_backend, "simulate_remove") as sim:
            preview = preview_uninstall([apt_item("gnome-shell", removable=False)])
        sim.assert_not_called()
        self.assertTrue(preview.ok)

    def test_local_invalid_reported_in_preview(self):
        outside = "/tmp/desinstalador-no-existe/malo.AppImage"
        item = web_item([], kind="app", root=outside, root_kind="file")
        preview = preview_uninstall([item], home=Path("/tmp/desinstalador-home-inexistente"))
        self.assertFalse(preview.ok)
        self.assertTrue(any("malo.AppImage" in error or "fuera del directorio personal" in error for error in preview.errors))

    def test_local_valid_in_preview(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            apps = home / ".local/share/applications"
            apps.mkdir(parents=True)
            shortcut = apps / "brave-x.desktop"
            shortcut.write_text("[Desktop Entry]\nType=Application\nName=Web\nExec=brave --app-id=x\n", encoding="utf-8")
            preview = preview_uninstall([web_item([str(shortcut)])], home=home)
            self.assertTrue(preview.ok)
            self.assertTrue(shortcut.exists())


class ClassifyErrorTests(unittest.TestCase):
    def test_authentication_codes(self):
        self.assertIn("Autenticación cancelada", classify_privileged_error(126, ""))
        self.assertIn("permisos de administrador", classify_privileged_error(127, ""))

    def test_lock_errors(self):
        messages = [
            "E: Could not get lock /var/lib/dpkg/lock-frontend. It is held by process 123 (apt-get)",
            "E: Unable to acquire the dpkg frontend lock (/var/lib/dpkg/lock-frontend), is another process using it?",
            "Waiting for cache lock: Could not get lock /var/lib/dpkg/lock-frontend.",
        ]
        for message in messages:
            text = classify_privileged_error(100, message)
            self.assertIn("otra actualización o gestor de paquetes", text, message)
            self.assertIn("Espera", text)

    def test_not_installed(self):
        self.assertIn("ya no está instalada", classify_privileged_error(100, "E: Unable to locate package foo"))
        self.assertIn("ya no está instalada", classify_privileged_error(1, "error: Nothing to do"))

    def test_prefers_last_e_line(self):
        output = "E: primero\nE: segundo error\n"
        self.assertEqual(classify_privileged_error(100, output), "segundo error")

    def test_generic(self):
        self.assertEqual(classify_privileged_error(1, "algo salió mal", "APT"), "algo salió mal")
        self.assertIn("Error de APT (código 5)", classify_privileged_error(5, "", "APT"))


class ExecuteTests(unittest.TestCase):
    def test_apt_success(self):
        item = apt_item("thunderbird", "Thunderbird")
        progress: list[str] = []
        with mock.patch.object(
            operations.apt_backend, "remove_packages", return_value=completed(0, "Remv thunderbird\n")
        ) as remove, mock.patch.object(operations.apt_backend, "is_installed", return_value=False):
            results = execute_uninstall([item], progress_callback=progress.append)
        remove.assert_called_once_with(["thunderbird"])
        self.assertEqual(len(results), 1)
        self.assertTrue(results[0].success)
        self.assertIn("Desinstalada correctamente", results[0].message)
        self.assertEqual(progress, ["Desinstalando paquetes APT…"])

    def test_apt_failure_reports_reason(self):
        item = apt_item("thunderbird")
        output = "E: Could not get lock /var/lib/dpkg/lock-frontend. It is held by process 1 (apt)\n"
        with mock.patch.object(operations.apt_backend, "remove_packages", return_value=completed(100, "", output)), mock.patch.object(
            operations.apt_backend, "is_installed", return_value=True
        ):
            results = execute_uninstall([item])
        self.assertFalse(results[0].success)
        self.assertIn("otra actualización o gestor de paquetes", results[0].message)

    def test_apt_reports_success_if_package_already_gone_even_with_error_code(self):
        item = apt_item("thunderbird")
        with mock.patch.object(operations.apt_backend, "remove_packages", return_value=completed(100, "E: algo\n")), mock.patch.object(
            operations.apt_backend, "is_installed", return_value=False
        ):
            results = execute_uninstall([item])
        self.assertTrue(results[0].success)

    def test_apt_auth_cancel_aborts_remaining_steps(self):
        apt = apt_item("vlc")
        fp_user = flatpak_item("org.example.User", "user")
        fp_system = flatpak_item("org.example.Sys", "system")
        web = web_item([], kind="web")
        with mock.patch.object(
            operations.apt_backend,
            "remove_packages",
            return_value=completed(126, "", "Error executing command as another user: Request dismissed"),
        ), mock.patch.object(operations.apt_backend, "is_installed") as apt_check, mock.patch.object(
            operations.flatpak_backend, "uninstall"
        ) as fp_uninstall, mock.patch.object(operations.flatpak_backend, "is_installed") as fp_check, mock.patch.object(
            operations.local_backend, "uninstall_local_app"
        ) as local_uninstall:
            results = execute_uninstall([apt, fp_system, fp_user, web])
        apt_check.assert_not_called()
        fp_uninstall.assert_not_called()
        fp_check.assert_not_called()
        local_uninstall.assert_not_called()
        self.assertEqual(results[0].message, "Autenticación cancelada.")
        for result in results:
            self.assertFalse(result.success)
        self.assertIn("No se desinstaló", results[1].message)
        self.assertIn("Autenticación cancelada", results[3].message)

    def test_flatpak_system_and_user_are_separate_calls(self):
        fp_system = flatpak_item("org.example.Sys", "system")
        fp_user = flatpak_item("org.example.User", "user")
        calls: list[tuple[list[str], str]] = []

        def fake_uninstall(app_ids, installation, timeout=600):
            calls.append((list(app_ids), installation))
            return completed(0)

        progress: list[str] = []
        with mock.patch.object(operations.flatpak_backend, "uninstall", side_effect=fake_uninstall), mock.patch.object(
            operations.flatpak_backend, "is_installed", return_value=False
        ):
            results = execute_uninstall([fp_user, fp_system], progress_callback=progress.append)
        self.assertEqual(calls, [(["org.example.Sys"], "system"), (["org.example.User"], "user")])
        self.assertTrue(all(result.success for result in results))
        self.assertEqual(len(progress), 2)
        self.assertIn("del sistema", progress[0])
        self.assertIn("del usuario", progress[1])

    def test_flatpak_system_auth_cancel_aborts_local(self):
        fp_system = flatpak_item("org.example.Sys", "system")
        local = web_item([], kind="web")
        with mock.patch.object(
            operations.flatpak_backend, "uninstall", return_value=completed(127, "", "Error executing command as another user")
        ), mock.patch.object(operations.flatpak_backend, "is_installed") as fp_check, mock.patch.object(
            operations.local_backend, "uninstall_local_app"
        ) as local_uninstall:
            results = execute_uninstall([fp_system, local])
        fp_check.assert_not_called()
        local_uninstall.assert_not_called()
        self.assertFalse(results[0].success)
        self.assertIn("permisos de administrador", results[0].message)
        self.assertIn("No se desinstaló", results[1].message)

    def test_flatpak_failure_keeps_going_with_other_scopes(self):
        fp_system = flatpak_item("org.example.Sys", "system")
        fp_user = flatpak_item("org.example.User", "user")
        results_map = {"system": completed(1, "", "error del sistema"), "user": completed(0)}

        def fake_uninstall(app_ids, installation, timeout=600):
            return results_map[installation]

        def fake_is_installed(app_id, installation, timeout=30):
            return installation == "system"

        with mock.patch.object(operations.flatpak_backend, "uninstall", side_effect=fake_uninstall), mock.patch.object(
            operations.flatpak_backend, "is_installed", side_effect=fake_is_installed
        ):
            results = execute_uninstall([fp_system, fp_user])
        self.assertFalse(results[0].success)
        self.assertEqual(results[0].message, "error del sistema")
        self.assertTrue(results[1].success)

    def test_flatpak_already_removed_counts_as_success(self):
        fp = flatpak_item("org.example.User", "user")
        with mock.patch.object(operations.flatpak_backend, "uninstall", return_value=completed(1, "", "error: not installed")), mock.patch.object(
            operations.flatpak_backend, "is_installed", return_value=False
        ):
            results = execute_uninstall([fp])
        self.assertTrue(results[0].success)

    def test_local_uninstall_runs_and_error_does_not_stop_others(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            apps = home / ".local/share/applications"
            apps.mkdir(parents=True)
            first = apps / "brave-uno.desktop"
            first.write_text("[Desktop Entry]\nType=Application\nName=Uno\nExec=brave --app-id=uno\n", encoding="utf-8")
            bad = web_item(["/etc/passwd"], kind="web", name="Malicioso")
            good = web_item([str(first)], kind="web", name="Bueno")
            results = execute_uninstall([bad, good], home=home)
            self.assertFalse(results[0].success)
            self.assertIn("fuera de la carpeta de usuario", results[0].message)
            self.assertTrue(results[1].success)
            self.assertFalse(first.exists())
            self.assertTrue(apps.is_dir())

    def test_non_removable_items_are_reported_without_actions(self):
        steam = AppItem(
            id="steam:1",
            source=SOURCE_STEAM,
            name="Juego",
            removable=False,
            not_removable_reason="Los juegos de Steam se desinstalan desde Steam",
        )
        with mock.patch.object(operations.apt_backend, "remove_packages") as apt_rm, mock.patch.object(
            operations.flatpak_backend, "uninstall"
        ) as fp_rm, mock.patch.object(operations.local_backend, "uninstall_local_app") as local_rm:
            results = execute_uninstall([steam])
        apt_rm.assert_not_called()
        fp_rm.assert_not_called()
        local_rm.assert_not_called()
        self.assertFalse(results[0].success)
        self.assertEqual(results[0].message, "Los juegos de Steam se desinstalan desde Steam")

    def test_unexpected_exception_in_backend_is_reported(self):
        apt = apt_item("vlc")
        fp = flatpak_item("org.example.User", "user")
        with mock.patch.object(operations.apt_backend, "remove_packages", side_effect=OSError("boom")), mock.patch.object(
            operations.flatpak_backend, "uninstall", return_value=completed(0)
        ), mock.patch.object(operations.flatpak_backend, "is_installed", return_value=False):
            results = execute_uninstall([apt, fp])
        self.assertFalse(results[0].success)
        self.assertIn("No se pudo ejecutar APT", results[0].message)
        self.assertTrue(results[1].success)

    def test_progress_callback_errors_do_not_break_operation(self):
        def broken(_message: str) -> None:
            raise RuntimeError("UI rota")

        with mock.patch.object(operations.apt_backend, "remove_packages", return_value=completed(0)), mock.patch.object(
            operations.apt_backend, "is_installed", return_value=False
        ):
            results = execute_uninstall([apt_item("vlc")], progress_callback=broken)
        self.assertTrue(results[0].success)


if __name__ == "__main__":
    unittest.main()
