import io
import unittest

from PIL import Image

from safety.core import InputError
from safety.preprocess import preprocess_image
from safety.provider import MAX_IMAGE_BYTES


def _make_image_bytes(size, fmt="PNG", mode="RGB", noise=False, exif_orientation=None):
    img = Image.new(mode, size, color=(200, 120, 80) if mode == "RGB" else (200, 120, 80, 180))
    if noise:
        import os
        raw = os.urandom(size[0] * size[1] * 3)
        img = Image.frombytes("RGB", size, raw)
    buf = io.BytesIO()
    kwargs = {}
    if exif_orientation is not None:
        exif = img.getexif()
        exif[274] = exif_orientation
        kwargs["exif"] = exif.tobytes()
    img.save(buf, format=fmt, **kwargs)
    return buf.getvalue()


class PreprocessTests(unittest.TestCase):
    def test_small_valid_jpeg_passes_through_untouched(self):
        raw = _make_image_bytes((640, 480), fmt="JPEG")
        out, mime, info = preprocess_image(raw, filename="small.jpg")
        self.assertEqual(out, raw)
        self.assertEqual(mime, "image/jpeg")
        self.assertFalse(info["applied"])

    def test_oversized_image_over_6mb_is_compressed_under_limit(self):
        # 2600x1900 随机噪声 PNG 体积远超 6 MB
        raw = _make_image_bytes((2600, 1900), fmt="PNG", noise=True)
        self.assertGreater(len(raw), MAX_IMAGE_BYTES)
        out, mime, info = preprocess_image(raw, filename="huge.png")
        self.assertEqual(mime, "image/jpeg")
        self.assertTrue(info["applied"])
        self.assertLessEqual(len(out), MAX_IMAGE_BYTES)
        self.assertLessEqual(max(info["processed_size"]), 1600)

    def test_high_resolution_jpeg_is_resized_to_max_side(self):
        raw = _make_image_bytes((3200, 2400), fmt="JPEG")
        out, mime, info = preprocess_image(raw, filename="4k.jpg", max_side=1200)
        self.assertTrue(info["applied"])
        self.assertEqual(mime, "image/jpeg")
        self.assertEqual(info["processed_size"], [1200, 900])

    def test_webp_and_rgba_converted_to_jpeg(self):
        raw = _make_image_bytes((400, 300), fmt="WEBP", mode="RGBA")
        out, mime, info = preprocess_image(raw, filename="desk.webp")
        self.assertTrue(info["applied"])
        self.assertEqual(mime, "image/jpeg")
        self.assertTrue(out.startswith(b"\xff\xd8\xff"))

    def test_exif_orientation_is_transposed(self):
        # 宽 600 高 400 的图带 Orientation=6（顺时针旋转 90°）→ 矫正后应变为 400×600
        raw = _make_image_bytes((600, 400), fmt="JPEG", exif_orientation=6)
        out, mime, info = preprocess_image(raw, filename="rotated.jpg")
        self.assertTrue(info["applied"])
        self.assertEqual(info["processed_size"], [400, 600])
        self.assertTrue(any("EXIF" in s for s in info["steps"]))

    def test_invalid_bytes_rejected(self):
        with self.assertRaises(InputError):
            preprocess_image(b"not an image at all", filename="bad.jpg")


if __name__ == "__main__":
    unittest.main()
