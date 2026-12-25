# Publishing Frameo Sync

## First push

Push the repository to the public GitHub repository `dobrac/ha-frameo-sync` on `main`. GitHub Actions uses its built-in token. No personal token, album links or pairing details belong in Actions secrets.

1. Open [Build and publish](https://github.com/dobrac/ha-frameo-sync/actions/workflows/build.yml). The automated tests run first. Native AMD64 and ARM64 runners then build and smoke-test both images. Only pushes or manual runs on the original main branch publish to GHCR.
2. When the [container package](https://github.com/users/dobrac/packages/container/ha-frameo-sync) first appears, open **Package settings → Change visibility → Public**. GitHub sets new packages to private even in public repositories. This makes the images, including their source archives, downloadable by anyone.
3. If the anonymous pull check failed while the package was private, choose **Re-run failed jobs**. Confirm that the last step succeeds before using the installation badge.
4. Open the repository badge and confirm **Add** in Home Assistant. Check that the store offers the expected version and install it. Verify preview, test on a real frame and then sync with a disposable album. For mirror testing, authorize the frame and remove just the test photo.

## Subsequent builds

Bump the quoted version in `synology_frameo/config.yaml` for each release. Keep it in the form `major.minor.patch`. GitHub Actions publishes the corresponding version and latest multi-platform tags after both native builds succeed. The store uses the exact version tag. A version can be visible in the store briefly before its image finishes publishing. Avoid reusing a version for different builds.

Installations and automations refer to the repository URL. A renamed repository, a different branch suffix, or a switch from local installation changes the app ID. Keep the URL stable.

The pipeline only tests software without live credentials. Review the upstream commit, notices and vendored contents when updating the Frameo client. Never post screenshots of credentials, album URLs, pairing files or unredacted logs.
