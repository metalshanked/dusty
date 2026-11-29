# Preparing a Dusty release

Use a fresh checkout of the intended release tag. Build the desktop packages using [the desktop build instructions](desktop/README.md). Build the Docker image for Linux AMD64 with `docker buildx build --platform linux/amd64 --load -t dusty:0.1.2 .`. On a shell with gzip, export it with `docker save dusty:0.1.2 | gzip > Dusty-0.1.2-docker-linux-amd64.tar.gz`.

The release directory contains these downloads:

- `Dusty-0.1.2-docker-linux-amd64.tar.gz`
- `Dusty-0.1.2-Windows-x64-Setup.exe`
- `Dusty-0.1.2-mac-arm64.zip`
- `Dusty-0.1.2-mac-x64.zip`
- `Dusty-0.1.2-source.zip`, exported with `git archive --prefix=dusty/ --format=zip v0.1.2` and the output redirected to the ZIP file in a binary-safe shell. In PowerShell, use `git archive --prefix=dusty/ --output=Dusty-0.1.2-source.zip v0.1.2`.
- `SHA256SUMS`, containing the SHA-256 digest of each of the five archives or installers above.

Generate the source archive from tracked files. Keep local settings, certificates, login sessions, household maps, captures and diagnostic reports outside the release directory. Inspect the unpacked installer, both Mac bundles and the Docker image layers before uploading a new build. Verify the checksums with `sha256sum -c SHA256SUMS` on Linux, `shasum -a 256 -c SHA256SUMS` on macOS, or `Get-FileHash -Algorithm SHA256` on Windows.

When ready to upload, push the reviewed commit and tag to the intended GitHub repository. From the directory containing the reviewed downloads, replace OWNER/REPO with that repository and run the following command. It creates an unpublished draft with an explicit list of assets.

```shell
gh release create v0.1.2 --repo OWNER/REPO --verify-tag --draft --title "Dusty 0.1.2" --notes-file RELEASE-NOTES.md Dusty-0.1.2-docker-linux-amd64.tar.gz Dusty-0.1.2-Windows-x64-Setup.exe Dusty-0.1.2-mac-arm64.zip Dusty-0.1.2-mac-x64.zip Dusty-0.1.2-source.zip SHA256SUMS
```

Review the draft and downloads before publishing. The Windows preview installer is unsigned. The local Mac preview bundles use ad-hoc signing and are unnotarized.
