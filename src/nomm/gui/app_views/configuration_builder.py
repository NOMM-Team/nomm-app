import gi
import gettext
import os
from nomm.platforms.steam import get_installed_steam_games, get_art
from nomm.core.user_config import CUSTOM_GAME_CONFIG_PATH
from nomm.core.tools import write_yaml
from nomm.core.wine_manager import COMMON_VERBS

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gtk, GLib, Gdk  # noqa: E402

_ = gettext.gettext


class PlatformChoiceDialog(Adw.MessageDialog):
    """Initial dialog asking if the game is installed and on which platform."""

    def __init__(self, parent_window, app, callback):
        super().__init__(transient_for=parent_window)
        self.callback = callback
        self.app = app
        self.stack = Gtk.Stack()
        self.stack.set_transition_type(Gtk.StackTransitionType.SLIDE_LEFT_RIGHT)
        self.set_extra_child(self.stack)
        self.stack.set_size_request(580, 785)
        self.show_builder_intro()

    def remove_stack_child(self, name):
        child = self.stack.get_child_by_name(name)
        if child:
            self.stack.remove(child)

    def show_builder_intro(self):
        self.remove_stack_child("app-builder-intro")
        status_page = Adw.StatusPage(
            title=_("NOMM Configuration Builder"),
            description=_("This utility allows you to add support to any game you want, easily. \n"
                          "This does not mean that NOMM is compatible with 100% of games, "
                          "NOMM simply has a suite of features that can help you mod as much as possible. "
                          "It is up to you to make sure that NOMM will be able to help mod the game you want to mod."),
            icon_name="nomm-logo"
        )
        status_page.add_css_class("setup-page")

        btn = Gtk.Button(label="Start configuring")
        btn.set_halign(Gtk.Align.CENTER)
        btn.set_margin_top(24)
        btn.add_css_class("suggested-action")
        btn.connect("clicked", self.show_customisation_starter)

        status_page.set_child(btn)
        self.stack.add_named(status_page, "app-builder-intro")
        self.stack.set_visible_child_name("app-builder-intro")
        GLib.timeout_add(100, lambda: status_page.add_css_class("visible"))

    def show_customisation_starter(self, button=None):
        self.remove_stack_child("app_builder_starter")

        status_page = Adw.StatusPage(
            title=_("How do you want to start building?"),
            description=_("Please choose how you would like to start building your configuration.\n"
                          "You can either start from scratch or with some fields pre-filled."),
            icon_name="add-configuration-symbolic"
        )

        content_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=24, halign=Gtk.Align.CENTER)
        content_box.set_margin_top(12)
        cards_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=16, halign=Gtk.Align.CENTER)

        selected_starter = {"name": None}

        # Group buttons together so selecting one unchecks the others (Radio functionality)
        group_button = None

        options = [
            {
                "name": "Steam",
                "icon": "steam-logo",
                "text": "Start building from a Steam game that is already installed on your system.\n"
                        "Some configuration fields will be pre-filled for your convenience."
            },
            {
                "name": "GOG",
                "icon": "gog-logo-symbolic",
                "text": "Starting from a GOG game is not implemented yet, but will be soon!\n"
                        "We apologise for the inconvenience."
            },
            {
                "name": "Epic",
                "icon": "epic-logo",
                "text": "Starting from an Epic game is not implemented yet, but will be soon!\n"
                        "We apologise for the inconvenience."
            },
            {
                "name": "Custom",
                "icon": "mat-edit-document-symbolic",
                "text": "Start building from scratch.\n"
                        "No fields will be pre-filled."
            }
        ]

        # Dynamic description label positioned above the action button
        desc_label = Gtk.Label(
            label="\n",
            wrap=True,
            justify=Gtk.Justification.CENTER,
            max_width_chars=50,
        )
        desc_label.add_css_class("dim-label")

        for starter in options:

            # Container for each emulator option card
            starter_card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8, halign=Gtk.Align.CENTER)
            starter_card.set_margin_start(12)
            starter_card.set_margin_end(12)
            starter_card.set_margin_top(12)
            starter_card.set_margin_bottom(12)

            starter_logo = Gtk.Image.new_from_icon_name(starter["icon"])
            starter_logo.set_pixel_size(100)
            starter_label = Gtk.Label(label=starter["name"], css_classes=["title-4"])

            starter_card.append(starter_logo)
            starter_card.append(starter_label)

            # Toggle Button wrapper to make the card clickable
            btn = Gtk.ToggleButton()
            btn.set_child(starter_card)
            btn.add_css_class("card")  # Gives it a nice Libadwaita rounded card border

            # Radio-button behavior setup
            if group_button is None:
                group_button = btn
            else:
                btn.set_group(group_button)

            # Update selection state when clicked
            def on_toggled(button, name=starter["name"], text=starter["text"], icon=starter["icon"]):
                if button.get_active():
                    selected_starter["name"] = name
                    selected_starter["icon"] = icon
                    desc_label.set_text(text)

                if name in ["GOG", "Epic"]:
                    cont_btn.set_sensitive(False)
                else:
                    cont_btn.set_sensitive(True)

            btn.connect("toggled", on_toggled)
            cards_box.append(btn)

        content_box.append(cards_box)

        cont_btn = Gtk.Button(label=_("Continue"), halign=Gtk.Align.CENTER, width_request=160)
        cont_btn.add_css_class("suggested-action")
        cont_btn.set_sensitive(False)

        def on_continue_clicked(btn):
            if selected_starter["name"] == "Custom":
                self.close()
                self.callback({})
            else:
                self.starter_game_picker(selected_starter)

        cont_btn.connect("clicked", on_continue_clicked)
        content_box.append(desc_label)
        content_box.append(cont_btn)

        status_page.set_child(content_box)

        self.stack.add_named(status_page, "app_builder_starter")
        self.stack.set_visible_child_name("app_builder_starter")

    def starter_game_picker(self, platform: dict):
        self.remove_stack_child("starter_game_picker")

        existing_game_names = []
        for match in self.app.matches:
            existing_game_names.append(match["name"])

        if platform["name"] == "Steam":
            installed_games = get_installed_steam_games(self.app.game_libraries)

        status_page = Adw.StatusPage(
            title=_("Select your game"),
            description=_("Please select the game you want to build a configuration for"),
            icon_name=platform["icon"]
        )
        content_box = Gtk.Box(
            orientation=Gtk.Orientation.VERTICAL,
            spacing=24,
            halign=Gtk.Align.CENTER,
        )
        content_box.set_margin_top(12)

        bg_picture = Gtk.Picture()
        bg_picture.set_content_fit(Gtk.ContentFit.COVER)
        bg_picture.set_opacity(0.3)
        bg_picture.set_hexpand(False)
        bg_picture.set_vexpand(False)
        bg_picture.set_size_request(-1, 250)
        bg_picture.set_halign(Gtk.Align.FILL)
        bg_picture.set_valign(Gtk.Align.CENTER)

        game_names = [game['name'] for game in installed_games]
        string_list = Gtk.StringList.new(game_names)

        hide_configured_check = Gtk.CheckButton(
            label=_("Hide already configured games"),
            active=True
        )
        hide_configured_check.set_cursor_from_name("pointer")
        content_box.append(hide_configured_check)

        def filter_func(item):
            if not hide_configured_check.get_active():
                return True
            return item.get_string() not in existing_game_names
        custom_filter = Gtk.CustomFilter.new(filter_func)
        filter_model = Gtk.FilterListModel.new(string_list, custom_filter)

        expression = Gtk.PropertyExpression.new(
            Gtk.StringObject, None, "string"
        )
        dropdown = Gtk.DropDown.new(filter_model, expression)
        dropdown.set_enable_search(True)
        dropdown.set_expression(expression)
        dropdown.set_search_match_mode(Gtk.StringFilterMatchMode.SUBSTRING)

        content_box.append(dropdown)

        cont_btn = Gtk.Button(
            label=_("Continue"), halign=Gtk.Align.CENTER, width_request=160
        )
        cont_btn.add_css_class("suggested-action")

        def on_hide_toggled(check_btn):
            custom_filter.changed(Gtk.FilterChange.DIFFERENT)

        hide_configured_check.connect("toggled", on_hide_toggled)

        def on_game_selection_changed(dropdown, param):
            selected_item = dropdown.get_selected_item()
            if selected_item:
                selected_name = selected_item.get_string()
                selected_game = next(
                    (g for g in installed_games if g["name"] == selected_name), None
                )
                if selected_game:
                    app_id = selected_game.get("appid")
                    art = get_art(self.app.steam_base, app_id)
                    if art and "poster" in art:
                        bg_picture.set_filename(art["poster"])
                        return
            bg_picture.set_filename(None)

        dropdown.connect("notify::selected", on_game_selection_changed)
        if installed_games:
            on_game_selection_changed(dropdown, None)

        def on_continue_clicked(btn):
            selected_item = dropdown.get_selected_item()
            if selected_item:
                selected_name = selected_item.get_string()
                selected_game = next(
                    (g for g in installed_games if g["name"] == selected_name), None
                )
                if selected_game:
                    prefilled_data = {
                        "name": selected_game.get("name", ""),
                        "steam_id": str(selected_game.get("appid", "")),
                        "steam_folder_name": selected_game.get("installdir", "")
                    }
                    self.close()
                    if self.callback:
                        self.callback(prefilled_data)

        cont_btn.connect("clicked", on_continue_clicked)
        content_box.append(cont_btn)

        status_page.set_child(content_box)

        overlay = Gtk.Overlay()
        overlay.set_child(bg_picture)
        overlay.add_overlay(status_page)

        self.stack.add_named(overlay, "starter_game_picker")
        self.stack.set_visible_child_name("starter_game_picker")


class ConfigurationBuilderWindow(Adw.Window):
    """Main configuration builder window featuring custom toggle button tabs."""

    def __init__(self, parent_window, app, initial_data: dict | None = None):
        super().__init__(transient_for=parent_window, modal=True)
        self.set_title(_("Configuration Builder"))
        self.set_default_size(700, 600)
        self.app = app

        # Main layout container
        main_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        self.set_content(main_box)

        self.stack = Adw.ViewStack()
        self.stack.set_vexpand(True)

        header = Adw.HeaderBar()
        switcher = Adw.ViewSwitcher()
        switcher.set_stack(self.stack)
        switcher.set_policy(Adw.ViewSwitcherPolicy.WIDE)
        header.set_title_widget(switcher)
        main_box.append(header)

        self.game_info_view = self._build_game_info_tab(initial_data or {})
        self.connections_info_view = self._build_connections_tab(initial_data or {})
        self.modding_info_view = self._build_modding_paths_tab()
        self.utilities_view = self._build_utilities_tab()

        self.game_info_page = self.stack.add_titled(self.game_info_view, "game_info", _("Game Info"))
        self.game_info_page.set_icon_name("mat-game-controller-symbolic")

        self.connections_info_page = self.stack.add_titled(self.connections_info_view, "game_info", _("Connections"))
        self.connections_info_page.set_icon_name("mat-puzzle-symbolic")

        self.modding_info_page = self.stack.add_titled(self.modding_info_view, "modding_info", _("Modding Paths"))
        self.modding_info_page.set_icon_name("mat-folder-managed-symbolic")

        self.utilities_page = self.stack.add_titled(self.utilities_view, "utilities", _("Utilities"))
        self.utilities_page.set_icon_name("mat-wrench-symbolic")

        def _on_visible_child_changed(stack, pspec):
            if self.linked_manager_row.get_active() and stack.get_visible_child_name() in ("modding_info", "utilities"):
                stack.set_visible_child_name("game_info")

        self.stack.connect("notify::visible-child", _on_visible_child_changed)

        def _set_widget_tree_sensitive(widget, sensitive):
            if isinstance(widget, Gtk.Button):
                widget.set_sensitive(sensitive)
            child = widget.get_first_child()
            while child is not None:
                _set_widget_tree_sensitive(child, sensitive)
                child = child.get_next_sibling()

        def _on_linked_manager_toggled(row, pspec):
            active = row.get_active()
            self.manager_link_row.set_visible(active)
            self.manager_name_row.set_visible(active)
            self.modding_info_view.set_sensitive(not active)
            self.utilities_view.set_sensitive(not active)
            self.nexus_id_row.set_visible(not active)
            self.color_row.set_visible(not active)
            self.wiki_link_row.set_visible(not active)

            switcher_child = switcher.get_first_child()
            while switcher_child is not None:
                _set_widget_tree_sensitive(switcher_child, not active)
                switcher_child = switcher_child.get_next_sibling()
            _set_widget_tree_sensitive(switcher.get_first_child(), True)

            if active and self.stack.get_visible_child_name() in ("modding_info", "utilities"):
                self.stack.set_visible_child_name("game_info")

        self.linked_manager_row.connect("notify::active", _on_linked_manager_toggled)

        main_box.append(self.stack)

        def _on_tab_toggled(btn, stack_name):
            if btn.get_active():
                self.stack.set_visible_child_name(stack_name)

        action_bar = Gtk.ActionBar()
        self.continue_btn = Gtk.Button(label=_("Save"))
        self.continue_btn.add_css_class("suggested-action")
        self.continue_btn.connect("clicked", self._on_save_clicked)
        action_bar.pack_end(self.continue_btn)
        main_box.append(action_bar)

    def _build_game_info_tab(self, initial_data: dict) -> Gtk.Widget:
        """Builds the Game Information form tab view."""
        page_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=16)
        page_box.set_margin_top(16)
        page_box.set_margin_bottom(16)
        page_box.set_margin_start(16)
        page_box.set_margin_end(16)

        preferences_group = Adw.PreferencesGroup(
            title=_("General Game Information"),
            description=_("Provide details on the target game.\n"
                          "Technically the only required field is the name, but please try and fill as many fields as you can."),
        )

        self.name_row = Adw.EntryRow(title=_("Game Title *"))
        self.name_row.set_text(str(initial_data.get("name", "")))
        self.name_row.set_tooltip_text(_("The full name of the game, as it shows up on game stores. Do NOT remove any numbers, spaces or symbols."))
        preferences_group.add(self.name_row)

        self.steam_folder_row = Adw.EntryRow(title=_("Game Folder Name"))
        self.steam_folder_row.set_text(str(initial_data.get("steam_folder_name", "")))
        self.steam_folder_row.set_tooltip_text(_("The game's install folder's name (for ex. in the steamapps/common folder)"))
        preferences_group.add(self.steam_folder_row)

        self.color_row = Adw.ActionRow(title=_("Accent Color"))
        self.color_dialog = Gtk.ColorDialog()
        self.color_button = Gtk.ColorDialogButton(dialog=self.color_dialog)
        self.color_button.set_margin_top(7)
        self.color_button.set_margin_bottom(7)
        self.color_row.set_tooltip_text(_("A colour that represents the game's art. This is used when the 'Per Game Accent Colour' option is enabled."
                                          " The accent colour of NOMM will switch to this colour when the game is being modded."))

        initial_color = "#3584e4"
        rgba = Gdk.RGBA()
        if not rgba.parse(initial_color):
            rgba.parse("#3584e4")
        self.color_button.set_rgba(rgba)

        self.color_row.add_suffix(self.color_button)
        preferences_group.add(self.color_row)

        self.wiki_link_row = Adw.EntryRow(title=_("Wiki URL"))
        self.wiki_link_row.set_text(str(initial_data.get("wiki_link", "")))
        self.wiki_link_row.set_tooltip_text(_("If you plan to create a wiki page on the NOMM wiki to help users mod this game, "
                                              "you can add the link to it here."))
        preferences_group.add(self.wiki_link_row)

        is_linked = False
        self.linked_manager_row = Adw.SwitchRow(title=_("Link to another mod manager"))
        self.linked_manager_row.set_active(is_linked)
        self.linked_manager_row.set_tooltip_text(_("Some games require very specific actions that are not supported by NOMM. In those cases, "
                                                   "NOMM allows linking to external, third party mod managers, assuming they are qualitative.\n"
                                                   "This NEEDS to be justified in any submission to the configuration repo."))
        preferences_group.add(self.linked_manager_row)

        self.manager_name_row = Adw.EntryRow(title=_("External Mod Manager Name"))
        self.manager_name_row.set_tooltip_text(_("The name of the external mod manager application. Include any necessary symbols, spaces & digits."))
        self.manager_name_row.set_visible(is_linked)
        self.manager_name_row.set_margin_start(24)
        preferences_group.add(self.manager_name_row)

        self.manager_link_row = Adw.EntryRow(title=_("External Mod Manager Link"))
        self.manager_link_row.set_tooltip_text(_("The link to the external mod manager application. Can be a web page url, "
                                                 "but an appstream:// web protocol is preferred."))
        self.manager_link_row.set_visible(is_linked)
        self.manager_link_row.set_margin_start(24)
        preferences_group.add(self.manager_link_row)

        page_box.append(preferences_group)
        scrolled = Gtk.ScrolledWindow()
        scrolled.set_child(page_box)
        scrolled.set_vexpand(True)
        return scrolled

    def _build_connections_tab(self, initial_data: dict) -> Gtk.Widget:
        """Builds the Connections form tab view."""
        page_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=16)
        page_box.set_margin_top(16)
        page_box.set_margin_bottom(16)
        page_box.set_margin_start(16)
        page_box.set_margin_end(16)

        store_group = Adw.PreferencesGroup(
            title=_("Game Store Information"),
            description=_("Provide IDs of the game for stores that sell the game"))

        self.steam_id_row = Adw.EntryRow(title=_("Steam App ID"))
        self.steam_id_row.set_text(str(initial_data.get("steam_id", "")))
        self.steam_id_row.set_tooltip_text(_("The standard, numerical, Steam app ID. Can be looked up on SteamDB or on the game's store page URL."))

        def _on_steam_id_changed(entry):
            text = entry.get_text()
            filtered = "".join(c for c in text if c.isdigit())
            if text != filtered:
                entry.set_text(filtered)

        self.steam_id_row.connect("changed", _on_steam_id_changed)
        store_group.add(self.steam_id_row)

        self.gog_id_row = Adw.EntryRow(title=_("GOG Game ID"))
        self.gog_id_row.set_text(str(initial_data.get("gog_id", "")))
        self.gog_id_row.set_tooltip_text(_("The GOG ID of the game, if the game is sold on GOG"))
        store_group.add(self.gog_id_row)

        mod_platform_group = Adw.PreferencesGroup(
            title=_("Mod Platform Integrations"),
            description=_("Provide IDs of the game for platforms that host mods for the game")
        )
        self.nexus_id_row = Adw.EntryRow(title=_("Nexus ID"))
        self.nexus_id_row.set_tooltip_text(_("The Nexus ID of the game, if the game has a page on the Nexus Mods platform.\n"
                                             "Generally this is a simplified version of the game's name."))
        mod_platform_group.add(self.nexus_id_row)

        self.gamebanana_id_row = Adw.EntryRow(title=_("GameBanana ID"))
        self.gamebanana_id_row.set_tooltip_text(_("The numerical GameBanana ID of the game, if the game has a page on the GameBanana platform"))
        mod_platform_group.add(self.gamebanana_id_row)

        page_box.append(store_group)
        page_box.append(mod_platform_group)
        scrolled = Gtk.ScrolledWindow()
        scrolled.set_child(page_box)
        scrolled.set_vexpand(True)
        return scrolled

    def _build_modding_paths_tab(self) -> Gtk.Widget:
        """Builds the Modding Paths configuration tab."""
        self.modding_groups_container = Gtk.Box(
            orientation=Gtk.Orientation.VERTICAL, spacing=16
        )

        scrolled = Gtk.ScrolledWindow()
        scrolled.set_vexpand(True)

        main_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=16)
        main_box.set_margin_top(16)
        main_box.set_margin_bottom(16)
        main_box.set_margin_start(16)
        main_box.set_margin_end(16)

        header_group = Adw.PreferencesGroup(
            title=_("Modding Paths Configuration"),
            description=_("Define the locations where mods will be deployed to.\n"
                          "There has to be at least one path group, but you can add more if you want."),
        )
        main_box.append(header_group)

        main_box.append(self.modding_groups_container)

        add_btn = Gtk.Button(label=_("Add Modding Path"))
        add_btn.add_css_class("pill")
        add_btn.set_halign(Gtk.Align.CENTER)
        add_btn.set_cursor_from_name("pointer")
        add_btn.connect("clicked", lambda _: self._add_modding_path_group())
        main_box.append(add_btn)

        scrolled.set_child(main_box)

        default_data = {
            "name": "Default path",
            "description": "The default path where mods will be extracted to",
            "base": "{game_path}",
            "path": "/",
        }
        self._add_modding_path_group(default_data, is_first=True)

        return scrolled

    def _add_modding_path_group(
        self, data: dict | None = None, is_first: bool = False
    ) -> None:
        """Creates and appends a triplet path configuration row group."""
        data = data or {"name": "", "description": "", "base": "{game_path}", "path": ""}

        group = Adw.PreferencesGroup()

        # Name Row
        name_row = Adw.EntryRow(title=_("Path Identifier *"))
        name_row.set_text(data.get("name", ""))
        name_row.set_tooltip_text(_("When multiple paths are defined, this will be the name of the path that will be shown to users in the UI"))
        group.add(name_row)

        # Description Row
        desc_row = Adw.EntryRow(title=_("Description *"))
        desc_row.set_text(data.get("description", ""))
        desc_row.set_tooltip_text(_("When multiple paths are defined, this will be the description visible to help users "
                                    "understand which path they should select for the mod they are installing"))
        group.add(desc_row)

        # Combined Path Row (Dropdown prefix + Entry path)
        path_row = Adw.ActionRow(title=_("Path *"))
        path_row.set_tooltip_text(_("The deployment path has to start at the root of:\n"
                                    "- The installed game files (most often it's this one),\n"
                                    "- The user data (ex. Steam compatdata folder),\n"
                                    "- The utility installation path (for utilities that don't get deployed to game files)\n"
                                    "Pick one of these options and then set the rest of the path."))

        base_combo = Gtk.DropDown.new_from_strings(
            [_("Game Installation Path"), _("User Data Path"), _("Utility Staging Path")]
        )
        base_combo.set_valign(Gtk.Align.CENTER)
        base_combo.set_selected(0)

        path_entry = Gtk.Entry(placeholder_text="/")
        path_entry.set_hexpand(True)
        path_entry.set_valign(Gtk.Align.CENTER)
        path_entry.set_text(data.get("path", ""))

        path_row.add_suffix(base_combo)
        path_row.add_suffix(path_entry)
        group.add(path_row)

        extract_row = Adw.SwitchRow(title=_("Extract game archives"))
        extract_row.set_active(True)
        extract_row.set_tooltip_text(_("Whether mod archives will be extracted, or left as archives"))
        group.add(extract_row)

        if not is_first:  # Only add the delete button if it's NOT the first group
            delete_btn = Gtk.Button(
                icon_name="mat-delete-symbolic",
                css_classes=["flat", "destructive-action"],
            )
            delete_btn.set_tooltip_text(_("Remove Path"))
            delete_btn.set_cursor_from_name("pointer")

            def _on_delete(_):
                self.modding_groups_container.remove(group)

            delete_btn.connect("clicked", _on_delete)
            group.set_header_suffix(delete_btn)

        group.widgets = {
            "name_row": name_row,
            "desc_row": desc_row,
            "base_combo": base_combo,
            "path_entry": path_entry,
            "extract": extract_row
        }

        self.modding_groups_container.append(group)

    def _update_modding_delete_buttons(self) -> None:
        """Ensures at least 1 path group remains by toggling delete button sensitivity."""
        children = []
        child = self.modding_groups_container.get_first_child()
        while child:
            children.append(child)
            child = child.get_next_sibling()

        can_delete = len(children) > 1
        for grp in children:
            if hasattr(grp, "widgets"):
                grp.widgets["delete_btn"].set_sensitive(can_delete)

    def _build_utilities_tab(self) -> Gtk.Widget:
        """Builds the Utilities form tab view."""
        self.utility_groups_container = Gtk.Box(
            orientation=Gtk.Orientation.VERTICAL, spacing=16
        )

        scrolled = Gtk.ScrolledWindow()
        scrolled.set_vexpand(True)

        main_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=16)
        main_box.set_margin_top(16)
        main_box.set_margin_bottom(16)
        main_box.set_margin_start(16)
        main_box.set_margin_end(16)

        header_group = Adw.PreferencesGroup(
            title=_("Utilities Configuration"),
            description=_("Define potential utilities that could be useful to have installed for this game.\n"
                          "These can be mod frameworks or tools that will be helpful for users."),
        )
        main_box.append(header_group)

        main_box.append(self.utility_groups_container)

        add_btn = Gtk.Button(label=_("Add Utility"))
        add_btn.add_css_class("pill")
        add_btn.set_halign(Gtk.Align.CENTER)
        add_btn.set_cursor_from_name("pointer")
        add_btn.connect("clicked", lambda _: self._add_utility_group())
        main_box.append(add_btn)

        scrolled.set_child(main_box)
        return scrolled

    def _add_utility_group(self) -> None:
        """Creates and appends a single utility group to the container."""

        utility_group = Adw.PreferencesGroup()

        name_row = Adw.EntryRow(title=_("Name *"))
        name_row.set_tooltip_text(_("The name of the utility"))
        utility_group.add(name_row)

        version_row = Adw.EntryRow(title=_("Version *"))
        version_row.set_tooltip_text(_("The version of the utility that you will be linking to"))
        utility_group.add(version_row)

        creator_row = Adw.EntryRow(title=_("Creator *"))
        creator_row.set_tooltip_text(_("The name of the creator of the utility"))
        utility_group.add(creator_row)

        creator_link_row = Adw.EntryRow(title=_("Creator Link (URL) *"))
        creator_link_row.set_tooltip_text(_("A link to the creator's page (Github, social media, Patreon, Nexus...) "
                                            "ideally ask the creator which one should be used."))
        utility_group.add(creator_link_row)

        creator_donation_link_row = Adw.EntryRow(title=_("Creator Donation Link (URL)"))
        creator_donation_link_row.set_tooltip_text(_("A link to the creator's donation page"))
        utility_group.add(creator_donation_link_row)

        self.source_types = ["direct", "flatpak", "github", "nexus"]

        source_type_list = Gtk.StringList.new([
            _("Direct Download"),
            _("Flatpak (Appstream)"),
            _("GitHub Release"),
            _("Nexus Mods")
        ])

        source_type_row = Adw.ComboRow(
            title=_("Source Type"),
            model=source_type_list
        )
        source_type_row.set_tooltip_text("Select the type of download. In most cases this will be direct download.\n"
                                         "If you need to get the absolute latest Github release, and the name of the executable keeps changing, "
                                         "select Github.\nIf the tool is published as a Flatpak, you may opt to set the download as a Flatpak "
                                         "instead.\nNexus mods links should ONLY be used in case the mod Author "
                                         "refuses to provide a direct download link to their tool outside of Nexus.")

        initial_type = "direct"
        if initial_type in self.source_types:
            source_type_row.set_selected(self.source_types.index(initial_type))

        utility_group.add(source_type_row)

        source_row = Adw.EntryRow(title=_("Source (URL) *"))
        source_row.set_margin_start(24)
        utility_group.add(source_row)

        regex_row = Adw.EntryRow(title=_("Github Asset Name Regex *"))
        regex_row.set_tooltip_text(_("A regex pattern matching the release asset filename to download (e.g. .*\\.zip)"))
        regex_row.set_margin_start(24)
        utility_group.add(regex_row)

        nexus_file_start_row = Adw.EntryRow(title=_("Start of file name*"))
        nexus_file_start_row.set_tooltip_text(_("The start of the name of the file downloaded from Nexus.\n"
                                              "Do not include the random string that comes after the name."))
        nexus_file_start_row.set_margin_start(24)
        utility_group.add(nexus_file_start_row)

        deploy_row = Adw.SwitchRow(title=_("Deploy to game files"))
        deploy_row.set_active(True)
        deploy_row.set_tooltip_text(_("Whether the utility files should be deployed to the game files or not."))
        utility_group.add(deploy_row)

        utility_path_row = Adw.EntryRow(title=_("Utility Path *"))
        utility_path_row.set_tooltip_text(_("The path where the utility needs to be deployed to"))
        utility_path_row.set_margin_start(24)
        utility_group.add(utility_path_row)

        deploy_row.bind_property(
            "active",
            utility_path_row,
            "visible"
        )

        executable_type_row = Adw.ComboRow(title=_("Executable Type"))
        utility_group.add(executable_type_row)

        executable_path_row = Adw.EntryRow(title=_("Utility executable path *"))
        executable_path_row.set_tooltip_text(_("The path to the executable in the utility contents"))
        executable_path_row.set_margin_start(24)
        utility_group.add(executable_path_row)

        wine_verbs_row = WineVerbsSelector()
        wine_verbs_row.set_tooltip_text(_("Select the required depencies (wine verbs) for the utility to launch."))
        wine_verbs_row.set_margin_start(24)
        utility_group.add(wine_verbs_row)

        launch_opts_row = Adw.EntryRow(title=_("Launch Options (Optional)"))
        launch_opts_row.set_tooltip_text(_("Some utilities require the user to add launch options to the game. "
                                           "This can be handled automatically by NOMM if you add the options here."))
        utility_group.add(launch_opts_row)

        enable_cmd_row = Adw.EntryRow(title=_("Enable Command (Optional)"))
        enable_cmd_row.set_tooltip_text(_("Some utilities require commands to be run in the shell after installation, add these here. "
                                          "This is a dangerous option so any submitted configuration that uses this will be reviewed closely."))
        utility_group.add(enable_cmd_row)

        filtering_row = Adw.ActionRow(title=_("Content Filtering"))
        filtering_row.set_tooltip_text(_("Use this option to filter the contents of the utility archive.\n"
                                         "If set in blacklist mode, NOMM will remove the specified files from the utility.\n"
                                         "If set in whitelist mode, NOMM will remove all the OTHER files but the ones specified.\n"
                                         "You can use ',' or ';' to split multiple file names."))

        filter_type = Gtk.DropDown.new_from_strings(
            [_("No filtering"), _("Whitelist files"), _("Blacklist files")]
        )
        filter_type.set_valign(Gtk.Align.CENTER)

        filter_type.set_selected(0)

        filename_filter = Gtk.Entry()
        filename_filter.set_hexpand(True)
        filename_filter.set_valign(Gtk.Align.CENTER)

        filename_filter.set_visible(False)

        def on_filter_type_changed(dropdown, _pspec):
            selected = dropdown.get_selected()
            is_active = selected != 0
            filename_filter.set_visible(is_active)
            if not is_active:
                filename_filter.set_text("")  # Clear text when disabling filter

        filter_type.connect("notify::selected", on_filter_type_changed)

        filtering_row.add_suffix(filter_type)
        filtering_row.add_suffix(filename_filter)
        utility_group.add(filtering_row)

        install_lock_row = Adw.EntryRow(title=_("Installation Lock Group (Optional)"))
        install_lock_row.set_tooltip_text(_("This is used to designate this utility as being incompatible with other utilities in a group. "
                                            "Set this field to any value, and if other utilities have the same value, NOMM will "
                                            "stop the user from installing other utilities alongside this one. Leave empty to disable the feature."))
        utility_group.add(install_lock_row)

        final_instructions_row = Adw.EntryRow(title=_("Final instructions"))
        final_instructions_row.set_tooltip_text(_("This message will be shown to the user when they have installed the utility.\n"
                                                  "You may for example use this to add some special instructions for the user to follow.\n"
                                                  "You may use markup (such as <b></b> or <i></i>) in this field"))
        utility_group.add(final_instructions_row)

        def update_executable_type_options():
            selected_source = self.source_types[source_type_row.get_selected()]

            if selected_source == "flatpak":
                utility_group.executable_types = ["flatpak", "browser"]
                model_strings = [_("Flatpak"), _("Browser Protocol")]
            else:
                utility_group.executable_types = ["non-exec", "linux", "windows", "browser"]
                model_strings = [
                    _("Non-Executable"),
                    _("Linux Executable"),
                    _("Windows Executable"),
                    _("Browser Protocol")
                ]

            executable_type_row.set_model(Gtk.StringList.new(model_strings))
            executable_type_row.set_selected(0)

        def update_source_row_format(*_args):
            selected_index = source_type_row.get_selected()
            selected_type = self.source_types[selected_index]

            regex_row.set_visible(selected_type == "github")
            nexus_file_start_row.set_visible(selected_type == "nexus")

            is_flatpak = selected_type == "flatpak"
            filtering_row.set_visible(not is_flatpak)
            enable_cmd_row.set_visible(not is_flatpak)
            install_lock_row.set_visible(not is_flatpak)
            deploy_row.set_visible(not is_flatpak)
            utility_path_row.set_visible(not is_flatpak)
            final_instructions_row.set_visible(not is_flatpak)

            if is_flatpak:
                filter_type.set_selected(0)
                filename_filter.set_text("")
                enable_cmd_row.set_text("")
                install_lock_row.set_text("")

            if selected_type == "flatpak":
                source_row.set_title(_("Appstream Package ID *"))
                source_row.set_tooltip_text(_("Please enter the full package ID of the app e.g. moe.nomm.Nomm or com.valvesoftware.Steam"))

            elif selected_type == "github":
                source_row.set_title(_("GitHub Repo URL *"))
                source_row.set_tooltip_text(_("Please fill in the full URL of the Github repo that "
                                              "NOMM should pull the latest version from"))

            elif selected_type == "nexus":
                source_row.set_title(_("Nexus mod link"))
                source_row.set_tooltip_text(_("The link to the mod page of the utility. Do NOT provide a Nexus download link."))

            else:  # Direct Download
                source_row.set_title(_("Source (URL) *"))
                source_row.set_tooltip_text(_("The link from where NOMM will download the utility. "
                                              "This NEEDS to be an actual direct download link"))

            update_executable_type_options()

        def update_executable_path_row_format(*_args):
            selected_index = executable_type_row.get_selected()
            if selected_index >= len(utility_group.executable_types):
                return
            selected_type = utility_group.executable_types[selected_index]

            executable_path_row.set_visible(selected_type in ["linux", "windows", "browser"])
            wine_verbs_row.set_visible(selected_type == "windows")

            if selected_type == "linux":
                executable_path_row.set_title(_("Linux script path *"))
                executable_path_row.set_tooltip_text(_("Enter the path to the linux shell script, relative to the root of the utility archive"))

            elif selected_type == "windows":
                executable_path_row.set_title(_("Windows executable path *"))
                executable_path_row.set_tooltip_text(_("Enter the path to the windows executable, relative to the root of the utility archive"))

            elif selected_type == "browser":
                executable_path_row.set_title(_("Web protocol link *"))
                executable_path_row.set_tooltip_text(_("Enter the web protocol url that will be launched when the play button is clicked"))

            else:  # Not an executable or Flatpak
                executable_path_row.set_visible(False)

        source_type_row.connect("notify::selected", update_source_row_format)
        executable_type_row.connect("notify::selected", update_executable_path_row_format)

        update_source_row_format()
        update_executable_path_row_format()

        delete_btn = Gtk.Button(
            icon_name="mat-delete-symbolic",
            css_classes=["flat", "destructive-action"],
        )
        delete_btn.set_tooltip_text(_("Remove Utility"))
        delete_btn.set_cursor_from_name("pointer")
        delete_btn.connect("clicked", lambda _: self.utility_groups_container.remove(utility_group))
        utility_group.set_header_suffix(delete_btn)

        utility_group.widgets = {
            "name": name_row,
            "version": version_row,
            "creator": creator_row,
            "creator_link": creator_link_row,
            "creator_donation_link": creator_donation_link_row,
            "source_type": source_type_row,
            "source_url": source_row,
            "nexus_file_name_start": nexus_file_start_row,
            "github_asset_regex": regex_row,
            "deploy_to_game_files": deploy_row,
            "deployment_path": utility_path_row,
            "executable_type": executable_type_row,
            "executable_path": executable_path_row,
            "wine_verbs": wine_verbs_row,
            "launch_options": launch_opts_row,
            "enable_command": enable_cmd_row,
            "filter_type": filter_type,
            "filename_filter": filename_filter,
            "installation_lock_group": install_lock_row,
            "final_instructions": final_instructions_row
        }

        self.utility_groups_container.append(utility_group)

    def _on_save_clicked(self, button):
        has_error = False

        name_val = self.name_row.get_text().strip()
        if not name_val:  # game name is compulsory
            self.name_row.add_css_class("error")
            has_error = True
        else:
            self.name_row.remove_css_class("error")

        # Modding paths
        modding_paths = []
        child = self.modding_groups_container.get_first_child()

        while child:
            if hasattr(child, "widgets"):
                w = child.widgets
                name = w["name_row"].get_text().strip()
                desc = w["desc_row"].get_text().strip()
                path_segment = w["path_entry"].get_text().strip()
                extract = w["extract"].get_active()

                for widget, val in [
                    (w["name_row"], name),
                    (w["desc_row"], desc),
                ]:
                    if not val:
                        widget.add_css_class("error")
                        has_error = True
                    else:
                        widget.remove_css_class("error")

                if not path_segment:
                    w["path_entry"].add_css_class("error")
                    has_error = True
                else:
                    w["path_entry"].remove_css_class("error")

                if w["base_combo"].get_selected() == 0:
                    base_prefix = "{game_path}"
                elif w["base_combo"].get_selected() == 1:
                    base_prefix = "{user_data_path}"
                else:
                    base_prefix = "{utility_path}"

                # Format slashes cleanly
                if not path_segment.startswith("/"):
                    path_segment = f"/{path_segment}"

                full_path = f"{base_prefix}{path_segment}"

                modding_paths.append(
                    {"name": name, "description": desc, "path": full_path, "extract_mod_archives": extract}
                )

            child = child.get_next_sibling()

        # Utility groups
        utility_groups = []
        invalid_utility_tab = False
        util_child = self.utility_groups_container.get_first_child()

        while util_child:
            if hasattr(util_child, "widgets"):
                form_entries = util_child.widgets

                form_entries = util_child.widgets

                executable_types = getattr(
                    util_child,
                    "executable_types",
                    ["non-exec", "linux", "windows", "browser"],
                )

                source_type_idx = form_entries["source_type"].get_selected()
                source_type = self.source_types[source_type_idx]

                # Validation
                required_widgets = [
                    form_entries["name"],
                    form_entries["version"],
                    form_entries["creator"],
                    form_entries["creator_link"],
                    form_entries["source_url"],
                ]

                utility_group = {
                    "name": form_entries["name"].get_text().strip(),
                    "version": form_entries["version"].get_text().strip(),
                    "creator": form_entries["creator"].get_text().strip(),
                    "creator_link": form_entries["creator_link"].get_text().strip(),
                    "creator_donation_link": form_entries["creator_donation_link"].get_text().strip(),
                    "source_type": source_type,
                    "source_url": form_entries["source_url"].get_text().strip(),
                }

                # Source-type-specific fields
                if source_type == "github":
                    utility_group["github_asset_regex"] = form_entries["github_asset_regex"].get_text().strip()
                    required_widgets.append(form_entries["github_asset_regex"])
                elif source_type == "nexus":
                    utility_group["nexus_file_name_start"] = form_entries["nexus_file_name_start"].get_text().strip()
                    required_widgets.append(form_entries["nexus_file_name_start"])

                # Deployment settings
                if source_type != "flatpak":
                    deploy_active = form_entries["deploy_to_game_files"].get_active()
                    utility_group["deploy_to_game_files"] = deploy_active
                    if deploy_active:
                        utility_group["deployment_path"] = form_entries["deployment_path"].get_text().strip()
                        required_widgets.append(form_entries["deployment_path"])

                # Executable settings
                exec_type_idx = form_entries["executable_type"].get_selected()
                if exec_type_idx < len(executable_types):
                    exec_type = executable_types[exec_type_idx]
                else:
                    exec_type = executable_types[0]

                utility_group["executable_type"] = exec_type

                if exec_type in ["linux", "windows", "browser"]:
                    utility_group["executable_path"] = form_entries["executable_path"].get_text().strip()
                    required_widgets.append(form_entries["executable_path"])

                if exec_type == "windows":
                    utility_group["wine_verbs"] = form_entries["wine_verbs"].get_selected_verbs()

                # Additional configurations
                utility_group["launch_options"] = form_entries["launch_options"].get_text().strip()

                if source_type != "flatpak":
                    utility_group["enable_command"] = form_entries["enable_command"].get_text().strip()
                    utility_group["installation_lock_group"] = form_entries["installation_lock_group"].get_text().strip()
                    utility_group["final_instructions"] = form_entries["final_instructions"].get_text().strip()

                    selected_filter = form_entries["filter_type"].get_selected()
                    filter_text = form_entries["filename_filter"].get_text().strip()
                    if selected_filter == 1:
                        utility_group["whitelist"] = filter_text
                    elif selected_filter == 2:
                        utility_group["blacklist"] = filter_text

                group_valid = True
                for widget in required_widgets:
                    if not widget.get_text().strip():
                        widget.add_css_class("error")
                        group_valid = False
                        invalid_utility_tab = True
                    else:
                        widget.remove_css_class("error")

                if group_valid:
                    # Remove empty fields so they don't clutter the yaml
                    utility_group = {
                        key: value
                        for key, value in utility_group.items()
                        if key == "deployment_path" or value != ""
                    }
                    utility_groups.append(utility_group)
                else:
                    has_error = True
            util_child = util_child.get_next_sibling()

        # If validation fails, stay on or jump to invalid tab
        if has_error:
            if not name_val:
                self.stack.set_visible_child_name("game_info")
            elif invalid_utility_tab:
                self.stack.set_visible_child_name("utilities")
            else:
                self.stack.set_visible_child_name("modding_info")
            return

        rgba = self.color_button.get_rgba()
        hex_color = f"#{int(rgba.red * 255):02x}{int(rgba.green * 255):02x}{int(rgba.blue * 255):02x}"

        config_data = {
            "name": name_val,
            "steam_folder_name": self.steam_folder_row.get_text().strip(),
            "steam_id": self.steam_id_row.get_text().strip(),
            "gog_id": self.gog_id_row.get_text().strip(),
            "nexus_id": self.nexus_id_row.get_text().strip(),
            "gamebanana_id": self.gamebanana_id_row.get_text().strip(),
            "accent_colour": hex_color,
            "wiki_link": self.wiki_link_row.get_text().strip(),
            "manager_name": self.manager_name_row.get_text().strip(),
            "manager_link": self.manager_link_row.get_text().strip(),
            "mod_paths": modding_paths,
            "utilities": utility_groups
        }
        custom_configuration_path = os.path.join(CUSTOM_GAME_CONFIG_PATH, name_val.replace(" ", "_").lower()+".yaml")
        write_yaml(config_data, custom_configuration_path)
        print(f"New custom configuration for game {name_val} saved to {custom_configuration_path}")
        self.app.show_loading_and_scan()

        if len(os.listdir(CUSTOM_GAME_CONFIG_PATH)) == 1:
            self.show_congrats_dialog()
        else:
            self.close()

    def show_congrats_dialog(self):
        dialog = Adw.AlertDialog(
            heading=_("First Configuration Created!"),
            body=_(
                "Congrats on creating your first game configuration!\n\n"
                "Once you've tested it and made sure it works, please don't hesitate "
                "to share it with the NOMM community on our Game Configuration GitHub repo!\n\n"
                "We sincerely hope you continue to enjoy using NOMM :)"
            ),
        )

        icon = Gtk.Image.new_from_icon_name("nomm-logo")
        icon.set_pixel_size(48)
        icon.add_css_class("accent")
        dialog.set_extra_child(icon)

        dialog.add_response("ok", _("Got it!"))
        dialog.add_response("github", _("Open GitHub Repo"))

        dialog.set_default_response("ok")
        dialog.set_response_appearance("github", Adw.ResponseAppearance.SUGGESTED)

        def _on_response(dialog_obj, response_id):
            if response_id == "github":
                uri_launcher = Gtk.UriLauncher(uri="https://github.com/nomm-team/nomm-configurations")
                uri_launcher.launch(None, None, None)
            self.close()

        dialog.connect("response", _on_response)
        dialog.present(self)


class WineVerbsSelector(Adw.ExpanderRow):
    def __init__(self):
        super().__init__()
        self.set_title(_("Wine Verbs (Dependencies)"))
        self.set_subtitle(_("Select required dependencies for the utility"))

        self.switches = {}

        for verb, description in COMMON_VERBS.items():
            row = Adw.ActionRow(title=description, subtitle=verb)
            switch = Gtk.Switch(valign=Gtk.Align.CENTER)

            # Connect callback to update subtitle preview
            switch.connect("notify::active", self._on_switch_toggled)

            row.add_suffix(switch)
            row.set_activatable_widget(switch)

            self.add_row(row)
            self.switches[verb] = switch

    def _on_switch_toggled(self, switch, gparam):
        selected = self.get_selected_verbs()
        if selected:
            self.set_subtitle(" ".join(selected))
        else:
            self.set_subtitle(_("None selected"))

    def get_selected_verbs(self) -> list[str]:
        """Returns a list of checked verb strings (e.g. ['vcrun2015', 'd3dx9'])"""
        return [verb for verb, switch in self.switches.items() if switch.get_active()]

    def set_selected_verbs(self, verbs: list[str]):
        """Helper to load saved verbs"""
        for verb, switch in self.switches.items():
            switch.set_active(verb in verbs)
