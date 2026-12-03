# Releases

There are none yet. The policy:

- GitHub Releases only, not PyPI.
- A release has a version in `VERSION`, a note in `releases/<version>.md`, a wheel, an sdist and `SHA256SUMS`.
- It is built from `main` after `ci-ok` passes, with a tag `v<version>`.
- The owner starts each release by hand (Actions, release, Run workflow), from `main`.
- The workflow refuses a development version, a missing note, an existing tag or failed tests.
- No release without useful features.
