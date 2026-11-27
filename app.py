"""Application entry: QApplication, signal handling, main window, lifecycle logging."""
from __future__ import annotations

import logging
import signal
import sys

from PySide6.QtCore import QLoggingCategory, QTimer
from PySide6.QtWidgets import QApplication

from vmapper.ui.main_window import MainWindow

log = logging.getLogger("vmapper")


def main(argv: list[str] | None = None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(levelname)s %(message)s")
    argv = list(sys.argv if argv is None else argv)
    # Bundled material PNGs carry malformed ICC profiles; libpng warns on every
    # load but the image decodes fine. Silence only the imageio warning category.
    QLoggingCategory.setFilterRules("qt.gui.imageio*=false")
    app = QApplication(argv)
    app.setQuitOnLastWindowClosed(False)
    app.setOrganizationName("vmapper")
    app.setApplicationName("vmapper")

    for sig in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
        signal.signal(sig, lambda *_: app.quit())
    wake = QTimer()
    wake.start(250)
    wake.timeout.connect(lambda: None)

    win = MainWindow()
    win.show()

    code = app.exec()
    if code == 0:
        log.info("Exit success")
    else:
        log.error("Exit failure (%d)", code)
    return code


if __name__ == "__main__":
    raise SystemExit(main())
