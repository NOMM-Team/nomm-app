import gi
import gettext

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")

from gi.repository import Adw, Gtk

_ = gettext.gettext


class ImportChoiceDialog(Adw.MessageDialog):
    def __init__(self, parent, archive_name, on_choice):
        super().__init__(transient_for=parent, modal=True)

        self.archive_name = archive_name
        self.on_choice = on_choice

        self.set_heading(_("Import an instance"))
        self.set_body(
            _("The staging already contains an instance.\n\n"
              "Merge keeps your current mods and adds the ones from the archive.\n"
              "Replace removes everything in your game's staging directory and imports the archive instead.")
        )

        self.add_response("cancel", _("Cancel"))
        self.add_response("replace", _("Replace"))
        self.add_response("merge", _("Merge"))
        self.set_response_appearance("merge", Adw.ResponseAppearance.SUGGESTED)
        self.set_response_appearance("replace", Adw.ResponseAppearance.DESTRUCTIVE)
        self.set_default_response("merge")

        extra = self._build_extra_content()
        if extra is not None:
            self.set_extra_child(extra)

        self.connect("response", self._on_response)

    def _build_extra_content(self):
        #TODO: Build the mod selection using a factory pattern
        return None

    def get_selected_mods(self):
        #TODO: add a mod selection
        return None

    def _on_response(self, dialog, response):
        self.destroy()
        if self.on_choice:
            self.on_choice(response)
