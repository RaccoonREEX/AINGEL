"""Entry point of AINGEL for Windows (AINGEL-Setup.exe and, once installed, AINGEL.exe)."""

import logging
import os
import sys
import traceback


def log_errors():
    folder = os.path.join(os.environ.get("LOCALAPPDATA", "."), "AINGEL")
    os.makedirs(folder, exist_ok=True)
    # Only program errors: never what the person says, sees or types.
    logging.basicConfig(filename=os.path.join(folder, "errores.log"), level=logging.ERROR, format="%(asctime)s %(message)s")
    sys.excepthook = lambda *exc: logging.error("".join(traceback.format_exception(*exc)))


def main():
    log_errors()
    from aingel import assistant, install
    if "--uninstall" in sys.argv:
        install.uninstall()
    elif getattr(sys, "frozen", False) and not install.installed_here() and "--agent" not in sys.argv:
        install.setup()
    else:
        assistant.main()


if __name__ == "__main__":
    try:
        main()
    except Exception:  # noqa: BLE001
        logging.error(traceback.format_exc())
        raise
