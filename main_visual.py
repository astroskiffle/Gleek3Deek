"""Visual search: the "Index for visual search" button and the progress dialog for the background job it starts.
The search box itself ("like:") is wired directly in main.py, next to the rest of the search box's own wiring - this
module is only the one-off action, kept separate the way each toolbar action's own mixin already is (main_library.py,
main_files.py, and so on)."""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QProgressDialog


class VisualSearchMixin:
    """The "Index for visual search" button: starts gallery.start_visual_index_build() and shows its progress."""

    def _index_for_visual_search(self):
        worker, message = self.gallery.start_visual_index_build()
        if worker is None:
            self.statusBar().showMessage(message, 8000)
            return
        bar = QProgressDialog(message, "Cancel", 0, 0, self)
        bar.setWindowTitle("Index for visual search")
        bar.setWindowModality(Qt.WindowModal)
        bar.setMinimumDuration(0)
        bar.canceled.connect(worker.cancel)

        def on_progress(done, total):
            bar.setRange(0, total)
            bar.setValue(done)
            bar.setLabelText(f"Indexing model {done + 1} of {total}…")

        def on_done(stats):
            bar.reset()
            n = stats["embedded"]
            msg = f"Indexed {n} model{'s' if n != 1 else ''} for visual search"
            if stats["failed"]:
                msg += f"  ({stats['failed']} could not be embedded)"
            self.statusBar().showMessage(msg, 8000)

        def on_cancelled():
            bar.reset()
            self.statusBar().showMessage("Indexing cancelled - what was embedded before that is kept", 8000)

        def on_failed(msg):
            bar.reset()
            self.statusBar().showMessage(msg, 10000)

        worker.progress.connect(on_progress)
        worker.done.connect(on_done)
        worker.cancelled.connect(on_cancelled)
        worker.failed.connect(on_failed)
        worker.start()
