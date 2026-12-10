"""The pixel size of the pictures a feed row shows (modules/web/attach.py image_size, sized): the page keeps the box of an
image before the file arrives, so a chat opened at its end is not pushed up by every picture that loads."""
import tests  # noqa: F401 — do not see the machine's settings, see tests/__init__.py
import io
import os
import struct
import tempfile
import unittest
import zlib

import platforms

from modules.web import attach


def png(w, h):
    def chunk(kind, body):
        return struct.pack(">I", len(body)) + kind + body + struct.pack(">I", zlib.crc32(kind + body))
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)) + chunk(b"IEND", b"")


def jpeg(w, h, orientation=None, order="II"):
    out = b"\xff\xd8"
    if orientation:
        e = lambda fmt, v: struct.pack(("<" if order == "II" else ">") + fmt, v)  # noqa: E731
        tiff = order.encode() + e("H", 42) + e("I", 8) + e("H", 1) + e("H", 0x0112) + e("H", 3) + e("I", 1) + e("H", orientation) + b"\0\0" + e("I", 0)
        body = b"Exif\0\0" + tiff
        out += b"\xff\xe1" + struct.pack(">H", len(body) + 2) + body
    out += b"\xff\xdb" + struct.pack(">H", 4) + b"\0\0"   # a table first: the frame header is not at the start
    return out + b"\xff\xc0" + struct.pack(">HBHHB", 11, 8, h, w, 1) + b"\0\0\0"


def gif(w, h):
    return b"GIF89a" + struct.pack("<HH", w, h) + b"\0\0\0"


def webp(kind, w, h):
    if kind == "VP8X":
        body = b"VP8X" + struct.pack("<I", 10) + b"\0\0\0\0" + (w - 1).to_bytes(3, "little") + (h - 1).to_bytes(3, "little")
    elif kind == "VP8L":
        body = b"VP8L" + struct.pack("<I", 5) + b"\x2f" + struct.pack("<I", (w - 1) | ((h - 1) << 14))
    else:
        body = b"VP8 " + struct.pack("<I", 10) + b"\0\0\0" + b"\x9d\x01\x2a" + struct.pack("<HH", w, h)
    return b"RIFF" + struct.pack("<I", len(body) + 4) + b"WEBP" + body


class ImageSize(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="imgsize-")
        self.addCleanup(platforms.current.rmtree, self.dir)

    def file(self, name, data):
        path = os.path.join(self.dir, name)
        with open(path, "wb") as f:
            f.write(data)
        return path

    def test_the_formats_a_chat_shows(self):
        for name, data, want in (("a.png", png(864, 204), (864, 204)), ("a.gif", gif(120, 80), (120, 80)),
                                 ("a.jpg", jpeg(400, 300), (400, 300)), ("x.webp", webp("VP8X", 640, 480), (640, 480)),
                                 ("l.webp", webp("VP8L", 33, 17), (33, 17)), ("v.webp", webp("VP8 ", 50, 60), (50, 60))):
            with self.subTest(name=name):
                self.assertEqual(attach.image_size(self.file(name, data)), want)

    def test_a_photo_taken_sideways_is_shown_turned_so_its_box_is_turned(self):
        for orientation, order, want in ((1, "II", (400, 300)), (3, "MM", (400, 300)), (6, "II", (300, 400)), (8, "MM", (300, 400))):
            with self.subTest(orientation=orientation):
                self.assertEqual(attach.image_size(self.file(f"o{orientation}.jpg", jpeg(400, 300, orientation, order))), want)

    def test_what_is_not_a_known_picture_has_no_size(self):
        for name, data in (("t.png", b"\x89PNG\r\n\x1a\n" + b"\0" * 8), ("n.txt", b"hello"), ("empty.png", b""),
                           ("cut.jpg", b"\xff\xd8\xff\xe0\x00"), ("huge.png", png(70000, 10))):
            with self.subTest(name=name):
                self.assertIsNone(attach.image_size(self.file(name, data)))
        self.assertIsNone(attach.image_size(os.path.join(self.dir, "missing.png")))

    def test_the_size_follows_the_file_when_it_is_replaced(self):
        path = self.file("a.png", png(10, 20))
        self.assertEqual(attach.image_size(path), (10, 20))
        self.file("a.png", png(30, 40) + b"\0")   # another size of the file: the remembered answer is not kept
        self.assertEqual(attach.image_size(path), (30, 40))

    def test_sized_rows_get_w_and_h_and_the_originals_are_left_alone(self):
        shot, other = self.file("s.png", png(864, 204)), self.file("d.pdf", b"%PDF")
        sent = {"kind": "file", "image": True, "path": shot}
        mine = {"kind": "in", "attachments": [{"path": shot, "mime": "image/png"}, {"path": other, "mime": "application/pdf"},
                                              {"path": os.path.join(self.dir, "gone.png"), "mime": "image/png"}]}
        plain = {"kind": "out", "text": "hi"}
        rows = [sent, mine, plain, {"kind": "file", "image": False, "path": other}]
        got = attach.sized(rows)
        self.assertIs(got, rows)
        self.assertEqual((got[0]["w"], got[0]["h"]), (864, 204))
        self.assertEqual([(f.get("w"), f.get("h")) for f in got[1]["attachments"]], [(864, 204), (None, None), (None, None)])
        self.assertIs(got[2], plain)
        self.assertNotIn("w", got[3])
        self.assertNotIn("w", sent, "a row the reader owns is replaced in the list, not edited")
        self.assertNotIn("w", mine["attachments"][0])


if __name__ == "__main__":
    unittest.main()
