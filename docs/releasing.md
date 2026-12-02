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
`apps/apple/scripts/release-mac.sh`. (Updates through Sparkle come later and are not part of it.) It never creates a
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
   say OK.

**Each release:**

1. Build the runtime if it is not built (`apps/apple/scripts/build-runtime.sh`).
2. `apps/apple/scripts/release-mac.sh --dry-run` prints every command and changes nothing. It still looks for your team, the
   certificate and the notary login, and stops with the one step that fixes a missing one.
3. `apps/apple/scripts/release-mac.sh` does it for real. It builds the app (the runtime copied in, this tree's package
   installed), signs every nested program and then the app with the hardened runtime and a secure timestamp, runs
   `check-signing.sh`, sends the app to Apple and waits, staples the ticket, asks Gatekeeper (`spctl`) whether it will open, and
   writes `Midstory-<version>.zip` and a short `.build.txt` (version, commit, package hash, team, zip hash; no names) in
   `apps/apple/build/release`. Options: `--team`, `--notary-profile`, `--out`, `--runtime`.

**What `check-signing.sh APP` proves** (the release script runs it, and you can run it on any app; it only reads):
every program in the app, found by what is inside it and not by its name, is signed with your team, has the hardened runtime
on and a secure timestamp; none can be attached to by a debugger (`get-task-allow`); only the speech engines' interpreter
carries `disable-library-validation` (see `apps/apple/Entitlements/entitlements.map`), and nothing carries any other
entitlement. On the ad hoc build that `build-mac.sh` makes for testing, it fails with a list: no team and no timestamp.
It does not prove that Apple accepts the app (that is the notarization step) or that the app runs: after a release, run the
checks in `docs/design/hands-on-checks.md` on the signed build.
