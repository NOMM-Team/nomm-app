
import gi
import gettext
from nomm.core.game_scanner import scan_all_games

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")

from gi.repository import Adw, Gtk, Gio, GObject

_ = gettext.gettext

class GameSelector(Adw.MessageDialog):
    def __init__(self, parent, on_confirm, on_cancel=None):
        super().__init__(transient_for=parent, modal=True)

        self.games: list[dict] = scan_all_games()[0]
        self.on_confirm = on_confirm
        self.on_cancel = on_cancel
        self.selected_game = None

        self.set_heading(_("Select a game compatible with your instance"))
        self.set_body(_("Pick a game from the list"))

        self.add_response("cancel", _("Cancel"))
        self.add_response("confirm", _("Confirm"))
        self.set_response_appearance("cancel", Adw.ResponseAppearance.DESTRUCTIVE)
        self.set_default_response("confirm")

        self.model = Gtk.StringList()
        for game in self.games:
            self.model.append(game["name"])

        factory = Gtk.SignalListItemFactory()
        factory.connect("setup", self._on_factory_setup)
        factory.connect("bind", self._on_factory_bind)

        self.dropdown = Gtk.DropDown(model=self.model, factory=factory)
        self.dropdown.connect("notify::selected-item", self._on_selected_item_notify)
        self.connect("response", self._on_response)
        self.set_extra_child(self.dropdown)

    def _on_factory_setup(self, factory, list_item):
        label = Gtk.Label()
        list_item.set_child(label)

    def _on_factory_bind(self, factory, list_item):
        label = list_item.get_child()
        game = list_item.get_item()
        label.set_text(game.get_string())

    def _on_selected_item_notify(self, dropdown, _):
        selected = self.dropdown.get_selected_item().get_string()
        print(f"[DEBUG] Selected item: {selected}")
        self.selected_game = dropdown.get_selected_item().get_string()

    def _on_response(self, dialog, response):
        print(f"[DEBUG] Response received: {response}")
        print(f"[DEBUG] self.selected_game: {self.selected_game}")
        print(f"[DEBUG] self.on_confirm: {self.on_confirm}")
        if response == "confirm":
            if self.selected_game and self.on_confirm:
                self.on_confirm(self.selected_game)
        else:
            if self.on_cancel:
                self.on_cancel()

        self.destroy()
