"""Offline integration tests with an HTTPS Synology fixture and a fake CLI."""
import io
import json
import os
from pathlib import Path
import ssl
import sqlite3
from contextlib import closing
import sys
import subprocess
import tempfile
import threading
import time
import unittest
from unittest.mock import patch
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit

from PIL import Image
from synology_frameo import bridge


def row(n, kind="photo"):
    return {"id": n, "owner_user_id": 1, "type": kind, "additional": {
        "thumbnail": {"unit_id": n + 100, "cache_key": f"{n}_key", "xl": "ready"}}}


class NAS(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def reply(self, body, cookie=False):
        self.send_response(200)
        if cookie:
            self.send_header("Set-Cookie", "sharing_sid=session; Path=/; Secure; HttpOnly")
        self.end_headers()
        if isinstance(body, bytes):
            self.wfile.write(body)
        else:
            self.wfile.write(json.dumps({"success": True, "data": body}).encode())

    def authorized(self):
        return (self.headers.get("Cookie") == "sharing_sid=session" and
                self.headers.get("X-SYNO-SHARING") == "SecretAlbum")

    def do_POST(self):
        params = parse_qs(self.rfile.read(int(self.headers["Content-Length"])).decode())
        if self.path != "/photo/mo/sharing/webapi/entry.cgi":
            return self.send_error(404)
        if params["api"] == ["SYNO.Core.Sharing.Login"] and params["sharing_id"] == ["SecretAlbum"]:
            return self.reply({}, cookie=True)
        if self.authorized() and params["api"] == ["SYNO.Foto.Browse.Album"]:
            n = self.server.count
            return self.reply({"list": [{"item_count": len(self.server.rows) if n is None else n}]})
        if not self.authorized() or params["api"] != ["SYNO.Foto.Browse.Item"]:
            return self.send_error(403)
        k = int(params["offset"][0])
        self.reply({"list": self.server.rows[k:k + int(params["limit"][0])]})

    def do_GET(self):
        params = parse_qs(urlsplit(self.path).query)
        n = int(params["id"][0]) - 100
        if not (self.authorized() and params["api"] == ["SYNO.Foto.Thumbnail"]
                and params["size"] == ["xl"] and params["cache_key"] == [f"{n}_key"]
                and params["_sharing_id"] == ["SecretAlbum"]):
            return self.send_error(403)
        if n in self.server.broken:
            return self.reply(b"broken")
        buf = io.BytesIO()
        img = Image.new("RGB", (40, 20), (10, 40, 20 * (n % 10)))
        tags = Image.Exif()
        tags[274], tags[270] = 6, "private"
        img.save(buf, "JPEG", exif=tags)
        self.reply(buf.getvalue())


class BridgeTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        crt, key = [Path(tmp.name) / p for p in ("cert.pem", "key.pem")]
        subprocess.run(["openssl", "req", "-x509", "-nodes", "-newkey", "rsa:2048",
                        "-days", "1", "-subj", "/CN=localhost", "-addext",
                        "subjectAltName=IP:127.0.0.1", "-keyout", key, "-out", crt],
                       check=True, capture_output=True)
        server = ThreadingHTTPServer(("127.0.0.1", 0), NAS)
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        ctx.load_cert_chain(crt, key)
        server.socket = ctx.wrap_socket(server.socket, server_side=True)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        cls.server = server
        cls.addClassCleanup(server.server_close)
        cls.addClassCleanup(server.shutdown)
        cls.url = f"https://127.0.0.1:{server.server_port}/photo/mo/sharing/SecretAlbum"
        cls.crt = crt

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.server.rows = [row(1), row(2, "video"), row(3, "live"), row(4)]
        self.server.broken = set()
        self.server.count = None
        (self.root / "other-sender").touch()
        self.opts = {"mode": "preview", "album_url": self.url, "batch_size": 1,
                     "friend_code": "0123 4567", "interval_minutes": 15}
        exe = self.root / "unframeo"
        exe.write_text('''#!/usr/bin/env python3
from pathlib import Path
import sys
a = sys.argv[1:]
assert a[:1] == ["-config"] and a[2:4] == ["-timeout","90s"]
cfg = Path(a[1])
if a[4] == "pair":
    assert a[5] == "01234567"
    assert not (cfg.parent.parent / "badpair").exists()
    cfg.write_text("test identity")
else:
    assert a[4:8] == ["-net","local","-discover","5s"]
    assert cfg.read_text() == "test identity"
    assert not (cfg.parent / "offline").exists()
    if a[8:] == ["permission","manage"]:
        assert not (cfg.parent/"denied").exists()
        (cfg.parent/"allowed").touch()
        sys.exit(0)
    if a[8] == "delete":
        assert len(a) == 10 and (cfg.parent/"allowed").exists()
        target, = [f for f in cfg.parent.glob("received*.id") if f.read_text() == a[9]]
        target.with_suffix(".jpg").unlink()
        with (cfg.parent/"removed").open("a") as out:
            print(a[9],file=out)
        sys.exit(0)
    assert a[8:10] == ["-fit","-id"] and 0 < int(a[10]) < 2**63
    assert a[11:] == ["send", a[-1]] and Path(a[-1]).is_file()
    p = cfg.parent / ("received%d.jpg" % len(list(cfg.parent.glob("received*.id"))))
    p.with_suffix(".id").write_text(a[10])
    p.write_bytes(Path(a[-1]).read_bytes())
''')
        exe.chmod(0o700)
        self.enterContext(patch.dict(os.environ, {"PATH": str(self.root) + ":" + os.environ["PATH"],
                                                 "SSL_CERT_FILE": str(self.crt)}))
        self.enterContext(patch.object(bridge, "PAGE", 2))

    def check(self, mode):
        return bridge.run(dict(self.opts, mode=mode), self.root)

    def test_preview_paging_no_delivery(self):
        with self.assertLogs("frameo", level="INFO") as logs:
            self.assertEqual(self.check("preview"), 0)
        self.assertIn("Found 3 still photos", str(logs.output))
        self.assertNotIn("SecretAlbum", str(logs.output))
        self.assertFalse((self.root / "frame.json").exists())
        self.assertFalse(list(self.root.glob("received*.jpg")))

    def test_restart_incremental_no_deletions(self):
        self.assertEqual(self.check("test"), 1)
        with Image.open(self.root / "received0.jpg") as img:
            self.assertEqual(img.size, (20, 40))
            self.assertFalse(img.getexif())
        del self.opts["friend_code"]
        self.assertEqual(self.check("test"), 0)
        self.assertEqual(self.check("sync"), 1)
        self.assertEqual(self.check("sync"), 1)
        self.assertEqual(self.check("sync"), 0)
        self.server.rows = [row(11), row(5)]  # 11 has the same pixels as 1
        self.assertEqual(self.check("sync"), 1)
        self.assertEqual(len(list(self.root.glob("received*.jpg"))), 4)
        self.server.rows = [row(1)]
        self.assertEqual(self.check("sync"), 0)

    def test_requires_test_before_sync(self):
        with self.assertRaises(bridge.Problem):
            self.check("sync")
        self.check("test")
        self.opts["album_url"] += "B"
        with self.assertRaisesRegex(bridge.Problem, "test mode"):
            self.check("sync")

    def test_failed_delivery_retried(self):
        self.check("test")
        flag = self.root / "offline"
        flag.touch()
        with self.assertRaisesRegex(bridge.Problem, "Local transfer"):
            self.check("sync")
        flag.unlink()
        self.assertEqual(self.check("sync"), 1)

    def test_failed_pair_leaves_no_identity(self):
        (self.root / "badpair").touch()
        with self.assertRaisesRegex(bridge.Problem, "Pairing failed"):
            self.check("test")
        self.assertFalse((self.root / "frame.json").exists())

    def test_failed_test_reuses_pairing_and_retries_once(self):
        offline = self.root / "offline"
        offline.touch()
        with self.assertRaisesRegex(bridge.Problem, "Local transfer"):
            self.check("test")
        self.assertTrue((self.root / "frame.json").exists())
        del self.opts["friend_code"]
        offline.unlink()
        self.assertEqual(self.check("test"), 1)
        self.assertEqual(self.check("test"), 0)
        self.assertEqual(len(list(self.root.glob("received*.jpg"))), 1)

    def test_transfer_errors_keep_frame_details_private(self):
        for error, expected in (
            (b"mdns: no matching service answered", "discovery"),
            (b"could not be reached on the local network: refused", "LAN"),
            (b"sending photo.jpg: error", "delivery"),
            (b"config: invalid", "pairing"),
            (b"stat -id: no such file or directory", "client error"),
        ):
            result = subprocess.CompletedProcess([], 1, stderr=b"PrivateFrame 12345678 " + error)
            with self.subTest(error=error), patch.object(subprocess, "run", return_value=result):
                with self.assertRaisesRegex(bridge.Problem, expected) as caught:
                    bridge.send(self.root / "frame.json", b"test", 42)
                self.assertNotIn("PrivateFrame", str(caught.exception))
                self.assertNotIn("12345678", str(caught.exception))

    def test_bad_previews_do_not_block(self):
        self.server.rows = [row(n) for n in range(1,13)]
        self.server.broken = set(range(1,11))
        with self.assertLogs("frameo", level="WARNING"):
            self.assertEqual(self.check("test"), 0)
        self.assertEqual(self.check("test"), 1)

    def test_unauthorized_url(self):
        for url in ["http://nas/mo/sharing/token", "https://nas/photo/",
                    "https://u:p@nas/mo/sharing/token"]:
            with self.assertRaises(bridge.Problem):
                bridge.Album(url)

    def test_home_assistant_action(self):
        self.check("test")
        (self.root / "options.json").write_text(json.dumps(
            dict(self.opts, mode="sync", interval_minutes=0)))
        code = ("from synology_frameo import bridge; import sys; "
                "bridge.DATA=bridge.Path(sys.argv[1]); bridge.main()")
        with subprocess.Popen([sys.executable, "-c", code, str(self.root)],
                              stdin=subprocess.PIPE, stderr=subprocess.PIPE) as app:
            try:
                self.assertIn(b"Started in sync mode", app.stderr.readline())
                app.stdin.write(b'{"command":"sync"}')
                app.stdin.flush()
                for _ in range(100):
                    if (self.root / "received1.jpg").exists():
                        break
                    time.sleep(.05)
                self.assertTrue((self.root / "received1.jpg").exists())
            finally:
                app.terminate()
                app.wait(5)

    def test_untrusted_certificate(self):
        with patch.dict(os.environ, {"SSL_CERT_FILE": "/nonexistent"}):
            with self.assertRaisesRegex(bridge.Problem, "certificate"):
                self.check("preview")

    def advance(self, seconds=901):
        self.now += seconds

    def mirror_setup(self, rows=None):
        self.server.rows = [row(1)] if rows is None else rows
        self.check("test")
        self.check("authorize")
        self.check("mirror")
        self.now = 1800000000
        self.enterContext(patch.object(bridge, "clock", lambda: self.now))
        return (self.root / "received0.id").read_text()

    def test_removal_and_readd(self):
        media_id = self.mirror_setup()
        self.server.rows = []
        self.check("mirror")
        self.advance(899)
        self.check("mirror")
        self.assertFalse((self.root / "removed").exists())
        self.advance(1)
        self.check("mirror")
        self.assertEqual((self.root / "removed").read_text().split(), [media_id])
        self.assertTrue((self.root / "other-sender").exists())
        self.server.rows = [row(1)]
        self.assertEqual(self.check("mirror"), 1)
        self.assertNotEqual((self.root / "received1.id").read_text(), media_id)

    def test_selective_and_duplicate_removal(self):
        first = self.mirror_setup([row(1), row(11), row(3)])
        self.server.rows = [row(11), row(3)]
        self.check("mirror")
        self.advance()
        self.check("mirror")
        self.assertFalse((self.root / "removed").exists())
        self.server.rows = [row(3)]
        self.check("mirror")
        self.advance()
        self.check("mirror")
        self.assertEqual((self.root / "removed").read_text().split(), [first])
        self.assertTrue((self.root / "received1.jpg").exists())

    def test_return_cancels_pending(self):
        self.mirror_setup()
        self.server.rows = []
        self.check("mirror")
        self.advance()
        self.server.rows = [row(1)]
        self.assertEqual(self.check("mirror"), 0)
        self.server.rows = []
        self.check("mirror")
        self.assertFalse((self.root / "removed").exists())

    def test_partial_listing_and_duplicate_page(self):
        self.mirror_setup()
        self.server.rows = []
        self.check("mirror")
        self.advance()
        self.server.count = 1
        with self.assertRaisesRegex(bridge.Problem, "Incomplete"):
            self.check("mirror")
        self.server.count = 2
        self.server.rows = [row(2), row(2)]
        with self.assertRaisesRegex(bridge.Problem, "Ambiguous"):
            self.check("mirror")
        self.assertFalse((self.root / "removed").exists())

    def test_recheck_before_delete(self):
        self.mirror_setup()
        self.server.rows = []
        self.check("mirror")
        self.advance()
        old = bridge.Album.photos
        def changing(album, verify=False):
            yield from old(album, verify)
            self.server.rows = [row(1)]
        with patch.object(bridge.Album, "photos", changing):
            with self.assertRaisesRegex(bridge.Problem, "changed"):
                self.check("mirror")
        self.assertFalse((self.root / "removed").exists())

    def test_permission_and_pairing_boundaries(self):
        self.check("test")
        (self.root / "denied").touch()
        with self.assertRaisesRegex(bridge.Problem, "permission"):
            self.check("authorize")
        with self.assertRaisesRegex(bridge.Problem, "authorize"):
            self.check("mirror")
        (self.root / "denied").unlink()
        self.check("authorize")
        (self.root / "frame.json").write_text("different frame")
        with self.assertRaisesRegex(bridge.Problem, "authorize"):
            self.check("mirror")
        self.assertFalse((self.root / "removed").exists())

    def test_offline_delete_retried(self):
        first = self.mirror_setup()
        self.server.rows = []
        self.check("mirror")
        self.advance()
        (self.root / "offline").touch()
        with self.assertRaisesRegex(bridge.Problem, "unconfirmed"):
            self.check("mirror")
        (self.root / "offline").unlink()
        self.check("mirror")
        self.assertEqual((self.root / "removed").read_text().split(), [first])

    def test_legacy_upload_never_guessed(self):
        # Reproduce v0.1.0 schema and pairing with no stored media IDs.
        source = bridge.Album(self.url).source
        (self.root / "frame.json").write_text("test identity")
        with closing(sqlite3.connect(self.root / "history.sqlite")) as db, db:
            db.executescript("""
                CREATE TABLE sent (source TEXT, item TEXT, digest TEXT, PRIMARY KEY (source,item));
                CREATE TABLE tested (source TEXT PRIMARY KEY);
            """)
            db.execute("INSERT INTO sent VALUES (?,?,?)", (source, "1/1", "unknown"))
            db.execute("INSERT INTO tested VALUES (?)", (source,))
        self.server.rows = []
        self.check("authorize")
        self.check("mirror")
        with patch.object(bridge, "clock", lambda: int(time.time()) + 3600):
            self.check("mirror")
        self.assertFalse((self.root / "removed").exists())

    def test_bound_deletions_and_add_only_switch(self):
        self.mirror_setup([row(1),row(3)])
        self.server.rows = []
        self.check("mirror")
        self.advance()
        self.check("sync")
        self.check("mirror")
        self.assertFalse((self.root / "removed").exists())
        self.advance()
        self.check("mirror")
        self.assertEqual(len((self.root / "removed").read_text().split()), 1)
        self.check("mirror")
        self.assertEqual(len((self.root / "removed").read_text().split()), 2)


    GOOGLE = "https://photos.google.com/share/albumABC?key=privateTOKEN"

    def google_page(self, rows, total, cursor=None):
        metadata = [None] * 21 + [total]
        payload = json.dumps([None, rows, cursor, metadata])
        return ("<html><script>AF_initDataCallback({key: 'ds:1', hash: '2', data:"
                + payload + ", sideChannel: {}});</script></html>").encode()

    def google_row(self, uid="photo1", video=False):
        url = "https://lh3.googleusercontent.com/pw/" + uid
        return [uid, [url, 1024, 768], 123] + [None]*6 + [{"76647426": [1]} if video else {}]

    def google_jpeg(self):
        buf = io.BytesIO()
        Image.new("RGB", (36, 20), (10, 70, 50)).save(buf, "JPEG")
        return buf.getvalue()

    def test_google_resolve_and_reject_private_urls(self):
        short = "https://photos.app.goo.gl/short123"
        redirect = bridge.urllib.error.HTTPError(short, 302, "", {"Location": self.GOOGLE}, None)
        with patch.object(bridge.urllib.request.OpenerDirector, "open", side_effect=redirect):
            self.assertEqual(bridge.GoogleAlbum(short).source, bridge.GoogleAlbum(self.GOOGLE).source)
        for url in ("http://photos.google.com/share/album?key=k",
                    "https://photos.google.com/album/album",
                    "https://photos.google.com.evil.example/share/name?key=k",
                    "https://photos.google.com/share/name",
                    "https://photos.google.com/share/name?key=a&key=b"):
            with self.assertRaises(bridge.Problem):
                bridge.GoogleAlbum(url)

    def test_google_pagination_video_and_rotating_urls(self):
        album = bridge.GoogleAlbum(self.GOOGLE)
        initial = self.google_page([self.google_row()], 3, "more")
        second = [None, [self.google_row("photo2"), self.google_row("video1", True)], None]
        response = (")]}'\n42\n" + json.dumps([["wrb.fr", "snAcKc", json.dumps(second)]])).encode()
        with patch.object(album, "fetch", side_effect=[initial, response]) as fetch:
            self.assertEqual([x[0] for x in album.photos(verify=True)], ["photo1", "photo2"])
            self.assertEqual(album.members, {"photo1", "photo2", "video1"})
            body = json.loads(fetch.call_args.args[1]["f.req"])
            self.assertEqual(json.loads(body[0][0][1]), ["albumABC", "more", None, "privateTOKEN"])
        changed = self.google_row()
        changed[1][0] += "rotated"
        with patch.object(album, "fetch", return_value=self.google_page([changed], 1)):
            self.assertEqual(album.photos(True)[0][0], "photo1")

    def test_google_incomplete_listing_stops_mirror(self):
        album = bridge.GoogleAlbum(self.GOOGLE)
        invalid = self.google_row()
        invalid[1][0] = "https://unrelated.example/image"
        for page in [b"<html>Sign in</html>", self.google_page([], None),
                     self.google_page([self.google_row()], 2),
                     self.google_page([self.google_row()]*2, 2),
                     self.google_page([invalid], 1),
                     self.google_page([self.google_row()], 2, "more")]:
            with patch.object(album, "fetch", side_effect=[page, b"not an album"]):
                with self.assertRaises(bridge.Problem):
                    album.photos(True)

    def test_google_only_and_isolated_mirror(self):
        self.check("test")
        syn_id = (self.root / "received0.id").read_text()
        cfg = {"google_album_url": self.GOOGLE, "batch_size": 1, "google_mode": "test"}
        [(name, job)] = bridge.sources(cfg)
        self.assertEqual(name, "Google Photos")
        page = self.google_page([self.google_row()], 1)
        with patch.object(bridge.GoogleAlbum, "fetch", side_effect=[page, self.google_jpeg()]):
            self.assertEqual(bridge.run(job, self.root), 1)
        google_id = (self.root / "received1.id").read_text()
        self.assertNotEqual(google_id, syn_id)
        with patch.object(bridge.GoogleAlbum, "fetch", return_value=page):
            bridge.run(dict(job, mode="authorize"), self.root)
            self.assertEqual(bridge.run(dict(job, mode="mirror"), self.root), 0)
        empty = self.google_page([], 0)
        with patch.object(bridge.GoogleAlbum, "fetch", return_value=empty):
            bridge.run(dict(job, mode="mirror"), self.root)
        with patch.object(bridge, "clock", lambda: int(time.time()) + 901):
            with patch.object(bridge.GoogleAlbum, "fetch", return_value=self.google_page([], 1)):
                with self.assertRaises(bridge.Problem):
                    bridge.run(dict(job, mode="mirror"), self.root)
            self.assertFalse((self.root / "removed").exists())
            with patch.object(bridge.GoogleAlbum, "fetch", return_value=empty):
                bridge.run(dict(job, mode="mirror"), self.root)
        self.assertEqual((self.root / "removed").read_text().split(), [google_id])
        self.assertTrue((self.root / "received0.jpg").exists())

    def test_google_failure_keeps_synology_running(self):
        jobs = bridge.sources(dict(self.opts, mode="test", google_album_url=self.GOOGLE))
        self.assertEqual([job["mode"] for _, job in jobs], ["test", "preview"])
        with patch.object(bridge, "DATA", self.root), self.assertLogs("frameo", level="INFO") as log:
            with patch.object(bridge.GoogleAlbum, "fetch", return_value=b"Sign in"):
                bridge.check_sources(list(reversed(jobs)))
        self.assertTrue((self.root / "received0.jpg").exists())
        self.assertIn("Google Photos", str(log.output))
        self.assertNotIn("privateTOKEN", str(log.output))

    def test_triggers(self):
        self.assertTrue(bridge.trigger('{"command":"sync"}'))
        for line in ["", "sync", "{}", '{"command":"delete"}']:
            self.assertFalse(bridge.trigger(line))


if __name__ == "__main__":
    unittest.main()
