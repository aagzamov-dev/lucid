"""Exercise the native download helper's URL and media boundaries without a network."""
from pathlib import Path
import shlex
import shutil
import subprocess
import tempfile
import unittest


DOCKS = Path(__file__).resolve().parents[2] / "luciddocks"
PAGE = "https://wallpaperwaifu.com/vehicles/neon-night-bmw-street-racing-live-wallpaper-2914/"
DOWNLOAD = "https://go.wallpaperwaifu.com/download.php?video=abcDEF12%2F%2B"


class WaifuDownloadTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not shutil.which("g++") or not shutil.which("pkg-config"):
            raise unittest.SkipTest("Compiler and pkg-config are required")
        flags = subprocess.run(["pkg-config", "--cflags", "--libs", "Qt6WebEngineWidgets"],
                               capture_output=True, text=True)
        if flags.returncode:
            raise unittest.SkipTest("Qt6WebEngineWidgets is required")
        temporary = tempfile.TemporaryDirectory()
        cls.addClassCleanup(temporary.cleanup)
        scratch = Path(temporary.name)
        source = scratch / "validation.cpp"
        source.write_text(r'''
#define main browserMain
#include "waifu-download.cpp"
#undef main

int main(int argc, char **argv)
{
    if (argc == 2)
        return validMp4Header(QByteArray::fromHex(argv[1]), 128) ? 0 : 1;
    if (argc == 3) {
        const QUrl url(QString::fromUtf8(argv[2]), QUrl::StrictMode);
        return (QByteArray(argv[1]) == "page" ? wallpaperPage(url) : downloadEndpoint(url)) ? 0 : 1;
    }
    return 2;
}
''')
        cls.binary = scratch / "validation"
        subprocess.run(["g++", "-fPIC", "-std=c++20", "-I", DOCKS, source, "-o", cls.binary,
                        *shlex.split(flags.stdout)], check=True, capture_output=True, text=True)

    def accepts(self, *args):
        return subprocess.run([self.binary, *args], capture_output=True).returncode == 0

    def test_wallpaper_pages_reject_credentials_query_and_unrelated_paths(self):
        self.assertTrue(self.accepts("page", PAGE))
        for wrong in (PAGE.replace("https:", "http:"), PAGE + "?preview=1", PAGE + "#download",
                      PAGE.replace("wallpaperwaifu.com/", "wallpaperwaifu.com.example.org/"),
                      PAGE.replace("wallpaperwaifu.com/", "user@wallpaperwaifu.com/"),
                      PAGE.replace("vehicles/", "unknown/"), PAGE.replace("-2914/", "/"),
                      PAGE.replace("bmw", "%2fbmw")):
            with self.subTest(url=wrong):
                self.assertFalse(self.accepts("page", wrong))

    def test_download_endpoints_limit_origin_path_and_opaque_query(self):
        self.assertTrue(self.accepts("download", DOWNLOAD))
        for wrong in (DOWNLOAD.replace("go.wallpaperwaifu.com", "wallpaperwaifu.com"),
                      DOWNLOAD.replace("/download.php", "/other.php"),
                      DOWNLOAD.replace("?video=", "?url="), DOWNLOAD + "&video=second",
                      DOWNLOAD + "#download", DOWNLOAD.replace("abcDEF12", "http%3A%2F%2F")):
            with self.subTest(url=wrong):
                self.assertFalse(self.accepts("download", wrong))

    def test_mp4_container_rejects_wrong_brand_and_impossible_box_size(self):
        valid = bytes.fromhex("000000186674797069736f6d0000020069736f6d6d703432")
        self.assertTrue(self.accepts(valid.hex()))
        for wrong in (b"<html>not a video</html>", valid[:13],
                      valid[:8] + b"avif" + valid[12:16] + b"avifav01",
                      bytes.fromhex("00010000") + valid[4:]):
            with self.subTest(header=wrong):
                self.assertFalse(self.accepts(wrong.hex()))


if __name__ == "__main__":
    unittest.main()
