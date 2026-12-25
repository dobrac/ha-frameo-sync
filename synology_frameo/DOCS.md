# Synology and Google Photos to Frameo

This Home Assistant OS app sends still photos from one Google Photos album, one Synology Photos album, or both to the same Frameo. It includes existing photos. Each active album can add up to 10 photos per check by default. Checks run every 15 minutes.

Use **mirror** to add and remove photos automatically. Use **sync** for additions only. Each new source starts in **preview**. If you put the same image in both services, the frame can receive two copies. Removing an image from one album only affects the copy tracked for that album.

## Install or upgrade

1. [Add the Frameo Sync repository](https://my.home-assistant.io/redirect/supervisor_add_addon_repository/?repository_url=https%3A%2F%2Fgithub.com%2Fdobrac%2Fha-frameo-sync) and confirm **Add**. Alternatively, in **Settings → Apps → Install app → ⋮ → Repositories**, add `https://github.com/dobrac/ha-frameo-sync`.
2. [Open the app](https://my.home-assistant.io/redirect/supervisor_app/?app=409b81ba_synology_frameo) under **Frameo Sync** and select **Install**. Supported architectures are amd64 and aarch64. If it does not appear, check for updates and refresh the store.
3. For a NAS using a private CA, place only the public CA certificate in the app's configuration folder as `nas-ca.crt`. On the Samba share this is `app_configs/409b81ba_synology_frameo/nas-ca.crt` for the default URL. The container reads it at `/config/nas-ca.crt`. Use a matching DNS name. Never copy a private key.
4. Open **Configuration**. Save and restart after each mode change, then check **Log**.

**Moving from the local ZIP** creates a separate app. Stop the old instance, back up its data and keep it until you have tested the new one. Pairing and delivery history do not transfer automatically. Without migration, the new instance must be paired and can duplicate existing photos. It cannot remove uploads made by the old instance. Test with a separate album first. Normal updates from this same repository keep the app data.

## 1. Preview each source

Configure one or both album links. Each source has its own mode and history. The frame pairing, check interval and grace period are shared. Run setup for one album at a time. Any source already in sync or mirror mode will continue processing when you restart the app unless its interval is zero.

### Google Photos

1. Open a dedicated album in Google Photos. Add one disposable test image. Enable **Link sharing** for the album and copy its link. Turn **Collaborate** off if you are the only person who should add photos. **Anyone with the link can see the album.** Keep it private, including in backups.
2. Open the link in a signed-out browser window. It must show the album without a Google login. Paste the link into **Google Photos album link**. Accepted forms include `https://photos.app.goo.gl/EXAMPLE` and `https://photos.google.com/share/ALBUM?key=KEY`. If a short link opens an intermediate page, use the expanded address. Leave the Synology link empty for Google-only use.
3. Set **Google Photos mode** to **preview**, save and restart. Check the log for the expected number of still photos and “Decoded one preview.” No Google password, cookies from your browser or API key are needed. Do not enter any Google credentials in the Synology password field.
4. Proceed to step 2 using **Google Photos mode**. If the frame is already paired, leave the friend code blank. After test, choose **sync** to add photos only, or follow step 3 to mirror removals too.

This is an experimental reader for the Google Photos shared album web page. It uses internet access to fetch the album and its image previews. Private sign-in-only albums and your full library are unsupported. The app follows continuation pages and tracks stable media IDs instead of temporary download links. Video detection uses the page's metadata and can miss a video poster. A layout change, consent page or rate limit may interrupt sync. If the album count is unavailable, the app cannot authorize or mirror that album. Add-only mode can still work if the listing is readable.

### Synology Photos

In Synology Photos, create an album with one non-sensitive test photo. Share the **album itself** with a view-only link so future additions appear at the same address. Use a direct HTTPS address reachable from the Home Assistant host, such as `https://nas.example.org:5001/photo/mo/sharing/EXAMPLE` or `https://photos.example.org/mo/sharing/EXAMPLE`. Keep the actual prefix and port your Photos installation uses. Check that the link opens in a private browser window on the LAN without a DSM sign-in.

The link grants access to anyone who can reach the NAS and has the link and any required link password. Keep the link private. No port forwarding or new public NAS endpoint is needed. A LAN address alone does not disable any existing external access. Use a password-protected share when supported. Password support is experimental across DSM versions. Never enter a DSM user password. Account-only sharing, HTTP, redirects and QuickConnect short links are unsupported.

Set **Synology Photos album link** and the optional **Album link password**. Leave **Synology mode** at `preview`. Start the app. Check for the expected count and “Decoded one preview.” Preview does not pair or send. Check that you selected the right album before continuing.

## 2. Verify one delivery

For the first pairing, tap **Add friend** on the frame and enter its digits in **Frameo friend code**. Preserve leading zeros. For a second source, use the existing pairing. Select `test` for the album being set up, save and restart. Pairing uses the Frameo service and requires internet. Photo transfers use local discovery and will fail if the frame is unreachable on the LAN. There is no relay fallback for photos.

Check that exactly one photo appears on the intended frame. Clear the friend code in Configuration after pairing. A successful test is remembered for that album URL. Restarting test mode will not send another photo. If the test fails, fix the problem and restart the app in test mode. A saved pairing takes precedence over any new code.

## 3. Enable automatic additions and removals

1. While near the paired frame, select **authorize**, save and restart. The app checks whether it can verify the full album, then requests management access. If prompted, tap **Allow** on the frame within 90 seconds. Run authorize for each album you want to mirror. Check the log for “Management authorized.” This mode does not send or delete photos.
2. Select **mirror**, save and restart. Enable **Start on boot**. The frame grants broad management permission. The app restricts its delete commands to saved IDs of successful uploads for this pairing and album.
3. Try a disposable photo sent by this version. After it appears on the frame, remove it from that album. Look for “Removals pending grace period” on the next check. With the default timer and a caught-up album, allow about 15–30 minutes for removal. Adding the photo back after deletion sends a fresh copy.

Choose **sync** instead if you only want additions. It requires no management approval. Switching to sync stops future deletions but leaves any previously granted permission on the frame. Stop the app to pause all transfers.

### What mirror can remove

- **Deletion on the frame is permanent.** Emptying the album can eventually remove every tracked frame copy, including the test photo. The app never writes to Synology or Google Photos. Photos from other people, untracked uploads and photos sent by v0.1.0 are outside its deletion history.
- An item must be missing from at least two complete checks separated by **Minutes to wait before deletion** (default 15). The timer starts on the first observed absence. Reappearance at a check cancels a pending removal. Checks compare the number of unique entries, including videos, with the album count supplied by each service. A final fresh listing must still agree before the delete batch. A failed request or detected incomplete listing stops removals for that source.
- Identical converted images in this album share one frame copy. The app keeps it while any tracked reference remains. It pauses removals while unprocessed uploads or failed previews could contain another reference. Resolve persistent preview errors to resume deletions.
- Each album per run uploads at most the batch size and deletes at most the smaller of the batch size and 10. Large albums can take many checks. A failed delete retains its mapping for retry. A lost acknowledgement or manually deleted frame copy can cause repeated errors. Verify the frame before taking further action.
- The app checks at startup and waits the selected number of minutes after each run. Changing the album URL creates a separate history and requires a new test and authorization. The old album's uploads are left alone. Switching back to a previously authorized URL can resume its history.

### Optional Home Assistant automation

For a daily check instead of the built-in timer, set **Minutes between checks** to `0` in sync or mirror mode. This also suppresses the startup check. Create a Home Assistant automation using the supplied `automation.yaml` in **Edit in YAML**. Change the time as desired. Each action requests one batch per active album, so size it accordingly. The action also works for an extra manual check in either timed mode. The same sync command follows the selected mode. A daily schedule requires at least two daily checks for a removal.

```yaml
action: hassio.app_stdin
data:
  app: 409b81ba_synology_frameo
  input:
    command: sync
```

If your Home Assistant version uses older names, select **Write data to add-on stdin** and choose the installed app in the UI. Older YAML uses `hassio.addon_stdin` and the field `addon`. Verify the app slug in its page URL. The app ignores triggers in preview, test and authorize modes.

## Troubleshooting

| Symptom | What to check |
| --- | --- |
| App missing | Refresh the store, verify directory depth and check Supervisor logs. |
| Google Photos does not load | Verify the expanded link works while signed out. A login, consent prompt, link revocation or format change stops that source. |
| Google Photos count mismatch | Wait until album changes settle. Mirror pauses if the count is missing, pages overlap or totals differ. Check the preview count before continuing. |
| NAS certificate or connection error | Verify local DNS, the port, the TLS certificate chain, and the hostname. The app rejects redirects and untrusted certificates. |
| DSM login or missing cookie | Verify share expiry, the link password and the direct Photos URL. DSM changes can affect this unofficial API. |
| No usable image | Let Photos finish indexing and generating XL previews. Check with an ordinary JPEG. |
| Pairing failed | Confirm internet access and generate a fresh friend code on the intended frame. |
| Immediate local transfer failure in 0.4.0 | Update in place to 0.4.1 or later. Leave the album in test mode and start the app again. The saved pairing and history are reused. |
| Paired but delivery failed | Check Wi-Fi client isolation and multicast DNS between HA and the frame. The app uses host networking for mDNS. If you have separate VLANs, test on the same subnet first. |
| No management prompt | Check the log for a complete album scan. Confirm local discovery and pairing, restart authorize and watch the frame. The installed firmware must support management. |
| No removals | Check for mirror mode, pending uploads, missing XL previews, the grace period, DSM count errors, or uploads made before v0.2.0. A changed pairing file blocks removal of earlier uploads. |
| Removed the app's friend on the frame | Stop the app. To reset both pairing and history, reinstall with app data removed and pair again. This can resend old photos. Back up first. |

## Storage and compatibility

- The app converts Synology XL previews and Google Photos previews to JPEG, applies EXIF orientation and removes embedded metadata. It sends the still part of eligible Live Photos. It skips recognized videos. HEIC depends on the NAS generating a usable preview. Full originals and original capture dates are not transferred.
- Delivery history and the private frame identity live in the app's persistent `/data` directory. Protect Home Assistant backups and NAS access logs. The frame client receives a temporary JPEG path for uploads. Protect its identity file as a management credential. This app opens no web interface and requires no Home Assistant API token.
- The app records successful sends by album item and by the resulting JPEG digest. A changed image under the same ID is skipped. Previously deleted photos can be sent again. A crash or lost acknowledgement during a send can cause a repeat. Failed sends are retried on the next sync. Failed previews move behind other pending images.
- This is an unofficial integration. The image build installs [unframeo commit 4c5815e](https://github.com/borje/unframeo/commit/4c5815eb314e1fde80805724b7bf7db506bc24b5) as a separate CLI from its upstream Go module. It is licensed under GPL-3.0-or-later. Its source and binary are not bundled in the ZIP. Both the Frameo protocol and the Synology sharing API may change. The offline tests use substitutes for Google Photos, the NAS and the CLI. Verify the build status and test with a real frame before relying on automatic sync.

## References

- [Google Photos sharing controls](https://support.google.com/photos/answer/9789702)
- [Shared album pagination example](https://github.com/simonmiddleton/download-google-photos)
- [Shared album item and video metadata](https://github.com/vikas5914/google-photos-album-image-url-fetch)
- [Home Assistant local app installation](https://contributors.home-assistant.io/apps/first-app/)
- [Home Assistant stdin action](https://www.home-assistant.io/actions/hassio.app_stdin/)
- [Synology Photos sharing API examples](https://github.com/N4S4/synology-photos-api)
- [Synology Photos slideshow client](https://github.com/Caleb9/synology-photos-slideshow/blob/main/synology_photos_client.py)
- [Frameo client source and documentation](https://github.com/borje/unframeo)
