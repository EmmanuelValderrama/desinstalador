"""Interfaz gráfica de Desinstalador (GTK 4 + libadwaita)."""

from __future__ import annotations

import os
import sys
import threading
from dataclasses import dataclass
from typing import Callable

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")

from gi.repository import Adw, Gdk, Gio, GLib, Gtk, Pango  # noqa: E402

from . import APP_ID, APP_NAME, APP_VERSION  # noqa: E402
from .catalog import Catalog, scan_installed_apps  # noqa: E402
from .models import (  # noqa: E402
    AppItem,
    GROUP_TITLES,
    SOURCE_APT,
    SOURCE_BADGES,
    SOURCE_FLATPAK,
    SOURCE_LOCAL,
    SOURCE_ORDER,
    SOURCE_STEAM,
)
from .operations import OpResult, PreviewResult, execute_uninstall, preview_uninstall  # noqa: E402
from .util import display_path  # noqa: E402

_CSS = """
.badge {
  font-size: 0.72rem;
  font-weight: 700;
  padding: 1px 8px;
  border-radius: 999px;
  color: #ffffff;
  min-height: 18px;
}
.badge-apt { background-color: #1c71d8; }
.badge-flatpak { background-color: #1a7f5a; }
.badge-local { background-color: #7a4bb0; }
.badge-steam { background-color: #9a5200; }
"""

_FILTER_SOURCES = ("all", SOURCE_APT, SOURCE_FLATPAK, SOURCE_LOCAL, SOURCE_STEAM)


def _escape(text: object) -> str:
    return GLib.markup_escape_text(str(text), -1)


def _plural(count: int, singular: str, plural: str) -> str:
    return singular if count == 1 else plural


@dataclass
class _Row:
    app: AppItem
    widget: Adw.ActionRow
    check: Gtk.CheckButton


class BusyDialog(Adw.Dialog):
    """Diálogo modal breve con spinner (comprobación previa)."""

    def __init__(self, title: str, message: str) -> None:
        super().__init__()
        self.set_title(title)
        self.set_can_close(False)
        self.set_content_width(400)
        self.set_follows_content_size(True)

        toolbar = Adw.ToolbarView()
        header = Adw.HeaderBar()
        header.set_title_widget(Adw.WindowTitle(title=title))
        toolbar.add_top_bar(header)

        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14)
        box.set_margin_top(24)
        box.set_margin_bottom(24)
        box.set_margin_start(24)
        box.set_margin_end(24)

        spinner = Adw.Spinner()
        spinner.set_size_request(36, 36)
        spinner.set_halign(Gtk.Align.CENTER)
        box.append(spinner)

        label = Gtk.Label(label=message)
        label.set_wrap(True)
        label.set_justify(Gtk.Justification.CENTER)
        box.append(label)

        toolbar.set_content(box)
        self.set_child(toolbar)


class ProgressDialog(Adw.Dialog):
    """Diálogo de progreso y resultados de la desinstalación."""

    def __init__(self, total: int) -> None:
        super().__init__()
        self._total = total
        self._finished = False
        self.set_title("Desinstalando")
        self.set_can_close(False)
        self.set_content_width(480)
        self.set_follows_content_size(True)

        toolbar = Adw.ToolbarView()
        header = Adw.HeaderBar()
        self._window_title = Adw.WindowTitle(title="Desinstalando")
        header.set_title_widget(self._window_title)
        toolbar.add_top_bar(header)

        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14)
        box.set_margin_top(22)
        box.set_margin_bottom(20)
        box.set_margin_start(22)
        box.set_margin_end(22)

        self._spinner = Adw.Spinner()
        self._spinner.set_size_request(36, 36)
        self._spinner.set_halign(Gtk.Align.CENTER)
        box.append(self._spinner)

        self._message = Gtk.Label(label="Preparando la desinstalación…")
        self._message.set_wrap(True)
        self._message.set_justify(Gtk.Justification.CENTER)
        box.append(self._message)

        self._scrolled = Gtk.ScrolledWindow()
        self._scrolled.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        self._scrolled.set_min_content_height(72)
        self._scrolled.set_max_content_height(280)
        self._scrolled.set_propagate_natural_height(True)
        self._scrolled.set_visible(False)
        self._results_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        self._results_box.set_margin_top(2)
        self._results_box.set_margin_bottom(2)
        self._results_box.set_margin_start(2)
        self._results_box.set_margin_end(10)
        self._scrolled.set_child(self._results_box)
        box.append(self._scrolled)

        self._close_button = Gtk.Button(label="Cerrar")
        self._close_button.add_css_class("pill")
        self._close_button.add_css_class("suggested-action")
        self._close_button.set_halign(Gtk.Align.CENTER)
        self._close_button.set_visible(False)
        self._close_button.connect("clicked", lambda *_: self.close())
        box.append(self._close_button)

        toolbar.set_content(box)
        self.set_child(toolbar)

    def set_progress(self, message: str) -> bool:
        if not self._finished:
            self._message.set_label(message)
        return False

    def show_results(self, results: list[OpResult]) -> None:
        if self._finished:
            return
        self._finished = True
        self._spinner.set_visible(False)
        successes = sum(1 for result in results if result.success)
        failures = len(results) - successes
        if failures == 0:
            heading = "Desinstalación completada"
        elif successes == 0:
            heading = "No se pudo desinstalar"
        else:
            heading = "Desinstalación completada con incidencias"
        self._window_title.set_title(heading)
        self.set_title(heading)
        self._message.set_label(
            f"{successes} de {len(results)} {_plural(len(results), 'aplicación desinstalada', 'aplicaciones desinstaladas')}."
        )
        self._message.add_css_class("title-4")

        child = self._results_box.get_first_child()
        while child is not None:
            nxt = child.get_next_sibling()
            self._results_box.remove(child)
            child = nxt
        for result in results:
            row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
            icon = Gtk.Image.new_from_icon_name(
                "object-select-symbolic" if result.success else "dialog-error-symbolic"
            )
            icon.add_css_class("success" if result.success else "error")
            icon.set_valign(Gtk.Align.START)
            row.append(icon)
            label = Gtk.Label()
            label.set_use_markup(True)
            label.set_markup(
                f"<b>{_escape(result.item.name)}</b>\n{_escape(result.message)}"
            )
            label.set_wrap(True)
            label.set_xalign(0.0)
            label.set_hexpand(True)
            row.append(label)
            self._results_box.append(row)

        self._scrolled.set_visible(True)
        self._close_button.set_visible(True)
        self._close_button.grab_focus()
        self.set_can_close(True)


class DesinstaladorWindow(Adw.ApplicationWindow):
    def __init__(
        self,
        application: Adw.Application,
        loader: Callable[[], Catalog] = scan_installed_apps,
    ) -> None:
        super().__init__(application=application, title=APP_NAME)
        self._loader = loader
        self.set_default_size(1000, 720)
        self.set_size_request(640, 460)

        self._busy = False
        self._loading = False
        self._closed = False
        self._scan_generation = 0
        self._catalog: list[AppItem] = []
        self._warnings: list[str] = []
        self._rows: list[_Row] = []
        self._row_by_id: dict[str, _Row] = {}
        self._groups: list[tuple[str, Adw.PreferencesGroup, list[_Row]]] = []
        self._selected: dict[str, AppItem] = {}
        self._filter_text = ""
        self._filter_source = "all"
        self._preview_dialog: BusyDialog | None = None
        self._progress_dialog: ProgressDialog | None = None

        self._build_ui()
        self.connect("close-request", self._on_close_request)
        self.refresh()

    # ------------------------------------------------------------------ UI
    def _build_ui(self) -> None:
        toolbar = Adw.ToolbarView()
        header = Adw.HeaderBar()
        header.set_title_widget(
            Adw.WindowTitle(title=APP_NAME, subtitle="Aplicaciones instaladas en tu equipo")
        )
        menu = Gio.Menu()
        menu.append("Recargar lista", "app.refresh")
        menu.append("Acerca de Desinstalador", "app.about")
        menu.append("Salir", "app.quit")
        menu_button = Gtk.MenuButton(
            icon_name="open-menu-symbolic",
            menu_model=menu,
            tooltip_text="Menú principal",
            primary=True,
        )
        header.pack_end(menu_button)
        toolbar.add_top_bar(header)

        content = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)

        top_bar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        top_bar.set_margin_top(6)
        top_bar.set_margin_bottom(6)
        top_bar.set_margin_start(18)
        top_bar.set_margin_end(18)

        self._search = Gtk.SearchEntry(placeholder_text="Buscar aplicaciones…", hexpand=True)
        self._search.set_size_request(220, -1)
        self._search.set_tooltip_text("Buscar por nombre, descripción o identificador (Ctrl+F)")
        self._search.connect("search-changed", self._on_search_changed)
        top_bar.append(self._search)

        self._source_dropdown = Gtk.DropDown.new_from_strings(
            ["Todas las fuentes", "APT", "Flatpak", "Locales", "Steam"]
        )
        self._source_dropdown.set_tooltip_text("Filtrar por origen de la aplicación")
        self._source_dropdown.connect("notify::selected", self._on_source_changed)
        top_bar.append(self._source_dropdown)

        self._refresh_button = Gtk.Button(
            icon_name="view-refresh-symbolic",
            tooltip_text="Recargar lista (Ctrl+R)",
            action_name="app.refresh",
        )
        top_bar.append(self._refresh_button)
        content.append(top_bar)

        self._banner = Adw.Banner(revealed=False)
        content.append(self._banner)

        self._stack = Gtk.Stack(vexpand=True, hexpand=True)
        self._stack.set_transition_type(Gtk.StackTransitionType.CROSSFADE)
        self._stack.set_transition_duration(120)

        loading = Gtk.Box(
            orientation=Gtk.Orientation.VERTICAL,
            spacing=14,
            halign=Gtk.Align.CENTER,
            valign=Gtk.Align.CENTER,
        )
        spinner = Adw.Spinner()
        spinner.set_size_request(40, 40)
        spinner.set_halign(Gtk.Align.CENTER)
        loading.append(spinner)
        loading_label = Gtk.Label(label="Buscando aplicaciones instaladas…")
        loading_label.add_css_class("dim-label")
        loading.append(loading_label)
        self._stack.add_named(loading, "loading")

        self._error_page = Adw.StatusPage(
            icon_name="dialog-error-symbolic",
            title="No se pudieron cargar las aplicaciones",
        )
        retry = Gtk.Button(label="Reintentar")
        retry.add_css_class("pill")
        retry.add_css_class("suggested-action")
        retry.set_halign(Gtk.Align.CENTER)
        retry.connect("clicked", lambda *_: self.refresh())
        self._error_page.set_child(retry)
        self._stack.add_named(self._error_page, "error")

        self._empty_page = Adw.StatusPage(
            icon_name="system-search-symbolic",
            title="Sin resultados",
            description="Prueba con otro término de búsqueda o cambia el filtro de origen.",
        )
        self._stack.add_named(self._empty_page, "empty")

        scrolled = Gtk.ScrolledWindow(vexpand=True, hexpand=True)
        scrolled.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        self._list_container = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=18)
        self._list_container.set_margin_top(4)
        self._list_container.set_margin_bottom(22)
        self._list_container.set_margin_start(18)
        self._list_container.set_margin_end(18)
        scrolled.set_child(self._list_container)
        self._stack.add_named(scrolled, "list")
        content.append(self._stack)
        toolbar.set_content(content)

        bottom = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        bottom.set_margin_top(10)
        bottom.set_margin_bottom(10)
        bottom.set_margin_start(18)
        bottom.set_margin_end(18)
        self._status_label = Gtk.Label(
            label="Selecciona las apps que quieras desinstalar",
            xalign=0.0,
            hexpand=True,
            ellipsize=Pango.EllipsizeMode.END,
        )
        self._status_label.add_css_class("dim-label")
        bottom.append(self._status_label)

        self._clear_button = Gtk.Button(label="Quitar selección")
        self._clear_button.add_css_class("flat")
        self._clear_button.set_visible(False)
        self._clear_button.connect("clicked", lambda *_: self.clear_selection())
        bottom.append(self._clear_button)

        self._uninstall_button = Gtk.Button(label="Desinstalar")
        self._uninstall_button.add_css_class("destructive-action")
        self._uninstall_button.add_css_class("pill")
        self._uninstall_button.set_sensitive(False)
        self._uninstall_button.set_tooltip_text("Desinstalar las aplicaciones seleccionadas")
        self._uninstall_button.connect("clicked", self._on_uninstall_clicked)
        bottom.append(self._uninstall_button)
        toolbar.add_bottom_bar(bottom)

        self.set_content(toolbar)
        self._refresh_selection_ui()

    def _make_icon(self, icon_value: str | None) -> Gtk.Image:
        image = Gtk.Image()
        image.set_pixel_size(40)
        image.set_valign(Gtk.Align.CENTER)
        theme = Gtk.IconTheme.get_for_display(self.get_display())
        if icon_value:
            if os.path.isabs(icon_value):
                if os.path.isfile(icon_value):
                    image.set_from_file(icon_value)
                else:
                    image.set_from_icon_name("application-x-executable")
            elif theme.has_icon(icon_value):
                image.set_from_icon_name(icon_value)
            else:
                image.set_from_icon_name("application-x-executable")
        else:
            image.set_from_icon_name("application-x-executable")
        return image

    def _build_row(self, app: AppItem) -> _Row:
        row = Adw.ActionRow(title=app.name)
        row.set_title_lines(1)
        row.set_subtitle_lines(1)
        subtitle = (app.summary or app.identifier) if app.removable else (
            app.not_removable_reason or "No se puede desinstalar desde aquí"
        )
        row.set_subtitle(subtitle)

        tip = [app.name]
        if app.summary:
            tip.append(app.summary)
        if app.identifier:
            tip.append(f"Identificador: {app.identifier}")
        if app.version:
            tip.append(f"Versión: {app.version}")
        if app.size_label:
            tip.append(f"Tamaño: {app.size_label}")
        if app.source == SOURCE_FLATPAK:
            installation = app.details.get("installation")
            tip.append("Instalación: " + ("usuario" if installation == "user" else "sistema"))
        if app.source == SOURCE_APT:
            tip.append(f"Paquete APT: {app.details.get('package', '')}")
        if app.source == SOURCE_LOCAL and app.details.get("kind") == "app":
            tip.append(f"Ruta de instalación: {display_path(str(app.details.get('root', '')))}")
        if not app.removable:
            tip.append(app.not_removable_reason)
        row.set_tooltip_text("\n".join(tip))

        prefix = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        prefix.set_valign(Gtk.Align.CENTER)
        check = Gtk.CheckButton()
        check.set_valign(Gtk.Align.CENTER)
        check.set_can_focus(False)
        check.set_can_target(False)  # el clic lo gestiona la fila completa
        if not app.removable:
            check.set_sensitive(False)
        check.connect("toggled", self._on_check_toggled, app.id)
        prefix.append(check)
        prefix.append(self._make_icon(app.icon))
        row.add_prefix(prefix)

        suffix = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        suffix.set_valign(Gtk.Align.CENTER)
        if app.size_label:
            size_label = Gtk.Label(label=app.size_label)
            size_label.add_css_class("dim-label")
            size_label.add_css_class("caption")
            suffix.append(size_label)
        if not app.removable:
            lock = Gtk.Image.new_from_icon_name("changes-prevent-symbolic")
            lock.add_css_class("dim-label")
            lock.set_tooltip_text(app.not_removable_reason)
            suffix.append(lock)
        badge = Gtk.Label(label=SOURCE_BADGES.get(app.source, app.source))
        badge.add_css_class("badge")
        badge.add_css_class(f"badge-{app.source}")
        badge.set_valign(Gtk.Align.CENTER)
        badge.set_tooltip_text(f"Origen: {SOURCE_BADGES.get(app.source, app.source)}")
        suffix.append(badge)
        row.add_suffix(suffix)

        if app.removable:
            row.set_activatable(True)
            row.connect("activated", self._on_row_activated, app.id)
        else:
            row.set_activatable(False)
        return _Row(app=app, widget=row, check=check)

    # ------------------------------------------------------------ Catálogo
    def refresh(self) -> None:
        if self._busy:
            return
        self._scan_generation += 1
        generation = self._scan_generation
        self._loading = True
        self._selected.clear()
        self._refresh_selection_ui()
        self._banner.set_revealed(False)
        self._stack.set_visible_child_name("loading")
        threading.Thread(target=self._scan_worker, args=(generation,), daemon=True).start()

    def _scan_worker(self, generation: int) -> None:
        try:
            catalog = self._loader()
        except Exception as exc:  # noqa: BLE001
            GLib.idle_add(self._on_scan_error, generation, str(exc))
            return
        GLib.idle_add(self._on_scan_loaded, generation, catalog)

    def _on_scan_loaded(self, generation: int, catalog: Catalog) -> bool:
        if self._closed or generation != self._scan_generation:
            return False
        self._loading = False
        self._catalog = list(catalog.apps)
        self._warnings = list(catalog.warnings)
        self._rebuild_rows()
        self._apply_filter()
        if self._warnings:
            self._banner.set_title(
                "Algunas fuentes no se pudieron revisar: " + " · ".join(self._warnings)
            )
            self._banner.set_revealed(True)
        self._refresh_selection_ui()
        return False

    def _on_scan_error(self, generation: int, message: str) -> bool:
        if self._closed or generation != self._scan_generation:
            return False
        self._loading = False
        self._error_page.set_description(message or "Error desconocido")
        self._stack.set_visible_child_name("error")
        self._refresh_selection_ui()
        return False

    def _rebuild_rows(self) -> None:
        self._selected.clear()
        self._rows.clear()
        self._row_by_id.clear()
        self._groups.clear()
        child = self._list_container.get_first_child()
        while child is not None:
            nxt = child.get_next_sibling()
            self._list_container.remove(child)
            child = nxt

        by_source: dict[str, list[AppItem]] = {source: [] for source in SOURCE_ORDER}
        for app in self._catalog:
            by_source.setdefault(app.source, []).append(app)

        for source in SOURCE_ORDER:
            apps = sorted(
                by_source.get(source, []),
                key=lambda item: (item.name.casefold(), item.name, item.id),
            )
            if not apps:
                continue
            group = Adw.PreferencesGroup(title=GROUP_TITLES.get(source, source))
            rows: list[_Row] = []
            for app in apps:
                built = self._build_row(app)
                group.add(built.widget)
                rows.append(built)
                self._rows.append(built)
                self._row_by_id[app.id] = built
            self._list_container.append(group)
            self._groups.append((source, group, rows))

    # ------------------------------------------------------------- Filtros
    def _on_search_changed(self, entry: Gtk.SearchEntry) -> None:
        self._filter_text = entry.get_text() or ""
        self._apply_filter()

    def _on_source_changed(self, dropdown: Gtk.DropDown, _pspec: object) -> None:
        index = dropdown.get_selected()
        self._filter_source = (
            _FILTER_SOURCES[index] if 0 <= index < len(_FILTER_SOURCES) else "all"
        )
        self._apply_filter()

    def _apply_filter(self) -> None:
        if self._loading:
            return
        tokens = [token for token in self._filter_text.casefold().split() if token]
        any_visible = False
        for source, group, rows in self._groups:
            source_ok = self._filter_source == "all" or source == self._filter_source
            group_visible = False
            for built in rows:
                if not source_ok:
                    match = False
                elif not tokens:
                    match = True
                else:
                    app = built.app
                    haystack = "\n".join(
                        [
                            app.name,
                            app.identifier,
                            app.summary,
                            app.id,
                            str(app.details.get("package", "")),
                            str(app.details.get("app_id", "")),
                        ]
                    ).casefold()
                    match = all(token in haystack for token in tokens)
                built.widget.set_visible(match)
                if match:
                    group_visible = True
            group.set_visible(group_visible)
            if group_visible:
                any_visible = True

        if not self._catalog:
            self._empty_page.set_title("No se encontraron aplicaciones")
            self._empty_page.set_description(
                "No se detectaron aplicaciones instaladas en las fuentes disponibles."
            )
            self._stack.set_visible_child_name("empty")
        elif not any_visible:
            self._empty_page.set_title("Sin resultados")
            self._empty_page.set_description(
                "Prueba con otro término de búsqueda o cambia el filtro de origen."
            )
            self._stack.set_visible_child_name("empty")
        else:
            self._stack.set_visible_child_name("list")

    # ---------------------------------------------------------- Selección
    def _on_check_toggled(self, check: Gtk.CheckButton, app_id: str) -> None:
        built = self._row_by_id.get(app_id)
        if built is None:
            return
        if check.get_active():
            if not built.app.removable:
                check.set_active(False)
                return
            self._selected[app_id] = built.app
        else:
            self._selected.pop(app_id, None)
        self._refresh_selection_ui()

    def _on_row_activated(self, _row: Adw.ActionRow, app_id: str) -> None:
        built = self._row_by_id.get(app_id)
        if built is None or not built.app.removable:
            return
        built.check.set_active(not built.check.get_active())

    def clear_selection(self) -> None:
        if self._busy or self._loading:
            return
        for app_id in list(self._selected):
            built = self._row_by_id.get(app_id)
            if built is not None and built.check.get_active():
                built.check.set_active(False)
            else:
                self._selected.pop(app_id, None)
        self._refresh_selection_ui()

    def _refresh_selection_ui(self) -> None:
        count = len(self._selected)
        if count == 0:
            text = "Selecciona las apps que quieras desinstalar"
        elif count == 1:
            text = "1 aplicación seleccionada"
        else:
            text = f"{count} aplicaciones seleccionadas"
        self._status_label.set_label(text)

        interactive = not self._loading and not self._busy
        self._search.set_sensitive(interactive)
        self._source_dropdown.set_sensitive(interactive)
        self._refresh_button.set_sensitive(interactive)
        self._list_container.set_sensitive(interactive)
        self._clear_button.set_visible(count > 0)
        self._clear_button.set_sensitive(interactive)
        self._uninstall_button.set_sensitive(interactive and count > 0)

    # ------------------------------------------------------------- Acciones
    def focus_search(self) -> None:
        if not self._loading and not self._busy:
            self._search.grab_focus()

    def is_busy(self) -> bool:
        return self._busy

    def _on_close_request(self, *_args: object) -> bool:
        if self._busy:
            return True  # no cerrar mientras se desinstala
        self._closed = True
        return False

    def _on_uninstall_clicked(self, _button: Gtk.Button) -> None:
        self._on_uninstall_clicked_idle()

    def _on_uninstall_clicked_idle(self) -> bool:
        if self._busy or self._loading or not self._selected:
            return False
        selected = list(self._selected.values())
        self._busy = True
        self._refresh_selection_ui()
        dialog = BusyDialog("Desinstalación", "Comprobando qué se desinstalará…")
        self._preview_dialog = dialog
        dialog.present(self)
        threading.Thread(target=self._preview_worker, args=(selected,), daemon=True).start()
        return False

    def _preview_worker(self, selected: list[AppItem]) -> None:
        try:
            result = preview_uninstall(selected)
        except Exception as exc:  # noqa: BLE001
            GLib.idle_add(self._on_preview_error, str(exc))
            return
        GLib.idle_add(self._on_preview_done, result)

    def _finish_preview(self) -> None:
        dialog = self._preview_dialog
        self._preview_dialog = None
        if dialog is not None:
            dialog.force_close()
        self._busy = False
        self._refresh_selection_ui()

    def _on_preview_error(self, message: str) -> bool:
        self._finish_preview()
        self._show_info_dialog(
            "No se pudo preparar la desinstalación",
            _escape(message),
            markup=False,
        )
        return False

    def _on_preview_done(self, result: PreviewResult) -> bool:
        self._finish_preview()
        if result.blocked or result.errors:
            self._show_preview_problems(result)
            return False
        self._show_confirm_dialog(result)
        return False

    def _show_info_dialog(self, heading: str, body: str, *, markup: bool = True) -> None:
        dialog = Adw.AlertDialog()
        dialog.set_heading(heading)
        if markup:
            dialog.set_body_use_markup(True)
        dialog.set_body(body)
        dialog.add_response("ok", "Entendido")
        dialog.set_default_response("ok")
        dialog.set_close_response("ok")
        # Adw.AlertDialog se cierra solo al activar una respuesta: no hay que llamar a close().
        dialog.present(self)

    def _show_preview_problems(self, result: PreviewResult) -> None:
        lines: list[str] = []
        if result.blocked:
            lines.append("<b>No se pueden desinstalar estas aplicaciones:</b>")
            for blocked in result.blocked:
                critical = ", ".join(blocked.critical)
                lines.append(
                    f"• <b>{_escape(blocked.item.name)}</b>: al quitarla también se eliminarían "
                    f"componentes críticos del sistema ({_escape(critical)})."
                )
            lines.append("")
            lines.append("Desmárcalas para poder continuar con el resto.")
        if result.errors:
            if lines:
                lines.append("")
            lines.append("<b>No se pudo preparar la desinstalación:</b>")
            for error in result.errors:
                lines.append(f"• {_escape(error)}")
        heading = "No se puede desinstalar" if result.blocked else "No se pudo preparar la desinstalación"
        self._show_info_dialog(heading, "\n".join(lines))

    def _show_confirm_dialog(self, preview: PreviewResult) -> None:
        items = preview.selected
        count = len(items)
        heading = (
            "¿Desinstalar 1 aplicación?"
            if count == 1
            else f"¿Desinstalar {count} aplicaciones?"
        )
        lines = ["<b>Se desinstalarán:</b>"]
        shown = items[:12]
        for item in shown:
            lines.append(
                f"• {_escape(item.name)} "
                f"<span foreground=\"gray\">({_escape(SOURCE_BADGES.get(item.source, item.source))})</span>"
            )
        if count > len(shown):
            lines.append(f"… y {count - len(shown)} más")

        if preview.extra_removed:
            if len(preview.extra_removed) <= 12:
                lines.append(
                    "\n<b>APT eliminará también estos paquetes necesarios:</b>\n"
                    + ", ".join(_escape(name) for name in preview.extra_removed)
                )
            else:
                lines.append(
                    f"\n<b>APT eliminará también {len(preview.extra_removed)} paquetes necesarios</b> "
                    "(dependencias)."
                )
        if preview.new_installed:
            extra = ", ".join(_escape(name) for name in preview.new_installed[:12])
            if len(preview.new_installed) > 12:
                extra += "…"
            lines.append(
                "\n<b>APT instalará automáticamente para mantener dependencias:</b>\n" + extra
            )

        local_apps = [
            item for item in items
            if item.source == SOURCE_LOCAL and item.details.get("kind") == "app"
        ]
        if local_apps:
            lines.append("\n<b>Se borrarán estas rutas de instalación:</b>")
            for item in local_apps[:8]:
                root = str(item.details.get("root", ""))
                lines.append(f"• {_escape(display_path(root))}")
            if len(local_apps) > 8:
                lines.append(f"… y {len(local_apps) - 8} más")
        web_apps = [
            item for item in items
            if item.source == SOURCE_LOCAL and item.details.get("kind") == "web"
        ]
        if web_apps:
            lines.append(
                "\n<span foreground=\"gray\">Los accesos directos web solo eliminan el lanzador; "
                "el navegador no se modifica.</span>"
            )
        lines.append(
            "\n<span foreground=\"gray\">Los datos y la configuración personal de las apps no se eliminan.</span>"
        )

        dialog = Adw.AlertDialog()
        dialog.set_heading(heading)
        dialog.set_body_use_markup(True)
        dialog.set_body("\n".join(lines))
        dialog.add_response("cancel", "Cancelar")
        dialog.add_response("uninstall", "Desinstalar")
        dialog.set_response_appearance("uninstall", Adw.ResponseAppearance.DESTRUCTIVE)
        dialog.set_default_response("cancel")
        dialog.set_close_response("cancel")

        def on_response(_d: Adw.AlertDialog, response: str) -> None:
            # El diálogo se cierra automáticamente al activar una respuesta.
            if response == "uninstall":
                GLib.idle_add(self._begin_operation, list(items))

        dialog.connect("response", on_response)
        dialog.present(self)

    def _begin_operation(self, items: list[AppItem]) -> bool:
        if self._closed or self._busy:
            return False
        self._busy = True
        self._refresh_selection_ui()
        dialog = ProgressDialog(len(items))
        self._progress_dialog = dialog
        dialog.connect("closed", self._on_progress_dialog_closed)
        dialog.present(self)
        threading.Thread(target=self._operation_worker, args=(dialog, items), daemon=True).start()
        return False

    def _operation_worker(self, dialog: ProgressDialog, items: list[AppItem]) -> None:
        def progress(message: str) -> None:
            GLib.idle_add(dialog.set_progress, message)

        try:
            results = execute_uninstall(items, progress_callback=progress)
        except Exception as exc:  # noqa: BLE001
            results = [OpResult(item, False, f"Error inesperado: {exc}") for item in items]
        GLib.idle_add(self._on_operation_done, dialog, results)

    def _on_operation_done(self, dialog: ProgressDialog, results: list[OpResult]) -> bool:
        if not self._closed:
            dialog.show_results(results)
        return False

    def _on_progress_dialog_closed(self, dialog: ProgressDialog) -> None:
        if dialog is not self._progress_dialog:
            return
        self._progress_dialog = None
        self._busy = False
        self._refresh_selection_ui()
        if not self._closed:
            self.refresh()


class DesinstaladorApplication(Adw.Application):
    def __init__(self, loader: Callable[[], Catalog] = scan_installed_apps) -> None:
        super().__init__(application_id=APP_ID, flags=Gio.ApplicationFlags.DEFAULT_FLAGS)
        self._loader = loader
        self.window: DesinstaladorWindow | None = None
        self.connect("startup", self._on_startup)
        self.connect("activate", self._on_activate)

    def _on_startup(self, _app: Adw.Application) -> None:
        display = Gdk.Display.get_default()
        if display is not None:
            provider = Gtk.CssProvider()
            if hasattr(provider, "load_from_string"):
                provider.load_from_string(_CSS)
            else:
                provider.load_from_data(_CSS.encode("utf-8"), -1)
            Gtk.StyleContext.add_provider_for_display(
                display, provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION
            )
            theme = Gtk.IconTheme.get_for_display(display)
            for base in (
                os.path.expanduser("~/.local/share/flatpak/exports/share/icons"),
                "/var/lib/flatpak/exports/share/icons",
            ):
                if os.path.isdir(base):
                    try:
                        theme.add_search_path(base)
                    except Exception:  # noqa: BLE001
                        pass

        actions = {
            "about": self._on_about,
            "refresh": self._on_refresh,
            "search": self._on_search,
            "quit": self._on_quit,
        }
        for name, callback in actions.items():
            action = Gio.SimpleAction.new(name, None)
            action.connect("activate", callback)
            self.add_action(action)
        self.set_accels_for_action("app.about", ["F1"])
        self.set_accels_for_action("app.refresh", ["<Control>r"])
        self.set_accels_for_action("app.search", ["<Control>f"])
        self.set_accels_for_action("app.quit", ["<Control>q"])

    def _on_activate(self, _app: Adw.Application) -> None:
        if self.window is None:
            self.window = DesinstaladorWindow(application=self, loader=self._loader)
        self.window.present()

    def _on_about(self, *_args: object) -> None:
        about = Adw.AboutDialog(
            application_name=APP_NAME,
            application_icon=APP_ID,
            version=APP_VERSION,
            developer_name="Emanuel",
            comments=(
                "Revisa las aplicaciones instaladas en tu equipo y desinstala las que ya no "
                "necesites. Compatible con APT, Flatpak y aplicaciones locales del usuario."
            ),
        )
        about.present(self.window)

    def _on_refresh(self, *_args: object) -> None:
        if self.window is not None:
            self.window.refresh()

    def _on_search(self, *_args: object) -> None:
        if self.window is not None:
            self.window.focus_search()

    def _on_quit(self, *_args: object) -> None:
        if self.window is not None and self.window.is_busy():
            return
        self.quit()


def run_gui(argv: list[str] | None = None) -> int:
    if Gdk.Display.open(None) is None:
        print(
            "No se pudo abrir la interfaz gráfica: no hay un servidor de pantalla disponible "
            "(¿estás en una sesión gráfica?).",
            file=sys.stderr,
        )
        return 1
    app = DesinstaladorApplication()
    return app.run(argv if argv is not None else [])
