import os
import secrets
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from dusty.remember import LIFETIME, RememberedSession


class RememberTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.path = Path(self.directory.name) / "remembered-session.bin"
        self.store = RememberedSession(self.path)
        self.token = secrets.token_urlsafe(32)
        self.session = {"email": "fixture@example.invalid", "user_data": {"token": "private-sdk-session"}}

    def test_reopen_and_wrong_browser(self):
        expires = self.store.save(self.token, self.session)
        for private in (self.token, "fixture@example.invalid", "private-sdk-session"):
            self.assertNotIn(private.encode(), self.path.read_bytes())
        if os.name == "posix":
            self.assertEqual(self.path.stat().st_mode & 0o777, 0o600)
        self.assertIsNone(self.store.load(secrets.token_urlsafe(32)))
        self.assertIsNone(self.store.load("ø"))
        self.assertEqual(RememberedSession(self.path).load(self.token), (expires, self.session))

    def test_tampering_and_logout(self):
        self.store.save(self.token, self.session)
        data = bytearray(self.path.read_bytes())
        data[-1] ^= 1
        self.path.write_bytes(data)
        self.assertIsNone(self.store.load(self.token))
        self.store.clear()
        self.assertIsNone(self.store.load(self.token))

    def test_expiry_and_rotation(self):
        with patch("time.time", return_value=1000):
            self.assertEqual(self.store.save(self.token, self.session), 1000 + LIFETIME)
            new = secrets.token_urlsafe(32)
            self.store.save(new, self.session)
            self.assertIsNone(self.store.load(self.token))
        with patch("time.time", return_value=1000 + LIFETIME):
            self.assertIsNone(self.store.load(new))
            self.assertFalse(self.path.exists())
