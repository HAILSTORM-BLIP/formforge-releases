# FormForge Android development releases

Signed Android builds for authorized FormForge testers.

- [Latest build and license](https://github.com/HAILSTORM-BLIP/formforge-releases/releases/latest)
- [Download the latest APK](https://github.com/HAILSTORM-BLIP/formforge-releases/releases/latest/download/FORMFORGE.apk)

The app checks for a newer build on opening or returning to the app. Android
asks for installation approval. Install an updater-enabled build before
expecting an in-app prompt. Updates require the same app signing certificate.

This repository contains release automation and downloadable artifacts. The
FormForge source repository is private. GitHub Actions polls its main branch
four times an hour and publishes only when the source changes.
