import gettext
import os
import webbrowser
import threading

from pathlib import Path

from gi.repository import Adw, Gdk, GLib, GObject, Gtk, Gio, GdkPixbuf, Pango

from nomm.core.mod_manager import (apply_deployment_map_changes, build_deployment_map,
                                   change_mod_index, check_for_conflicts,
                                   check_for_deployment_map_change,
                                   load_staging_metadata, read_index,
                                   toggle_mod_state)
from nomm.platforms.nexus import get_nexus_changelog, endorse_nexus_mod
from nomm.platforms.nexus import get_mod_info as get_nexus_mod_info
from nomm.platforms.gamebanana import get_mod_info as get_gamebanana_mod_info
from nomm.core.tools import timestamp_converter, write_yaml
from nomm.gui.ui_builders import create_icon_button, create_icon_row
from nomm.gui.text_window import TextWindow
from nomm.gui.dashboard_views.mod_browser import ModBrowserWindow
from typing import Optional, Callable
from nomm.core.archive_manager import bundle_current_mods, import_from_archive
from nomm.gui.app_views import import_dialog
from src.nomm.gui import dashboard

_ = gettext.gettext
ngettext = gettext.ngettext


class ModsTab(Gtk.Box):
    def __init__(self, dashboard):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        self.set_margin_start(15)
        self.set_margin_end(15)
        self.set_margin_top(20)

        self.dashboard = dashboard

        self.sc = Gtk.ScrolledWindow(vexpand=True)

        # Deployment map is used to redeploy files while moving items
        staging_metadata = load_staging_metadata(self.dashboard.staging_metadata_path)
        self.deployment_map = build_deployment_map(staging_metadata)

        # Action bar top right
        self.action_bar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        self.mod_search_entry = Gtk.SearchEntry(placeholder_text=_("Search mods..."))
        self.mod_search_entry.set_size_request(300, -1)
        self.mod_search_entry.connect("search-changed", self.on_search_changed)
        self.action_bar.append(self.mod_search_entry)

        # Filters
        self.filter_group = Gtk.Box(css_classes=["linked"])
        self.current_filter = "all"
        all_filter_btn = Gtk.ToggleButton(label=_("All"), active=True)
        all_filter_btn.connect("toggled", self.on_filter_toggled, "all")
        self.filter_group.append(all_filter_btn)
        for filter_type, label in [("enabled", _("Enabled")), ("disabled", _("Disabled"))]:
            btn = Gtk.ToggleButton(label=label, group=all_filter_btn)
            btn.connect("toggled", self.on_filter_toggled, filter_type)
            self.filter_group.append(btn)

        self.action_bar.append(self.filter_group)

        folder_btn = create_icon_button(
            icon_name="mat-folder-symbolic",
            tooltip=_("Open staging folder"),
            on_click=lambda x: webbrowser.open(f"file://{self.dashboard.staging_path}")
        )

        self.update_btn = create_icon_button(
            icon_name="refresh-mods-symbolic",
            tooltip=_("Refresh Metadata & Check for updates\n"
                      "This will replace all current mod metadata with fresh data coming straight from the modding platform."),
            on_click=self.check_for_updates
        )

        if dashboard.game_info["wiki_link"]:
            icon = "globe-book-symbolic"
            url = f"https://nomm.moe/docs/game-guides/{dashboard.game_info["wiki_link"]}"
        else:
            icon = "mat-globe-cancel-symbolic"
            url = "https://nomm.moe/docs/no-wiki-page"
        wiki_btn = create_icon_button(
            icon_name=icon,
            tooltip=_("Open wiki page"),
            on_click=lambda x: webbrowser.open(url)
        )

        browser = ModBrowserWindow(
            parent_window=self.dashboard.app.win,
            game_info=dashboard.game_info,
            downloads_metadata_path=dashboard.downloads_metadata_path,
            headers=dashboard.headers
        )
        browser_btn = create_icon_button(
            icon_name="mat-store-symbolic",
            tooltip=_("Get more mods from available mod platforms"),
            on_click=lambda x: browser.present(),
        )

        self.import_btn = create_icon_button(icon_name="document-import-ocal-symbolic", tooltip=_("Import an instance from an archive"), on_click=lambda x: self.import_instance())

        self.export_btn = create_icon_button(icon_name="document-export-ocal-symbolic", tooltip=_("Export your instance to share it with a friend"), on_click=lambda x: self.export_instance())
        self.export_btn.set_hexpand(True)

        # Add all the buttons
        self.action_bar.append(self.export_btn)
        self.action_bar.append(self.import_btn)
        self.action_bar.append(browser_btn)
        self.action_bar.append(wiki_btn)
        self.action_bar.append(folder_btn)
        self.action_bar.append(self.update_btn)

        if dashboard.platform in ["steam", "heroic-gog", "heroic-epic"]:
            launch_btn = create_icon_button(
                icon_name="media-playback-start",
                tooltip=_(f"Launch {dashboard.game_name}"),
                on_click=self.dashboard.on_launch_clicked
            )
            self.action_bar.append(launch_btn)

        self.append(self.action_bar)

        # Container for List + Preview
        self.main_content = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=0)
        self.append(self.main_content)

        # Mod list
        self.mods_list_box = Gtk.ListBox(css_classes=["dashboard-list"])
        self.mods_list_box.set_filter_func(self.filter_mods_func)
        self.mods_list_box.connect("row-activated", self.on_row_clicked)
        self.mods_list_box.set_overflow(Gtk.Overflow.HIDDEN)
        self.list_scroll = Gtk.ScrolledWindow(vexpand=True, hexpand=True, css_classes=["shadow-box"])
        self.main_content.append(self.list_scroll)

        # Preview pane with Revealer
        self.revealer = Gtk.Revealer(transition_type=Gtk.RevealerTransitionType.SLIDE_LEFT)
        self.revealer.set_hexpand(False)
        self.revealer.set_halign(Gtk.Align.END)
        self.main_content.append(self.revealer)

        self.setup_preview_pane()
        self.populate_list()

    def setup_preview_pane(self):
        self.preview_pane = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=5, margin_start=15)
        self.preview_pane.set_size_request(390, -1)
        self.preview_pane.set_hexpand(False)

        # This is used for the close button left of the preview
        self.preview_overlay = Gtk.Overlay()

        thumb_overlay = Gtk.Overlay()
        thumb_overlay.set_halign(Gtk.Align.CENTER)

        # Container for the image to handle centering and potential rounding
        self.thumb_container = Gtk.Box(halign=Gtk.Align.CENTER)
        self.thumb_container.set_size_request(300, 168)
        self.thumb_container.add_css_class("rounded-thumb")
        self.thumb_container.set_overflow(Gtk.Overflow.HIDDEN)
        self.thumb_container.set_hexpand(False)
        thumb_overlay.set_child(self.thumb_container)
        self.preview_pane.append(thumb_overlay)

        self.platform_btn = Gtk.Button()
        self.platform_btn.set_cursor_from_name("pointer")

        self.platform_icon = Gtk.Image()
        self.platform_icon.set_pixel_size(30)
        self.platform_icon.set_margin_top(4)
        self.platform_icon.set_margin_start(4)
        self.platform_icon.set_margin_bottom(4)
        self.platform_icon.set_margin_end(4)
        self.platform_btn.set_child(self.platform_icon)
        self.platform_btn.add_css_class("circular")
        self.platform_btn.set_halign(Gtk.Align.END)
        self.platform_btn.set_valign(Gtk.Align.END)
        self.platform_btn.set_margin_bottom(8)
        self.platform_btn.set_margin_end(8)
        thumb_overlay.add_overlay(self.platform_btn)

        # Header Container
        header = Gtk.Overlay(margin_top=10)
        header.add_css_class("preview-pane-title-parent")

        # Preview Pane Title
        self.preview_title = Gtk.Label(css_classes=["title-1"])
        self.preview_title.set_ellipsize(Pango.EllipsizeMode.END)
        self.preview_title.set_max_width_chars(35)
        self.preview_title.set_xalign(0.5)  # Keeps it centered in the header space
        header.set_child(self.preview_title)

        # Modify Mod Alias overlay box
        self.modify_alias_overlay_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, css_classes=["preview-pane-button-overlay"])
        self.modify_alias_overlay_box.set_halign(Gtk.Align.END)
        self.modify_alias_overlay_box.set_valign(Gtk.Align.CENTER)
        self.modify_alias_overlay_box.add_css_class("has-alias-action")

        # Modify Mod Alias button
        self.modify_alias_btn = Gtk.Button(icon_name="edit-symbolic", css_classes=["flat"])
        self.modify_alias_btn.set_cursor_from_name("pointer")
        self.modify_alias_btn.set_tooltip_text(_("Add or modify the mod's alias"))
        self.modify_alias_btn.set_margin_end(10)

        self.modify_alias_overlay_box.append(self.modify_alias_btn)
        header.add_overlay(self.modify_alias_overlay_box)

        self.preview_pane.append(header)

        # Metadata Display
        self.details_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=5, margin_start=10, margin_end=10)

        # Info Row Container
        self.info_row = Gtk.Overlay(css_classes=["preview-pane-summary-parent"])
        self.info_row.set_margin_top(10)
        self.info_row.set_visible(False)

        # The summary paragraph
        self.summary_label = Gtk.Label(css_classes=["dim-label"])
        self.summary_label.set_wrap(True)
        self.summary_label.set_max_width_chars(45)
        self.summary_label.set_wrap_mode(Pango.WrapMode.WORD_CHAR)
        self.summary_label.set_xalign(0)
        self.summary_label.set_hexpand(True)
        self.summary_label.set_margin_bottom(15)

        # Set the base widget for the overlay
        self.info_row.set_child(self.summary_label)

        # Full summary button overlay
        self.btn_overlay_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, css_classes=["preview-pane-button-overlay"])
        self.btn_overlay_box.set_halign(Gtk.Align.END)
        self.btn_overlay_box.set_valign(Gtk.Align.START)
        self.btn_overlay_box.set_visible(False)

        # Full summary button
        self.description_btn = Gtk.Button()
        self.description_btn.set_cursor_from_name("pointer")
        self.description_btn.add_css_class("flat")
        self.description_btn.set_tooltip_text(_("Read full description"))

        desc_btn_icon = Gtk.Image.new_from_icon_name("list-add-symbolic")
        self.description_btn.set_child(desc_btn_icon)

        # Assemble overlay tree
        self.btn_overlay_box.append(self.description_btn)
        self.info_row.add_overlay(self.btn_overlay_box)
        self.details_box.append(self.info_row)

        # Contents Row
        self.contents_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        self.contents_row.set_visible(False)
        contents_row_label = Gtk.Label(label=_("Mod Contents:"), css_classes=["dim-label"])
        self.contents_row.append(contents_row_label)
        # File counter
        self.files_btn = Gtk.Button()
        self.files_btn.set_cursor_from_name("pointer")
        self.files_btn.add_css_class("badge-action-row")
        self.contents_row.append(self.files_btn)
        self.details_box.append(self.contents_row)

        # Version Row
        self.version_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        self.version_row.set_visible(False)
        version_row_label = Gtk.Label(label=_("Versioning:"), css_classes=["dim-label"])
        self.version_row.append(version_row_label)
        # Version Badge
        self.version_btn = Gtk.Button()
        self.version_btn.set_cursor_from_name("pointer")
        button_content = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        button_content.set_halign(Gtk.Align.CENTER)
        self.version_btn_changelog_icon = Gtk.Image.new_from_icon_name("help-about-symbolic")
        self.version_btn_changelog_icon.set_visible(False)
        self.version_btn_label = Gtk.Label()
        self.version_btn_upgrade_icon = Gtk.Image.new_from_icon_name("arrow-circle-right-symbolic")
        self.version_btn_upgrade_icon.set_visible(False)
        self.version_btn_label_new = Gtk.Label()
        self.version_btn_label_new.set_visible(False)
        button_content.append(self.version_btn_changelog_icon)
        button_content.append(self.version_btn_label)
        button_content.append(self.version_btn_upgrade_icon)
        button_content.append(self.version_btn_label_new)
        self.version_btn.set_child(button_content)
        self.version_btn.add_css_class("badge-action-row")
        self.version_row.append(self.version_btn)
        # Hide button
        self.version_hide_btn = create_icon_button(
            icon_name="mat-hide-symbolic",
            tooltip=_("Ignore this version"),
            icon_size=18
        )
        self.version_row.append(self.version_hide_btn)
        self.details_box.append(self.version_row)

        # Deployment Row
        self.deployment_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        self.deployment_row.set_visible(False)
        deployment_row_label = Gtk.Label(label=_("Deploy to Path:"), css_classes=["dim-label"])
        self.deployment_row.append(deployment_row_label)
        # Deployment path button
        self.deployment_btn = Gtk.Button()
        self.deployment_btn.set_cursor_from_name("pointer")
        self.deployment_btn.add_css_class("badge-action-row")
        self.deployment_label = Gtk.Label()
        self.deployment_label.set_ellipsize(Pango.EllipsizeMode.START)
        self.deployment_label.set_max_width_chars(25)
        self.deployment_btn.set_child(self.deployment_label)
        self.deployment_row.append(self.deployment_btn)
        # Deployment path change button
        self.deployment_update_btn = Gtk.Button()
        self.deployment_update_btn.set_cursor_from_name("pointer")
        self.deployment_update_btn.add_css_class("badge-action-row")
        deployment_update_btn_icon = Gtk.Image.new_from_icon_name("edit-symbolic")
        self.deployment_update_btn.set_child(deployment_update_btn_icon)
        self.deployment_row.append(self.deployment_update_btn)
        self.details_box.append(self.deployment_row)

        # Uploader Row
        self.uploader_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        self.uploader_row.set_visible(False)
        uploader_row_label = Gtk.Label(label=_("Uploader:"), css_classes=["dim-label"])
        self.uploader_row.append(uploader_row_label)
        # Uploader button
        self.uploader_btn = Gtk.Button()
        self.uploader_btn.set_cursor_from_name("pointer")
        self.uploader_btn.add_css_class("badge-action-row")
        self.uploader_row.append(self.uploader_btn)
        self.details_box.append(self.uploader_row)

        # Endorsement Row
        self.endorsement_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        self.endorsement_row.set_visible(False)
        endorsement_row_label = Gtk.Label(label=_("Endorsements:"), css_classes=["dim-label"])
        self.endorsement_row.append(endorsement_row_label)
        # Endorse button
        self.endorse_btn = Gtk.Button()
        self.endorse_btn.set_cursor_from_name("pointer")
        endorse_button_content = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        endorse_button_content.set_halign(Gtk.Align.CENTER)
        self.endorse_btn_icon = Gtk.Image()
        self.endorse_btn_label = Gtk.Label()
        endorse_button_content.append(self.endorse_btn_label)
        endorse_button_content.append(self.endorse_btn_icon)
        self.endorse_btn.set_child(endorse_button_content)
        self.endorse_btn.add_css_class("badge-action-row")
        self.endorsement_row.append(self.endorse_btn)
        self.details_box.append(self.endorsement_row)

        # Mod ID matcher Row
        self.mod_id_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        mod_id_row_label = Gtk.Label(label=_("Mod ID:"), css_classes=["dim-label"])
        self.mod_id_row.append(mod_id_row_label)
        # Mod ID update button
        self.mod_id_btn = Gtk.Button()
        self.mod_id_btn.set_cursor_from_name("pointer")
        self.mod_id_btn.add_css_class("badge-action-row")
        self.mod_id_row.append(self.mod_id_btn)
        self.details_box.append(self.mod_id_row)

        self.preview_pane.append(self.details_box)
        self.preview_overlay.set_child(self.preview_pane)

        # Close button
        close_btn = Gtk.Button(icon_name="go-next-symbolic", css_classes=["flat"], halign=Gtk.Align.CENTER)
        close_btn.set_cursor_from_name("pointer")
        close_btn.add_css_class("floating-close-btn")
        close_btn.connect("clicked", lambda x: self.on_close_preview())
        close_btn.set_valign(Gtk.Align.CENTER)
        close_btn.set_halign(Gtk.Align.START)
        self.preview_overlay.add_overlay(close_btn)

        self.revealer.set_child(self.preview_overlay)

    def on_close_preview(self):
        self.mods_list_box.select_row(None)
        self.revealer.set_reveal_child(False)

    def on_row_clicked(self, listbox, row):

        mod_name = row.get_title()
        mod_info = row.mod_data
        mod_index = row.mod_data_index

        # Clear previous thumbnail
        while child := self.thumb_container.get_first_child():
            self.thumb_container.remove(child)
        # Add new thumbnail
        thumbnail_path = mod_info.get("thumbnail")
        if thumbnail_path and os.path.exists(thumbnail_path):
            thumb_path = thumbnail_path
            pixbuf = GdkPixbuf.Pixbuf.new_from_file_at_scale(
                thumb_path, 405, 1000, True
            )
            texture = Gdk.Texture.new_for_pixbuf(pixbuf)
            self.preview_thumbnail = Gtk.Picture.new_for_paintable(texture)
            self.preview_thumbnail.set_hexpand(False)
            self.preview_thumbnail.set_vexpand(False)
        else:  # no thumbnail provided
            self.preview_thumbnail = Gtk.Image.new_from_icon_name("nomm-logo")
            self.preview_thumbnail.set_pixel_size(150)
            self.preview_thumbnail.set_hexpand(True)
            self.preview_thumbnail.set_halign(Gtk.Align.CENTER)

        self.thumb_container.append(self.preview_thumbnail)

        # Platform Link Button
        if "mod_link" in mod_info and mod_info["mod_link"]:
            if mod_info.get("platform") == "GameBanana":
                self.platform_icon.set_from_icon_name("gamebanana-logo")
            else:
                self.platform_icon.set_from_icon_name("nexus-logo")
            self.platform_btn.set_visible(True)
            if hasattr(self, "_platform_link_handler_id"):
                self.platform_btn.disconnect(self._platform_link_handler_id)
            self._platform_link_handler_id = self.platform_btn.connect("clicked", lambda b: webbrowser.open(mod_info["mod_link"]))
        else:
            self.platform_btn.set_visible(False)

        # Preview pane title
        self.preview_title.set_label(mod_info.get("alias", mod_name))

        # Alias modify button
        if hasattr(self, "_modify_alias_handler_id") and self._modify_alias_handler_id:
            self.modify_alias_btn.disconnect(self._modify_alias_handler_id)
        self._modify_alias_handler_id = self.modify_alias_btn.connect("clicked", lambda x: self.pick_new_alias(mod_info, mod_index))

        # Info Row Processing
        summary_text = mod_info.get("summary", "").strip()
        self._has_description = bool("description" in mod_info and mod_info["description"])

        if summary_text or self._has_description:
            self.info_row.set_visible(True)
            self.summary_label.set_text(summary_text)

            if self._has_description:
                self.btn_overlay_box.set_visible(True)
                self.btn_overlay_box.add_css_class("has-desc")  # Tell CSS it's allowed to fade in

                try:
                    with open(mod_info["description"]) as f:
                        description_content = f.read()
                except Exception as e:
                    print(f"Error reading description: {e}")
                    description_content = ""

                title = _(f"Mod Description for {mod_name}")

                if hasattr(self, "_desc_handler_id"):
                    self.description_btn.disconnect(self._desc_handler_id)

                self._desc_handler_id = self.description_btn.connect(
                    "clicked", self.on_description_btn_clicked, title, description_content
                )
            else:
                self.btn_overlay_box.set_visible(False)
                self.btn_overlay_box.remove_css_class("has-desc")
        else:
            self.info_row.set_visible(False)

        # Contents row
        if "mod_files" in mod_info:
            number_of_files = len(mod_info["mod_files"])
            self.files_btn.set_tooltip_text("\n".join(mod_info["mod_files"]))
            self.files_btn.set_label(ngettext("{} File", "{} Files", number_of_files).format(number_of_files))
            folder_path = self.dashboard.staging_path / mod_info["folder_name"]
            # Disconnect previous connect
            if hasattr(self, "_files_handler_id") and self._files_handler_id:
                self.files_btn.disconnect(self._files_handler_id)
            # Connect and store new ID
            self._files_handler_id = self.files_btn.connect("clicked", lambda x: webbrowser.open(f"file://{folder_path}"))
            self.contents_row.set_visible(True)
        else:
            self.contents_row.set_visible(False)

        # Version Row
        if "version" in mod_info:
            self.version_btn_label.set_label(mod_info["version"])
            self.version_row.set_visible(True)
            self.version_hide_btn.set_visible(False)
            if hasattr(self, "_version_link_handler_id"):
                self.version_btn.disconnect(self._version_link_handler_id)
            self._version_link_handler_id = self.version_btn.connect("clicked", lambda b: webbrowser.open(mod_info["mod_link"] + "?tab=files"))
            # Changelog Tooltip
            if "changelog" in mod_info and mod_info["changelog"]:
                self.version_btn_changelog_icon.set_visible(True)
                self.version_btn.set_tooltip_text(mod_info["changelog"])
            else:
                self.version_btn_changelog_icon.set_visible(False)
                self.version_btn.set_tooltip_text("")
            # Update management
            if "new_version" in mod_info and mod_info["version"] != mod_info["new_version"]\
                    and mod_info.get("ignored_version") != mod_info["new_version"]:
                self.version_btn.add_css_class("badge-action-row-accent")
                self.version_btn_label.set_label(mod_info["version"])
                self.version_btn_label_new.set_label(mod_info["new_version"])
                self.version_btn_label_new.set_visible(True)
                self.version_btn_upgrade_icon.set_visible(True)
                if hasattr(self, "_version_hide_button_handler"):
                    self.version_hide_btn.disconnect(self._version_hide_button_handler)
                self._version_hide_button_handler = self.version_hide_btn.connect(
                    "clicked",
                    lambda x: self.ignore_new_version(mod_info["new_version"], mod_index, listbox, row))
                self.version_hide_btn.set_visible(True)
            else:
                self.version_btn.remove_css_class("badge-action-row-accent")
                self.version_btn_label_new.set_visible(False)
                self.version_btn_upgrade_icon.set_visible(False)
        else:
            self.version_row.set_visible(False)

        # Deployment Row
        if "deployment_path" in mod_info:
            self.deployment_label.set_label(mod_info["deployment_path"])
            self.deployment_label.set_tooltip_text(mod_info["deployment_path"])
            if hasattr(self, "_deployment_handler_id") and self._deployment_handler_id:
                self.deployment_btn.disconnect(self._deployment_handler_id)
            # Connect and store new ID
            self._deployment_handler_id = self.deployment_btn.connect("clicked", lambda x: webbrowser.open(f"file://{mod_info["deployment_path"]}"))
            self.deployment_row.set_visible(True)
            if "enabled_timestamp" not in mod_info:  # only show modify button if the mod is disabled
                self.deployment_update_btn.set_visible(True)
                if hasattr(self, "_update_handler_id") and self._update_handler_id:
                    self.deployment_update_btn.disconnect(self._update_handler_id)
                self._update_handler_id = self.deployment_update_btn.connect(
                    "clicked",
                    lambda x: self.pick_new_deployment_path(mod_info, row.mod_data_index))
            else:
                self.deployment_update_btn.set_visible(False)
        else:
            self.deployment_row.set_visible(False)

        # Uploader Row
        if "uploader" in mod_info:
            self.uploader_btn.set_label(mod_info["uploader"])
            if "uploader_url" in mod_info:  # GameBanana
                uploader_link = mod_info["uploader_url"]
            else:  # Nexus mods
                # TODO: Platform-linked logic should be moved out of generic modules. Should add uploader_url when we get metadata for Nexus, not here
                uploader_link = f"https://www.nexusmods.com/profile/{mod_info["uploader"]}"
            if hasattr(self, "_uploader_link_handler_id"):
                self.uploader_btn.disconnect(self._uploader_link_handler_id)
            self._uploader_link_handler_id = self.uploader_btn.connect("clicked", lambda b: webbrowser.open(uploader_link))
            self.uploader_row.set_visible(True)
        else:
            self.uploader_row.set_visible(False)

        # Endorsement Row
        if "endorsements" in mod_info and mod_info["endorsements"]:
            self.endorse_btn_label.set_label(str(mod_info["endorsements"]))
            # Remove any current link on button
            if hasattr(self, "_endorse_link_handler_id"):
                self.endorse_btn.disconnect(self._endorse_link_handler_id)
            if "endorsed" not in mod_info or not mod_info.get("endorsed"):
                # Not endorsed yet
                self.endorse_btn_icon.set_from_icon_name("go-up-symbolic")
                self.endorse_btn.remove_css_class("badge-action-row-accent")
                self._endorse_link_handler_id = self.endorse_btn.connect("clicked", self.on_endorse_button_clicked,
                                                                         mod_info, row.mod_data_index, False)
            else:
                # Already endorsed
                self.endorse_btn_icon.set_from_icon_name("go-down-symbolic")
                self.endorse_btn.add_css_class("badge-action-row-accent")
                self._endorse_link_handler_id = self.endorse_btn.connect("clicked", self.on_endorse_button_clicked,
                                                                         mod_info, row.mod_data_index, True)
            self.endorsement_row.set_visible(True)
        else:
            self.endorsement_row.set_visible(False)

        # Mod Info Row
        if "mod_id" in mod_info and mod_info["mod_id"]:
            self.mod_id_btn.remove_css_class("badge-action-row-accent")
            self.mod_id_btn.set_label(mod_info["mod_id"])
        else:
            self.mod_id_btn.add_css_class("badge-action-row-accent")
            self.mod_id_btn.set_label(_("No mod ID registered"))
        self.mod_id_btn.set_tooltip_text(_("Change currently linked mod ID.\n"
                                           "This will require a refresh of the metadata and will be reset if you reinstall the mod."))
        if hasattr(self, "_mod_id_handler_id") and self._mod_id_handler_id:
            self.mod_id_btn.disconnect(self._mod_id_handler_id)
        # Connect and store new ID
        self._mod_id_handler_id = self.mod_id_btn.connect("clicked", lambda x: self.pick_new_mod_id(mod_info, mod_name))

        # Display the pane!
        self.revealer.set_reveal_child(True)

    def ignore_new_version(self, new_version, mod_index, listbox, row):
        staging_metadata = load_staging_metadata(self.dashboard.staging_metadata_path)
        staging_metadata["mods"][mod_index]["ignored_version"] = new_version
        write_yaml(staging_metadata, self.dashboard.staging_metadata_path)

        # Update the in-memory mod data on the row
        row.mod_data["ignored_version"] = new_version

        # Instantly update the preview pane UI to reflect the ignored version
        self.version_btn.remove_css_class("badge-action-row-accent")
        self.version_btn_label_new.set_visible(False)
        self.version_btn_upgrade_icon.set_visible(False)
        self.version_hide_btn.set_visible(False)

        # Refresh the main mods list UI
        self.populate_list()

    def pick_new_alias(self, mod_info, mod_index):
        dialog = Adw.MessageDialog(
            transient_for=self.get_root(),
            heading=_('Change Mod Alias'),
            body=_("Enter your desired alias for this mod. This will replace the currently visible name in the UI."),
        )

        dialog.add_response("cancel", _("Cancel"))
        dialog.add_response("save", _("Save"))
        dialog.set_response_appearance("save", Adw.ResponseAppearance.SUGGESTED)
        dialog.set_default_response("save")

        entry_box = Gtk.ListBox()
        entry_box.add_css_class("boxed-list")

        entry_row = Adw.EntryRow(title=_("Mod Alias"))
        entry_row.set_activates_default(True)  # Pressing Enter triggers the default dialog action

        current_id = mod_info.get("alias")
        if current_id:
            entry_row.set_text(current_id)

        entry_box.append(entry_row)

        dialog.set_extra_child(entry_box)

        def on_response(source_dialog, response_id):
            if response_id != "save" or not entry_row.get_text().strip():
                return

            new_alias = entry_row.get_text().strip()

            staging_metadata = load_staging_metadata(self.dashboard.staging_metadata_path)
            staging_metadata["mods"][mod_index]["alias"] = new_alias
            write_yaml(staging_metadata, self.dashboard.staging_metadata_path)

            # Instantly reflect the change on the UI
            self.preview_title.set_label(new_alias)
            self.mod_id_btn.remove_css_class("badge-action-row-accent")
            self.populate_list()
            source_dialog.destroy()

        dialog.connect("response", on_response)
        dialog.present()

    def on_description_btn_clicked(self, button, title, description):
        desc_win = TextWindow(self.dashboard.app.win, title, description, text_type="markup")
        desc_win.present()

    def pick_new_mod_id(self, mod_info, mod_index):
        dialog = Adw.MessageDialog(
            transient_for=self.get_root(),
            heading=_("Change Mod ID"),
            body=_("Select the platform and enter the new ID for this mod."
                   "The next time you do a metadata update (top right button on the mods tab), "
                   "this will completely replace the existing metadata for this mod.\n"
                   "Keep in mind that if you reinstall this mod from its archive file, "
                   "the metadata will be overwritten and you will have to change this value again."),
        )
        dialog.set_heading_use_markup(True)
        dialog.add_response("cancel", _("Cancel"))
        dialog.add_response("save", _("Save"))
        dialog.set_response_appearance("save", Adw.ResponseAppearance.SUGGESTED)
        dialog.set_default_response("save")

        entry_box = Gtk.ListBox()
        entry_box.add_css_class("boxed-list")

        # Platform Selection Dropdown
        platforms = ["Nexus", "GameBanana"]
        # Create a StringList model for the options
        model = Gtk.StringList.new(platforms)

        platform_row = Adw.ComboRow(title=_("Platform"), model=model)

        # Pre-select current platform if set in YAML
        current_platform = mod_info.get("platform", "Nexus")
        if current_platform in platforms:
            platform_row.set_selected(platforms.index(current_platform))

        entry_box.append(platform_row)

        # Mod ID Entry Row
        entry_row = Adw.EntryRow(title=_("Mod ID"))
        entry_row.set_activates_default(True)

        current_id = str(mod_info.get("mod_id", ""))
        if current_id:
            entry_row.set_text(current_id)

        entry_box.append(entry_row)

        dialog.set_extra_child(entry_box)

        def on_response(source_dialog, response_id):
            if response_id == "save":
                new_id = entry_row.get_text().strip()
                if not new_id:
                    return  # Skip if blank

                # Get selected platform string from index
                selected_index = platform_row.get_selected()
                new_platform = platforms[selected_index]

                # Write changes to YAML
                staging_metadata = load_staging_metadata(self.dashboard.staging_metadata_path)
                staging_metadata["mods"][mod_index]["mod_id"] = new_id
                staging_metadata["mods"][mod_index]["platform"] = new_platform
                write_yaml(staging_metadata, self.dashboard.staging_metadata_path)

                # Reflect the change on the UI
                self.mod_id_btn.set_label(new_id)
                self.mod_id_btn.remove_css_class("badge-action-row-accent")

            # Cleanly destroy the dialog window tracking allocation
            source_dialog.destroy()
            self.populate_list()

        dialog.connect("response", on_response)
        # Bring the layout cleanly into focus
        dialog.present()

    def pick_new_deployment_path(self, mod_info, mod_index):
        # Create the FileChooserNative
        picker = Gtk.FileChooserNative(
            title=_("Select New Deployment Directory"),
            transient_for=self.get_root(),
            action=Gtk.FileChooserAction.SELECT_FOLDER,
            accept_label=_("Select"),
            cancel_label=_("Cancel"),
        )

        # Pre-select the existing path
        current_path = mod_info.get("deployment_path")
        if current_path:
            # Convert string path to a Gio.File object
            folder = Gio.File.new_for_path(current_path)
            picker.set_current_folder(folder)

        # Handle the response
        def on_response(dialog, response_id):
            if response_id == Gtk.ResponseType.ACCEPT:
                selected_file = dialog.get_file()
                new_path = selected_file.get_path()

                # Logic to save the new path
                staging_metadata = load_staging_metadata(self.dashboard.staging_metadata_path)
                staging_metadata["mods"][mod_index]["deployment_path"] = new_path
                write_yaml(staging_metadata, self.dashboard.staging_metadata_path)

                # Update UI label immediately
                self.deployment_label.set_label(new_path)
                self.deployment_label.set_tooltip_text(new_path)

            dialog.destroy()

        picker.connect("response", on_response)
        picker.show()

    def on_endorse_button_clicked(self, button, mod_info: dict, mod_index: str, unendorse: bool):
        if endorse_nexus_mod(self.dashboard.headers, self.dashboard.game_info["nexus_id"], mod_info["mod_id"], unendorse):
            if unendorse:  # we just unendorsed the mod
                print(f"Successfully unendorsed mod {mod_info.get("alias", mod_info.get("display_name"))}")
                self.endorse_btn_label.set_label(str(mod_info["endorsements"]))
                self.endorse_btn.remove_css_class("badge-action-row-accent")
                self.endorse_btn_icon.set_from_icon_name("go-up-symbolic")
            else:  # we just endorsed the mod
                print(f"Successfully endorsed mod {mod_info.get("alias", mod_info.get("display_name"))}")
                self.endorse_btn_label.set_label(str(mod_info["endorsements"] + 1))
                self.endorse_btn.add_css_class("badge-action-row-accent")
                self.endorse_btn_icon.set_from_icon_name("go-down-symbolic")
            # Save state to metadata
            staging_metadata = load_staging_metadata(self.dashboard.staging_metadata_path)
            staging_metadata["mods"][mod_index]["endorsed"] = not unendorse
            write_yaml(staging_metadata, self.dashboard.staging_metadata_path)
            self.populate_list()
        else:
            self.dashboard.show_message(_("Failed to endorse"), _("Could not endorse the selected mod, please make sure "
                                                                  "you have provided your API key and are connected to the internet."))

    def populate_list(self):

        def prepare_data():
            staging_path = self.dashboard.staging_path
            staging_metadata = load_staging_metadata(self.dashboard.staging_metadata_path)

            indexed_mods = read_index(self.dashboard.staging_metadata_path)

            missing_files_per_mod = {
                mod: [f for f in staging_metadata["mods"][mod].get("mod_files", [])
                      if not os.path.exists(staging_path / staging_metadata["mods"][mod]["folder_name"] / f)]
                for mod in staging_metadata.get("mods", {})
            }

            conflicts = check_for_conflicts(self.dashboard.staging_metadata_path)

            GLib.idle_add(on_data_prepared, staging_path, staging_metadata, indexed_mods, conflicts, missing_files_per_mod)

        def build_welcome_box():
            game_info = self.dashboard.game_info
            vbox = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12, halign=Gtk.Align.CENTER)
            intro_paragraph = _(f"Hi and welcome to your very own NOMM dashboard for {game_info["name"]}.\n"
                                "It feels a bit empty right now, but you'll fill this up soon enough!\n"
                                "Before you start though, here's a few things that should help you along the way:")
            status_page = Adw.StatusPage(
                title=_("No mods installed... yet."),
                description=intro_paragraph,
                icon_name="nomm-logo-empty"
            )
            vbox.append(status_page)

            if game_info.get("utilities"):
                label = _("This game comes with preconfigured utilities that can help you in your modding journey."
                          " We recommend you go check them out.")
                vbox.append(create_icon_row(
                    icon_name="emblem-system-symbolic",
                    tooltip="Open utilities tab",
                    label=label,
                    css_classes=["suggested-action"],
                    on_click=lambda x: self.dashboard.tools_tab_btn.set_active(True)
                ))

            if game_info.get("wiki_link"):
                label = _("This configuration has a dedicated wiki page on our website, don't hesitate to click here"
                          " and give our website some love <3")
                vbox.append(create_icon_row(
                    icon_name="globe-book-symbolic",
                    tooltip="Open wiki page",
                    label=label,
                    on_click=lambda x: webbrowser.open(f"https://nomm.moe/docs/game-guides/{game_info["wiki_link"]}")
                ))

            label = _("Go and find out all the cool ways you can add mods on the Downloads tab (okay there's not that"
                      " many but you should still go there)")
            vbox.append(create_icon_row(
                icon_name="downloaded-symbolic",
                tooltip="Open the downloads tab",
                label=label,
                on_click=lambda x: self.dashboard.dl_tab_btn.set_active(True)
            ))

            label = _("Import an amazing mod collection that a friend sent you (or a stranger... do you seriously trust anyone on internet?!) ")
            vbox.append(create_icon_row(icon_name="document-import-ocal-symbolic", tooltip="Import an instance", label=label, on_click=lambda x: self.import_instance()))
            self.set_instance_busy(self.dashboard.game_name in self.dashboard.app.instances_progess)
            return vbox

        def on_data_prepared(staging_path, staging_metadata, indexed_mods, conflicts, missing_files_per_mod):
            valignment = self.sc.get_valign()
            srow = None
            if self.mods_list_box.get_selected_row() is not None:
                srow = self.mods_list_box.get_selected_row().mod_data_index

            while child := self.mods_list_box.get_first_child():
                self.mods_list_box.remove(child)

            if not staging_metadata or not staging_metadata.get("mods"):
                box = build_welcome_box()
                self.action_bar.set_visible(False)
                self.list_scroll.set_child(box)
                return

            # Restore UI when mods are present
            self.action_bar.set_visible(True)
            self.list_scroll.set_child(self.mods_list_box)

            load_index_sizegroup = Gtk.SizeGroup(mode=Gtk.SizeGroupMode.HORIZONTAL)

            for index, mod in enumerate(indexed_mods, start=1):

                if mod not in staging_metadata["mods"]:
                    continue

                mod_metadata = staging_metadata["mods"][mod]
                if "folder_name" not in mod_metadata:
                    print(f"Staging mod metadata malformed: missing folder_name for mod {mod}")
                    continue

                mod_link = mod_metadata.get("mod_link", "")
                mod_files = mod_metadata.get("mod_files", [])

                row = Adw.ActionRow(title=mod_metadata.get("alias", mod_metadata.get("display_name", mod)))
                row.set_activatable(True)
                row.mod_data = mod_metadata
                row.mod_data_index = mod
                row.set_subtitle(mod_metadata.get("author", ""))

                row_element_margin = 10

                # Toggle Switch
                mod_toggle_switch = Gtk.Switch(active=True if "enabled_timestamp" in mod_metadata else False,
                                               valign=Gtk.Align.CENTER, css_classes=["accent-switch"])
                mod_toggle_switch.connect("state-set", self.on_mod_toggled, mod_files, mod)
                if mod in self.dashboard.currently_toggling:
                    mod_toggle_switch.set_active(True)
                    mod_toggle_switch.set_sensitive(False)
                row.add_prefix(mod_toggle_switch)

                if conflicts:
                    # Drag for load order
                    drag_handle = Gtk.Image.new_from_icon_name("open-menu-symbolic")
                    drag_handle.set_cursor_from_name("grab")
                    drag_handle.set_margin_end(6)
                    drag_source = Gtk.DragSource(actions=Gdk.DragAction.MOVE)
                    drag_source.connect("prepare", self.on_drag_prepare, mod)
                    drag_handle.add_controller(drag_source)
                    row.add_prefix(drag_handle)

                    # Load Index
                    index_label = Gtk.Label(label=f"{index}")
                    index_label.add_css_class("dim-label")
                    index_label.set_margin_end(6)
                    index_label.set_valign(Gtk.Align.CENTER)
                    load_index_sizegroup.add_widget(index_label)
                    row.add_prefix(index_label)

                drop_target = Gtk.DropTarget(actions=Gdk.DragAction.MOVE)
                drop_target.set_gtypes([GObject.TYPE_STRING])
                drop_target.connect("drop", self.on_row_drop, mod)
                row.add_controller(drop_target)

                # Suffix: Missing Files
                missing_files = missing_files_per_mod.get(mod, [])
                if missing_files:
                    missing_file_badge = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
                    missing_file_badge.add_css_class("warning-badge")
                    missing_file_badge.set_valign(Gtk.Align.CENTER)
                    missing_file_badge.set_margin_end(row_element_margin)
                    label_text = ngettext(
                        "Missing {} file",
                        "Missing {} files",
                        len(missing_files)
                    ).format(len(missing_files))
                    missing_file_badge.set_tooltip_text(_("Missing Files:")+"\n\n".join(missing_files))
                    missing_file_badge.append(Gtk.Label(label=label_text))
                    row.add_prefix(missing_file_badge)

                # Conflits
                conflicting_mods = []
                for conflict_list in conflicts:
                    if mod in conflict_list:
                        other_mods = conflict_list.copy()
                        other_mods.remove(mod)
                        conflicting_mods.extend(other_mods)
                if conflicting_mods:
                    conflicts_badge = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
                    conflicts_badge.add_css_class("warning-badge")
                    conflicts_badge.set_valign(Gtk.Align.CENTER)
                    conflicts_badge.set_margin_end(row_element_margin)
                    label_text = ngettext("Conflicting mod: {}", "Conflicting mods: {}", len(conflicting_mods)).format("\n".join(conflicting_mods))
                    conflicts_badge.set_tooltip_text(label_text)
                    conflict_icon = Gtk.Image.new_from_icon_name("vcs-merge-request-symbolic")
                    conflict_icon.set_pixel_size(18)
                    conflicts_badge.append(conflict_icon)
                    row.add_suffix(conflicts_badge)

                # Text file (Readme)
                text_file = self.find_text_file(mod_metadata.get("mod_files", []))
                if text_file:
                    info_text_badge = Gtk.Button()
                    button_content = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=2)
                    info_icon = Gtk.Image.new_from_icon_name("breaking-news-symbolic")
                    info_icon.set_pixel_size(22)
                    button_content.append(info_icon)
                    info_text_badge.add_css_class("help-about-symbolic")
                    info_text_badge.set_tooltip_text(_("This mod contains a text file, click to view."))
                    info_text_badge.set_child(button_content)
                    info_text_badge.set_cursor_from_name("pointer")
                    info_text_badge.connect("clicked", self.dashboard.load_text_file, Path(staging_path) / mod_metadata["folder_name"] / text_file)
                    info_text_badge.set_valign(Gtk.Align.CENTER)
                    info_text_badge.set_margin_end(row_element_margin)
                    row.add_suffix(info_text_badge)

                # Update available badge
                version_current = mod_metadata.get("version", "")
                version_new = mod_metadata.get("new_version", "")
                if version_current and version_new and (version_new != version_current) and version_new != mod_metadata.get("ignored_version"):
                    update_badge = Gtk.Button(margin_top=10, margin_bottom=10)
                    update_badge_icon = Gtk.Image.new_from_icon_name("upgrade-symbolic")
                    update_badge_icon.set_pixel_size(22)
                    update_badge.connect("clicked", lambda b, link=mod_link: webbrowser.open(link + "?tab=files"))
                    update_badge_icon.add_css_class("transparent-bg-accent-icon")
                    update_badge.set_child(update_badge_icon)
                    update_badge.set_cursor_from_name("pointer")
                    row.add_suffix(update_badge)

                # Timestamps
                if "install_timestamp" in mod_metadata or "enabled_timestamp" in mod_metadata:
                    timestamp_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2, valign=Gtk.Align.CENTER, margin_end=15)

                    # Enabled Timestamp
                    if "enabled_timestamp" in mod_metadata:
                        enabled_timestamp_label = timestamp_converter(mod_metadata["enabled_timestamp"])
                        enabled_tooltip = _("Enabled: {}").format(timestamp_converter(mod_metadata["enabled_timestamp"], "long"))

                        enabled_row = self.dashboard.create_timestamp_row(enabled_timestamp_label, enabled_tooltip, "enabled-symbolic")
                        timestamp_box.append(enabled_row)

                    # Installed Timestamp
                    if "install_timestamp" in mod_metadata:
                        installed_timestamp_label = timestamp_converter(mod_metadata["install_timestamp"])
                        installed_tooltip = _("Installed: {}").format(timestamp_converter(mod_metadata["install_timestamp"], "long"))

                        installed_row = self.dashboard.create_timestamp_row(installed_timestamp_label, installed_tooltip, "installed-symbolic")
                        timestamp_box.append(installed_row)
                    row.add_suffix(timestamp_box)

                # Trash
                u_stack = Gtk.Stack(transition_type=Gtk.StackTransitionType.CROSSFADE, hhomogeneous=False, interpolate_size=True)
                bin_btn = Gtk.Button(icon_name="mat-delete-symbolic", valign=Gtk.Align.CENTER, css_classes=["flat"])
                conf_del_btn = Gtk.Button(icon_name="mat-delete-forever-symbolic", valign=Gtk.Align.CENTER, css_classes=["destructive-action"])
                conf_del_btn.connect("clicked", self.dashboard.on_uninstall_item, mod)

                bin_btn.connect("clicked", lambda b, s=u_stack: [
                    s.set_visible_child_name("c"),
                    GLib.timeout_add_seconds(3, lambda: s.set_visible_child_name("b") or False)
                ])
                u_stack.add_named(bin_btn, "b")
                u_stack.add_named(conf_del_btn, "c")
                row.add_suffix(u_stack)

                self.mods_list_box.append(row)

                if mod == srow:
                    self.mods_list_box.select_row(row)

            self.sc.set_valign(valignment)

        threading.Thread(target=prepare_data, daemon=True).start()

    def find_text_file(self, mod_files):
        for file_path in mod_files:
            if file_path.endswith(".txt"):
                return file_path
        return None

    def filter_mods_func(self, row) -> bool:
        """Combined filter callback for search query AND enabled/disabled status."""
        if self.current_filter != "all":
            if self.current_filter == "enabled" and "enabled_timestamp" not in row.mod_data:
                return False
            if self.current_filter == "disabled" and "enabled_timestamp" in row.mod_data:
                return False

        search_text = self.mod_search_entry.get_text().strip().lower()
        if search_text:
            display_name = row.mod_data.get("display_name", row.mod_data.get("name", "")).lower()
            summary = row.mod_data.get("summary", "").lower()

            if search_text not in display_name and search_text not in summary:
                return False

        return True

    def on_filter_toggled(self, btn, f_name):
        """Callback for filter toggle buttons."""
        if btn.get_active():
            self.current_filter = f_name
            self.mods_list_box.invalidate_filter()

    def on_search_changed(self, entry):
        """Callback for search entry typing/clearing."""
        self.mods_list_box.invalidate_filter()

    def on_mod_toggled(self, switch, state: bool, mod_files: list, mod: str):

        switch.set_sensitive(False)
        self.dashboard.currently_toggling.add(mod)

        if state:
            self.deployment_update_btn.set_visible(False)
        else:
            self.deployment_update_btn.set_visible(True)

        def worker():
            deployment_output = toggle_mod_state(
                mod_name=mod,
                mod_files=mod_files,
                state=state,
                staging_dir=str(self.dashboard.staging_path),
                deployment_map=self.deployment_map
            )
            GLib.idle_add(on_toggle_done, deployment_output)

        def on_toggle_done(deployment_output):
            if deployment_output["success"]:
                self.deployment_map = deployment_output['deployment_map']
            # UI Fallback if toggle fail
            self.dashboard.currently_toggling.discard(mod)
            switch.set_sensitive(True)
            if state and not deployment_output['success']:
                switch.set_active(False)
                return False

            # UI Refresh
            self.dashboard.update_indicators()
            self.populate_list()

            return False

        threading.Thread(target=worker, daemon=True).start()

    def on_drag_prepare(self, source, x, y, mod_name):
        value = GObject.Value(GObject.TYPE_STRING, mod_name)
        return Gdk.ContentProvider.new_for_value(value)

    def on_row_drop(self, target, value, _x, _y, mod_name):
        if value == mod_name:
            return False

        current_mods = read_index(self.dashboard.staging_metadata_path)
        staging_metadata = load_staging_metadata(self.dashboard.staging_metadata_path)

        dest_dir = staging_metadata["mods"][mod_name]["deployment_path"]

        if mod_name in current_mods:
            target_index = current_mods.index(mod_name)
            new_staging_metadata = change_mod_index(self.dashboard.staging_metadata_path, value, target_index)

            # Redeploy the files that changed
            new_deployment_map = build_deployment_map(new_staging_metadata)
            if new_deployment_map != self.deployment_map:
                changes = check_for_deployment_map_change(new_deployment_map, self.deployment_map)
                apply_deployment_map_changes(self.dashboard.staging_path, dest_dir, changes, mod_name)
                self.deployment_map = new_deployment_map

            # Refresh UI
            self.populate_list()
            return True
        return False

    def check_for_updates(self, btn):
        staging_metadata = load_staging_metadata(self.dashboard.staging_metadata_path)
        if not staging_metadata:
            print(f"Staging metadata not found at: {self.dashboard.staging_metadata_path}. Aborting update process.")
            return

        btn.set_sensitive(False)

        def on_updates_checked(updated_metadata):
            write_yaml(updated_metadata, self.dashboard.staging_metadata_path)
            self.populate_list()
            btn.set_sensitive(True)

        self.check_for_mod_updates_async(staging_metadata, Path(self.dashboard.downloads_path), on_updates_checked)

    def export_instance(self) -> None:
        staging_path = self.dashboard.staging_path
        game_name = self.dashboard.game_name
        if game_name in self.dashboard.app.instances_progress:
            print("An export is already in progress")
            return

        self.dashboard.app.begin_import(game_name)

        def worker():
            try:
                status = bundle_current_mods(staging_path, game_name, self.dashboard.app.make_progress_cb(game_name))
            except Exception as e:
                status = False
                print(f"Unable to bundle the current instance: {e}")
            GLib.idle_add(on_export_done, status)

        def on_export_done(status: bool):
            if status:
                print(f"Exported instance for {game_name}")
            else:
                print(f"Error while exporting an instance for {game_name}")
            self.dashboard.app.end_import(game_name)

        threading.Thread(target=worker, daemon=True).start()

    def import_instance(self) -> None:
        if self.dashboard.game_name in self.dashboard.app.instances_progress:
            print("An import is already in progress")
            return

        dialog = Gtk.FileChooserDialog(title=_("Select an instance"), transient_for=self.get_root(), action=Gtk.FileChooserAction.OPEN)
        dialog.add_button("_Import", Gtk.ResponseType.ACCEPT)
        dialog.add_button("_Cancel", Gtk.ResponseType.CANCEL)

        def on_file_open_response(native, response):
            if response == Gtk.ResponseType.ACCEPT:
                self.choose_import_type(native.get_file().get_path())
            dialog.destroy()

        dialog.connect("response", on_file_open_response)
        dialog.show()

    def choose_import_type(self, file_path: str) -> None:
        dest = self.dashboard.staging_path

        def on_choice(choice: str):
            if choice == "cancel":
                return
            erase = (choice == "replace")

            def on_target(target):
                if target is None:
                    return
                run_import(file_path, dest, erase, target["path"])

            targets = self.dashboard.deployment_targets
            if len(targets) > 1:
                self.dashboard.downloads_tab.choose_deployment_path(on_target)
            else:
                on_target(targets[0])

        def run_import(file_path: str, dest, erase:bool, deployment_path: str) -> None:
            game_name = self.dashboard.game_name
            if game_name in self.dashboard.app.instances_progress:
                print("An import is already in progress")
                return

            self.dashboard.app.begin_import(game_name)

            def worker():
                try:
                    success = import_from_archive(file_path, dest, deployment_path=deployment_path, erase=erase, progress_cb=self.dashboard.app.make_progress_cb(game_name))
                except Exception as e:
                    print(f"Import failed: {e}")
                    success = False
                GLib.idle_add(on_import_done, success)

            threading.Thread(target=worker, daemon=True).start()

        def on_import_done(status: bool):
            self.dashboard.app.end_import(self.dashboard.game_name)
            if not status:
                print(f"Unable to import archive to {self.dashboard.game_name}")
                return
            print(f"Imported archive to {self.dashboard.game_name}")

            new_staging = load_staging_metadata(self.dashboard.staging_metadata_path)
            self.deployment_map = build_deployment_map(new_staging)
            self.populate_list()

        metadata = load_staging_metadata(self.dashboard.staging_metadata_path)
        if metadata.get("mods") or metadata.get("index"):
            choice_dialog = import_dialog.ImportChoiceDialog(
                parent=self.get_root(),
                archive_name=os.path.basename(file_path),
                on_choice=on_choice,
            )
            choice_dialog.present()
        else:
            on_choice("merge")

    def check_for_mod_updates_async(self, staging_metadata: dict, download_dir: Path, on_complete_callback: Optional[Callable]) -> None:
        def worker():
            print("Checking for updates in background...")
            nexus_id = self.dashboard.game_info.get("nexus_id")
            for mod_name, mod_metadata in staging_metadata.get("mods", {}).items():
                mod_id = mod_metadata.get("mod_id")
                local_version = str(mod_metadata.get("version", ""))
                if not mod_id:
                    print(f"No mod ID found for {mod_name}, skipping update check")
                    continue

                mod_platform = mod_metadata.get("platform", "Nexus")
                print(f"Checking for update for mod: {mod_name} on platform: {mod_platform}")

                if mod_platform == "Nexus":
                    if not nexus_id:
                        print("Nexus_id not found in staging metadata. Skipping update check.")
                        continue
                    new_metatadata = get_nexus_mod_info(self.dashboard.nexus_headers, nexus_id, mod_id, download_dir,
                                                        mod_metadata["folder_name"] if "folder_name" in mod_metadata else mod_metadata["name"])
                elif mod_platform == "GameBanana":
                    new_metatadata = get_gamebanana_mod_info(self.dashboard.headers, mod_id, download_dir,
                                                             mod_metadata["folder_name"] if "folder_name" in mod_metadata else mod_metadata["name"])
                else:
                    print("Unrecognised platform")
                    continue
                remote_version = str(new_metatadata.get("new_version", ""))

                if remote_version and remote_version != local_version:
                    print(f"New version available: {local_version} -> {remote_version}")
                if mod_platform == "Nexus":
                    staging_metadata["mods"][mod_name]["changelog"] = get_nexus_changelog(self.dashboard.nexus_headers,
                                                                                          nexus_id, mod_id, remote_version)

                # update mod_metadata with new metadata values
                staging_metadata["mods"][mod_name] |= new_metatadata

            GLib.idle_add(on_complete_callback, staging_metadata)

        threading.Thread(target=worker, daemon=True).start()

    def set_instance_busy(self, busy: bool) -> None:
        for widget in (self.import_btn, self.export_btn, self.update_btn, self.main_content):
            widget.set_sensitive(busy)
