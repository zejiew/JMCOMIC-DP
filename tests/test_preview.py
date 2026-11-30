"""封面预览（v1.3.4）：双击列表 → 弹窗 → 填图 → 缩放 / 另存。

不联网。用一个假引擎造一张真图片，走完整的「后台线程 → 队列 → 填窗」路径，
确保双击真的会开窗、图真的会画上去、缓存和出错兜底都管用。
"""

import io
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import jmfav.gui as gui_mod
from jmfav.engine import AlbumStub, PreviewImage
from jmfav.preview import PreviewWindow, suggest_window_size


class _SilentBox:
    """自动化里不能弹模态框。"""

    def __getattr__(self, _name):
        return lambda *a, **k: None

    def askyesno(self, *a, **k):
        return True


gui_mod.messagebox = _SilentBox()

from jmfav.gui import JmApp  # noqa: E402


def make_png(width=1359, height=1920, color=(250, 200, 220)):
    """造一张真 PNG（尺寸和禁漫单页一致，好验证缩放）。"""
    from PIL import Image, ImageDraw

    img = Image.new('RGB', (width, height), color)
    d = ImageDraw.Draw(img)
    d.rectangle((40, 40, width - 40, height // 3), fill=(120, 190, 230))
    d.text((60, 60), 'PREVIEW', fill=(255, 255, 255))
    buf = io.BytesIO()
    img.save(buf, format='PNG')
    return buf.getvalue()


class FakeEngine:
    """只实现预览需要的两件事：登录态与取封面。"""

    logged_in = True
    client = object()

    def __init__(self, payload):
        self.payload = payload
        self.calls = []

    def fetch_cover(self, album_id, title='', fallback_page=True):
        self.calls.append(str(album_id))
        if isinstance(self.payload, Exception):
            raise self.payload
        return self.payload


def main():
    app = JmApp()
    app.update()
    ok = True

    def check(label, cond, extra=''):
        nonlocal ok
        print(('PASS ' if cond else 'FAIL ') + label + (f'  {extra}' if extra else ''))
        if not cond:
            ok = False

    png = make_png()
    app.engine = FakeEngine(PreviewImage(
        album_id='111', title='第一本', data=png, suffix='.png',
        source='cover', ok=True, seconds=0.3))
    app.tab_fav.set_albums([AlbumStub('111', '第一本'), AlbumStub('222', '第二本')])
    app.update()

    # ---- 双击真的会开窗 ----
    app._open_preview('111', '第一本')
    for _ in range(400):
        app.update()
        time.sleep(0.01)
        if app._preview_pending is None:
            break

    win = None
    for child in app.winfo_children():
        if isinstance(child, PreviewWindow):
            win = child
            break

    check('双击后出现预览窗', win is not None)
    if win is None:
        app.destroy()
        print('RESULT: FAILED（没开出窗口）')
        return 1

    app.update()
    check('窗口标题带作品名', '第一本' in win.lbl_title.cget('text'),
          win.lbl_title.cget('text'))
    check('图片已解码', win._pil is not None and win._pil.size[0] == 1359,
          str(getattr(win._pil, 'size', None)))
    check('画布上有图', len(win.canvas.find_all()) >= 1)
    check('另存按钮已启用', str(win.btn_save.cget('state')) == 'normal',
          str(win.btn_save.cget('state')))
    check('底栏说明了来源', '封面' in win.lbl_meta.cget('text'),
          win.lbl_meta.cget('text'))

    # 图片比例决定窗口比例：竖图窗口应该比横图高
    w1, h1 = win.winfo_width(), win.winfo_height()
    check('竖图窗口偏高', h1 > w1, f'{w1}x{h1}')

    # ---- 缩放 ----
    class Ev:
        delta = 120

    before = win._zoom
    win._on_wheel(Ev())
    app.update()
    check('滚轮放大', win._zoom > before, f'{before} → {win._zoom}')
    check('放大后重画了', len(win.canvas.find_all()) >= 1)

    ev = Ev()
    ev.delta = -120
    for _ in range(6):
        win._on_wheel(ev)
    app.update()
    check('缩小有下限', win._zoom >= 1.0, str(win._zoom))

    # ---- 缓存：同一本第二次不再联网 ----
    fake = app.engine
    app._open_preview('111', '第一本')
    app.update()
    check('第二次走缓存不再请求网络', fake.calls == ['111'], str(fake.calls))

    # ---- 出错兜底 ----
    app.engine = FakeEngine(PreviewImage(album_id='333', title='坏本',
                                         ok=False, error='封面下载失败'))
    app._open_preview('333', '坏本')
    for _ in range(400):
        app.update()
        time.sleep(0.01)
        if app._preview_pending is None:
            break
    app.update()
    texts = [win2 for win2 in app.winfo_children()
             if isinstance(win2, PreviewWindow)]
    bad_text = ''
    for w in texts:
        for item in w.canvas.find_all():
            if w.canvas.type(item) == 'text':
                bad_text += w.canvas.itemcget(item, 'text')
    check('失败时窗口里有错误说明', '取不到预览图' in bad_text, bad_text[:40])

    # ---- 抛异常也不该崩 ----
    app.engine = FakeEngine(RuntimeError('网络断了'))
    app._open_preview('444', '异常本')
    for _ in range(400):
        app.update()
        time.sleep(0.01)
        if app._preview_pending is None:
            break
    check('引擎抛异常后队列已清空', app._preview_pending is None)

    # ---- 没登录时点双击只提示，不开窗 ----
    class LoggedOut:
        logged_in = False
        client = None

    app.engine = LoggedOut()
    app._open_preview('555', '未登录本')
    app.update()
    opened = [c for c in app.winfo_children() if isinstance(c, PreviewWindow)]
    check('未登录不硬开窗', all('555' not in str(w.lbl_sub.cget('text'))
                                for w in opened))

    # ---- 换了本子之后，旧请求的结果不能串到新标题下 ----
    class SlowEngine:
        logged_in = True
        client = object()

        def __init__(self):
            self.release = {}

        def fetch_cover(self, album_id, title='', fallback_page=True):
            # 卡住，等测试手动放行——模拟「A 还在取，用户又点了 B」
            while not self.release.get(album_id):
                time.sleep(0.01)
            return PreviewImage(album_id=str(album_id), title=title,
                                data=png, suffix='.png', source='cover', ok=True)

    slow = SlowEngine()
    app.engine = slow
    app._preview_cache.clear()

    app._open_preview('701', 'A 本')
    app.update()
    app._open_preview('702', 'B 本')      # 复用同一个窗口，切到 B
    app.update()

    win3 = None
    for child in app.winfo_children():
        if isinstance(child, PreviewWindow) and child.current_album == '702':
            win3 = child
            break
    check('换本子复用同一个窗口', win3 is not None)
    check('窗口当前指向 B 本', win3.current_album == '702',
          win3.current_album)

    # 先放行 A（过期的那个），再放行 B
    win_count_before = len([c for c in app.winfo_children()
                            if isinstance(c, PreviewWindow)])
    slow.release['701'] = True
    for _ in range(300):
        app.update()
        time.sleep(0.01)
        if app._preview_pending is None or app._preview_pending[1] != '701':
            break
    app.update()
    check('过期结果不串台（标题仍是 B）',
          'B 本' in win3.lbl_title.cget('text'),
          win3.lbl_title.cget('text'))

    slow.release['702'] = True
    for _ in range(400):
        app.update()
        time.sleep(0.01)
        if app._preview_pending is None:
            break
    app.update()
    check('B 本自己的图正常填入', win3._pil is not None)
    check('没有堆出第二个预览窗',
          len([c for c in app.winfo_children()
               if isinstance(c, PreviewWindow)]) == win_count_before,
          str(win_count_before))

    # ---- 窗口尺寸建议 ----
    tall = suggest_window_size(1359, 1920)
    wide = suggest_window_size(1920, 1000)
    square = suggest_window_size(400, 400)
    check('竖图建议更高', tall[1] > wide[1], f'{tall} vs {wide}')
    # 真实的封面就是 400×400 方图：别给它开个 760 宽的高窗留白边
    check('方图窗口不会过宽', square[0] <= 460, str(square))
    check('方图窗口接近正方形', abs(square[0] - square[1]) < 200,
          f'{square}')

    # 窗口必须装得进屏幕：1366×768 的笔记本上 900 高的窗会顶出底部
    sw, sh = app.winfo_screenwidth(), app.winfo_screenheight()
    check('竖图窗口不超出屏幕宽', tall[0] <= sw, f'{tall} vs {sw}')
    check('竖图窗口不超出屏幕高', tall[1] <= sh, f'{tall} vs {sh}')
    check('横图窗口不超出屏幕', wide[0] <= sw and wide[1] <= sh,
          f'{wide} vs {sw}x{sh}')

    app.destroy()
    print('RESULT:', 'OK' if ok else 'FAILED')
    return 0 if ok else 1


if __name__ == '__main__':
    raise SystemExit(main())
