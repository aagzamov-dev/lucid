"""Check the Qt helper protocol without a network or live browser profile."""
import importlib.util
import io
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

SCRIPT = Path(__file__).resolve().parents[2] / "luciddocks/konachan_web.py"
spec = importlib.util.spec_from_file_location("konachan_web", SCRIPT)
konachan_web = importlib.util.module_from_spec(spec)
spec.loader.exec_module(konachan_web)


class BrowserTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.home = Path(temporary.name)
        env = patch.dict(os.environ, XDG_STATE_HOME=temporary.name)
        env.start()
        self.addCleanup(env.stop)
        helper = self.home / "fixture"
        helper.write_text("""#!/usr/bin/env python3
import json
import sys
from pathlib import Path
profile = Path(sys.argv[1])
marker = profile / "marker"
prefetched = ""
for line in sys.stdin:
    request = json.loads(line)
    if isinstance(request, dict):
        prefetched = request["prefetch"]
        assert prefetched == "original" and request["urls"] in (["sample"], ["sample-missing"])
        if request["urls"] == ["sample-missing"]:
            sys.stdout.buffer.write(b"ERR Missing sample\\n")
        else:
            sys.stdout.buffer.write(b"1\\ns")
    elif request == ["original"]:
        assert prefetched == "original"
        prefetched = ""
        sys.stdout.buffer.write(b"PROGRESS 1\\n1\\no")
    elif "batch" in line:
        sys.stdout.buffer.write(b"3\\nabcERR Missing image\\n2\\nde")
    elif "progress-error" in line:
        sys.stdout.buffer.write(b"PROGRESS 2\\nERR Interrupted\\n")
    elif "progress-invalid" in line:
        sys.stdout.buffer.write(b"PROGRESS 4\\n3\\nabc")
    elif "progress" in line:
        sys.stdout.buffer.write(b"PROGRESS 1\\nPROGRESS 3\\n3\\nabc")
    elif "short" in line:
        sys.stdout.buffer.write(b"3\\nab")
        break
    elif "error" in line:
        sys.stdout.buffer.write(b"ERR Verification required\\n")
    else:
        sys.stdout.buffer.write(b"1\\n1" if marker.exists() else b"1\\n0")
        marker.touch()
    sys.stdout.buffer.flush()
""")
        helper.chmod(0o700)
        binary = patch.object(konachan_web, "executable", return_value=helper)
        binary.start()
        self.addCleanup(binary.stop)

    def test_profile_survives_exit_without_retaining_the_process(self):
        for expected in (b"0", b"1"):
            browser = konachan_web.Browser()
            try:
                self.assertEqual(browser.fetch(["search"], 1), [expected])
            finally:
                browser.close()
            self.assertEqual(browser.process.returncode, 0)

    def test_failed_thumbnail_preserves_the_rest_of_the_batch(self):
        browser = konachan_web.Browser()
        self.addCleanup(browser.close)
        self.assertEqual(browser.fetch(["batch", "missing", "last"], 3), [b"abc", b"", b"de"])

    def test_original_progress_precedes_delivery_to_target(self):
        browser = konachan_web.Browser()
        self.addCleanup(browser.close)
        target = io.BytesIO()
        updates = []
        browser.fetch(["progress"], 3, target, progress=lambda done: updates.append((done, target.tell())))
        self.assertEqual(updates, [(1, 0), (3, 0)])
        self.assertEqual(target.getvalue(), b"abc")
        self.assertEqual(browser.fetch(["progress"], 3), [b"abc"])

    def test_sample_prefetch_preserves_original_when_sample_succeeds_or_fails(self):
        browser = konachan_web.Browser()
        self.addCleanup(browser.close)
        self.assertEqual(browser.fetch(["sample"], 1, prefetch="original"), [b"s"])
        self.assertEqual(browser.fetch(["original"], 1), [b"o"])
        with self.assertRaisesRegex(ValueError, "Missing sample"):
            browser.fetch(["sample-missing"], 1, prefetch="original")
        updates = []
        self.assertEqual(browser.fetch(["original"], 1, progress=updates.append), [b"o"])
        self.assertEqual(updates, [1])

    def test_progress_keeps_final_error_and_rejects_invalid_counts(self):
        browser = konachan_web.Browser()
        self.addCleanup(browser.close)
        updates = []
        with self.assertRaisesRegex(ValueError, "Interrupted"):
            browser.fetch(["progress-error"], 3, progress=updates.append)
        self.assertEqual(updates, [2])
        with self.assertRaisesRegex(ValueError, "invalid response"):
            browser.fetch(["progress-invalid"], 3)

    def test_original_failure_and_verification_errors(self):
        browser = konachan_web.Browser()
        self.addCleanup(browser.close)
        with self.assertRaisesRegex(ValueError, "Verification required"):
            browser.fetch(["error"], 10)
        with self.assertRaisesRegex(ValueError, "interrupted"):
            browser.fetch(["short"], 3, io.BytesIO())


if __name__ == "__main__":
    unittest.main()
