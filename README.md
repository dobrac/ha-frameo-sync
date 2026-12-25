# Frameo Sync for Home Assistant OS

Send photos from a Synology Photos album, a Google Photos album, or both to one paired Frameo over the local network.

[![Add this repository to Home Assistant](https://my.home-assistant.io/badges/supervisor_add_addon_repository.svg)](https://my.home-assistant.io/redirect/supervisor_add_addon_repository/?repository_url=https%3A%2F%2Fgithub.com%2Fdobrac%2Fha-frameo-sync)
[![Build and publish](https://github.com/dobrac/ha-frameo-sync/actions/workflows/build.yml/badge.svg)](https://github.com/dobrac/ha-frameo-sync/actions/workflows/build.yml)

**Experimental community app.** The offline tests use simulated devices. Start with a small album and check delivery on your frame before enabling permanent deletion. The app uses unofficial interfaces that may change.

## Install

1. Tap **Add this repository to Home Assistant** above and confirm **Add** in your Home Assistant instance.
2. [Open Frameo Sync in the app store](https://my.home-assistant.io/redirect/supervisor_app/?app=409b81ba_synology_frameo) and select **Install**. Supported devices use ARM64 or AMD64.
3. Open **Configuration**, paste a shared album link and select **preview**. Save, start the app and check **Log**.
4. Enter a friend code from the frame, switch to **test** and restart. After the test photo arrives, clear the code and select **sync** to send additions. Enable **Start on boot**.

If you prefer manual setup, go to **Settings → Apps → Install app → ⋮ → Repositories** and add `https://github.com/dobrac/ha-frameo-sync`. Check for updates and refresh the store.

See the [setup guide](synology_frameo/DOCS.md) for private NAS certificates, optional mirroring, troubleshooting and the [Home Assistant automation](automation.yaml). A local installation has its own data. Stop it before trying the store app to prevent duplicate uploads.

## Choose a mode per album

| Mode | Behavior |
| --- | --- |
| Preview | Read the album and decode one image without sending. |
| Test | Send one photo and remember the successful test. |
| Sync | Copy new photos, including the existing backlog. |
| Authorize | Request management permission on the frame. |
| Mirror | Sync additions and permanently delete copies the app tracked for this album after a grace period. |

The default is ten uploads per album every 15 minutes. Mirror requires two verified scans at least 15 minutes apart and a final membership check. If a listing fails verification, removal pauses for that source. Deleting the contents of an album can remove all its tracked copies. The app never writes to the source albums.

## Privacy and network access

- Keep share links, passwords, friend codes and the contents of `/data` out of Git and issue reports. Anyone with a Google Photos sharing link may see the album.
- Host networking enables local multicast discovery. Pairing requires internet access. Google Photos uses the internet. Photo delivery and frame management use the local network. No incoming web service or Home Assistant API token is required.
- The two albums have separate histories, so the same photo in both can be sent twice. Videos are skipped where recognized. The app sends JPEG previews and removes EXIF metadata.

## Development

On Linux with Python 3.12+, Pillow, PyYAML and OpenSSL, run the following from the repository root.

```sh
python3 scripts/check.py
python3 -m unittest discover -s tests -v
docker build -t frameo-sync:test synology_frameo
docker run --rm --network none frameo-sync:test unframeo help
```

[Build and release notes](RELEASING.md) cover first publication and anonymous access checks.

## License and dependencies

GPL-3.0-or-later. See [LICENSE](LICENSE) and [NOTICE](synology_frameo/NOTICE). The image includes the separate [unframeo CLI](https://github.com/borje/unframeo/tree/4c5815eb314e1fde80805724b7bf7db506bc24b5). Each image ships the matching application source, vendored Go dependencies, build recipe and upstream notices in `/usr/share/frameo-sync/source.tar.gz`. Extract them with `docker run --rm --network none ghcr.io/dobrac/ha-frameo-sync:0.4.1 cat /usr/share/frameo-sync/source.tar.gz > source.tar.gz`, substituting the desired version.

Independent project. Frameo, Google, Synology and Home Assistant are trademarks of their respective owners.
