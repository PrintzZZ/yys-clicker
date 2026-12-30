"""入口。必须先声明 DPI 感知，再创建 QApplication。

正常由 pythonw.exe 启动（没有控制台），所以出错时除了弹窗还要写日志文件。
"""

from __future__ import annotations

import os
import sys
import time
import traceback

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, BASE_DIR)

from yys import winapi  # noqa: E402

winapi.enable_dpi_awareness()

from PySide6.QtWidgets import QApplication, QMessageBox  # noqa: E402

from yys.app import MainWindow  # noqa: E402

LOG_DIR = os.path.join(BASE_DIR, "logs")


def _write_log(text: str) -> None:
    try:
        os.makedirs(LOG_DIR, exist_ok=True)
        with open(os.path.join(LOG_DIR, "error.log"), "a", encoding="utf-8") as f:
            f.write(f"\n===== {time.strftime('%Y-%m-%d %H:%M:%S')} =====\n{text}\n")
    except Exception:  # noqa: BLE001
        pass


def _excepthook(exc_type, exc, tb):
    text = "".join(traceback.format_exception(exc_type, exc, tb))
    try:
        if sys.stderr is not None:
            sys.stderr.write(text)
    except Exception:  # noqa: BLE001
        pass
    _write_log(text)
    app = QApplication.instance()
    if app is not None:
        QMessageBox.critical(None, "出错了", text[-1500:] + f"\n\n详情已写到 logs\\error.log")
    else:
        raise SystemExit(text)


def main() -> int:
    sys.excepthook = _excepthook
    app = QApplication(sys.argv)
    app.setApplicationName("阴阳师点击助手")
    app.setOrganizationName("YYS Assistant")

    win = MainWindow()
    win.show()
    return app.exec()


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except SystemExit:
        raise
    except Exception:  # noqa: BLE001
        _excepthook(*sys.exc_info())
        raise SystemExit(1)
