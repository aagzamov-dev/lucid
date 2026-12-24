import os
from pathlib import Path
import subprocess
import tempfile
import time
import unittest


class GalleryDimensions(unittest.TestCase):
    def test_cached_preview_reports_original_size(self):
        scanner = Path(__file__).resolve().parents[2] / 'luciddocks/wallpaper-thumbs.sh'
        with tempfile.TemporaryDirectory() as home:
            pictures = Path(home) / "Images"
            pictures.mkdir()
            picture = pictures / "Test image.jpg"
            subprocess.run(["magick", "-size", "1920x1080", "xc:blue", picture], check=True)
            os.utime(picture, (1_700_000_000, 1_700_000_000))
            for _ in range(10):
                row = subprocess.check_output([scanner, pictures], env=dict(os.environ, HOME=home), text=True)
                if row.rstrip("\n").split("\t")[1]:
                    break
                time.sleep(0.1)
            columns = row.rstrip("\n").split("\t")
            self.assertEqual(columns[4], "1920x1080")
            self.assertEqual(float(columns[5]), 1_700_000_000)
