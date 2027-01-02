# SPDX-License-Identifier: BSD-3-Clause
"""Review authority. No imports from the SDK or the case builder."""
import csv
import ctypes as c
import hashlib
import json
from pathlib import Path
import struct
import sys
import zlib

REV = '3cd5f96d67e7a560e0f00bd73621c4e7042e58da'
NAMES = ['gallery1', 'gallery5'] + ['kodim%02d' % i for i in range(1, 25)]
ENTRIES = {'convert': 'YUV', 'explicit': 'YUV', 'encode': 'WebP', 'cwebp': 'WebP'}
HOSTS = {'x86_64': 'linux-glibc-Haswell-noTSX-tcg', 'aarch64': 'linux-glibc-cortex-a72-tcg'}


def sha(data):
    return hashlib.sha256(data).hexdigest()


def png(w, h, data):
    def chunk(tag, payload):
        return struct.pack('>I', len(payload)) + tag + payload + struct.pack('>I', zlib.crc32(tag + payload))
    rows = b''.join(b'\0' + data[i:i+w*4] for i in range(0, len(data), w*4))
    return (b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', struct.pack('>IIBBBBB', w, h, 8, 6, 0, 0, 0))
            + chunk(b'IDAT', zlib.compress(rows, 3)) + chunk(b'IEND', b''))


def decode(data, w, h, decoder, channels=4):
    info = decoder.WebPGetInfo
    width, height = c.c_int(), c.c_int()
    if not info(data, len(data), c.byref(width), c.byref(height)) or (width.value, height.value) != (w, h):
        raise ValueError('WebP dimensions')
    fn = decoder.WebPDecodeRGBAInto if channels == 4 else decoder.WebPDecodeRGBInto
    fn.restype = c.c_void_p
    buf = c.create_string_buffer(w*h*channels)
    if fn(data, len(data), buf, len(buf), w*channels) != c.addressof(buf):
        raise ValueError('WebP decode')
    return buf.raw


def lock(root):
    from PIL import Image
    inputs = root/'inputs'
    inputs.mkdir(exist_ok=True)
    refs = root/'refs'
    gallery = (refs/'bench.py').read_text()
    hashes = (refs/'photos.sh').read_text()
    rows = list(csv.DictReader((refs/'kodak.csv').open()))
    assert [r['name'] for r in rows] == NAMES[2:]
    decoder = c.CDLL(str((root/'decoder.so').resolve()))
    photos = {}
    for i, name in enumerate(NAMES):
        f = root/'photos'/name
        if i < 2:
            w, h = [(550, 368), (1024, 752)][i]
            assert f'("{name}", {w}, {h}, 8, 8, 6, "srgb")' in gallery
            src = f.with_suffix('.webp')
            raw = src.read_bytes()
            rgb = decode(raw, w, h, decoder, 3)
            assert f'{sha(raw)}  {src.name}' in hashes
        else:
            row = rows[i-2]
            w, h = int(row['width']), int(row['height'])
            src = f.with_suffix('.png')
            raw = src.read_bytes()
            assert sha(raw) == row['png_sha256']
            im = Image.open(src)
            assert im.size == (w, h) and im.mode == 'RGB'
            rgb = im.tobytes()
        ppm = sha(f'P6\n{w} {h}\n255\n'.encode() + rgb)
        assert (f'{ppm}  {name}.ppm' in hashes if i < 2 else ppm == row['ppm_sha256']), (name, ppm)
        rgba = Image.frombytes('RGB', (w, h), rgb).convert('RGBA').tobytes()
        lossless = png(w, h, rgba)
        for ext, data in [('rgba', rgba), ('png', lossless)]:
            (inputs/f'{name}.{ext}').write_bytes(data)
        assert Image.open(inputs/f'{name}.png').tobytes() == rgba
        photos[name] = dict(width=w, height=h, source=sha(raw), url=f.with_suffix('.url').read_text(),
                            rgb=sha(rgb), ppm=ppm, rgba=sha(rgba), png=sha(lossless),
                            mapping={e: name + ('.png' if e == 'cwebp' else '.rgba') for e in ENTRIES})
    result = dict(revision=REV, review=sha(Path(__file__).read_bytes()), hosts=HOSTS,
                  refs={f.name: sha(f.read_bytes()) for f in refs.iterdir()}, photos=photos,
                  providers=['A','B'], phases=['F1','F2'], entries=ENTRIES,
                  counts={'D1':[104,52], 'D2':[104,52], 'S1':[78,26]},
                  primary=dict(config='main', repeat=1, sharp=1, quality=75, method=4, exact=0,
                               preprocessing=0, threads=0, metadata='none', lossless=0, matrix='WebP',
                               transfer='sRGB', depth=8))
    encoded = json.dumps(result, indent=2, sort_keys=True).encode() + b'\n'
    with (root/'roster.json').open('xb') as out:
        out.write(encoded)
    (root/'roster.json').chmod(0o444)
    print(sha(encoded), len(photos))


if __name__ == '__main__':
    lock(Path(sys.argv[1]))
