# Releasing

For the maintainer. `tools/release.py` (standard library only) helps with the version, the changelog and a check of the
built package. It never tags, pushes or publishes: those are steps a person takes.

Publishing to PyPI or GitHub waits for the maintainer. Nothing here does it for you, and no step below should be run by an
automated helper.

## Steps, in order

1. **Start clean.** Be on `main` with everything committed and `uv run pytest -q` passing. The tool refuses a dirty tree.

2. **Look at what a bump would do** (changes nothing), then do it. The version lives in four places, which the tool sets
   together: `pyproject.toml`, `midstory/__init__.py`, and the plugin's `plugin.json` and `marketplace.json`. It also sets the
   Mac and iPhone apps' version in `apps/apple/Midstory.xcodeproj/project.pbxproj`: every `MARKETING_VERSION` becomes the new
   version and every `CURRENT_PROJECT_VERSION` becomes one more than the highest found (the build number only goes up, even
   when the same version is rebuilt). Nothing else in that file changes. It refuses a version that is not newer, places that
   already disagree, or a project file without those lines. `release.py check` also confirms the Xcode project matches.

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
   git add pyproject.toml midstory/__init__.py midstory/plugin/.claude-plugin apps/apple/Midstory.xcodeproj/project.pbxproj CHANGELOG.md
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
account are yours. Every value below is invented. What testers see once it is installed is in [the apps guide](apps.md).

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
   certificate and the notary login, and stops with the one step that fixes a missing one. It also checks, and reports, that the
   build would take only what git shows (next step).
3. `apps/apple/scripts/release-mac.sh` does it for real. Before anything is built it refuses to start unless the checkout is
   exactly what git shows: `git status --porcelain` must be empty, no ignored file may sit under `apps/apple/Mac`,
   `apps/apple/MidstoryKit`, `apps/apple/iOS`, `midstory`, `modules` or `demo` (a `__pycache__` folder does not count), and
   `Signing.local.xcconfig` may hold only comments, blank lines and `DEVELOPMENT_TEAM`, `SPARKLE_FEED_URL` and
   `SPARKLE_PUBLIC_KEY` settings (an `#include` is refused). Each refusal names what to clean up. Then it builds a fresh runtime from the pinned Python archive into a
   temporary folder and the app into a temporary derived-data folder (the runtime copied in, this tree's package installed), so
   that nothing left in the reused `apps/apple/build/` folders can be signed and shipped. It builds, signs, notarizes and staples
   inside a private temporary folder, and moves the stapled app, the zip and the record into `--out` only at the end; the
   temporary folders are removed. It then reads the feed address and public key out of the built app and stops unless the feed is
   `https`, the key is 32 bytes of base64 **and the signing key's public half is that key**. That proof runs on every release with
   updates on, whether or not `--appcast` is given: the key is the keychain's `midstory` account, or `--ed-key-file FILE`. It deletes Sparkle's XPC services (the app has no sandbox and never uses
   them), signs every nested program, each nested bundle (`.framework`, `.xpc`, `.app`) and then the app with the hardened runtime and a secure timestamp, runs
   `check-signing.sh`, sends the app to Apple and waits, staples the ticket, asks Gatekeeper (`spctl`) whether it will open, and
   writes `Midstory-<version>.zip` and a short `.build.txt` (version, commit, package hash, team, `updates: on`, the feed address,
   the public key, zip hash; no names; and `test_overrides: on` if the tests' switch was set) in `apps/apple/build/release`. Options: `--team`, `--notary-profile`, `--out`, `--appcast`, `--ed-key-file`, `--no-updates`.
   `--no-updates` signs and notarizes a build that can never update itself, for the time before there is an update key and a
   feed host. It is accepted only when the app was built with neither `SPARKLE_FEED_URL` nor `SPARKLE_PUBLIC_KEY` set (with
   either one set, the way forward is to take both out, or to release with updates on so the key is checked), never with
   `--appcast` or `--ed-key-file`, and the build record says `updates: off`. Do not hand such a
   build out widely: whoever installs it has to fetch every later version by hand.
   A release ignores `MIDSTORY_RELEASE_BUILD` and the other test stand-ins (`MIDSTORY_RUNTIME_PIN`, `PYTHON`,
   `MIDSTORY_SIGNING_LOCAL` and the rest); they work only with the tests' own switch, `MIDSTORY_TESTING=1`, and the build record
   says when it was set.

**What the first real release showed** (Midstory 0.1.0, made with `--no-updates`):

- **It takes about 35 minutes** from start to finish. Most of that is waiting for Apple's notary service. The build and the
  signing take a small part of it.
- **The first time `codesign` uses your Developer ID key, macOS asks for permission.** The dialog says `codesign` wants to use a
  key in your keychain. Click **Always Allow**, and enter your login password if it asks. *Allow* covers one use only, and `codesign` signs many
  programs, so you would be asked again and again. Stay at the Mac for the first signing step.
- **Keep the Mac unlocked and awake for the whole run.** A locked screen hides the notary login from the script (see "Once", step
  4), and a sleeping Mac stalls a run that takes this long. Wrap the command so the Mac stays awake:

  ```
  caffeinate -d -i apps/apple/scripts/release-mac.sh --no-updates
  ```

**Check the finished zip as a tester would get it.** A downloaded app is marked as quarantined, and Gatekeeper judges it only then,
so look at a copy that has the mark. Do this in a new, empty folder, not in the release folder:

```
mkdir ~/midstory-check && cd ~/midstory-check
unzip -q /path/to/Midstory-0.1.0.zip
xattr -w com.apple.quarantine "0081;$(printf %x $(date +%s));Safari;" Midstory.app
spctl --assess --type execute -vv Midstory.app
xcrun stapler validate Midstory.app
codesign --verify --strict --deep Midstory.app
syspolicy_check distribution Midstory.app
apps/apple/scripts/check-bundle.sh Midstory.app/Contents/Resources/runtime
```

Use plain `unzip` here, not `ditto -x`: `ditto` quietly folds macOS `._` files back in, so it hides a zip that Finder would
unpack into a broken app (0.1.0's first zip did exactly that; `release-mac.sh` now refuses such a zip). Better still, also
double-click a second copy in Finder and check that one too. Run the last command from your checkout, where `apps/apple/scripts/` is. Each check should pass: `spctl` says `accepted` and `source=Notarized Developer ID`;
`stapler validate` says the ticket is valid; `codesign` prints nothing; `syspolicy_check distribution` (macOS 14 and newer) reports
no problems. `check-bundle.sh` runs the bundled Python against a temporary home and installs nothing; if its Lookout never answers, the
failure ends with the Lookout's output and where it was stuck. Last, compare the zip's
SHA-256 with the `zip_sha256` line of the build record beside it:

```
shasum -a 256 /path/to/Midstory-0.1.0.zip
grep zip_sha256 /path/to/Midstory-0.1.0.build.txt
```

The two hashes must match. Delete `~/midstory-check` when you are done.

**Giving it to testers.** From 0.1.5 a release made with `--appcast` (below) reaches everyone on 0.1.5 or later through
**Check for Updates…** once the feed repository is pushed. A first install still goes by hand: on the repository's **Releases**
page on GitHub, make a new release for the tag, leave **Set as a pre-release** unticked and **Set as the latest release**
ticked (the README's download link opens the latest release; from 0.1.5 releases are full releases), attach the zip, and write
short install notes:
the Mac it needs (Apple silicon, macOS 14 or newer), unzip, quit any older Midstory, drag **Midstory** to Applications and
choose **Replace**; later versions arrive through the app. Put the zip's SHA-256 in the notes so a
tester can check it. The repository is public, so anyone can see the page and download the zip.

**What `check-signing.sh APP` proves** (the release script runs it, and you can run it on any app; it only reads):
every program in the app, found by what is inside it and not by its name, and every nested bundle, is signed with your team by
a "Developer ID Application" certificate (an Apple Development signature from the same team fails), has the hardened runtime
on and a secure timestamp, and passes `codesign --verify --strict --deep --all-architectures` against a designated requirement that names more than the
certificate's label: Apple's root, the Developer ID Certification Authority, a Developer ID Application leaf and your team ID in
the leaf's organizational unit; none can be attached to by a debugger (`get-task-allow`); only the speech engines' interpreter
carries `disable-library-validation` (see `apps/apple/Entitlements/entitlements.map`), and nothing carries any other
entitlement. On the ad hoc build that `build-mac.sh` makes for testing, it fails with a list: no team and no timestamp.
It does not prove that Apple accepts the app (that is the notarization step) or that the app runs: after a release, run the
checks in `docs/design/hands-on-checks.md` on the signed build, starting with 5a (the new version installed over the previous
one), before anyone else gets it.

### Updates (Sparkle 2)

The Mac app updates itself with Sparkle, pinned to one exact release in the Xcode project
(`Package.resolved` is committed). Only the Mac target links it. The app checks a feed (`appcast.xml`) that lists each release
with its size and an EdDSA signature; the feed itself is signed too. The app needs both signatures to verify before it extracts
anything, and it asks the person before it installs. The feed must be `https`. The feed is a separate public repository
served by GitHub Pages under a custom domain on the maintainer's own domain, so the address no longer changes when a repository
moves (0.1.5's address broke that way); its address is `SPARKLE_FEED_URL` in the untracked `Signing.local.xcconfig`. A local checkout of that
repository is the `--appcast` folder, and pushing the checkout publishes the release. The maintainer's private key is a file
outside this checkout (made the way `make-test-key.sh` makes a test key, so no release ever stops for a keychain prompt), passed
with `--ed-key-file`; `sparkle-keys.sh` below is the keychain alternative.

**Making the keys, once.** Sparkle's tools come with the pinned package: after the first `apps/apple/scripts/build-mac.sh`
they are in `apps/apple/build/DerivedData/SourcePackages/artifacts/sparkle/Sparkle/bin/`. **Never run a tool from that folder
yourself:** it is reused between builds and git ignores it, so a program put there would be handed your key. Use
`apps/apple/scripts/sparkle-keys.sh` instead: it copies the pinned tool into a private temporary folder, checks the **copy's**
SHA-256 against `apps/apple/scripts/sparkle-tools.pin` (the pinned 2.10.1 package), runs the copy and removes it. Run
`apps/apple/scripts/sparkle-keys.sh generate`. Every call names the keychain account `midstory`, which keeps this app's key in its
own keychain item and never in Sparkle's shared default one (`generate_keys --account midstory` is what runs). It makes an EdDSA
key pair, keeps the **private key in your login keychain** and prints the **public key** (`sparkle-keys.sh public` prints it
again). When the Sparkle pin moves, update the pin file with it. Then:

- Back the private key up: `apps/apple/scripts/sparkle-keys.sh export FILE` writes it (`generate_keys -x`) to a new file that
  only you can read; it refuses a file that exists, or one inside this checkout. Keep that in a password manager or offline,
  never in this repo, and never in the feed folder: `make-appcast.sh` refuses a key file inside it. Losing it means nobody can be updated by a build you sign; a stolen one lets someone sign updates as you.
- A fork makes its own pair and its own feed. A key is never shared between forks.
- Put the **public** key and the feed address in `apps/apple/Signing.local.xcconfig` (untracked; see the `.example` beside it,
  which shows how to write `https://` in an xcconfig):

  ```
  SPARKLE_PUBLIC_KEY = <what sparkle-keys.sh printed>
  SPARKLE_FEED_URL = https:/$()/updates.example.com/midstory/appcast.xml
  ```

  Both reach the app's Info.plist. With either one missing the updater never starts and the menu item is greyed out.

**Building an appcast.** Raise `CURRENT_PROJECT_VERSION` (the build number) for every release; Sparkle compares it. Then:

```
apps/apple/scripts/release-mac.sh --dry-run --appcast ~/midstory-feed     # prints every step, including the appcast one
apps/apple/scripts/release-mac.sh --appcast ~/midstory-feed
```

The release script moves the finished zip and its record into `--out`, then makes the appcast from them. `make-appcast.sh` does
not trust the folders it is given. If `~/midstory-feed/appcast.xml` exists it first checks the feed's signature with your key and
stops, saying the published feed was changed by someone else, if it does not verify. It checks the **source** zip's SHA-256
against the `zip_sha256` line of the build record beside it (or the `--zip-sha256` option, which a zip with no record needs),
signs that source zip with `sign_update` (the key comes from your keychain, which only your machine has; it may ask once to allow
it), copies it into the feed folder, checks the copy's hash and verifies its signature, and only then adds the release to
`appcast.xml` (version, build, size, signature, minimum macOS; an earlier item for the same version and build is replaced; a build
number that is not higher than every other item's is refused, and so is an item whose own build number is not a number), signs
the feed, and verifies it. A zip of the same name already in the feed folder with different bytes is not replaced unless you pass
`--replace`. Every Sparkle tool it runs is a checked private copy, as above. `--ed-key-file FILE` uses a key file instead of the
keychain. `apps/apple/scripts/make-appcast.sh` does just this step for any zip. The download address in an item is the zip's file
name, which Sparkle reads relative to the feed, so the zip sits beside `appcast.xml` wherever it is hosted.

**The local update test (hands on; needs a signed build).**

   Use a throwaway **test key** and a **separate test folder** for this, never your real key and never the real feed folder.
1. Make the test key: `apps/apple/scripts/make-test-key.sh`. It makes an Ed25519 key with `openssl` (no keychain, no Sparkle
   tool), writes the private test key to a file in a new private temporary folder and prints the file's path and the test
   public key. Then set, in `Signing.local.xcconfig`,
   `SPARKLE_PUBLIC_KEY = <the test public key>` and `SPARKLE_FEED_URL = http:/$()/127.0.0.1:8123/appcast.xml`. Plain `http` to
   `127.0.0.1` is accepted by a **Debug** build only. Build and install an older version (say build 1) into Applications, with
   background services installed and running.
2. Raise the build number and build the newer version the same way (a Debug build with the same settings; the release script
   builds Release, which refuses plain `http`), and zip it into a new test folder, not the real feed folder
   (`ditto -c -k --keepParent Midstory.app ~/midstory-test/Midstory-<version>.zip`). Run
   `apps/apple/scripts/make-appcast.sh --zip ~/midstory-test/Midstory-<version>.zip --dir ~/midstory-test/feed --version ... --build ... --ed-key-file <the test key file> --zip-sha256 $(shasum -a 256 ~/midstory-test/Midstory-<version>.zip | cut -d' ' -f1)`.
   Then serve the folder: `apps/apple/scripts/serve-test-feed.sh ~/midstory-test/feed`. When you are done, put your real
   settings back in `Signing.local.xcconfig` (a release would stop on the `http` feed address), and delete the test folders and the
   test key's folder.
3. In the old app choose **Check for Updates…**. Watch for: the update is **offered, not installed** until you click; the app
   **quits and relaunches** on the new version; a feed or zip changed by one byte is **refused**; and the services, which were
   running during the update, **move to the new code**.
4. For that last one, before the update note the process ids of the Lookout and the tick (`launchctl list | grep midstory`),
   then after the update (with "Install on Quit" the app does not relaunch, so try that once without opening it) check that:
   - `<home>/state/runtime-version` was rewritten. It has four lines: the version, the app's runtime path, the build's
     `package_sha256` (from `midstory-build.json`) and the app's build number (`CFBundleVersion`). The last three are the new
     app's, so a new build with the same version and path still changes the file;
   - within about a minute, **even if the app is not opened**, the Lookout has a **new** process id (the next tick saw its own build
     differ from the stamp, the same app's interpreter and a build not older, and rewrote the stamp; the Lookout and `voice
     process` saw it change, exited cleanly and launchd started them again), and `midstory schedule check` is quiet;
   - no process still has the old `Midstory.app` runtime open (`lsof` on the old path shows none), and the Lookout log shows no
     crash or half-finished request.

   The app also does this on the first launch of any new build: it runs `midstory schedule install` through its bundled runtime,
   the same command the Setup tab uses, which rewrites the stamp. That command also reloads the launchd units (`bootout`, then
   `bootstrap`), so on the Mac the services restart at that moment; watch that a tick or `voice process` that was mid-work is
   picked up cleanly afterwards (the change journal is what makes a cut-off safe). It skips it when the services are not installed,
   and tries again next launch if the command refused (for example, because the command line owns that home); a refusal is
   logged. **It never moves the services to older code**: when this copy's build number is lower than the one in the stamp (say
   an old copy left in Downloads), neither the app nor the tick rewrites the stamp. The app logs it, and the services note and
   `midstory doctor` say that this copy is older. Try it once by opening the old copy after the update.

## The iPhone and watch apps (your own devices)

`apps/apple/scripts/install-iphone.sh` builds the iPhone app for the phone plugged in to this Mac, installs it and opens it. It is for
your own phone: a Debug build signed with your Apple Development certificate and a profile Xcode makes for that phone. It is not a
release, it is not notarized and it cannot update itself. Run it yourself in a Terminal; no automated helper should. Every value
below is invented. To put the app on the App Store, after TestFlight, see
[Submitting to the App Store](#submitting-to-the-app-store-after-testflight).

**Once:**

1. The Apple Development certificate and your team ID in `apps/apple/Signing.local.xcconfig`: steps 1, 2 and 4 under "The Mac app"
   above (`signing-setup.sh` writes the file and `signing-setup.sh --check` checks the certificate).
2. Your Apple ID (the one with your developer team) signed in to Xcode: Xcode, Settings, Accounts. The script asks Xcode to register
   the phone and make the profile (`-allowProvisioningUpdates` and `-allowProvisioningDeviceRegistration`; without the second,
   a phone the team has never seen fails with "Your team has no devices"), and Xcode does that with this account.
3. On the phone: **Settings, Privacy & Security, Developer Mode**, switch it on. The phone restarts; unlock it, tap *Turn On* and enter
   the passcode. The option appears only after the phone has been connected to a Mac running Xcode once.
4. Plug the phone in with a cable, unlock it and tap *Trust* when it asks "Trust This Computer?".

**Each time:**

1. `apps/apple/scripts/install-iphone.sh --dry-run` prints every command and changes nothing. It still reads your team and lists
   the connected devices (read-only), and stops with the one step that fixes what is missing: no team, no phone, a phone that
   is not paired, or Developer Mode off.
2. `apps/apple/scripts/install-iphone.sh` does it. With more than one iPhone connected it lists them and stops; run it again with
   `--device` and an identifier, UDID or name from the list. `--no-launch` installs without opening the app. The build goes
   into `apps/apple/build/DerivedData-iphone`.
3. On the phone, the first time only: if it says "Untrusted Developer", open **Settings, General, VPN & Device Management**, tap
   your Apple ID under *Developer App* and tap *Trust*, then open Midstory.

**The watch app** is inside the iPhone app. With a paired Apple Watch it installs from the Watch app on the phone (My Watch,
scroll to Midstory, Install), or by itself if automatic app install is on. The watch needs Developer Mode too (Settings, Privacy &
Security, Developer Mode on the watch; it restarts). A Debug profile lasts a limited time (a week or more, depending on the
account); run the script again to renew it.

If the build says no account is signed in, add one in Xcode, Settings, Accounts. After that, `docs/design/hands-on-checks.md`,
Part 2, has the checks to run on the phone.

## The iPhone app on TestFlight

TestFlight is Apple's way to hand a beta to testers, with a public link. The Watch app rides inside the iPhone app, so there is one
build to send. The build and the upload need your Apple developer account; no helper run does them. The texts to paste are drafted
in [App Store Connect texts](app-store.md), and the app's privacy policy is [here](iphone-app-privacy.md). Every value below is invented.

**The icon.** App Store Connect refuses a build without a 1024-pixel App Store icon. The iPhone and Watch apps carry one, in each
app's `Assets.xcassets`, drawn by `tools/app_icon.py`; to change the icon, change that script and run it again
(`uv run python tools/app_icon.py`), and the tests check the committed images match it.

**Once, in App Store Connect (appstoreconnect.apple.com):**

1. Register the two App IDs first, on the developer account's Certificates, Identifiers & Profiles page: Identifiers, **+**, App
   IDs, App, explicit, no capabilities. `org.midstory.Midstory.iphone` is the iPhone app and `org.midstory.Midstory.iphone.watchkitapp`
   the Watch app. Installs on your own phone use Xcode's wildcard ID, so neither exists until you register it, and New App lists only
   registered IDs.
2. My Apps, **+**, New App. Platform iOS, the iPhone app's bundle ID, a SKU of your choice and a name. Store names are unique across
   the App Store and "Midstory" is taken, so give a longer one, such as "Midstory by Example Lab"; the name under the icon on the
   home screen stays Midstory. The listing shows a blank icon until the first build is processed: the icon comes from the build.
3. TestFlight, **+** next to Internal Testing: a group for your own devices, with automatic distribution on, and yourself as its
   tester. Internal builds need no beta review: each processed build reaches the TestFlight app on your phone, and the Watch app
   installs from it to a paired watch (no Developer Mode needed on either).
4. App Privacy: answer as [App Store Connect texts](app-store.md#app-privacy-answers) says (no data collected, no tracking). Put the
   privacy policy address in App Information. The policy is [this page](iphone-app-privacy.md), hosted where you like.
5. Export compliance: the build says it uses no non-exempt encryption (`ITSAppUsesNonExemptEncryption` is false in both Info.plists),
   so nothing is asked per build. If App Store Connect asks anyway, use the answer in the same page.
6. TestFlight, Test Information: the beta app description, feedback email and contact (the drafts are in the same page), and under
   Beta App Review Information the reviewer notes. Sign-in is **not required**, and the notes name the demo button.
7. TestFlight, **+** next to External Groups: make a group, such as "Public testers", and turn on its public link (set a tester
   limit if you want one). The link works once a build in the group has passed beta review.

**Each release:**

1. Make the release first (`tools/release.py`), so the iPhone, Watch and Mac apps carry one version and one build number.
   The tree must be clean and the Xcode account signed in (Xcode, Settings, Accounts).
2. `apps/apple/scripts/upload-iphone.sh --dry-run` prints every step and changes nothing. Then `apps/apple/scripts/upload-iphone.sh`
   (no `--upload`) archives and exports the `.ipa` into `apps/apple/build/iphone/` so you can look at it; nothing is sent.
3. `apps/apple/scripts/upload-iphone.sh --upload` sends it to App Store Connect, using the Apple account Xcode is signed in to. Your
   team comes from `apps/apple/Signing.local.xcconfig`; it is never written into the repository.
4. Wait for processing (minutes to an hour): the build shows under TestFlight, and Apple emails when it is ready.
5. Add the build to the external group, fill **What to test** (draft in [App Store Connect texts](app-store.md#what-to-test)) and
   submit it for beta review. The first build of a version is reviewed by Apple, usually within a day; later builds of the same
   version are often not.
6. When it is approved, the public link works. Put the link in the README and the install guide, and in this release's CHANGELOG
   entry, and say the iPhone app is available.

A build number can be used only once for a version. To send a fixed build of the same version, raise `CURRENT_PROJECT_VERSION` in
all three targets and commit before running the script again.

## Submitting to the App Store (after TestFlight)

An external TestFlight beta is optional: a build that passed your own internal test can go straight to App Review. The first App Store version is reviewed in full, so allow a few days. The Watch app rides inside the iPhone app, so there is one build and one submission.

**Before you start:** the TestFlight steps above are done once (App IDs, the app record, the icon, App Privacy, export compliance), the privacy policy and a support page are live at public https addresses, and the app's Settings links to the policy (**Privacy policy**, which opens in the phone's browser).

1. **Version and build.** Pick the version people will see (for a first listing, `1.0` reads better than a `0.x`). Set `MARKETING_VERSION` in all three targets, and raise `CURRENT_PROJECT_VERSION` above every build you have uploaded for that version (a build number is used once per version). Make the release as above, then archive and upload with `apps/apple/scripts/upload-iphone.sh --upload`, and wait for processing.
2. **Create the version.** In App Store Connect, My Apps, the app, **+** next to iOS App: enter the version number.
3. **Texts.** Paste each from your private listing files (the store name, for example "Midstory by Example Lab", the subtitle, promotional text, keywords, description and What's New). Limits: name and subtitle 30 characters, promotional text 170, keywords 100 (commas, no spaces, none repeated from the name or subtitle), description 4,000 (**TO CHECK** the current limits on Apple's page). Keep every claim true to the app and to [the privacy policy](iphone-app-privacy.md). Support address `https://support.example.com`; privacy policy address `https://privacy.example.com`; marketing address may be empty.
4. **App Privacy and age rating.** Answer as [App Store Connect texts](app-store.md#app-privacy-answers) and [its age rating](app-store.md#age-rating) say. **TO CHECK** that App Store Connect's current age-rating questionnaire (Apple changed it in 2025) has no question the page doesn't cover.
5. **Pick the build.** On the version page, under Build, choose the processed build. The Watch app comes with it.
6. **Screenshots.** Upload the iPhone set and the Watch set (a Watch app needs Watch screenshots). Take them from the demo modes on invented data. **TO CHECK** the exact pixel sizes and which sizes are required on Apple's "Screenshot specifications" page in App Store Connect Help; they have changed between iPhone generations.
7. **Review information.** Contact name, a phone number and an email App Review can reach (`reviewer@example.com`). Sign-in is not required. Paste the reviewer notes from [App Store Connect texts](app-store.md#notes-for-the-reviewer): the demo first, no Mac needed, the Watch demo, and each permission described in the words of the Info.plist strings.
8. **Price and availability.** Price: Free. Countries: all, or the ones you choose. **TO CHECK** any region-specific requirements.
9. **Release setting.** Choose **Manually release this version**, so approval does not publish it by itself.
10. **Add for Review**, then **Submit to App Review**. Apple emails the result. If rejected, fix what the message names, raise the build number, upload again and resubmit.
11. **After approval,** press **Release This Version** when you are ready. Then put the App Store link in the README and the install guide and in this release's CHANGELOG entry, and say the iPhone app is available.
