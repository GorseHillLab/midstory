# Releasing

For the maintainer. `tools/release.py` (standard library only) helps with the version, the changelog and a check of the
built package. It never tags, pushes or publishes: those are steps a person takes.

Publishing to PyPI or GitHub waits for the maintainer. Nothing here does it for you, and no step below should be run by an
automated helper.

## Steps, in order

1. **Start clean.** Be on `main` with everything committed and `uv run pytest -q` passing. The tool refuses a dirty tree.

2. **Look at what a bump would do** (changes nothing), then do it. The version lives in four places, which the tool sets
   together: `pyproject.toml`, `midstory/__init__.py`, and the plugin's `plugin.json` and `marketplace.json`. It refuses a
   version that is not newer, or places that already disagree.

   ```
   python3 tools/release.py bump 0.1.0 --check
   python3 tools/release.py bump 0.1.0
   ```

   Update any test that names the old version (for example `tests/test_smoke.py`), then run the tests.

3. **Draft the changelog.** This adds a dated `## 0.1.0` section from the commit subjects since the last version tag (or since
   the first commit), grouped plainly. It never invents entries and refuses to add a section twice.

   ```
   python3 tools/release.py changelog --check
   python3 tools/release.py changelog
   ```

   Then edit `CHANGELOG.md` by hand: merge and reword entries for readers, drop what doesn't matter, and fold in the
   "Unreleased" summary.

4. **Check the package.** This builds the wheel and sdist (`uv build --offline`, so uv's cache must already hold the build
   backend), installs the wheel into a fresh temporary virtual environment with a temporary `HOME`, and runs
   `midstory --version`, `midstory init` on a copy of `demo/notes`, `midstory doctor` and `midstory demo --yes`. It then
   confirms the plugin files and module prompts are in the wheel and runs the leak scanner on the unpacked wheel. It prints one
   line per step and stops at the first failure.

   ```
   python3 tools/release.py check
   ```

5. **Commit** the version and changelog as one small commit, and run the leak scanner on the tree:

   ```
   git add pyproject.toml midstory/__init__.py midstory/plugin/.claude-plugin CHANGELOG.md
   git commit -m "Release 0.1.0"
   python3 tools/leakscan.py --tree
   ```

6. **Tag** the commit. The next changelog starts from this tag.

   ```
   git tag -a v0.1.0 -m "Midstory 0.1.0"
   ```

7. **Push** the commit and the tag (the pre-push hook runs the leak scanner; never bypass it):

   ```
   git push origin main v0.1.0
   ```

8. **Publish** (only when the maintainer decides to). Build from the tagged commit, then upload to PyPI or attach the files to
   a GitHub release:

   ```
   uv build
   uv publish
   ```

   Until then, [install](install.md) still works from a clone.

## The Mac app

The Mac app is signed with a Developer ID certificate, checked, sent to Apple to be notarized, stapled and zipped by one script,
`apps/apple/scripts/release-mac.sh`; with `--appcast DIR` it also adds the release to an update feed (see "Updates" below). It never creates a
certificate or registers a device, and no step here should be run by an automated helper: the certificate and the Apple
account are yours. Every value below is invented.

**Once:**

1. **The certificate.** In Xcode, open Settings, Accounts, pick your team, Manage Certificates, and add a *Developer ID
   Application* certificate. (For the iPhone and watch apps, add an *Apple Development* one too.)
2. **Your team ID, in a file git ignores.** The team ID (ten letters and digits, such as `ABCDE12345`) is never committed.
   Run `apps/apple/scripts/signing-setup.sh`: it asks for the ID and writes `apps/apple/Signing.local.xcconfig`. (Or copy
   `Signing.local.xcconfig.example` to that name and edit it.) Xcode and `xcodebuild` both read it, so the iPhone and watch apps
   use your team too. Without the file, the unsigned builds work exactly as before.
3. **The notarization login.** Run `xcrun notarytool store-credentials midstory-notary`. It asks for your Apple ID and an
   app-specific password (made at account.apple.com) and keeps them in your keychain. They never go in the repo or on a command
   line of ours.
4. Run `apps/apple/scripts/signing-setup.sh --check`. It says, in order, what is present and what is missing. Everything should
   say OK. The *Apple Development* check passes only for a certificate made for your team (the team ID is in the
   certificate's subject, not in its name); for one from another team it names that team, and Xcode's Manage Certificates,
   with your team picked, makes one for yours. Run the check, and a release, with the Mac unlocked: newer Xcode keeps the
   notarization login where nothing can read it while the screen is locked, so a locked Mac looks as if the login were missing.

**Each release:**

1. Nothing to build by hand: a release builds its own runtime (below). It needs the network for two things, the pinned Python
   archive (its hash is checked) and the pinned Sparkle package (SwiftPM checks it).
2. `apps/apple/scripts/release-mac.sh --dry-run` prints every command and changes nothing. It still looks for your team, the
   certificate and the notary login, and stops with the one step that fixes a missing one.
3. `apps/apple/scripts/release-mac.sh` does it for real. It builds a fresh runtime from the pinned Python archive into a
   temporary folder and the app into a temporary derived-data folder (the runtime copied in, this tree's package installed), so
   that nothing left in the reused `apps/apple/build/` folders can be signed and shipped; both folders are removed at the end. It
   then reads the feed address and public key out of the built app and stops unless the feed is `https`, the key is 32 bytes of
   base64 and the signing key's public half is that key. It deletes Sparkle's XPC services (the app has no sandbox and never uses
   them), signs every nested program, each nested bundle (`.framework`, `.xpc`, `.app`) and then the app with the hardened runtime and a secure timestamp, runs
   `check-signing.sh`, sends the app to Apple and waits, staples the ticket, asks Gatekeeper (`spctl`) whether it will open, and
   writes `Midstory-<version>.zip` and a short `.build.txt` (version, commit, package hash, team, zip hash; no names) in
   `apps/apple/build/release`. Options: `--team`, `--notary-profile`, `--out`, `--appcast`, `--ed-key-file`, `--no-updates`.
   `--no-updates` signs and notarizes a build that can never update itself, for the time before there is an update key and a
   feed host. It is accepted only when the app was built with neither `SPARKLE_FEED_URL` nor `SPARKLE_PUBLIC_KEY` set (with
   either one set, the usual check runs), never with `--appcast`, and the build record says `updates: off`. Do not hand such a
   build out widely: whoever installs it has to fetch every later version by hand.
   A release ignores `MIDSTORY_RELEASE_BUILD` and the other test stand-ins; they work only with the tests' own switch.

**What `check-signing.sh APP` proves** (the release script runs it, and you can run it on any app; it only reads):
every program in the app, found by what is inside it and not by its name, and every nested bundle, is signed with your team by
a "Developer ID Application" certificate (an Apple Development signature from the same team fails), has the hardened runtime
on and a secure timestamp, and passes `codesign --verify --strict --deep --all-architectures`; none can be attached to by a debugger (`get-task-allow`); only the speech engines' interpreter
carries `disable-library-validation` (see `apps/apple/Entitlements/entitlements.map`), and nothing carries any other
entitlement. On the ad hoc build that `build-mac.sh` makes for testing, it fails with a list: no team and no timestamp.
It does not prove that Apple accepts the app (that is the notarization step) or that the app runs: after a release, run the
checks in `docs/design/hands-on-checks.md` on the signed build.

### Updates (Sparkle 2)

The Mac app updates itself with Sparkle, pinned to one exact release in the Xcode project
(`Package.resolved` is committed). Only the Mac target links it. The app checks a feed (`appcast.xml`) that lists each release
with its size and an EdDSA signature; the feed itself is signed too. The app needs both signatures to verify before it extracts
anything, and it asks the person before it installs. The feed must be `https`. **There is no download host yet**, so no real
feed address exists: the steps below work with a feed served on your own Mac.

**Making the keys, once.** Sparkle's tools come with the pinned package: after the first `apps/apple/scripts/build-mac.sh`
they are in `apps/apple/build/DerivedData/SourcePackages/artifacts/sparkle/Sparkle/bin/`. Run
`generate_keys --account midstory` there. The `--account midstory` matters: it keeps this app's key in its own keychain item and
never in Sparkle's shared default one, and every call the scripts make names it. It makes an EdDSA key pair, keeps the
**private key in your login keychain** and prints the **public key**. The scripts run Sparkle's tools only when their SHA-256 is
the one in `apps/apple/scripts/sparkle-tools.pin` (the pinned 2.10.1 package), so a program planted in a build folder never gets the
key; when the Sparkle pin moves, update that file with it. Then:

- Back the private key up (`generate_keys --account midstory -x FILE` writes it to a file; keep that in a password manager or offline, never in
  this repo, and never in the feed folder: `make-appcast.sh` refuses a key file inside it). Losing it means nobody can be updated by a build you sign; a stolen one lets someone sign updates as you.
- A fork makes its own pair and its own feed. A key is never shared between forks.
- Put the **public** key and the feed address in `apps/apple/Signing.local.xcconfig` (untracked; see the `.example` beside it,
  which shows how to write `https://` in an xcconfig):

  ```
  SPARKLE_PUBLIC_KEY = <what generate_keys printed>
  SPARKLE_FEED_URL = https:/$()/updates.example.com/midstory/appcast.xml
  ```

  Both reach the app's Info.plist. With either one missing the updater never starts and the menu item is greyed out.

**Building an appcast.** Raise `CURRENT_PROJECT_VERSION` (the build number) for every release; Sparkle compares it. Then:

```
apps/apple/scripts/release-mac.sh --dry-run --appcast ~/midstory-feed     # prints every step, including the appcast one
apps/apple/scripts/release-mac.sh --appcast ~/midstory-feed
```

After the zip is made it signs the zip with `sign_update` (the key comes from your keychain, which only your machine has; it may
ask once to allow it), adds the release to `~/midstory-feed/appcast.xml` (version, build, size, signature, minimum macOS; an
earlier item for the same version and build is replaced; a build number that is not higher than every other item's is refused), signs the feed, and verifies both. `--ed-key-file FILE` uses a key file instead of the
keychain. `apps/apple/scripts/make-appcast.sh` does just this step for any zip. The download address in an item is the zip's file
name, which Sparkle reads relative to the feed, so the zip sits beside `appcast.xml` wherever it is hosted.

**The local update test (hands on; needs a signed build).**

1. Set `SPARKLE_FEED_URL = http:/$()/127.0.0.1:8123/appcast.xml` in `Signing.local.xcconfig`. Plain `http` to `127.0.0.1` is accepted
   by a **Debug** build only. Build and install an older version (say build 1) into Applications, with background services
   installed and running.
2. Raise the build number and build the newer version the same way (a Debug build with the same settings; the release script
   builds Release, which refuses plain `http`), zip it (`ditto -c -k --keepParent Midstory.app Midstory-<version>.zip`), and run
   `apps/apple/scripts/make-appcast.sh --zip ... --dir ~/midstory-feed --version ... --build ...`. Then serve the folder:
   `apps/apple/scripts/serve-test-feed.sh ~/midstory-feed`.
3. In the old app choose **Check for Updates…**. Watch for: the update is **offered, not installed** until you click; the app
   **quits and relaunches** on the new version; a feed or zip changed by one byte is **refused**; and the services, which were
   running during the update, **move to the new code**.
4. For that last one, before the update note the process ids of the Lookout and the tick (`launchctl list | grep midstory`),
   then after the first launch of the new app check that:
   - `<home>/state/runtime-version` was rewritten (its first line is the new version and its second the new app's runtime path);
   - the Lookout has a **new** process id (it exited cleanly at its next request and launchd started it again), and the next tick
     runs on the new code (`midstory schedule check` is quiet);
   - no process still has the old `Midstory.app` runtime open (`lsof` on the old path shows none), and the Lookout log shows no
     crash or half-finished request.

   The app does this on the first launch of any new build: it runs `midstory schedule install` through its bundled runtime, the
   same command the Setup tab uses, which rewrites the stamp. That command also reloads the launchd units (`bootout`, then
   `bootstrap`), so on the Mac the services restart at that moment even when the kernel version, and so the stamp's text, did not
   change; watch that a tick or `voice process` that was mid-work is picked up cleanly afterwards (the change journal is what
   makes a cut-off safe). It skips it when the services are not installed, and tries again
   next launch if the command refused (for example, because the command line owns that home).
