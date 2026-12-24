"""Previsualización y ejecución de desinstalaciones."""

from __future__ import annotations

import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from . import apt_backend, flatpak_backend, local_backend
from .models import AppItem, SOURCE_APT, SOURCE_FLATPAK, SOURCE_LOCAL
from .util import combined_output, strip_arch, tail_lines


@dataclass
class BlockedApp:
    item: AppItem
    critical: list[str] = field(default_factory=list)


@dataclass
class PreviewResult:
    selected: list[AppItem]
    apt_plan: apt_backend.AptSimulation | None = None
    blocked: list[BlockedApp] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    extra_removed: list[str] = field(default_factory=list)
    new_installed: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.errors and not self.blocked


@dataclass
class OpResult:
    item: AppItem
    success: bool
    message: str


ProgressCallback = Callable[[str], None]


def _emit(callback: ProgressCallback | None, message: str) -> None:
    if callback is None:
        return
    try:
        callback(message)
    except Exception:  # noqa: BLE001 - una UI rota no debe romper la operación
        pass


def preview_uninstall(
    items: list[AppItem], home: str | Path | None = None
) -> PreviewResult:
    """Comprueba qué ocurriría (sin modificar nada) y detecta bloqueos de seguridad."""
    result = PreviewResult(selected=list(items))
    removable = [item for item in items if item.removable]

    apt_items = [item for item in removable if item.source == SOURCE_APT]
    if apt_items:
        packages = list(dict.fromkeys(strip_arch(str(item.details.get("package", ""))) for item in apt_items))
        packages = [package for package in packages if package]
        try:
            simulation = apt_backend.simulate_remove(packages)
        except subprocess.TimeoutExpired:
            result.errors.append("APT tardó demasiado en comprobar la desinstalación.")
            simulation = None
        except Exception as exc:  # noqa: BLE001
            result.errors.append(f"No se pudo comprobar APT: {exc}")
            simulation = None
        if simulation is not None:
            if simulation.error:
                result.errors.append(f"APT: {simulation.error}")
            elif simulation.protected_hits:
                blocked_map = apt_backend.find_blocked_packages(packages)
                for item in apt_items:
                    package = strip_arch(str(item.details.get("package", "")))
                    hits = blocked_map.get(package)
                    if hits:
                        result.blocked.append(BlockedApp(item, hits))
                if not result.blocked:
                    for item in apt_items:
                        result.blocked.append(BlockedApp(item, list(simulation.protected_hits)))
            else:
                removed_set = set(simulation.removed)
                missing = [package for package in packages if package not in removed_set]
                if missing:
                    result.errors.append(
                        "Estos paquetes ya no están instalados: " + ", ".join(missing)
                        + ". Recarga la lista."
                    )
                else:
                    result.apt_plan = simulation
                    selected_packages = set(packages)
                    result.extra_removed = [
                        name for name in simulation.removed if name not in selected_packages
                    ]
                    result.new_installed = list(simulation.installed)

    for item in removable:
        if item.source == SOURCE_LOCAL:
            try:
                local_backend.validate_local_item(item, home=home)
            except local_backend.LocalUninstallError as exc:
                result.errors.append(f"{item.name}: {exc}")

    return result


def classify_privileged_error(returncode: int, output: str, tool: str = "") -> str:
    """Traduce códigos y errores habituales de pkexec/apt/flatpak a un mensaje claro."""
    if returncode == 126:
        return "Autenticación cancelada."
    if returncode == 127:
        return "No se concedieron permisos de administrador."
    lowered = (output or "").lower()
    if (
        "could not get lock" in lowered
        or "unable to acquire the dpkg frontend lock" in lowered
        or "another process using it" in lowered
        or "is another process using it" in lowered
    ):
        return "Hay otra actualización o gestor de paquetes en uso. Espera a que termine e inténtalo de nuevo."
    if "unable to locate package" in lowered or "is not installed" in lowered or "not installed" in lowered:
        return "La aplicación ya no está instalada. Recarga la lista."
    if "no such file or directory" in lowered and "pkexec" in lowered:
        return "No se encontró pkexec para solicitar permisos."
    if "no package found" in lowered or "nothing to do" in lowered:
        return "La aplicación ya no está instalada. Recarga la lista."
    lines = [line[3:].strip() for line in (output or "").splitlines() if line.startswith("E: ")]
    if lines:
        return lines[-1]
    tail = tail_lines(output, 3, 350)
    if tail:
        return tail
    return f"Error de {tool or 'la operación'} (código {returncode})."


def _is_cancel(returncode: int) -> bool:
    return returncode in (126, 127)


def _apt_results(
    apt_items: list[AppItem], callback: ProgressCallback | None
) -> tuple[dict[str, OpResult], str | None]:
    """Devuelve (resultados por id, motivo de cancelación de permisos si la hubo)."""
    results: dict[str, OpResult] = {}
    packages = list(dict.fromkeys(strip_arch(str(item.details.get("package", ""))) for item in apt_items))
    packages = [package for package in packages if package]
    if not packages:
        for item in apt_items:
            results[item.id] = OpResult(item, False, "No se encontró el nombre del paquete APT.")
        return results, None
    _emit(callback, "Desinstalando paquetes APT…")
    try:
        proc = apt_backend.remove_packages(packages)
    except subprocess.TimeoutExpired:
        for item in apt_items:
            results[item.id] = OpResult(item, False, "La desinstalación tardó demasiado y se interrumpió.")
        return results, None
    except Exception as exc:  # noqa: BLE001
        for item in apt_items:
            results[item.id] = OpResult(item, False, f"No se pudo ejecutar APT: {exc}")
        return results, None

    output = combined_output(proc)
    if _is_cancel(proc.returncode):
        message = classify_privileged_error(proc.returncode, output, "APT")
        for item in apt_items:
            results[item.id] = OpResult(item, False, message)
        return results, message

    for item in apt_items:
        package = strip_arch(str(item.details.get("package", "")))
        if not apt_backend.is_installed(package):
            results[item.id] = OpResult(item, True, "Desinstalada correctamente.")
        else:
            results[item.id] = OpResult(
                item, False, classify_privileged_error(proc.returncode, output, "APT")
            )
    return results, None


def _flatpak_results(
    flatpak_items: list[AppItem], installation: str, callback: ProgressCallback | None
) -> tuple[dict[str, OpResult], str | None]:
    results: dict[str, OpResult] = {}
    app_ids = list(dict.fromkeys(str(item.details.get("app_id", "")) for item in flatpak_items))
    app_ids = [app_id for app_id in app_ids if app_id]
    if not app_ids:
        for item in flatpak_items:
            results[item.id] = OpResult(item, False, "No se encontró el identificador Flatpak.")
        return results, None
    scope_text = "del sistema" if installation == "system" else "del usuario"
    _emit(callback, f"Desinstalando aplicaciones Flatpak {scope_text}…")
    try:
        proc = flatpak_backend.uninstall(app_ids, installation)
    except subprocess.TimeoutExpired:
        for item in flatpak_items:
            results[item.id] = OpResult(item, False, "La desinstalación tardó demasiado y se interrumpió.")
        return results, None
    except Exception as exc:  # noqa: BLE001
        for item in flatpak_items:
            results[item.id] = OpResult(item, False, f"No se pudo ejecutar Flatpak: {exc}")
        return results, None

    output = combined_output(proc)
    if installation == "system" and _is_cancel(proc.returncode):
        message = classify_privileged_error(proc.returncode, output, "Flatpak")
        for item in flatpak_items:
            results[item.id] = OpResult(item, False, message)
        return results, message

    for item in flatpak_items:
        app_id = str(item.details.get("app_id", ""))
        if not flatpak_backend.is_installed(app_id, installation):
            results[item.id] = OpResult(item, True, "Desinstalada correctamente.")
        else:
            results[item.id] = OpResult(
                item, False, classify_privileged_error(proc.returncode, output, "Flatpak")
            )
    return results, None


def execute_uninstall(
    items: list[AppItem],
    progress_callback: ProgressCallback | None = None,
    home: str | Path | None = None,
) -> list[OpResult]:
    """Ejecuta la desinstalación de los ítems indicados y devuelve un resultado por ítem."""
    results: dict[str, OpResult] = {}
    abort_reason: str | None = None
    processed: set[str] = set()

    def remember(item: AppItem, success: bool, message: str) -> None:
        results[item.id] = OpResult(item, success, message)
        processed.add(item.id)

    def abort_with(reason: str) -> None:
        nonlocal abort_reason
        if abort_reason is None:
            abort_reason = reason

    apt_items = [item for item in items if item.source == SOURCE_APT and item.removable]
    if apt_items:
        apt_results, cancel = _apt_results(apt_items, progress_callback)
        results.update(apt_results)
        processed.update(apt_results)
        if cancel:
            abort_with(cancel)

    if abort_reason is None:
        for installation in ("system", "user"):
            group = [
                item
                for item in items
                if item.source == SOURCE_FLATPAK
                and item.removable
                and item.details.get("installation") == installation
            ]
            if not group:
                continue
            group_results, cancel = _flatpak_results(group, installation, progress_callback)
            results.update(group_results)
            processed.update(group_results)
            if cancel:
                abort_with(cancel)
                break

    if abort_reason is None:
        local_items = [item for item in items if item.source == SOURCE_LOCAL and item.removable]
        for item in local_items:
            _emit(progress_callback, f"Eliminando {item.name}…")
            try:
                message = local_backend.uninstall_local_app(item, home=home)
                remember(item, True, message)
            except local_backend.LocalUninstallError as exc:
                remember(item, False, str(exc))
            except OSError as exc:
                remember(item, False, f"No se pudo eliminar: {exc}")

    for item in items:
        if item.id in processed:
            continue
        if not item.removable:
            reason = item.not_removable_reason or "No se puede desinstalar desde aquí."
            remember(item, False, reason)
        elif abort_reason is not None:
            remember(item, False, f"No se desinstaló: {abort_reason}")
        else:
            remember(item, False, "No se pudo procesar este elemento.")

    return [results[item.id] for item in items]
