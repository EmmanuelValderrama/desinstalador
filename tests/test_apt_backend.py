"""Pruebas del proveedor APT (sin tocar el sistema real: todo va simulado)."""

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

from app import apt_backend  # noqa: E402


def proc(stdout: str = "", stderr: str = "", returncode: int = 0) -> subprocess.CompletedProcess[str]:
    return subprocess.CompletedProcess(args=["apt-get"], returncode=returncode, stdout=stdout, stderr=stderr)


class ParseSimulationTests(unittest.TestCase):
    def test_parses_removed_installed_and_errors(self):
        output = "\n".join(
            [
                "Reading package lists...",
                "Building dependency tree...",
                "The following packages will be REMOVED:",
                "  evince thunderbird",
                "The following NEW packages will be installed:",
                "  papers",
                "0 upgraded, 1 newly installed, 2 to remove and 0 not upgraded.",
                "Inst papers [48.0-1] (48.0-2 Debian:stable [amd64])",
                "Remv evince [48.0-1]",
                "Remv thunderbird:amd64 [1:115.0-1]",
                "E: Unable to locate package foo",
            ]
        )
        removed, installed, errors = apt_backend._parse_simulation(output)
        self.assertEqual(removed, ["evince", "thunderbird"])
        self.assertEqual(installed, ["papers"])
        self.assertEqual(errors, ["Unable to locate package foo"])

    def test_dedupes_and_drops_installed_also_removed(self):
        output = "Remv a [1]\nRemv a [1]\nPurg b [2]\nInst a [1] (2 [amd64])\nInst c [1] (2 [amd64])\n"
        removed, installed, errors = apt_backend._parse_simulation(output)
        self.assertEqual(removed, ["a", "b"])
        self.assertEqual(installed, ["c"])
        self.assertEqual(errors, [])


class SimulateRemoveTests(unittest.TestCase):
    def test_invokes_apt_simulation_and_detects_protected(self):
        output = "Remv gnome-shell [48.0]\nRemv gnome-session [48.0]\n"
        with mock.patch.object(apt_backend, "run_capture", return_value=proc(output)) as run:
            simulation = apt_backend.simulate_remove(["gnome-shell", "gnome-shell:amd64"])
        args, kwargs = run.call_args
        self.assertEqual(args[0], [apt_backend.APT_GET, "-s", "remove", "gnome-shell"])
        self.assertEqual(kwargs["env"]["LC_ALL"], "C")
        self.assertEqual(simulation.removed, ["gnome-shell", "gnome-session"])
        self.assertEqual(simulation.protected_hits, ["gnome-shell", "gnome-session"])
        self.assertIsNone(simulation.error)

    def test_simulation_failure_reports_first_e_line(self):
        with mock.patch.object(
            apt_backend,
            "run_capture",
            return_value=proc("", "E: Unable to locate package foo\n", 100),
        ):
            simulation = apt_backend.simulate_remove(["foo"])
        self.assertEqual(simulation.error, "Unable to locate package foo")
        self.assertEqual(simulation.removed, [])

    def test_simulation_failure_without_e_line_uses_tail(self):
        with mock.patch.object(apt_backend, "run_capture", return_value=proc("", "algo falló\n", 1)):
            simulation = apt_backend.simulate_remove(["foo"])
        self.assertEqual(simulation.error, "algo falló")

    def test_rejects_invalid_names_without_running_apt(self):
        with mock.patch.object(apt_backend, "run_capture") as run:
            simulation = apt_backend.simulate_remove(["foo;rm -rf /"])
        run.assert_not_called()
        self.assertIsNotNone(simulation.error)
        self.assertIn("no válido", simulation.error)

    def test_empty_list_does_not_run_apt(self):
        with mock.patch.object(apt_backend, "run_capture") as run:
            simulation = apt_backend.simulate_remove([])
        run.assert_not_called()
        self.assertIsNone(simulation.error)
        self.assertEqual(simulation.removed, [])

    def test_find_blocked_packages(self):
        def fake_simulate(packages, timeout=120):
            if packages == ["malo"]:
                return apt_backend.AptSimulation(removed=["malo", "gnome-shell"], protected_hits=["gnome-shell"])
            return apt_backend.AptSimulation(removed=packages)

        with mock.patch.object(apt_backend, "simulate_remove", side_effect=fake_simulate):
            blocked = apt_backend.find_blocked_packages(["malo", "bueno", "malo", "nombre raro"])
        self.assertEqual(blocked, {"malo": ["gnome-shell"]})

    def test_is_protected(self):
        for name in ("gnome-shell", "gnome-shell:amd64", "gnome-core", "python3", "python3-gi", "pkexec", "apt", "dpkg"):
            self.assertTrue(apt_backend.is_protected(name), name)
        for name in ("thunderbird", "vlc", "gnome-calculator", "evince"):
            self.assertFalse(apt_backend.is_protected(name), name)


class RemovePackagesTests(unittest.TestCase):
    def test_rejects_invalid_and_empty(self):
        with self.assertRaises(ValueError):
            apt_backend.remove_packages([])
        with self.assertRaises(ValueError):
            apt_backend.remove_packages(["foo bar"])

    def test_command_uses_pkexec_env_and_no_autoremove(self):
        captured = {}

        def fake_run(args, **kwargs):
            captured["args"] = args
            captured["kwargs"] = kwargs
            return proc("Remv thunderbird [1]\n")

        with mock.patch.object(apt_backend, "run_capture", side_effect=fake_run):
            result = apt_backend.remove_packages(["thunderbird", "thunderbird:amd64", "vlc"])
        self.assertEqual(result.returncode, 0)
        command = captured["args"]
        self.assertEqual(Path(command[0]).name, "pkexec")
        self.assertEqual(command[1], "/usr/bin/env")
        self.assertIn("DEBIAN_FRONTEND=noninteractive", command)
        self.assertIn("LC_ALL=C", command)
        tail = command[command.index("LC_ALL=C") + 1:]
        self.assertEqual(tail, [apt_backend.APT_GET, "remove", "-y", "thunderbird", "vlc"])
        self.assertNotIn("autoremove", command)
        self.assertNotIn("purge", command)
        self.assertNotIn("--allow-change-held-packages", command)


class IsInstalledTests(unittest.TestCase):
    def test_installed(self):
        with mock.patch.object(apt_backend, "run_capture", return_value=proc("install ok installed\n")) as run:
            self.assertTrue(apt_backend.is_installed("thunderbird:amd64"))
        self.assertEqual(run.call_args[0][0][-1], "thunderbird")

    def test_not_installed(self):
        with mock.patch.object(
            apt_backend, "run_capture", return_value=proc("", "dpkg-query: no packages found\n", 1)
        ):
            self.assertFalse(apt_backend.is_installed("thunderbird"))
        with mock.patch.object(apt_backend, "run_capture", return_value=proc("deinstall ok config-files\n")):
            self.assertFalse(apt_backend.is_installed("thunderbird"))

    def test_doubt_counts_as_installed(self):
        with mock.patch.object(apt_backend, "run_capture", side_effect=subprocess.TimeoutExpired("dpkg-query", 20)):
            self.assertTrue(apt_backend.is_installed("thunderbird"))
        self.assertFalse(apt_backend.is_installed("nombre raro"))


class ScanAptAppsTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self._tmp.name)
        (self.dir / "foo.desktop").write_text(
            "[Desktop Entry]\nType=Application\nName=Foo\nComment=App Foo\nExec=/usr/bin/foo\nIcon=foo\n"
            "Categories=Utility;\n",
            encoding="utf-8",
        )
        (self.dir / "foo-panel.desktop").write_text(
            "[Desktop Entry]\nType=Application\nName=Panel de Foo\nExec=/usr/bin/foo-panel\n"
            "X-GNOME-Settings-Panel=true\n",
            encoding="utf-8",
        )
        (self.dir / "gnome-shell.desktop").write_text(
            "[Desktop Entry]\nType=Application\nName=GNOME Shell\nExec=/usr/bin/gnome-shell\nIcon=gnome-shell\n",
            encoding="utf-8",
        )
        (self.dir / "oculto.desktop").write_text(
            "[Desktop Entry]\nType=Application\nName=Oculto\nExec=/usr/bin/oculto\nNoDisplay=true\n",
            encoding="utf-8",
        )
        (self.dir / "ajeno.desktop").write_text(
            "[Desktop Entry]\nType=Application\nName=Ajeno\nExec=/usr/bin/ajeno\n",
            encoding="utf-8",
        )
        self.packages = {
            "foo": {"version": "1.2-3", "size_kb": "2048", "summary": "Resumen Foo"},
            "gnome-shell": {"version": "48.0", "size_kb": "4096", "summary": "Shell"},
        }
        self.owners = {
            str(self.dir / "foo.desktop"): ["foo"],
            str(self.dir / "foo-panel.desktop"): ["foo"],
            str(self.dir / "gnome-shell.desktop"): ["gnome-shell"],
            str(self.dir / "oculto.desktop"): ["paquete-no-instalado"],
            str(self.dir / "ajeno.desktop"): ["otro"],
        }

    def tearDown(self):
        self._tmp.cleanup()

    def test_scan_groups_by_package_and_marks_protected(self):
        with mock.patch.object(apt_backend, "_installed_packages", return_value=self.packages), mock.patch.object(
            apt_backend, "_desktop_owners", return_value=self.owners
        ) as owners_mock:
            items = apt_backend.scan_apps(str(self.dir))
        owners_mock.assert_called_once()
        by_pkg = {item.identifier: item for item in items}
        self.assertEqual(set(by_pkg), {"foo", "gnome-shell"})

        foo = by_pkg["foo"]
        self.assertEqual(foo.id, "apt:foo")
        self.assertEqual(foo.source, "apt")
        # foo.desktop gana a foo-panel.desktop (panel de configuración).
        self.assertEqual(foo.name, "Foo")
        self.assertEqual(foo.summary, "App Foo")
        self.assertEqual(foo.icon, "foo")
        self.assertEqual(foo.version, "1.2-3")
        self.assertEqual(foo.size_label, "2 MB")
        self.assertTrue(foo.removable)

        shell = by_pkg["gnome-shell"]
        self.assertFalse(shell.removable)
        self.assertTrue(shell.not_removable_reason)

    def test_errors_reading_dpkg_raise(self):
        with mock.patch.object(
            apt_backend, "run_capture", return_value=proc("", "dpkg-query: error", 2)
        ):
            with self.assertRaises(RuntimeError):
                apt_backend._installed_packages()

    def test_installed_packages_parser(self):
        output = (
            "thunderbird\tii \t319881\t1:115.0-1\tMail client\n"
            "config-only\trc \t10\t1.0\tNot installed\n"
            "half\tiH \t10\t1.0\tHalf installed\n"
            "libgtk-4-1:amd64\tii \t11261\t4.18.6\tGTK\n"
            "bad name\tii \t1\t1\tbad\n"
        )
        with mock.patch.object(apt_backend, "run_capture", return_value=proc(output)):
            packages = apt_backend._installed_packages()
        self.assertEqual(set(packages), {"thunderbird", "libgtk-4-1"})
        self.assertEqual(packages["thunderbird"]["size_kb"], "319881")
        self.assertEqual(packages["thunderbird"]["version"], "1:115.0-1")
        self.assertEqual(packages["thunderbird"]["summary"], "Mail client")


if __name__ == "__main__":
    unittest.main()
