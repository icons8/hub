"""A picture's thumbnail where there is no sips (Linux, Windows): by the ffmpeg voice uses, when the machine has one
(modules/files/imgthumb.py); without one the original goes, as before."""
import tests  # noqa: F401 — do not see the machine's settings
import os
import random
import struct
import subprocess
import tempfile
import unittest
import zlib
from unittest import mock

import platforms
from modules.files import imgthumb
from modules.files import server as files_server


def png(path, w, h, alpha=False, noise=True):
    """A png of w×h: noise (it does not compress, as a screenshot's photo does not) or one colour."""
    rnd = random.Random(7)
    px = 4 if alpha else 3
    rows = b"".join(b"\0" + (bytes(rnd.getrandbits(8) for _ in range(w * px)) if noise else b"\x80" * (w * px))
                    for _ in range(h))

    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))
    with open(path, "wb") as f:
        f.write(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 6 if alpha else 2, 0, 0, 0))
                + chunk(b"IDAT", zlib.compress(rows)) + chunk(b"IEND", b""))
    return path


def ffmpeg_reads_png():
    """What the test with a real ffmpeg asks of it: a PNG decoder (a build without zlib has none) and the JPEG encoder
    of the copy."""
    if not imgthumb.has_ffmpeg("ffmpeg"):
        return False

    def names(flag):
        out = subprocess.run(["ffmpeg", "-hide_banner", flag], capture_output=True, text=True, timeout=30).stdout
        return {words[1] for words in map(str.split, out.splitlines()) if len(words) > 1}
    return "png" in names("-decoders") and "mjpeg" in names("-encoders")


class Thumb(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="imgthumb-")
        self.addCleanup(platforms.current.rmtree, self.dir)
        self.state = os.path.join(self.dir, "state")
        self.runs = []

    def fake(self, cmd, **_):   # the fake ffmpeg writes a small jpeg or png where it was told
        self.runs.append(cmd)
        with open(cmd[-1], "wb") as f:
            f.write(b"\x89PNG small" if "png" in cmd[cmd.index("-c:v") + 1] else b"\xff\xd8 small")
        return subprocess.CompletedProcess(cmd, 0, b"", b"")

    def thumb(self, path, w=480, ff="/x/ffmpeg", has=True):
        with mock.patch.object(files_server.shutil, "which", return_value=None), \
                mock.patch.object(imgthumb, "has_ffmpeg", return_value=has), \
                mock.patch.object(imgthumb.subprocess, "run", side_effect=self.fake):
            return files_server.thumbnail(self.state, path, w, ff)

    def test_no_ffmpeg_gives_the_original_as_before(self):
        pic = png(os.path.join(self.dir, "a.png"), 900, 20)
        self.assertIsNone(self.thumb(pic, has=False))
        self.assertIsNone(self.thumb(pic, ff=None, has=False))
        self.assertEqual(self.runs, [])

    def test_a_wide_picture_is_scaled_by_ffmpeg_with_its_decoders_only(self):
        pic = png(os.path.join(self.dir, "a.png"), 900, 20)
        out, st = self.thumb(pic)
        self.assertEqual((os.path.basename(out)[-8:], files_server.thumb_px(out), st.st_size), ("-480.jpg", 480, os.path.getsize(pic)))
        (cmd,) = self.runs
        self.assertEqual(cmd[cmd.index("-codec_whitelist") + 1], "png,mjpeg,webp")
        self.assertEqual(cmd[cmd.index("-f") + 1], "png_pipe")   # the demuxer named by the content, not guessed
        self.assertEqual(cmd[cmd.index("-protocol_whitelist") + 1], "file")
        # the decoder's own limit, before the input: a bitstream larger than its header says is refused by ffmpeg
        self.assertLess(cmd.index("-max_pixels"), cmd.index("-i"))
        self.assertEqual(int(cmd[cmd.index("-max_pixels") + 1]), files_server.THUMB_PIXELS)
        self.assertEqual(self.thumb(pic)[0], out)   # the copy again: no second run
        self.assertEqual(len(self.runs), 1)

    def test_transparency_keeps_a_png(self):
        out, _ = self.thumb(png(os.path.join(self.dir, "a.png"), 900, 20, alpha=True))
        self.assertTrue(out.endswith("-480.png"), out)

    def test_what_is_not_run_at_all(self):
        narrow = png(os.path.join(self.dir, "narrow.png"), 300, 20)
        huge = os.path.join(self.dir, "huge.png")   # a header saying 20000×20000: never handed to ffmpeg
        with open(narrow, "rb") as f, open(huge, "wb") as g:
            head = bytearray(f.read())
            head[16:24] = struct.pack(">II", 20000, 20000)
            g.write(head)
        named = os.path.join(self.dir, "fake.png")   # a text named .png
        with open(named, "w") as f:
            f.write("not a picture\n")
        short = os.path.join(self.dir, "short.png")   # cut short after its signature and chunk name (still being written)
        with open(short, "wb") as f:
            f.write(b"\x89PNG\r\n\x1a\n\0\0\0\x0dIHDR\0\0")
        mirrored = os.path.join(self.dir, "upside.jpg")   # EXIF orientation 3: the browser turns it, ffmpeg would not
        exif = b"MM\0*\0\0\0\x08\0\x01" + b"\x01\x12\0\x03\0\0\0\x01\0\x03\0\0" + b"\0\0\0\0"
        app1 = b"Exif\0\0" + exif
        with open(mirrored, "wb") as f:
            f.write(b"\xff\xd8\xff\xe1" + struct.pack(">H", len(app1) + 2) + app1
                    + b"\xff\xc0\x00\x11\x08" + struct.pack(">HH", 20, 900) + b"\x03" + b"\0" * 9)
        self.assertIsNone(imgthumb.header(short))
        cut = os.path.join(self.dir, "cut.webp")   # a VP8X header cut before its sizes: no made-up width
        with open(cut, "wb") as f:
            f.write(b"RIFF\0\0\0\0WEBPVP8X\0\0\0\0\x10\0\0\0\x83\x03")
        self.assertIsNone(imgthumb.header(cut))
        self.assertIsNone(imgthumb.header(mirrored))
        for path in (narrow, huge, named, short, mirrored):
            self.assertIsNone(self.thumb(path), path)
        self.assertEqual(self.runs, [])

    def test_the_header_of_a_webp_and_a_jpeg(self):
        vp8x = b"RIFF\0\0\0\0WEBPVP8X" + b"\0\0\0\0" + bytes([0x10, 0, 0, 0]) + (899).to_bytes(3, "little") + (19).to_bytes(3, "little")
        web = os.path.join(self.dir, "a.webp")
        with open(web, "wb") as f:
            f.write(vp8x)
        self.assertEqual(imgthumb.header(web), ("webp_pipe", 900, 20, True))
        jpg = os.path.join(self.dir, "a.jpg")   # SOI, then a baseline frame header: 20 high, 900 wide
        with open(jpg, "wb") as f:
            f.write(b"\xff\xd8\xff\xc0\x00\x11\x08" + struct.pack(">HH", 20, 900) + b"\x03" + b"\0" * 9)
        self.assertEqual(imgthumb.header(jpg), ("jpeg_pipe", 900, 20, False))

    @unittest.skipUnless(ffmpeg_reads_png(), "needs an ffmpeg that reads PNG")
    def test_a_real_ffmpeg_makes_a_smaller_copy(self):
        pic = png(os.path.join(self.dir, "shot.png"), 960, 300)
        with mock.patch.object(imgthumb.Scaler, "pick", classmethod(lambda cls, ff: cls(ff))):   # as where there is no sips
            got = files_server.thumbnail(self.state, pic, 480, "ffmpeg")
        self.assertIsNotNone(got)
        self.assertLess(os.path.getsize(got[0]), os.path.getsize(pic) / 3)
        with open(got[0], "rb") as f:
            self.assertEqual(f.read(3), b"\xff\xd8\xff")
        self.assertEqual(files_server.jpeg_width(got[0]), 480)


if __name__ == "__main__":
    unittest.main()
