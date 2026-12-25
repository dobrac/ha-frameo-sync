"""Synology Photos and Google Photos to one paired Frameo. No inbound network API."""
import hashlib
import http.cookiejar
import io
import json
import logging
import os
from pathlib import Path
import re
import select
import secrets
import sqlite3
import ssl
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
from contextlib import closing

from PIL import Image, ImageOps

clock = time.time
LOG = logging.getLogger("frameo")
DATA = Path("/data")
PAGE = 100
LOCAL = ("-net", "local", "-discover", "5s")
ACTIVE = ("sync", "mirror")
MAX_BYTES = 16 * 1024 * 1024
CA = Path("/config/nas-ca.crt")


class Problem(Exception):
    """Only messages safe for the app log."""


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


class Album:
    def __init__(self, url, password="", ca=CA):
        parsed = urllib.parse.urlsplit(url.strip())
        match = re.fullmatch(r"(/(?:[a-zA-Z0-9._~-]+/)*mo/sharing)/([A-Za-z0-9_-]+)/?", parsed.path)
        if (parsed.scheme != "https" or not parsed.hostname or parsed.username is not None
                or not match or ".." in parsed.path.split("/")):
            raise Problem("Use a direct HTTPS Synology album URL ending in /mo/sharing/CODE.")
        prefix, self.code = match.groups()
        self.api = f"https://{parsed.netloc}{prefix}/webapi/entry.cgi"
        self.source = hashlib.sha256((self.api + "/" + self.code).encode()).hexdigest()
        self.password = password
        context = ssl.create_default_context()
        if ca.exists():
            context.load_verify_locations(cafile=str(ca))
        self.cookies = http.cookiejar.CookieJar()
        self.http = urllib.request.build_opener(
            urllib.request.ProxyHandler({}), NoRedirect(),
            urllib.request.HTTPSHandler(context=context),
            urllib.request.HTTPCookieProcessor(self.cookies))

    def request(self, api, method, version=1, image=False, **fields):
        form = urllib.parse.urlencode(dict(api=api, method=method, version=version, **fields))
        headers = {} if method == "login" else {"X-SYNO-SHARING": self.code}
        req = urllib.request.Request(self.api + ("?" + form if image else ""),
                                     None if image else form.encode(), headers)
        try:
            with self.http.open(req, timeout=30) as resp:
                data = resp.read(MAX_BYTES + 1)
        except urllib.error.HTTPError as exc:
            raise Problem(f"NAS HTTP {exc.code} on {method}. Check the direct album URL.") from None
        except (OSError, urllib.error.URLError) as exc:
            if isinstance(getattr(exc, "reason", exc), ssl.SSLCertVerificationError):
                raise Problem("NAS certificate verification failed. Check hostname and CA.") from None
            raise Problem("NAS unreachable. Check DNS, HTTPS port and connectivity.") from None
        if len(data) > MAX_BYTES:
            raise Problem("NAS response exceeds 16 MiB.")
        if image and not data.lstrip().startswith(b"{"):
            return data
        try:
            result = json.loads(data)
        except ValueError:
            raise Problem("Expected Synology Photos JSON. Check the URL and reverse proxy.") from None
        if not isinstance(result, dict) or result.get("success") is not True or image:
            err = result.get("error", {}) if isinstance(result, dict) else {}
            code = err.get("code") if isinstance(err, dict) else None
            raise Problem(f"NAS {method} failed (DSM code {code if type(code) is int else 'unknown'}).")
        return result.get("data", {})

    def count(self):
        data = self.request("SYNO.Foto.Browse.Album", "get")
        albums = data.get("list") if isinstance(data, dict) else None
        if not isinstance(albums, list) or len(albums) != 1 or not isinstance(albums[0], dict):
            raise Problem("Cannot verify album metadata. No deletions.")
        total = albums[0].get("item_count")
        if type(total) is not int or total < 0:
            raise Problem("Missing album item count. No deletions.")
        return total

    def photos(self, verify=False):
        login = {"sharing_id": self.code}
        if self.password:
            login["password"] = json.dumps(self.password, ensure_ascii=False)
        self.request("SYNO.Core.Sharing.Login", "login", **login)
        if not any(c.name == "sharing_sid" and c.value for c in self.cookies):
            raise Problem("Missing album session cookie. Check sharing permissions and password.")
        expected = self.count() if verify else None
        offset, seen = 0, set()
        self.members = set()
        while True:
            result = self.request("SYNO.Foto.Browse.Item", "list", offset=offset, limit=PAGE,
                                  sort_by="takentime", sort_direction="asc",
                                  additional='["thumbnail"]', passphrase=self.code)
            rows = result.get("list") if isinstance(result, dict) else None
            if not isinstance(rows, list):
                raise Problem("Unexpected Synology Photos listing.")
            if not rows:
                break
            before = len(seen)
            for item in rows:
                key = (item.get("owner_user_id"), item["id"])
                if verify and (key in seen or type(key[1]) is not int
                               or type(key[0]) is not int or not item.get("type")):
                    raise Problem("Ambiguous album item or duplicate page. No deletions.")
                if key in seen:
                    continue
                seen.add(key)
                self.members.add(f"{key[0]}/{key[1]}")
                if item.get("type") == "photo" or (item.get("type") == "live"
                        and item.get("live_type", "photo") == "photo"):
                    yield f"{key[0]}/{key[1]}", item
            if len(seen) == before or offset > 500000:
                raise Problem("Album paging stalled or exceeded 500,000 items.")
            offset += len(rows)
            if len(rows) < PAGE:
                break

        if verify and (len(seen) != expected or self.count() != expected):
            raise Problem("Incomplete or changing album listing. No deletions.")

    def jpeg(self, item):
        thumb = (item.get("additional") or {}).get("thumbnail") or {}
        if not thumb.get("cache_key") or thumb.get("xl") in ("broken", "pending"):
            raise Problem("XL preview unavailable.")
        raw = self.request("SYNO.Foto.Thumbnail", "get", version=2, image=True,
                           _sharing_id=self.code, id=thumb.get("unit_id", item["id"]),
                           cache_key=thumb["cache_key"], type="unit", size="xl")
        return encode_jpeg(raw)


def encode_jpeg(raw):
    try:
        with Image.open(io.BytesIO(raw), formats=("JPEG", "PNG", "WEBP")) as img:
            if img.width * img.height > 24000000:
                raise Problem("Preview exceeds 24 megapixels.")
            img.thumbnail((2560, 2560), Image.Resampling.LANCZOS)
            clean = ImageOps.exif_transpose(img).convert("RGB")
            clean.info.clear()
            output = io.BytesIO()
            clean.save(output, "JPEG", quality=92)
            return output.getvalue()
    except (OSError, ValueError, Image.DecompressionBombError):
        raise Problem("Invalid or unsupported preview.") from None


class GoogleAlbum:
    """Read an anonymous link-shared album. Never use a user's Google session."""
    ORIGIN = "https://photos.google.com"
    SHORT = re.compile(r"https://photos\.app\.goo\.gl/[A-Za-z0-9_-]+/?(?:\?[^#\s]*)?")
    FULL = re.compile(r"https://photos\.google\.com/share/([A-Za-z0-9_-]+)/?\?[^#\s]+")
    IMAGE = re.compile(r"https://lh[0-9]+\.googleusercontent\.com/[A-Za-z0-9_./~-]+")
    DATA = re.compile(r"""AF_initDataCallback\(\s*\{\s*['"]?key['"]?\s*:\s*['"]ds:1['"][^{}]{0,512}?\bdata['"]?\s*:\s*""")
    RPC = "snAcKc"

    def __init__(self, url):
        self.http = urllib.request.build_opener(
            urllib.request.ProxyHandler({}), NoRedirect(),
            urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
        url = url.strip().split("#", 1)[0]
        if self.SHORT.fullmatch(url):
            url = self.expand(url)
        match = self.FULL.fullmatch(url)
        keys = urllib.parse.parse_qs(urllib.parse.urlsplit(url).query).get("key", [])
        if not match or len(keys) != 1 or not re.fullmatch(r"[a-zA-Z0-9_-]+", keys[0]):
            raise Problem("Use a Google Photos album share link that works when signed out.")
        self.album_id = match.group(1)
        self.key = keys[0]
        self.url = f"{self.ORIGIN}/share/{self.album_id}?key={self.key}&hl=en"
        self.source = "google:" + hashlib.sha256(self.url.encode()).hexdigest()

    def expand(self, url):
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        try:
            with self.http.open(req, timeout=20):
                pass
        except urllib.error.HTTPError as error:
            with error:
                if error.code in (301, 302, 303, 307, 308):
                    return error.headers.get("Location", "")
        except OSError:
            raise Problem("Google Photos short link unreachable.") from None
        raise Problem("Paste the expanded photos.google.com/share/ link from a signed-out browser.")

    def fetch(self, url, fields=None):
        headers = {"User-Agent": "Mozilla/5.0", "Accept-Language": "en-US,en;q=0.8"}
        body = None
        if fields is not None:
            headers.update({"Origin": self.ORIGIN, "Referer": self.ORIGIN + "/", "X-Same-Domain": "1"})
            body = urllib.parse.urlencode(fields).encode()
        try:
            req = urllib.request.Request(url, data=body, headers=headers)
            with self.http.open(req, timeout=30) as resp:
                data = resp.read(MAX_BYTES + 1)
        except urllib.error.HTTPError as error:
            with error:
                raise Problem(f"Google Photos HTTP {error.code}. Check link sharing and connectivity.") from None
        except OSError:
            raise Problem("Google Photos is unreachable.") from None
        if len(data) > MAX_BYTES:
            raise Problem("Google Photos response exceeds 16 MiB.")
        return data

    def next_page(self, cursor, html, page_no):
        query = {"rpcids": self.RPC, "source-path": "/share/" + self.album_id,
                 "hl": "en-US", "rt": "c", "_reqid": 100000 * page_no + 12345,
                 "soc-app": 165, "soc-platform": 1, "soc-device": 1}
        session = re.search(r'"FdrFJe"\s*:\s*"(-?\d+)"', html)
        build = re.search(r"boq_photosuiserver_[A-Za-z0-9._-]+", html)
        if session:
            query["f.sid"] = session[1]
        if build:
            query["bl"] = build[0]
        request = json.dumps([self.album_id, cursor, None, self.key])
        url = self.ORIGIN + "/_/PhotosUi/data/batchexecute?" + urllib.parse.urlencode(query)
        raw = self.fetch(url, {"f.req": json.dumps([[[self.RPC, request, None, "generic"]]])})
        text = raw.decode("utf-8")
        start = re.search(r'\[\s*\[\s*"wrb.fr"', text)
        if not start:
            raise Problem("Missing Google Photos continuation page.")
        envelope, _ = json.JSONDecoder().raw_decode(text, start.start())
        if envelope[0][:2] != ["wrb.fr", self.RPC]:
            raise Problem("Unexpected Google Photos continuation response.")
        return json.loads(envelope[0][2])

    def photos(self, verify=False):
        try:
            return self.read_album(verify)
        except (ValueError, KeyError, IndexError, TypeError, RecursionError):
            raise Problem("Unrecognized Google Photos page. Check the link or page format.") from None

    def read_album(self, verify):
        html = self.fetch(self.url).decode("utf-8")
        blocks = list(self.DATA.finditer(html))
        if len(blocks) != 1:
            raise Problem("Expected one shared album. Check for a login, consent or expired link.")
        page, _ = json.JSONDecoder().raw_decode(html, blocks[0].end())
        metadata = page[3] if len(page) > 3 else None
        count = metadata[21] if isinstance(metadata, list) and len(metadata) > 21 else None
        if type(count) is not int or count < 0:
            if verify:
                raise Problem("Google Photos did not supply a valid item count. Mirroring paused.")
            count = None
        members, cursors, photos = set(), set(), []
        while True:
            if not isinstance(page, list) or len(page) < 3:
                raise Problem("Incomplete Google Photos page.")
            rows, cursor = page[1:3]
            if rows is None and count == 0:
                rows = []
            if not isinstance(rows, list) or (not rows and (cursor or cursors)):
                raise Problem("Missing Google Photos items.")
            for row in rows:
                if not isinstance(row, list) or not re.fullmatch(r"[a-zA-Z0-9_-]{5,256}", row[0]):
                    raise Problem("Malformed Google Photos item.")
                uid = row[0]
                if uid in members:
                    raise Problem("Overlapping Google Photos pages. Try again later.")
                members.add(uid)
                if len(row) > 9 and isinstance(row[9], dict) and "76647426" in row[9]:
                    continue
                image = row[1][0]
                if not self.IMAGE.fullmatch(image):
                    raise Problem("Unexpected Google Photos image address.")
                photos.append((uid, image))
            if cursor is None or cursor == "":
                break
            if (not isinstance(cursor, str) or cursor in cursors or len(cursors) >= 500
                    or len(cursor) > 8192):
                raise Problem("Invalid or repeated Google Photos continuation.")
            cursors.add(cursor)
            page = self.next_page(cursor, html, len(cursors))
        if count is not None and count != len(members):
            raise Problem("Google Photos listing does not match the album count. Skipping this check.")
        self.members = members
        return photos

    def jpeg(self, item):
        if not self.IMAGE.fullmatch(item):
            raise Problem("Invalid Google Photos image address.")
        return encode_jpeg(self.fetch(item + "=w2560-h2560"))


def transfer_error(stderr):
    # Never include raw CLI output in logs. It can contain private frame details.
    if b"no frame is paired yet" in stderr:
        return "No paired frame in the saved configuration."
    if b"config:" in stderr or b"no default frame" in stderr or b"no frame named" in stderr:
        return "Could not load the saved Frameo pairing. Check your backup."
    if b"mdns: no matching service answered" in stderr:
        return "The paired frame did not answer discovery. Check frame power and multicast DNS."
    if b"mdns:" in stderr:
        return "Local discovery failed. Check multicast support on Home Assistant's network."
    if b"could not be reached on the local network" in stderr:
        return "Could not connect to the frame over the LAN. Check Wi-Fi isolation and pairing."
    if b"sending " in stderr:
        return "Connected to the frame but delivery was not confirmed. Check the frame before retrying."
    return "Frameo client error. Check the app version and temporary storage."


def client(config, *args):
    try:
        proc = subprocess.run(
            ["unframeo", "-config", str(config), "-timeout", "90s", *args],
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
            timeout=100, check=False,
            env={"PATH": os.environ["PATH"], "HOME": str(config.parent), "USER": "HomeAssistant"})
    except subprocess.TimeoutExpired:
        raise Problem("Frameo timed out. Check connectivity and the frame.") from None
    if proc.returncode:
        if args[0] == "pair":
            raise Problem("Pairing failed. Check internet access and use a fresh friend code.")
        if "permission" in args:
            raise Problem("Management permission failed. Retry authorize while at the frame.")
        if "delete" in args:
            raise Problem("Deletion unconfirmed. History retained. Check management permission and LAN.")
        raise Problem("Local transfer failed. " + transfer_error(proc.stderr))


def pair(root, code):
    config = root / "frame.json"
    if config.exists():
        return config
    digits = re.sub(r"[\s-]", "", str(code))
    if not re.fullmatch(r"[0-9]{6,16}", digits):
        raise Problem("Set the friend code from Add friend on the frame, then restart in test mode.")
    with tempfile.TemporaryDirectory(dir=root) as work:
        candidate = Path(work) / "frame.json"
        client(candidate, "pair", digits)
        if not candidate.is_file() or not candidate.stat().st_size:
            raise Problem("Pairing returned no configuration.")
        candidate.replace(config)
    LOG.info("Paired. Clear the friend code in Configuration.")
    return config


def send(config, jpeg, media_id):
    with tempfile.TemporaryDirectory() as work:
        path = Path(work) / "photo.jpg"
        path.write_bytes(jpeg)
        # unframeo treats every argument after "send" as a file or URL.
        client(config, *LOCAL, "-fit", "-id", str(media_id), "send", str(path))


def identity(config):
    return hashlib.sha256(config.read_bytes()).hexdigest()


def authorize(db, album, config):
    # No uploads or deletes in this mode. Check the album interface before prompting.
    list(album.photos(verify=True))
    with db:
        db.execute("DELETE FROM grants WHERE source=?", (album.source,))
        db.execute("UPDATE uploads SET missing=NULL WHERE source=?", (album.source,))
    LOG.info("Tap Allow on the frame within 90 seconds to grant photo management.")
    client(config, *LOCAL, "permission", "manage")
    with db:
        db.execute("INSERT INTO grants VALUES (?,?)", (album.source, identity(config)))
    LOG.info("Management authorized. Select mirror and restart to enable removals.")


def reconcile(db, album, config, grace, limit):
    """Only explicit IDs from acknowledged uploads on this pairing are eligible."""
    source = album.source
    paired = identity(config)
    if not db.execute("SELECT 1 FROM grants WHERE source=? AND pairing=?",
                      (source, paired)).fetchone():
        raise Problem("Select authorize and approve management on the frame before mirroring.")
    refs = {}
    for key, digest in db.execute("SELECT item,digest FROM sent WHERE source=?", (source,)):
        refs.setdefault(digest, set()).add(key)
    now = int(clock())
    eligible = []
    waiting = 0
    with db:
        records = db.execute("""SELECT digest,media_id,missing FROM uploads
            WHERE source=? AND pairing=? ORDER BY missing,media_id""", (source, paired)).fetchall()
        for digest, media_id, missing in records:
            if not refs.get(digest) or refs[digest] & album.members:
                if missing is not None:
                    db.execute("UPDATE uploads SET missing=NULL WHERE media_id=?", (media_id,))
            elif missing is None or now < missing:
                db.execute("UPDATE uploads SET missing=? WHERE media_id=?", (now, media_id))
                waiting += 1
            elif now - missing >= grace:
                eligible.append((digest, media_id))
            else:
                waiting += 1
    LOG.info("Removals pending grace period: %d. Eligible: %d.", waiting, len(eligible))
    if not eligible:
        return
    # Refresh the entire membership directly before the destructive batch. A changed
    # album can introduce a new duplicate, so wait for the next processing pass.
    prior = album.members
    list(album.photos(verify=True))
    if prior != album.members:
        with db:
            db.execute("UPDATE uploads SET missing=NULL WHERE source=?", (source,))
        raise Problem("Album changed during the check. Removal timers reset.")
    removed = 0
    for digest, media_id in eligible[:min(10, limit)]:
        if identity(config) != paired or type(media_id) is not int or media_id <= 0:
            raise Problem("Frame identity or media ID changed. Removal stopped.")
        client(config, *LOCAL, "delete", str(media_id))
        with db:
            db.execute("DELETE FROM uploads WHERE media_id=?", (media_id,))
            # A later re-add must upload under a fresh media ID.
            db.execute("DELETE FROM sent WHERE source=? AND digest=?", (source, digest))
        removed += 1
        LOG.info("Removed %d photo(s) from the frame this check.", removed)


def run(options, root=None):
    root = root or DATA
    mode = options["mode"]
    if mode not in ("preview", "test", "sync", "authorize", "mirror"):
        raise Problem("Unknown mode.")
    grace = options.get("delete_grace_minutes", 15)
    if type(grace) is not int or not 1 <= grace <= 10080:
        raise Problem("Deletion grace period must be between 1 and 10080 minutes.")
    config = root / "frame.json"
    limit = options["batch_size"]
    if type(limit) is not int or not 1 <= limit <= 100:
        raise Problem("Batch size must be 1 to 100.")
    if options.get("provider") == "google":
        album = GoogleAlbum(options["google_album_url"])
    else:
        album = Album(options["album_url"], options.get("album_password") or "")
    with closing(sqlite3.connect(root / "history.sqlite")) as db:
        db.executescript("""
            CREATE TABLE IF NOT EXISTS sent (source TEXT, item TEXT, digest TEXT,
                PRIMARY KEY (source,item));
            CREATE INDEX IF NOT EXISTS by_content ON sent(digest);
            CREATE TABLE IF NOT EXISTS deferred (source TEXT, item TEXT, tried INTEGER,
                PRIMARY KEY (source,item));
            CREATE TABLE IF NOT EXISTS tested (source TEXT PRIMARY KEY);
            CREATE TABLE IF NOT EXISTS grants (source TEXT PRIMARY KEY, pairing TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS uploads (
                source TEXT NOT NULL, digest TEXT NOT NULL, media_id INTEGER PRIMARY KEY,
                pairing TEXT NOT NULL, missing INTEGER, UNIQUE(source,digest));
            CREATE INDEX IF NOT EXISTS source_content ON sent(source,digest);
        """)
        tested = db.execute("SELECT 1 FROM tested WHERE source=?", (album.source,)).fetchone()
        if mode == "test" and tested:
            LOG.info("Test already completed for this album. Select sync to continue.")
            return 0
        if mode in (*ACTIVE, "authorize") and (not tested or not config.is_file()):
            raise Problem("Run test mode for this album and verify the photo on the frame first.")
        if mode == "authorize":
            authorize(db, album, config)
            return 0
        if mode == "mirror":
            if not db.execute("SELECT 1 FROM grants WHERE source=? AND pairing=?",
                              (album.source, identity(config))).fetchone():
                raise Problem("Select authorize and approve management on the frame before mirroring.")
        else:
            with db:
                db.execute("UPDATE uploads SET missing=NULL WHERE source=?", (album.source,))
        known = {row[0] for row in db.execute("SELECT item FROM sent WHERE source=?", (album.source,))}
        photos = list(album.photos(verify=mode == "mirror"))
        pending = [(key, item) for key, item in photos if key not in known]
        LOG.info("Found %d still photos, %d unseen album items.", len(photos), len(pending))
        if mode == "preview":
            if photos:
                album.jpeg((pending or photos)[0][1])
                LOG.info("Decoded one preview. No photos sent.")
            return 0
        # Move broken previews behind unseen ones so they cannot stall later photos.
        retries = dict(db.execute("SELECT item,tried FROM deferred WHERE source=?", (album.source,)))
        pending.sort(key=lambda row: retries.get(row[0], 0))
        sent = failures = processed = 0
        for key, item in pending:
            if sent >= (1 if mode == "test" else limit) or failures >= 10:
                break
            try:
                jpeg = album.jpeg(item)
            except Problem as exc:
                LOG.warning("Skipping a photo for this check. %s", exc)
                with db:
                    db.execute("INSERT OR REPLACE INTO deferred VALUES (?,?,?)",
                               (album.source, key, time.time_ns()))
                failures += 1
                continue
            digest = hashlib.sha256(jpeg).hexdigest()
            duplicate = db.execute("SELECT 1 FROM sent WHERE source=? AND digest=?",
                                   (album.source, digest)).fetchone()
            if not duplicate:
                config = pair(root, options.get("friend_code", ""))
                media_id = secrets.randbelow(2**63 - 1) + 1
                while db.execute("SELECT 1 FROM uploads WHERE media_id=?", (media_id,)).fetchone():
                    media_id = secrets.randbelow(2**63 - 1) + 1
                send(config, jpeg, media_id)
                sent += 1
            with db:
                db.execute("DELETE FROM deferred WHERE source=? AND item=?", (album.source, key))
                db.execute("INSERT INTO sent VALUES (?,?,?)", (album.source, key, digest))
                if not duplicate:
                    db.execute("INSERT INTO uploads VALUES (?,?,?,?,NULL)",
                               (album.source, digest, media_id, identity(config)))
                if mode == "test" and sent:
                    db.execute("INSERT INTO tested VALUES (?)", (album.source,))
            processed += 1
        if mode == "mirror":
            if processed == len(pending):
                reconcile(db, album, config, grace * 60, limit)
            else:
                # A pending item might be another reference to a previously sent copy.
                with db:
                    db.execute("UPDATE uploads SET missing=NULL WHERE source=?", (album.source,))
                LOG.warning("Removals paused until all pending photos have been processed.")
        LOG.info("Sent %d photos over the LAN. %d preview errors.", sent, failures)
        if mode == "test" and not sent:
            LOG.warning("Add a new photo with a usable preview, then restart to test.")
        return sent


def trigger(line):
    try:
        return json.loads(line) == {"command": "sync"}
    except ValueError:
        return False


def sources(options):
    jobs = []
    if options.get("album_url"):
        jobs.append(("Synology", dict(options, provider="synology")))
    if options.get("google_album_url"):
        jobs.append(("Google Photos", dict(options, provider="google",
                                          mode=options.get("google_mode", "preview"))))
    return jobs


def check_sources(jobs):
    for name, options in jobs:
        LOG.info("Checking %s in %s mode.", name, options["mode"])
        try:
            run(options)
        except Problem as exc:
            LOG.error("%s: %s", name, exc)
        except Exception as exc:
            LOG.error("%s: unexpected %s. Check options, storage and compatibility.",
                      name, type(exc).__name__)


def main():
    os.umask(0o077)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    options = json.loads((DATA / "options.json").read_text())
    jobs = sources(options)
    if not jobs:
        LOG.error("Set a Synology Photos or Google Photos album link in Configuration.")
        return
    active = [job for job in jobs if job[1]["mode"] in ACTIVE]
    interval = int(options["interval_minutes"]) * 60 if active else 0
    readable = [sys.stdin]
    LOG.info("Started in %s mode. Only local frame transfers are enabled.",
             ", ".join(job[1]["mode"] for job in jobs))
    check_sources([job for job in jobs if job not in active])
    due = bool(interval)
    while True:
        if due:
            check_sources(active)
        deadline = time.monotonic() + interval if interval else None
        due = False
        while not due:
            timeout = max(0, deadline - time.monotonic()) if deadline else None
            if not readable:
                time.sleep(timeout if deadline else 3600)
                due = bool(deadline)
            elif select.select(readable, [], [], timeout)[0]:
                # Supervisor sends a small JSON map. Accept a trailing newline or none.
                chunk = os.read(sys.stdin.fileno(), 4096)
                if not chunk:
                    readable.clear()
                else:
                    due = bool(active) and any(map(trigger, chunk.splitlines()))
            else:
                due = True


if __name__ == "__main__":
    main()
