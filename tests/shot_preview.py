"""渲染真实封面预览窗，出图给人看（v1.3.4）。

用法：python tests/shot_preview.py [车号]
产物：tests/_preview_shot.png
"""

import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import jmfav.gui as gui_mod
from jmfav.engine import AlbumStub, JmEngine


class _SilentBox:
    def __getattr__(self, _n):
        return lambda *a, **k: None


gui_mod.messagebox = _SilentBox()

from jmfav.gui import JmApp  # noqa: E402
from jmfav.preview import PreviewWindow  # noqa: E402


def grab(app, out_path):
    """Windows 下用 PrintWindow 抓窗口位图（不依赖第三方截图库）。"""
    import ctypes
    from ctypes import wintypes

    from PIL import Image

    app.update()
    time.sleep(0.5)
    app.update()

    hwnd = int(app.winfo_id())
    user32 = ctypes.windll.user32
    gdi32 = ctypes.windll.gdi32

    rect = wintypes.RECT()
    user32.GetWindowRect(hwnd, ctypes.byref(rect))
    w, h = rect.right - rect.left, rect.bottom - rect.top

    hdc = user32.GetWindowDC(hwnd)
    memdc = gdi32.CreateCompatibleDC(hdc)
    bmp = gdi32.CreateCompatibleBitmap(hdc, w, h)
    gdi32.SelectObject(memdc, bmp)
    user32.PrintWindow(hwnd, memdc, 2)      # 2 = PW_RENDERFULLCONTENT

    class BITMAPINFOHEADER(ctypes.Structure):
        _fields_ = [('biSize', wintypes.DWORD), ('biWidth', wintypes.LONG),
                    ('biHeight', wintypes.LONG), ('biPlanes', wintypes.WORD),
                    ('biBitCount', wintypes.WORD),
                    ('biCompression', wintypes.DWORD),
                    ('biSizeImage', wintypes.DWORD),
                    ('biXPelsPerMeter', wintypes.LONG),
                    ('biYPelsPerMeter', wintypes.LONG),
                    ('biClrUsed', wintypes.DWORD),
                    ('biClrImportant', wintypes.DWORD)]

    bi = BITMAPINFOHEADER()
    bi.biSize = ctypes.sizeof(BITMAPINFOHEADER)
    bi.biWidth = w
    bi.biHeight = -h
    bi.biPlanes = 1
    bi.biBitCount = 32
    bi.biCompression = 0

    buf = ctypes.create_string_buffer(w * h * 4)
    gdi32.GetDIBits(memdc, bmp, 0, h, buf, ctypes.byref(bi), 0)
    img = Image.frombuffer('RGBA', (w, h), buf, 'raw', 'BGRA', 0, 1)
    img.convert('RGB').save(out_path)

    gdi32.DeleteObject(bmp)
    gdi32.DeleteDC(memdc)
    user32.ReleaseDC(hwnd, hdc)
    print('已保存', out_path, img.size)


def main():
    album_id = sys.argv[1] if len(sys.argv) > 1 else '350234'
    out = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                       '_preview_shot.png')

    app = JmApp()
    app.update()

    engine = JmEngine(log=lambda s: None)
    engine.connect_anonymous()
    app.engine = engine

    app.tab_fav.set_albums([AlbumStub(album_id, '預覽截圖用本子')])
    app.update()

    app._open_preview(album_id, '預覽截圖用本子')
    for _ in range(800):
        app.update()
        time.sleep(0.02)
        if app._preview_pending is None:
            break

    win = next((c for c in app.winfo_children()
                if isinstance(c, PreviewWindow)), None)
    if win is None:
        print('没开出窗口')
        return 1

    grab(win, out)
    app.destroy()
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
