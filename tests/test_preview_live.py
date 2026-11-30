"""预览封面真联网验证（v1.3.4）。

只取一张封面 / 一页，不下载整本。用来确认真实环境下
「封面地址 → 字节 → PIL 解码」这条链路成立，以及第一页兜底真的能走。

用法：
    python tests/test_preview_live.py            # 用默认车号
    python tests/test_preview_live.py 350234     # 指定车号
"""

import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from jmfav.engine import JmEngine, _cover_url


def main():
    album_id = sys.argv[1] if len(sys.argv) > 1 else '350234'
    engine = JmEngine(log=lambda s: None)

    print(f'车号 {album_id}')
    print(f'封面地址 {_cover_url(album_id)}')

    started = time.time()
    engine.connect_anonymous()
    print(f'建客户端 {time.time() - started:.1f}s')

    ok = True

    # 1) 只取封面：不解码，先看字节是不是图片
    try:
        started = time.time()
        resp = engine.client.get_jm_image(_cover_url(album_id))
        resp.require_success()
        data = resp.content
        cost = time.time() - started
        print(f'封面字节 {len(data)} B，用时 {cost:.2f}s')
        from PIL import Image
        import io
        img = Image.open(io.BytesIO(data))
        print(f'封面尺寸 {img.size}')
        if len(data) < 5000:
            ok = False
            print('FAIL 封面太小，可能不是图')
        if img.size[0] < 100:
            ok = False
            print('FAIL 封面尺寸异常')
    except Exception as exc:
        ok = False
        print('FAIL 封面取不到:', exc)

    # 2) 走引擎的完整 fetch_cover（含兜底逻辑）
    started = time.time()
    preview = engine.fetch_cover(album_id, '预览测试')
    cost = time.time() - started
    print(f'\nfetch_cover: ok={preview.ok} source={preview.source} '
          f'bytes={len(preview.data)} suffix={preview.suffix} '
          f'用时 {cost:.2f}s')
    if not preview.ok:
        ok = False
        print('FAIL', preview.error)
    else:
        from PIL import Image
        import io
        img = Image.open(io.BytesIO(preview.data))
        print(f'  解码尺寸 {img.size}，来源标签「{preview.source_label}」')
        if img.size[0] < 100:
            ok = False
            print('FAIL 预览尺寸异常')

    print('\nRESULT:', 'OK' if ok else 'FAILED')
    return 0 if ok else 1


if __name__ == '__main__':
    raise SystemExit(main())
