"""Application entry: QApplication, signal handling, main window, lifecycle logging."""
from __future__ import annotations

import logging
import signal
import sys

from PySide6.QtCore import QLoggingCategory, QTimer
from PySide6.QtWidgets import QApplication

from vmapper.ui.main_window import MainWindow

log = logging.getLogger("vmapper")
APP_NAME = "vmapper"


def _set_macos_app_name(name: str) -> None:
    """macOS shows the bundle name in the menu bar / Dock -- "python" when run from a
    script. Rename it in the main bundle's Info dictionary (must run before the
    QApplication / NSApplication exists). Plain ctypes, no PyObjC needed."""
    if sys.platform != "darwin":
        return
    try:
        import ctypes
        import ctypes.util
        objc = ctypes.cdll.LoadLibrary(ctypes.util.find_library("objc"))
        ctypes.cdll.LoadLibrary(ctypes.util.find_library("Foundation"))
        objc.objc_getClass.restype = ctypes.c_void_p
        objc.objc_getClass.argtypes = [ctypes.c_char_p]
        objc.sel_registerName.restype = ctypes.c_void_p
        objc.sel_registerName.argtypes = [ctypes.c_char_p]
        send = objc.objc_msgSend

        def msg(obj, sel, *args, types=()):
            send.restype = ctypes.c_void_p
            send.argtypes = [ctypes.c_void_p, ctypes.c_void_p, *types]
            return send(obj, objc.sel_registerName(sel), *args)

        def nsstring(s: str):
            return msg(objc.objc_getClass(b"NSString"), b"stringWithUTF8String:", s.encode(),
                       types=(ctypes.c_char_p,))
        bundle = msg(objc.objc_getClass(b"NSBundle"), b"mainBundle")
        info = msg(bundle, b"infoDictionary")      # mutable for the main bundle in practice
        if info:
            for key in ("CFBundleName", "CFBundleDisplayName"):
                msg(info, b"setObject:forKey:", nsstring(name), nsstring(key),
                    types=(ctypes.c_void_p, ctypes.c_void_p))
    except Exception as exc:                        # cosmetic only: never block startup
        log.debug("could not rename the macOS app: %s", exc)


def check_sources() -> int:
    """`vmapper --check-sources`: print whether NDI / Syphon input work and what they see."""
    from vmapper.core.media import NDISource, SyphonSource
    print(f"vmapper {__import__('vmapper').__version__}")
    print(f"NDI    available={NDISource.available()} sources={NDISource.available_sources()}")
    print(f"Syphon available={SyphonSource.available()} servers={SyphonSource.available_servers()}")
    return 0


def main(argv: list[str] | None = None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(levelname)s %(message)s")
    argv = list(sys.argv if argv is None else argv)
    if "--check-sources" in argv:
        return check_sources()
    # Bundled material PNGs carry malformed ICC profiles; libpng warns on every
    # load but the image decodes fine. Silence only the imageio warning category.
    QLoggingCategory.setFilterRules("qt.gui.imageio*=false")
    _set_macos_app_name(APP_NAME)
    app = QApplication(argv)
    app.setQuitOnLastWindowClosed(False)
    app.setOrganizationName(APP_NAME)
    app.setApplicationName(APP_NAME)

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
