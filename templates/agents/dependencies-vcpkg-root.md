## How this repository gets swarm-core

- **swarm-core's `core/`**: through vcpkg in manifest mode at the repository
  root (swarm-routing/.github#489, #894); there is no `core/` and no ns-3 build
  here. `vcpkg.json` depends on `swarm-core` and pins its version and
  port-version with an `overrides` entry; `vcpkg-configuration.json` takes the
  port from
  [swarm-routing/vcpkg-registry](https://github.com/swarm-routing/vcpkg-registry)
  at a `baseline` commit and vcpkg's helper ports from the builtin registry.
  The root `CMakeLists.txt` calls `find_package(swarm-core CONFIG REQUIRED)`
  (imported target `swarm::core`) and never reads the lock; configure it with
  the vcpkg toolchain,
  `-DCMAKE_TOOLCHAIN_FILE="$VCPKG_ROOT/scripts/buildsystems/vcpkg.cmake"`. CI
  sets vcpkg up with swarm-routing/.github's `setup-vcpkg` action.
- **`swarm-core.lock`** names the same release (repository, tag, commit,
  version, SHA256 of its asset), rendered by swarm-routing/.github
  `tools/checks/release_lock.py`, never typed.
- **One version**: the `swarm-core / pin` check (swarm-routing/.github
  `tools/checks/check-swarm-core-pin.py`, root vcpkg layout) verifies the lock
  against the release, that the override pins the lock's version, and that the
  registry baseline is a commit on the registry's `main` holding exactly that
  version and port-version. A newer swarm-core release is a warning on a PR or
  a merge group, red on `main` only while org-bot's bump PR is open.
- **Bumping**: never by hand. org-bot's `swarm-core-pin` task opens one PR
  (`org-bot/swarm-core-pin`) that moves the lock, the override and the registry
  baseline, once the registry's `main` holds the release.
