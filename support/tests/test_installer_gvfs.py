import subprocess
import unittest
from pathlib import Path


INSTALLER = (Path(__file__).resolve().parents[2] / "install.sh").read_text()


class InstallerTrash(unittest.TestCase):
    def test_gvfs_is_required(self):
        required = INSTALLER.split("PKG_REQUIRED=(", 1)[1].split(")", 1)[0]
        self.assertIn("gvfs", required.split())

    def resolve(self, *, skip=False, accept=True, installed=False, failure="batch"):
        start = INSTALLER.index('for p in "${WANTED[@]}"')
        end = INSTALLER.index('step "Installing the shell"', start)
        # Simulate an unrelated package breaking the repository transaction.
        script = """
            set -e
            SKIP_DEPS=$1
            accept=$2
            installed=$3
            failure=$4
            WANTED=(gvfs other)
            missing=()
            PKG_DOCK=()
            say() { :; }
            warn() { echo "$*"; }
            ask() { [[ $accept == 1 ]]; }
            have_pkg() { [[ $1 == gvfs && $installed == 1 ]]; }
            pacman() { [[ $1 == -Si ]]; }
            sudo() {
                echo "$*"
                [[ $failure != all ]] || return 1
                [[ $failure != batch || $* == 'pacman -S --needed --noconfirm gvfs' ]] || return 1
                installed=1
            }
        """
        return subprocess.check_output(
            ["bash", "-c", script + INSTALLER[start:end], "test",
             str(int(skip)), str(int(accept)), str(int(installed)), failure], text=True
        )

    def test_failed_batch_retries_missing_gvfs(self):
        self.assertIn("pacman -S --needed --noconfirm gvfs", self.resolve().splitlines())
        self.assertNotIn("gvfs", self.resolve(installed=True))

    def test_successful_batch_needs_no_retry(self):
        self.assertEqual(self.resolve(failure="none").splitlines(),
                         ["pacman -S --needed --noconfirm gvfs other"])

    def test_failed_retry_explains_missing_trash(self):
        self.assertIn("cannot open Trash without gvfs", self.resolve(failure="all"))

    def test_skipping_packages_only_warns(self):
        for output in (self.resolve(skip=True), self.resolve(accept=False)):
            self.assertNotIn("pacman -S", output)
            self.assertIn("Trash", output)
