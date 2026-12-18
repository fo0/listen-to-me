"""The two update switches on Settings → Updates and how they depend on each
other (#508, ADR-0014).

"Install updates automatically" runs its own checks — on startup and every few
hours — so while it is on, "Check for updates on startup" is implied: the box
shows ticked and is disabled. The user's own choice for it is kept underneath
and comes back (and is what gets saved) once automatic installs are off again,
so turning the automatic switch on and off never rewrites the other setting.

On a build that cannot replace its own exe (anything but the frozen Windows
build) the automatic switch is disabled with a note saying so, and with
``insecure_ssl`` on the note says that automatic installs pause — the two cases
in which the switch is on and nothing would happen. Given the General page's
"Ignore SSL certificate errors" box, the note follows that box as it is ticked,
before the window is saved.
"""

from __future__ import annotations

from .autoupdate_rules import CHECK_INTERVAL_S


class AutoUpdateSwitches:
    """Keeps `start_box`, `auto_box` and `note` (a hint label) consistent.
    Main thread only, like every widget."""

    def __init__(self, start_box, auto_box, note, start_choice: bool, ssl_box=None):
        self.start_box = start_box
        self.auto_box = auto_box
        self.note = note
        self.ssl_box = ssl_box  # the unsaved insecure_ssl checkbox, or None
        self._start_choice = bool(start_choice)
        start_box.toggled.connect(self._remember_start_choice)
        auto_box.toggled.connect(lambda _checked: self.sync())
        if ssl_box is not None:
            ssl_box.toggled.connect(lambda _checked: self.sync())
        self.sync()

    def _remember_start_choice(self, checked: bool) -> None:
        if self.start_box.isEnabled():  # a click, not sync() implying it
            self._start_choice = bool(checked)

    def start_check_value(self) -> bool:
        """What ``update_check_on_start`` saves: the user's own choice."""
        return self._start_choice

    def _ssl_ignored(self) -> bool:
        """``insecure_ssl`` as the window shows it: the General page's box,
        unsaved, when given — else the saved setting."""
        if self.ssl_box is not None:
            return self.ssl_box.isChecked()
        from . import netutil

        return not netutil.verify()

    def sync(self) -> None:
        from . import updater

        supported = updater.can_self_update()
        self.auto_box.setEnabled(supported)
        auto = supported and self.auto_box.isChecked()
        self.start_box.blockSignals(True)
        try:
            self.start_box.setChecked(True if auto else self._start_choice)
        finally:
            self.start_box.blockSignals(False)
        self.start_box.setEnabled(not auto)
        hours = CHECK_INTERVAL_S // 3600
        if not supported:
            text = (
                "Automatic installs apply to the Windows .exe build — here an update "
                "is announced and installed from the release page."
            )
        elif not auto:
            text = ""
        elif self._ssl_ignored():
            text = (
                "Paused while “Ignore SSL certificate errors” is on: an update is "
                "announced and installed by hand, after its warning."
            )
        else:
            text = (
                f"Checks on startup and every {hours} hours, so the startup check is "
                "implied. Installs only while you are not recording and no window "
                "is open, then restarts quietly in the tray."
            )
        self.note.setText(text)
        self.note.setVisible(bool(text))
        # A sibling label is not announced with the checkbox it explains, and
        # this one says why the switch is greyed out or that it is paused. The
        # tooltip goes along: a description is read instead of it.
        tip = self.auto_box.toolTip()
        self.auto_box.setAccessibleDescription(f"{text} {tip}".strip() if text else "")
