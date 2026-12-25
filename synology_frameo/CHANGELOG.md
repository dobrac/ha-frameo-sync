# Changes

## 0.4.1

- Fix a photo ID option that the Frameo client treated as a filename, blocking uploads from both providers before contacting the frame.
- Distinguish pairing, discovery, connection and delivery errors without logging private client output.
- Test the upload command with the actual Frameo client during each image build.

Update in place to keep your pairing and history. If a test failed in 0.4.0, leave the album in test mode and start the updated app to retry.

## 0.4.0

- Add a Home Assistant app repository and installation links.
- Build and test ARM64 and AMD64 images on GitHub Actions.
- Load an optional private NAS CA certificate from the app's read-only configuration folder.

## 0.3.0

- Allow an independent Google Photos shared album alongside Synology Photos.

## 0.2.0

- Add optional mirroring with tracked media IDs and a deletion grace period.

## 0.1.0

- Send new Synology Photos previews to a locally paired Frameo.
