"""Public-source isolation, snapshot identity and release failure behavior."""
import hashlib
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest import mock
import zipfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
from flask import Flask
from event_runtime.license_support import create_source_download
from event_core.source_release import SourceReleaseError, PREFIX, read_source_files, source_archive


class CommunityLicenseTests(unittest.TestCase):
    def fixture(self, directory):
        root = Path(directory)
        for name in ("LICENSE", "backend/app.py", "frontend/static/ui.css"):
            path = root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("public", encoding="utf-8")
        self.manifest(root, ["LICENSE", "backend/app.py", "frontend/static/ui.css"])
        return root

    def manifest(self, root, files):
        (root / "source-manifest.json").write_text(json.dumps({"schema": 1, "version": "2.0.2-community", "files": files}), encoding="utf-8")

    def client(self, root=None):
        app = Flask(__name__)
        app.add_url_rule("/community-source", view_func=create_source_download(root))
        return app.test_client()

    def test_license_copies_and_noncommercial_hosting_exception(self):
        data = (ROOT / "LICENSE").read_bytes()
        for name in ("licenses/MMCL-1.0.txt", "frontend/static/community-license.txt"):
            self.assertEqual(data, (ROOT / name).read_bytes())
        self.assertIn("志愿者", data.decode())
        self.assertIn("不撤销、不追溯限制", data.decode())

    def test_unlisted_and_gitignored_python_markdown_and_live_data_never_enter_archive(self):
        with tempfile.TemporaryDirectory() as directory:
            root = self.fixture(directory)
            private = ["backend/local_settings.py", "docs/customer-notes.md", "frontend/static/private.js",
                       ".env", "config/event.json", ".local/match.db", "config/event.eventdraft"]
            (root / ".gitignore").write_text("backend/local_settings.py\ndocs/customer-notes.md\n", encoding="utf-8")
            for name in private:
                p = root / name
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_text("SYNTHETIC_PRIVATE_SENTINEL", encoding="utf-8")
            with zipfile.ZipFile(source_archive(root)) as archive:
                self.assertFalse(any("SYNTHETIC_PRIVATE_SENTINEL" in archive.read(n).decode(errors="ignore") for n in archive.namelist()))
                self.assertEqual(set(n.removeprefix(PREFIX) for n in archive.namelist()),
                                 {"LICENSE", "backend/app.py", "frontend/static/ui.css", "source-manifest.json", "SOURCE_SNAPSHOT.json"})

    def test_deterministic_archive_contains_verifiable_file_hashes(self):
        with tempfile.TemporaryDirectory() as directory:
            root = self.fixture(directory)
            first = source_archive(root).getvalue()
            self.assertEqual(first, source_archive(root).getvalue())
            with zipfile.ZipFile(io.BytesIO(first)) as archive:
                snapshot = json.loads(archive.read(PREFIX + "SOURCE_SNAPSHOT.json"))
                for name, digest in snapshot["files"].items():
                    self.assertEqual(digest, hashlib.sha256(archive.read(PREFIX + name)).hexdigest())

    def test_missing_inventory_fails_closed(self):
        with tempfile.TemporaryDirectory() as directory:
            self.assertEqual(self.client(directory).get('/community-source').status_code, 503)

    def test_unsafe_missing_and_duplicate_inventory_entries_are_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            root = self.fixture(directory)
            for name in ("../private.py", "/absolute.py", "C:/private.py", "backend/../LICENSE", "backend\\app.py",
                         ".env", "backend/data/passwords.py", "private.db", "missing.py", "source-manifest.json"):
                with self.subTest(name=name):
                    self.manifest(root, [name])
                    with self.assertRaises((SourceReleaseError, OSError)):
                        read_source_files(root)
            self.manifest(root, ["LICENSE", "LICENSE"])
            with self.assertRaises(SourceReleaseError):
                read_source_files(root)

    def test_linked_directory_is_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            root = self.fixture(directory)
            try:
                (root / "linked").symlink_to(root / "backend", target_is_directory=True)
            except OSError:
                self.skipTest("This Windows sandbox does not allow link creation")
            self.manifest(root, ["linked/app.py"])
            with self.assertRaises(SourceReleaseError):
                read_source_files(root)

    def test_linked_ancestor_detection_without_platform_link_privilege(self):
        with tempfile.TemporaryDirectory() as directory:
            root = self.fixture(directory)
            real = Path.is_symlink
            with mock.patch.object(Path, "is_symlink", lambda path: path == root / "backend" or real(path)):
                with self.assertRaises(SourceReleaseError):
                    read_source_files(root)

    def test_new_private_files_do_not_change_snapshot_and_modified_source_requires_restart(self):
        with tempfile.TemporaryDirectory() as directory:
            root = self.fixture(directory)
            client = self.client(root)
            first = client.get('/community-source').data
            (root / "backend/private.py").write_text("SYNTHETIC_PRIVATE_SENTINEL")
            self.assertEqual(client.get('/community-source').data, first)
            (root / "backend/app.py").write_text("new version")
            self.assertEqual(client.get('/community-source').status_code, 503)
            restarted = self.client(root).get('/community-source')
            self.assertEqual(restarted.status_code, 200)
            self.assertNotEqual(restarted.data, first)

    def test_inventory_changes_or_deleted_files_require_restart(self):
        with tempfile.TemporaryDirectory() as directory:
            root = self.fixture(directory)
            client = self.client(root)
            (root / "LICENSE").unlink()
            self.assertEqual(client.get('/community-source').status_code, 503)

    def test_frozen_archive_missing_tampered_or_wrong_binding_is_rejected(self):
        with tempfile.TemporaryDirectory() as directory, \
             mock.patch.object(sys, "frozen", True, create=True), \
             mock.patch.object(sys, "executable", str(Path(directory) / "EventRuntime.exe")), \
             mock.patch.object(sys, "_MEIPASS", str(Path(directory) / "_internal"), create=True), \
             mock.patch.object(sys, "_community_source_sha256", "wrong", create=True):
            root = Path(directory)
            self.assertEqual(self.client().get('/community-source').status_code, 503)
            source = root / "approved"
            source.mkdir()
            data = source_archive(self.fixture(source)).getvalue()
            archive = root / "SourceCode.zip"
            archive.write_bytes(data)
            resources = root / "_internal"
            resources.mkdir()
            (resources / "community-source.json").write_text(json.dumps({"archive_sha256": hashlib.sha256(data).hexdigest()}))
            self.assertEqual(self.client().get('/community-source').status_code, 503)
            with mock.patch.object(sys, "_community_source_sha256", hashlib.sha256(data).hexdigest()):
                client = self.client()
                self.assertEqual(client.get('/community-source').data, data)
                archive.write_bytes(b"tampered")
                self.assertEqual(client.get('/community-source').data, data)
                self.assertEqual(self.client().get('/community-source').status_code, 503)

    def test_invalid_zip_with_matching_hash_is_rejected(self):
        with tempfile.TemporaryDirectory() as directory, \
             mock.patch.object(sys, "frozen", True, create=True), \
             mock.patch.object(sys, "executable", str(Path(directory) / "EventRuntime.exe")), \
             mock.patch.object(sys, "_MEIPASS", str(Path(directory)), create=True), \
             mock.patch.object(sys, "_community_source_sha256", hashlib.sha256(b"not zip").hexdigest(), create=True):
            root = Path(directory)
            (root / "SourceCode.zip").write_bytes(b"not zip")
            (root / "community-source.json").write_text(json.dumps({"archive_sha256": hashlib.sha256(b"not zip").hexdigest()}))
            self.assertEqual(self.client().get('/community-source').status_code, 503)

    def test_malformed_frozen_metadata_fails_closed(self):
        with tempfile.TemporaryDirectory() as directory, \
             mock.patch.object(sys, "frozen", True, create=True), \
             mock.patch.object(sys, "executable", str(Path(directory) / "EventRuntime.exe")), \
             mock.patch.object(sys, "_MEIPASS", directory, create=True):
            root = Path(directory)
            (root / "community-source.json").write_text("[]")
            self.assertEqual(self.client().get('/community-source').status_code, 503)

    def test_checkout_download_is_public_and_matches_current_license(self):
        response = self.client(ROOT).get('/community-source')
        self.assertEqual(response.status_code, 200)
        with zipfile.ZipFile(io.BytesIO(response.data)) as archive:
            self.assertEqual(archive.read(PREFIX + "LICENSE"), (ROOT / "LICENSE").read_bytes())
            self.assertFalse(any(n.endswith(('.db', '.eventdraft')) for n in archive.namelist()))
