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
