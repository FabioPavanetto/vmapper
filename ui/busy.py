"""A small "working..." indicator for operations that block for a moment (audio decoding)."""
from __future__ import annotations

from contextlib import contextmanager

from PySide6.QtCore import Qt
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import QApplication, QProgressDialog, QWidget


@contextmanager
def busy(parent: QWidget | None, text: str):
    """Wait cursor + an indeterminate progress dialog for the duration of the block.
    The work inside must let the event loop paint (see `decode_audio_file`)."""
    dlg = QProgressDialog(text, "", 0, 0, parent)
    dlg.setWindowTitle("Please wait")
    dlg.setCancelButton(None)
    dlg.setWindowModality(Qt.WindowModality.WindowModal)
    dlg.setMinimumDuration(0)
    dlg.setAutoClose(False)
    dlg.show()
    QGuiApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
    QApplication.processEvents()
    try:
        yield dlg
    finally:
        QGuiApplication.restoreOverrideCursor()
        dlg.close()
        dlg.deleteLater()
