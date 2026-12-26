from nomm.gui.ui_builders import create_icon_button
import os
import webbrowser
import gettext

from pathlib import Path

import rarfile
from gi.repository import Adw, Gdk, Gio, Gtk

from nomm.core.user_config import load_user_config, update_user_config
from nomm.core.mod_manager import (completely_uninstall_mod, get_metadata_path, get_mod_statistics,
                                   load_staging_metadata, remove_mod_from_metadata)
from nomm.core.colour_manager import set_accent_colour, reset_accent_colour
from nomm.gui.dashboard_views.downloads_tab import DownloadsTab
from nomm.gui.dashboard_views.mods_tab import ModsTab
from nomm.gui.dashboard_views.utilities_tab import UtilitiesTab

rarfile.UNRAR_TOOL = "/app/bin/unrar"

_ = gettext.gettext


class GameDashboard(Gtk.Box):
    def __init__(self, application, game_info, **kwargs):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, **kwargs)
        self.app = application
        self.game_info = game_info
        self.game_name = game_info["name"]
        self.game_path = game_info["path"]
        self.platform = game_info["platform"]
        self.app_id = game_info.get("app_id")
        # self.game_config = load_yaml(game_info["game_config_path"])
        user_config = load_user_config()
        self.downloads_path = str(Path(os.path.join(Path(user_config.get("download_path")), self.game_name)))
        self.staging_path = Path(os.path.join(Path(user_config.get("staging_path")), self.game_name))
        self.staging_metadata_path = get_metadata_path(self.staging_path, is_staging=True)
        self.downloads_metadata_path = get_metadata_path(self.downloads_path, is_staging=False)
        self.deployment_targets = game_info["mod_paths"]

        # Threading preconfiguration
        self.currently_toggling = set()
        self.currently_installing = set()
        self.downloader = application.downloader
        self.progress_bar = Gtk.ProgressBar(show_text=False)
        self.progress_bar.set_hexpand(True)
        self.progress_bar.set_visible(False)

        progress = self.app.instances_progress.get(self.game_name)
        if progress is not None:
            self.update_instance_progress(progress["done"], progress["total"])

        # UI preconfiguration
        self.current_filter = "all"
        self.active_tab = "mods"

        self.headers = self.app.headers
        self.nexus_headers = self.app.headers.copy()
        self.nexus_headers["apikey"] = user_config.get("nexus_api_key")

        monitor = Gdk.Display.get_default().get_monitors().get_item(0)
        win_height = monitor.get_geometry().height
        banner_height = int(win_height * 0.15)

        # Assets management
        main_layout = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        header = Adw.HeaderBar()
        main_layout.append(header)

        banner_overlay = Gtk.Overlay()

        if game_info["img"]["hero"]:
            banner_mask = Gtk.ScrolledWindow(propagate_natural_height=False, vexpand=False)
            banner_mask.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.NEVER)
            banner_mask.set_size_request(-1, banner_height)

            try:
                hero_tex = Gdk.Texture.new_from_file(Gio.File.new_for_path(game_info["img"]["hero"]))
                hero_img = Gtk.Picture(paintable=hero_tex, content_fit=Gtk.ContentFit.COVER, can_shrink=True)
                hero_img.set_valign(Gtk.Align.START)
                banner_mask.set_child(hero_img)
                banner_mask.get_vadjustment().set_value(0)
                banner_overlay.set_child(banner_mask)
            except Exception as e:
                print(f"Error loading hero: {e}")

        # Tab buttons
        tab_container = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, homogeneous=False)
        main_tabs_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, homogeneous=True, hexpand=True)

        # MODS TAB OVERLAY
        mods_tab_overlay = Gtk.Overlay()
        self.mods_tab_btn = Gtk.ToggleButton(label=_("MODS"), css_classes=["overlay-tab"])
        self.mods_tab_btn.set_cursor_from_name("pointer")

        # Add the back button (change game)
        back_btn = create_icon_button(
            icon_name="back-arrow-symbolic",
            tooltip=_("Go back to game library"),
            icon_size=40,
            on_click=self.on_back_clicked,
            css_classes=["flat", "shadow-button"]
        )
        back_btn.set_halign(Gtk.Align.START)

        # Mod count box
        mods_badge_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=4)
        mods_badge_box.set_halign(Gtk.Align.END)
        mods_badge_box.set_valign(Gtk.Align.END)
        mods_badge_box.set_margin_bottom(8)
        mods_badge_box.set_margin_end(8)

        # Active mod count box
        self.mods_inactive_label = Gtk.Label(label="0", css_classes=["badge-accent"])
        self.mods_active_label = Gtk.Label(label="0", css_classes=["badge-grey"])
        mods_badge_box.append(self.mods_inactive_label)
        mods_badge_box.append(self.mods_active_label)

        # Mods tab overlay append
        mods_tab_overlay.set_child(self.mods_tab_btn)
        mods_tab_overlay.add_overlay(mods_badge_box)
        mods_tab_overlay.add_overlay(back_btn)
        main_tabs_box.append(mods_tab_overlay)

        # Downloads tab overlay append
        dl_tab_overlay = Gtk.Overlay()
        self.dl_tab_btn = Gtk.ToggleButton(label=_("DOWNLOADS"), css_classes=["overlay-tab"])
        self.dl_tab_btn.set_cursor_from_name("pointer")

        # Mod count box
        dl_badge_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=4)
        dl_badge_box.set_halign(Gtk.Align.END)
        dl_badge_box.set_valign(Gtk.Align.END)
        dl_badge_box.set_margin_bottom(8)
        dl_badge_box.set_margin_end(8)

        # Active mod count box
        self.dl_avail_label = Gtk.Label(label="0", css_classes=["badge-accent"])
        self.dl_inst_label = Gtk.Label(label="0", css_classes=["badge-grey"])
        dl_badge_box.append(self.dl_avail_label)
        dl_badge_box.append(self.dl_inst_label)

        dl_tab_overlay.set_child(self.dl_tab_btn)
        dl_tab_overlay.add_overlay(dl_badge_box)
        main_tabs_box.append(dl_tab_overlay)

        tab_container.append(main_tabs_box)

        # Utilities tab
        if game_info.get("utilities"):
            self.tools_tab_btn = Gtk.ToggleButton(css_classes=["overlay-tab"])
            wrench_icon = Gtk.Image.new_from_icon_name("emblem-system-symbolic")
            wrench_icon.set_pixel_size(48)
            self.tools_tab_btn.set_child(wrench_icon)
            self.tools_tab_btn.set_size_request(banner_height, banner_height)
            self.tools_tab_btn.set_cursor_from_name("pointer")
            self.tools_tab_btn.connect("toggled", self.on_tab_changed, "tools")
            tab_container.append(self.tools_tab_btn)

        # Grouping
        self.dl_tab_btn.set_group(self.mods_tab_btn)
        if game_info.get("utilities"):
            self.tools_tab_btn.set_group(self.mods_tab_btn)
        self.mods_tab_btn.set_active(True)

        # Banner
        banner_overlay.add_overlay(tab_container)
        main_layout.append(banner_overlay)

        self.view_stack = Gtk.Stack(transition_type=Gtk.StackTransitionType.SLIDE_LEFT_RIGHT, transition_duration=400, vexpand=True)
        self.mods_tab_btn.connect("toggled", self.on_tab_changed, "mods")
        self.dl_tab_btn.connect("toggled", self.on_tab_changed, "downloads")

        main_layout.append(self.view_stack)

        # Initializing the three views
        self.create_mods_page()
        self.create_downloads_page()
        if game_info.get("utilities"):
            self.create_tools_page()

        self.update_indicators()

        footer = Gtk.CenterBox(margin_start=40, margin_end=40, margin_top=10)
        footer.set_center_widget(self.progress_bar)
        footer.set_margin_top(8)
        footer.set_margin_bottom(8)
        footer.set_margin_start(12)
        footer.set_margin_end(12)

        main_layout.append(footer)
        self.append(main_layout)

        # Per game accent colour theming
        self._accent_style_provider = None
        if user_config.get("enable_per_game_accent_colour") and game_info["accent_colour"]:
            self._accent_style_provider = set_accent_colour(game_info["accent_colour"], self._accent_style_provider)

    def update_indicators(self):
        stats = get_mod_statistics(self.staging_metadata_path, self.downloads_path)

        self.mods_inactive_label.set_text(str(stats["mods_inactive"]))
        self.mods_active_label.set_text(str(stats["mods_active"]))
        self.dl_avail_label.set_text(str(stats["downloads_available"]))
        self.dl_inst_label.set_text(str(stats["downloads_installed"]))

    def create_mods_page(self):
        if self.view_stack.get_child_by_name("mods"):
            self.view_stack.remove(self.view_stack.get_child_by_name("mods"))

        self.mods_tab = ModsTab(self)
        if self.game_name in self.app.instances_progress:
            self.mods_tab.set_sensitive(False)
        self.view_stack.add_named(self.mods_tab, "mods")

    def create_downloads_page(self):
        if self.view_stack.get_child_by_name("downloads"):
            self.view_stack.remove(self.view_stack.get_child_by_name("downloads"))
        self.downloads_tab = DownloadsTab(self, self.downloader)
        if self.game_name in self.app.instances_progress:
            self.downloads_tab.set_sensitive(False)
        self.view_stack.add_named(self.downloads_tab, "downloads")

    def create_tools_page(self):
        if self.view_stack.get_child_by_name("tools"):
            self.view_stack.remove(self.view_stack.get_child_by_name("tools"))

        self.tools_tab = UtilitiesTab(self, self.downloader)
        self.view_stack.add_named(self.tools_tab, "tools")

    def load_text_file(self, btn, path):
        if path.exists():
            # file:// protocol usually triggers the default text editor for text files
            webbrowser.open(f"file://{path.resolve()}")
        else:
            self.show_message(
                _("Error when attempting to load text file"),
                _("File not found at:\n {}").format(path)
            )

    def create_timestamp_row(self, text: str, tooltip: str, icon_name: str) -> Gtk.Box:
        row_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6, halign=Gtk.Align.END)

        icon = Gtk.Image.new_from_icon_name(icon_name)
        icon.set_pixel_size(14)
        icon.add_css_class("dim-label")

        label = Gtk.Label(label=text, xalign=0, css_classes=["dim-label", "caption"])
        row_box.set_tooltip_text(tooltip)
        row_box.append(icon)
        row_box.append(label)
        return row_box

    def on_uninstall_item(self, btn, mod_name: str):
        staging_metadata = load_staging_metadata(self.staging_metadata_path)
        mod_files = staging_metadata["mods"][mod_name].get("mod_files", [])
        dest_dir = staging_metadata["mods"][mod_name]["deployment_path"]
        staging_mod_dir = os.path.join(self.staging_path, staging_metadata["mods"][mod_name]["folder_name"])

        completely_uninstall_mod(staging_mod_dir, dest_dir, mod_files)

        remove_mod_from_metadata(self.staging_metadata_path, mod_name)

        self.create_mods_page()
        self.create_downloads_page()
        self.update_indicators()

    # Replaced errorbox by MessageDialog
    def show_message(self, header, body):
        d = Adw.MessageDialog(transient_for=self.app.win, heading=header, body=body)
        d.add_response("ok", "OK")
        d.connect("response", lambda d, r: d.close())
        d.present()

    def on_tab_changed(self, btn, name):
        if btn.get_active():
            self.active_tab = name
            self.view_stack.set_visible_child_name(name)
            self.update_indicators()

    def on_back_clicked(self, btn):
        update_user_config("last_selected_game", "dashboard")
        reset_accent_colour(self._accent_style_provider)
        self.app.return_to_library()

    def on_launch_clicked(self, btn):
        if self.app_id:
            if self.platform == "steam":
                webbrowser.open(f"steam://launch/{self.app_id}")
            elif self.platform == "heroic-gog":
                webbrowser.open(f"heroic://launch/gog/{self.app_id}")
            elif self.platform == "heroic-epic":
                webbrowser.open(f"heroic://launch/epic/{self.app_id}")

    def launch(self): self.present()

    def update_instance_progress(self, done:int, total:int):
        if total > 0:
            self.progress_bar.set_fraction(done / total)
            self.progress_bar.set_text(f"{done}/{total}")
        else:
            self.progress_bar.set_fraction(0)
        self.progress_bar.set_visible(True)
