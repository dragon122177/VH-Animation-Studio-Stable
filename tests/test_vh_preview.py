import unittest
from PIL import Image
from vh_engine.imaging.preview import alpha_summary, composite, contact_sheet


class PreviewTests(unittest.TestCase):
    def test_alpha(self):
        image = Image.new('RGBA', (3, 1))
        image.putdata([(255, 255, 255, 0), (200, 20, 20, 128), (255, 255, 255, 255)])
        self.assertEqual(alpha_summary(image), dict(width=3, height=1, clear=1, partial=1, opaque=1))
        before = image.tobytes()
        self.assertEqual(composite(image, 'dark').getpixel((2, 0)), (255, 255, 255))
        self.assertNotEqual(composite(image, 'dark').getpixel((0, 0)), (255, 255, 255))
        self.assertEqual(before, image.tobytes())

    def test_checker(self):
        out = composite(Image.new('RGBA', (4, 4)), tile=2)
        self.assertNotEqual(out.getpixel((0, 0)), out.getpixel((2, 0)))
        self.assertEqual(out.getpixel((0, 0)), out.getpixel((2, 2)))

    def test_sheet(self):
        first = Image.new('RGBA', (100, 200))
        second = Image.new('RGBA', (10, 20))
        out = contact_sheet([first, second], limit=(50, 100), gap=5)
        self.assertEqual(out.size, (65, 100))
        self.assertEqual(first.size, (100, 200))

    def test_invalid(self):
        with self.assertRaises(ValueError):
            contact_sheet([])
        with self.assertRaises(ValueError):
            composite(Image.new('RGBA', (1, 1)), tile=0)


if __name__ == '__main__':
    unittest.main()
