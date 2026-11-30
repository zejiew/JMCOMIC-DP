"""封面预览窗（v1.3.4）。

双击列表里的条目时弹一个小窗，先把封面拉下来看一眼——比先下整本再判断
划算得多。窗口是「先开窗、后填图」：网络那几百毫秒里窗口已经在了，
显示「正在获取封面…」，不会让人觉得点了没反应。

几个取舍：

- **只用一张图。** 预览只下封面（``/media/albums/<id>.jpg``，几十 KB），
  不拉详情、不串行翻章节；封面在 CDN 上没了才退到第一章第一页。
- **按窗口自适应缩放。** 禁漫单页多是 1359×1920 的竖图，窗口装不下，
  缩放用 LANCZOS 缩小（比直接 ``subsample`` 好看），滚轮可以放大看细节。
- **不做动画 / 不做翻页。** 那属于阅读器，不属于下载器的第一眼判断。
"""

from __future__ import annotations

import io
import tkinter as tk
from tkinter import filedialog, messagebox, ttk
from typing import Callable, Optional

from .theme import PALETTE, f

# 自适应上限：再大就超出小屏笔记本的可视区了（实际值按屏幕再收一次）
MAX_W, MAX_H = 760, 900
MIN_W, MIN_H = 380, 300

ZOOM_MIN, ZOOM_MAX = 1.0, 4.0


def _load_pil(data: bytes):
    """把字节解成 PIL 图（GIF 取第一帧，透明图铺白底）。"""
    from PIL import Image

    img = Image.open(io.BytesIO(data))
    try:
        img.seek(0)                     # GIF / 动图只看第一帧
    except Exception:
        pass

    if img.mode in ('RGBA', 'LA', 'P'):
        base = Image.new('RGB', img.size, (255, 255, 255))
        rgba = img.convert('RGBA')
        base.paste(rgba, mask=rgba.split()[-1])
        return base
    return img.convert('RGB')


class PreviewWindow(tk.Toplevel):
    """封面预览窗。调用方先 ``new`` 出来，拿到图后调 ``set_image``。"""

    def __init__(self, master, title: str = '预览', subtitle: str = '',
                 on_open_page: Optional[Callable[[], None]] = None,
                 size_hint: Optional[tuple] = None,
                 album_id: str = ''):
        super().__init__(master)
        self.title('封面预览 · JM 下载器')
        self.configure(bg=PALETTE['bg'])
        self.transient(master)

        self._pil = None            # 原图（PIL）
        self._photo = None          # 当前显示的 PhotoImage
        self._zoom = 1.0            # 相对「适应窗口」的倍数
        self._suffix = ''
        self._data = b''
        self._meta_base = ''
        self._auto_size = True
        self._on_open_page = on_open_page
        self._refit_job = None
        # 这个窗口「现在」该显示哪一本。窗口是复用的，取图是异步的，
        # 换了本子之后旧请求的结果可能才回到，靠它把串台的图挡掉。
        self.current_album = str(album_id or '')

        self._build(title, subtitle)
        self._place_window(size_hint)

        self.bind('<Escape>', lambda _e: self.destroy())
        self.bind('<Configure>', self._on_configure)
        self.protocol('WM_DELETE_WINDOW', self.destroy)

    # ---------------- 界面 ----------------

    def _build(self, title: str, subtitle: str) -> None:
        head = ttk.Frame(self, style='Card.TFrame', padding=(12, 8))
        head.pack(fill='x')

        self.lbl_title = tk.Label(
            head, text=title or '（无标题）', bg=PALETTE['card'],
            fg=PALETTE['text'], font=f(10, True), anchor='w', justify='left',
            wraplength=MAX_W - 40)
        self.lbl_title.pack(anchor='w', fill='x')

        self.lbl_sub = tk.Label(
            head, text=subtitle, bg=PALETTE['card'],
            fg=PALETTE['text_muted'], font=f(8), anchor='w', justify='left',
            wraplength=MAX_W - 40)
        self.lbl_sub.pack(anchor='w', fill='x', pady=(2, 0))

        # 底栏先占住底部：画布是 fill='both' 的，pack 顺序里排在后面
        # 就会把剩余空间全吃掉，窗口一矮底栏整条消失（第一版就栽在这）。
        foot = ttk.Frame(self, padding=(12, 8))
        foot.pack(side='bottom', fill='x')
        self._build_footer(foot)

        body = ttk.Frame(self)
        body.pack(fill='both', expand=True)

        # 请求尺寸给个小值，真正的尺寸由 pack 的剩余空间决定
        self.canvas = tk.Canvas(body, bg=PALETTE['card_alt'],
                                highlightthickness=0, bd=0,
                                width=10, height=10)
        self.canvas.pack(fill='both', expand=True)

        # 占位文字：图还没到 / 出错时都靠它给反馈
        self.canvas.create_text(MAX_W // 2, 120, text='正在获取封面…',
                                fill=PALETTE['text_muted'], font=f(10),
                                tags=('hint',))

        self.canvas.bind('<MouseWheel>', self._on_wheel)

    def _build_footer(self, foot) -> None:
        # 按钮先 pack：pack 按顺序分配宽度，后来者可能一点都拿不到。
        # 反过来的话（标签在前）窗口一窄，「打开网页」就被挤没了。
        ttk.Button(foot, text='关闭', width=6, style='Soft.TButton',
                   command=self.destroy).pack(side='right')
        self.btn_save = ttk.Button(foot, text='另存为', width=7,
                                   style='Soft.TButton', state='disabled',
                                   command=self._save_as)
        self.btn_save.pack(side='right', padx=5)
        self.btn_page = ttk.Button(foot, text='打开网页', width=8,
                                   style='Soft.TButton',
                                   state='normal' if self._on_open_page else 'disabled',
                                   command=self._open_page)
        self.btn_page.pack(side='right')

        self.lbl_meta = ttk.Label(foot, text='', style='HintBg.TLabel',
                                  anchor='w')
        self.lbl_meta.pack(side='left', fill='x', expand=True)

    def _place_window(self, size_hint: Optional[tuple]) -> None:
        """先给个不太离谱的尺寸（方形封面偏方、竖页偏高），拿到图后再精调。"""
        max_w, max_h = screen_limits(self)
        w, h = size_hint or (int(max_w * 0.72), int(max_h * 0.72))
        w = max(MIN_W, min(max_w, int(w)))
        h = max(MIN_H, min(max_h, int(h)))

        self.update_idletasks()
        try:
            px, py = self.master.winfo_rootx(), self.master.winfo_rooty()
            pw, ph = self.master.winfo_width(), self.master.winfo_height()
        except tk.TclError:
            px = py = 0
            pw, ph = self.winfo_screenwidth(), self.winfo_screenheight()

        x = px + max(0, (pw - w) // 2)
        y = py + max(0, (ph - h) // 3)
        # 别把窗口推出屏幕
        sw, sh = self.winfo_screenwidth(), self.winfo_screenheight()
        x = max(0, min(x, sw - w - 8))
        y = max(0, min(y, sh - h - 40))
        self.geometry(f'{w}x{h}+{x}+{y}')
        self.minsize(MIN_W, MIN_H)

    # ---------------- 填图 ----------------

    def set_image(self, data: bytes, suffix: str = '',
                  meta: str = '') -> None:
        """拿到图片字节后填进窗口。解码失败就在窗口里说明白。"""
        try:
            pil = _load_pil(data)
        except Exception as exc:
            self.show_error(f'这张图打不开：{exc}')
            return

        self._pil = pil
        self._data = bytes(data)
        self._suffix = suffix or '.jpg'
        self._zoom = 1.0
        self.btn_save.configure(state='normal')
        self.set_meta(meta)
        if self._auto_size:
            # 第一张图到手后按它的比例把窗口调一次，之后用户再拖就不动了
            self._auto_size = False
            self._resize_for(pil.size)
        self._fit_now()

    def _resize_for(self, size: tuple) -> None:
        try:
            w, h = suggest_window_size(*size, widget=self)
            x, y = self.winfo_x(), self.winfo_y()
            # 调大之后别把窗口推出屏幕
            sw, sh = self.winfo_screenwidth(), self.winfo_screenheight()
            x = max(0, min(x, sw - w - 8))
            y = max(0, min(y, sh - h - 40))
            self.geometry(f'{w}x{h}+{x}+{y}')
            self.update_idletasks()
        except tk.TclError:
            pass

    def show_error(self, message: str) -> None:
        self.canvas.delete('all')
        self.canvas.create_text(
            max(40, self.canvas.winfo_width() // 2), 90,
            text=f'取不到预览图\n\n{message}',
            fill=PALETTE['err'], font=f(9), justify='center',
            width=max(200, self.canvas.winfo_width() - 60))

    def reset(self, album_id: str = '', title: str = '',
              subtitle: str = '正在获取封面…') -> None:
        """换一本再看时复用同一个窗口，清掉上一张图。"""
        self.current_album = str(album_id or '')
        self._pil = None
        self._photo = None
        self._data = b''
        self._suffix = ''
        self._zoom = 1.0
        self._meta_base = ''
        self._auto_size = True
        self.lbl_title.configure(text=title or '（无标题）')
        self.lbl_sub.configure(text=subtitle)
        self.lbl_meta.configure(text='')
        self.btn_save.configure(state='disabled')
        self.canvas.delete('all')
        self.canvas.create_text(
            max(60, self.canvas.winfo_width() // 2), 120,
            text='正在获取封面…', fill=PALETTE['text_muted'], font=f(10))

    def set_open_page(self, callback: Optional[Callable[[], None]]) -> None:
        """换一本时「打开网页」要跟着指向新的一本。"""
        self._on_open_page = callback
        self.btn_page.configure(state='normal' if callback else 'disabled')

    # ---------------- 缩放与重绘 ----------------

    def _on_configure(self, event=None) -> None:
        if event is not None and event.widget is not self:
            return
        if self._pil is None:
            return
        if self._refit_job is not None:
            try:
                self.after_cancel(self._refit_job)
            except Exception:
                pass
        # 拖窗口时别每一像素都重算一次缩放
        self._refit_job = self.after(90, self._fit_now)

    def _fit_now(self) -> None:
        self._refit_job = None
        if self._pil is None:
            return
        cw = max(50, self.canvas.winfo_width())
        ch = max(50, self.canvas.winfo_height())
        iw, ih = self._pil.size
        # 「适应窗口」只缩不放：图本来就小（封面 400×400）时别硬拉大，糊
        base = min(cw / iw, ch / ih, 1.0)
        scale = max(0.02, base * self._zoom)
        w, h = max(1, int(iw * scale)), max(1, int(ih * scale))

        from PIL import ImageTk

        shown = self._pil if (w, h) == (iw, ih) else \
            self._pil.resize((w, h), self._fit_filter(scale))
        try:
            photo = ImageTk.PhotoImage(shown)
        except Exception as exc:
            self.show_error(f'显示失败：{exc}')
            return

        self._photo = photo
        self.canvas.delete('all')
        self.canvas.create_image(cw // 2, ch // 2, image=photo, anchor='center')

    @staticmethod
    def _fit_filter(scale: float):
        from PIL import Image

        # 缩小用 LANCZOS（抗锯齿最明显），放大用 BICUBIC（LANCZOS 放大会振铃）
        if scale > 1.0:
            return Image.BICUBIC
        return Image.LANCZOS

    def _on_wheel(self, event) -> None:
        if self._pil is None:
            return
        step = 1.15 if event.delta > 0 else 1 / 1.15
        new_zoom = max(ZOOM_MIN, min(ZOOM_MAX, self._zoom * step))
        if abs(new_zoom - self._zoom) < 1e-3:
            return
        self._zoom = new_zoom
        self._fit_now()
        self.lbl_meta.configure(text=self._meta_with_zoom())

    def set_meta(self, text: str) -> None:
        self._meta_base = text
        self.lbl_meta.configure(text=self._meta_with_zoom())

    def _meta_with_zoom(self) -> str:
        base = self._meta_base or ''
        if not self._pil:
            return base
        pct = int(round(self._zoom * 100))
        extra = f'缩放 {pct}% · 滚轮可放大' if pct != 100 else '滚轮可放大'
        return f'{base}  ·  {extra}' if base else extra

    # ---------------- 按钮 ----------------

    def _open_page(self) -> None:
        if self._on_open_page is not None:
            self._on_open_page()

    def _save_as(self) -> None:
        if not self._data:
            return
        default = (self.lbl_title.cget('text') or 'cover').strip()[:60]
        path = filedialog.asksaveasfilename(
            parent=self, title='保存预览图',
            defaultextension=self._suffix or '.jpg',
            initialfile=f'{default}{self._suffix or ".jpg"}',
            filetypes=[('图片', '*.jpg *.jpeg *.png *.webp'),
                       ('所有文件', '*.*')])
        if not path:
            return
        try:
            with open(path, 'wb') as fp:
                fp.write(self._data)
            messagebox.showinfo('已保存', path, parent=self)
        except OSError as exc:
            messagebox.showerror('保存失败', str(exc), parent=self)


def screen_limits(widget=None) -> tuple:
    """按当前屏幕算一个可用的 (最大宽, 最大高)。

    固定写 760×900 在 1366×768 的笔记本上会顶出屏幕底部——窗口比屏幕还高，
    底栏直接看不见。所以上限要跟着屏幕走，并且留出标题栏和任务栏的余量。
    给了 ``widget`` 就用它自己所属的屏幕（多显示器时不至于按主屏算）。
    """
    sw, sh = 1366, 768
    try:
        if widget is not None:
            sw, sh = widget.winfo_screenwidth(), widget.winfo_screenheight()
        else:
            root = tk._default_root
            if root is not None:
                sw, sh = root.winfo_screenwidth(), root.winfo_screenheight()
    except Exception:
        pass

    # 宽留 120：别糊住父窗口；高留 140：标题栏 + 任务栏 + 一点边
    return (max(360, min(MAX_W, sw - 120)),
            max(280, min(MAX_H, sh - 140)))


def suggest_window_size(width: int, height: int, widget=None) -> tuple:
    """按图片比例建议一个窗口尺寸（含标题栏与底栏的余量）。

    要点是**别只会给最大宽度**：禁漫的封面其实是 400×400 的方图，
    正文页才是 1359×1920 的竖图。两样都塞进同一个 760 宽的框，
    方图就会上下留一大片白边。所以先按图本身大小贴，再按高度封顶。
    """
    max_w, max_h = screen_limits(widget)
    if not width or not height:
        return (max_w, max_h)

    pad_w, pad_h = 24, 130          # 左右余量 / 标题栏 + 底栏
    max_body_w = max_w - pad_w
    max_body_h = max_h - pad_h

    ratio = height / float(width)
    body_w = min(max_body_w, float(width))     # 小图不放大，免得糊
    body_h = body_w * ratio
    if body_h > max_body_h:                    # 竖图：改由高度封顶
        body_h = max_body_h
        body_w = body_h / ratio

    w = int(max(MIN_W, min(max_w, body_w + pad_w)))
    h = int(max(MIN_H, min(max_h, body_h + pad_h)))
    return (w, h)
