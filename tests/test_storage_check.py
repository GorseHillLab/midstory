"""FileStorage read, list and check: identity rules, text rules, policy, and that check changes nothing. Invented data only."""

import hashlib
import os
import unicodedata

import pytest

from midstory.errors import Refused
from midstory.policy import WritePolicy
from midstory.proposal import Proposal
from midstory.storage.files import FileStorage

POLICY = WritePolicy.from_writes(
    "meeting-notes",
    {"Meetings": ["create"], "Daily": ["create", "append"], "People": ["append", "replace"], "Solo": ["append"]},
)


@pytest.fixture
def env(tmp_path):
    notes, home = tmp_path / "notes", tmp_path / "home"
    notes.mkdir()
    home.mkdir()
    (home / "config.toml").write_text("schema = 'midstory.config/1'\n")
    return notes, home, FileStorage(notes, home)


def put(notes, rel, data):
    p = notes / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(data if isinstance(data, bytes) else data.encode())
    return p


def sha(data):
    return hashlib.sha256(data if isinstance(data, bytes) else data.encode()).hexdigest()


def proposal(*ops, bases=None):
    data = {"summary": "s", "ops": [{"why": "w", "content": "", **o} for o in ops], "notes_for_user": [], "sources": []}
    return Proposal.from_agent(data, "20261202T121503Z-3f9a0c1e", "meeting-notes", bases)


def op(kind, path, content="", **kw):
    return {"op": kind, "path": path, "content": content, **kw}


def final(plan, disk):
    return plan._files[disk][1]


def reasons(plan):
    return [r.reason for r in plan.refusals]


# ---------------------------------------------------------------- read and list


def test_read_missing_and_present(env):
    notes, _, fs = env
    assert fs.read("People/Pat Example.md") is None
    put(notes, "People/Pat Example.md", "# Pat\n")
    n = fs.read("people/pat example.md")
    assert n.path == "People/Pat Example.md" and n.text == "# Pat\n" and n.data == b"# Pat\n"
    assert n.sha256 == sha("# Pat\n") and n.mtime > 0


def test_read_bom_kept_in_data_not_text(env):
    notes, _, fs = env
    put(notes, "a.md", b"\xef\xbb\xbfhello\n")
    n = fs.read("a.md")
    assert n.data.startswith(b"\xef\xbb\xbf") and n.text == "hello\n"


def test_read_refusals(env, tmp_path):
    notes, _, fs = env
    put(notes, "bad.md", b"\xff\xfe nope")
    with pytest.raises(Refused):
        fs.read("bad.md")
    with pytest.raises(Refused):
        fs.read("../x.md")
    outside = tmp_path / "outside.md"
    outside.write_text("secret")
    os.symlink(outside, notes / "link.md")
    with pytest.raises(Refused):
        fs.read("link.md")


def test_list_sorted_recursive_skips_hidden_and_symlinks(env, tmp_path):
    notes, _, fs = env
    for rel in ["Daily/b.md", "Daily/a.md", "Daily/2026/c.md", "Daily/.hidden.md", "Daily/x.txt", "Daily/.sub/d.md", "Other/e.md"]:
        put(notes, rel, "x")
    os.symlink(tmp_path, notes / "Daily" / "linkdir")
    os.symlink(notes / "Daily" / "a.md", notes / "Daily" / "link.md")
    put(notes, "Daily/Gone.md", "x")
    put(notes, "Daily/.Gone.md.icloud", "x")
    assert fs.list("Daily", "*.md") == ["Daily/a.md", "Daily/b.md"]
    assert fs.list("Daily", "**/*.md") == ["Daily/2026/c.md", "Daily/a.md", "Daily/b.md"]
    assert fs.list("", "**/*.md")[0] == "Daily/2026/c.md"
    assert fs.list("Missing", "*.md") == []
    assert fs.list("daily", "*.md") == ["Daily/a.md", "Daily/b.md"]


# ---------------------------------------------------------------- allowed ops


def test_create_bytes_and_diff(env):
    _, _, fs = env
    plan = fs.check(proposal(op("create", "Meetings/2026-12-01 Budget review.md", "# Budget review\nPat Example attended.\n")), POLICY)
    assert plan.ok and len(plan.ops) == 1
    po = plan.ops[0]
    assert po.base == "absent" and po.path_on_disk == "Meetings/2026-12-01 Budget review.md"
    assert final(plan, po.path_on_disk) == b"# Budget review\nPat Example attended.\n"
    assert po.diff.startswith("--- a/Meetings/2026-12-01 Budget review.md\n+++ b/Meetings/2026-12-01 Budget review.md\n")
    assert "+# Budget review\n" in po.diff


def test_append_plain_adds_missing_newline(env):
    notes, _, fs = env
    put(notes, "People/Pat Example.md", "# Pat\n- one")
    plan = fs.check(proposal(op("append", "People/Pat Example.md", "- two")), POLICY)
    assert plan.ok
    assert final(plan, "People/Pat Example.md") == b"# Pat\n- one\n- two\n"
    assert plan.ops[0].base == sha("# Pat\n- one")


def test_append_under_goes_after_last_nonblank_line_of_section(env):
    notes, _, fs = env
    text = "# Pat\n\n## Log\n- a\n- b\n\n\n## Other\nz\n"
    put(notes, "People/Pat Example.md", text)
    plan = fs.check(proposal(op("append", "People/Pat Example.md", "- c", under="## Log")), POLICY)
    assert final(plan, "People/Pat Example.md") == b"# Pat\n\n## Log\n- a\n- b\n- c\n\n\n## Other\nz\n"
    assert "+- c\n" in plan.ops[0].diff


def test_append_under_section_ends_at_same_or_higher_level_only(env):
    notes, _, fs = env
    put(notes, "People/Pat Example.md", "## Log\n- a\n### Sub\n- s\n## Next\n")
    plan = fs.check(proposal(op("append", "People/Pat Example.md", "- c", under="## Log")), POLICY)
    assert final(plan, "People/Pat Example.md") == b"## Log\n- a\n### Sub\n- s\n- c\n## Next\n"


def test_append_under_empty_section_and_last_section_without_newline(env):
    notes, _, fs = env
    put(notes, "People/Pat Example.md", "## Log\n\n## End")
    plan = fs.check(proposal(op("append", "People/Pat Example.md", "- x", under="## Log"),
                             op("append", "People/Pat Example.md", "- y", under="## End")), POLICY)
    assert final(plan, "People/Pat Example.md") == b"## Log\n- x\n\n## End\n- y\n"


def test_under_ignores_trailing_whitespace_but_not_text(env):
    notes, _, fs = env
    put(notes, "People/Pat Example.md", "## Log   \n- a\n")
    assert fs.check(proposal(op("append", "People/Pat Example.md", "- b", under="## Log")), POLICY).ok
    assert not fs.check(proposal(op("append", "People/Pat Example.md", "- b", under="## Lo")), POLICY).ok
    assert not fs.check(proposal(op("append", "People/Pat Example.md", "- b", under="# Log")), POLICY).ok


def test_under_zero_or_two_matches_refused(env):
    notes, _, fs = env
    put(notes, "People/Pat Example.md", "## Log\n- a\n## Log\n- b\n")
    plan = fs.check(proposal(op("append", "People/Pat Example.md", "x", under="## Log")), POLICY)
    assert not plan.ok and "more than once" in reasons(plan)[0]
    plan = fs.check(proposal(op("append", "People/Pat Example.md", "x", under="## Missing")), POLICY)
    assert not plan.ok and "no heading" in reasons(plan)[0]


def test_heading_in_front_matter_or_code_fence_is_ignored(env):
    notes, _, fs = env
    text = "---\ntitle: x\n## Log\n---\n```\n## Log\n```\n~~~md\n## Log\n~~~\n## Log\n- real\n"
    put(notes, "People/Pat Example.md", text)
    plan = fs.check(proposal(op("append", "People/Pat Example.md", "- new", under="## Log")), POLICY)
    assert plan.ok and final(plan, "People/Pat Example.md").decode().endswith("## Log\n- real\n- new\n")
    put(notes, "People/Sam Example.md", "---\n## Log\n---\n```\n## Log\n```\n")
    plan = fs.check(proposal(op("append", "People/Sam Example.md", "- new", under="## Log")), POLICY)
    assert not plan.ok


def test_create_if_missing(env):
    notes, _, fs = env
    plan = fs.check(proposal(op("append", "Daily/2026-12-02.md", "- [[Budget review]]", under="## Meetings", create_if_missing=True)), POLICY)
    assert plan.ok and final(plan, "Daily/2026-12-02.md") == b"## Meetings\n\n- [[Budget review]]\n"
    assert plan.ops[0].base == "absent"
    put(notes, "Daily/2026-12-03.md", "## Meetings\n")
    plan = fs.check(proposal(op("append", "Daily/2026-12-03.md", "- x", under="## Meetings", create_if_missing=True)), POLICY)
    assert final(plan, "Daily/2026-12-03.md") == b"## Meetings\n- x\n"
    plan = fs.check(proposal(op("append", "Daily/new.md", "plain", create_if_missing=True)), POLICY)
    assert final(plan, "Daily/new.md") == b"plain\n"


# ---------------------------------------------------------------- refusals by policy and state


def test_policy_refusals(env):
    notes, _, fs = env
    put(notes, "Meetings/old.md", "x")
    plan = fs.check(proposal(
        op("create", "Elsewhere/a.md", "x"),
        op("append", "Meetings/old.md", "x"),
        op("create", "Meetings-old/a.md", "x"),
        op("append", "Solo/a.md", "x", create_if_missing=True),
        op("create", "Meetings/ok.md", "x"),
    ), POLICY)
    assert [r.index for r in plan.refusals] == [0, 1, 2, 3]
    assert "outside" in reasons(plan)[0] and "may not append" in reasons(plan)[1] and "both create and append" in reasons(plan)[3]
    assert [p.index for p in plan.ops] == [4] and not plan.ok


def test_create_over_existing_and_append_to_missing(env):
    notes, _, fs = env
    put(notes, "Meetings/a.md", "x")
    assert not fs.check(proposal(op("create", "Meetings/a.md", "y")), POLICY).ok
    assert not fs.check(proposal(op("create", "meetings/A.md", "y")), POLICY).ok  # same name under case-folding
    plan = fs.check(proposal(op("append", "Daily/none.md", "y")), POLICY)
    assert not plan.ok and "nothing to append to" in reasons(plan)[0]


def test_proposal_error_is_one_refusal(env):
    _, _, fs = env
    plan = fs.check(proposal(op("create", "Meetings/a.md", "<script>x</script>")), POLICY)
    assert not plan.ok and len(plan.refusals) == 1 and plan.refusals[0].index == -1 and plan.ops == ()


def test_replace_rules(env):
    notes, _, fs = env
    put(notes, "People/Pat Example.md", "old\n")
    r = op("replace", "People/Pat Example.md", "new\n")
    plan = fs.check(proposal(r, bases={"People/Pat Example.md": sha("old\n")}), POLICY)
    assert plan.ok and final(plan, "People/Pat Example.md") == b"new\n"
    plan = fs.check(proposal(r, bases={"People/Pat Example.md": sha("something else")}), POLICY)
    assert not plan.ok and "changed since" in reasons(plan)[0]
    plan = fs.check(proposal(r), POLICY)
    assert not plan.ok and "not staged" in reasons(plan)[0]
    plan = fs.check(proposal(op("replace", "People/None.md", "x"), bases={"People/None.md": sha("x")}), POLICY)
    assert not plan.ok
    plan = fs.check(proposal(op("replace", "Daily/a.md", "x"), bases={"Daily/a.md": sha("x")}), POLICY)
    assert not plan.ok and "may not replace" in reasons(plan)[0]


def test_replace_keeps_bom_and_crlf(env):
    notes, _, fs = env
    raw = b"\xef\xbb\xbfold\r\nlines\r\n"
    put(notes, "People/Pat Example.md", raw)
    plan = fs.check(proposal(op("replace", "People/Pat Example.md", "new\nlines\n"), bases={"People/Pat Example.md": sha(raw)}), POLICY)
    assert final(plan, "People/Pat Example.md") == b"\xef\xbb\xbfnew\r\nlines\r\n"


# ---------------------------------------------------------------- text rules


def test_crlf_and_bom_kept_on_append(env):
    notes, _, fs = env
    put(notes, "People/Pat Example.md", b"\xef\xbb\xbf# Pat\r\n- a")
    plan = fs.check(proposal(op("append", "People/Pat Example.md", "- b\n- c")), POLICY)
    assert final(plan, "People/Pat Example.md") == b"\xef\xbb\xbf# Pat\r\n- a\r\n- b\r\n- c\r\n"
    assert plan.ops[0].base == sha(b"\xef\xbb\xbf# Pat\r\n- a")


def test_two_ops_on_one_file_apply_in_order(env):
    notes, _, fs = env
    put(notes, "People/Pat Example.md", "## Log\n- a\n")
    plan = fs.check(proposal(op("append", "People/Pat Example.md", "- b", under="## Log"),
                             op("append", "people/pat example.md", "- c", under="## Log")), POLICY)
    assert plan.ok and final(plan, "People/Pat Example.md") == b"## Log\n- a\n- b\n- c\n"
    assert plan.ops[0].base == plan.ops[1].base == sha("## Log\n- a\n")
    assert "+- c\n" in plan.ops[1].diff and "+- b\n" not in plan.ops[1].diff
    assert len(plan._files) == 1


def test_create_then_append_in_one_plan_and_new_folder_names_agree(env):
    _, _, fs = env
    plan = fs.check(proposal(op("create", "Daily/2027/a.md", "one\n"), op("append", "daily/2027/A.md", "two")), POLICY)
    assert plan.ok and final(plan, "Daily/2027/a.md") == b"one\ntwo\n"
    plan = fs.check(proposal(op("create", "Daily/2027/a.md", "one\n"), op("create", "daily/2027/b.md", "two\n")), POLICY)
    assert sorted(plan._files) == ["Daily/2027/a.md", "Daily/2027/b.md"]


# ---------------------------------------------------------------- identity


def test_nfd_on_disk_matched_by_nfc_path(env):
    notes, _, fs = env
    nfd = unicodedata.normalize("NFD", "Café Notes.md")
    put(notes, f"People/{nfd}", "x\n")
    on_disk = [n for n in os.listdir(notes / "People")][0]
    plan = fs.check(proposal(op("append", "People/Café Notes.md", "y")), POLICY)
    assert plan.ok and plan.ops[0].path_on_disk == f"People/{on_disk}"
    assert fs.read("People/Café Notes.md").path == f"People/{on_disk}"


def test_case_variant_matches_existing_file(env):
    notes, _, fs = env
    put(notes, "People/Pat Example.md", "x\n")
    plan = fs.check(proposal(op("append", "people/PAT EXAMPLE.md", "y")), POLICY)
    assert plan.ok and plan.ops[0].path_on_disk == "People/Pat Example.md"


def test_case_variant_folder_matches_existing_folder(env):
    notes, _, fs = env
    put(notes, "Daily/2026/a.md", "x\n")
    plan = fs.check(proposal(op("create", "daily/2026/b.md", "y\n")), POLICY)
    assert plan.ok and plan.ops[0].path_on_disk == "Daily/2026/b.md"


def test_two_case_variants_on_disk_refused(env):
    notes, _, fs = env
    put(notes, "People/Pat.md", "1")
    try:
        put(notes, "People/PAT.md", "2")
    except OSError:
        pytest.skip("file system could not hold two names differing by case")
    if len(os.listdir(notes / "People")) < 2:
        pytest.skip("file system is case-insensitive")
    plan = fs.check(proposal(op("append", "People/pat.md", "y")), POLICY)
    assert not plan.ok and "differ only by" in reasons(plan)[0]
    with pytest.raises(Refused):
        fs.read("People/pat.md")


def test_symlinked_file_and_folder_refused(env, tmp_path):
    notes, _, fs = env
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "t.md").write_text("secret\n")
    (notes / "People").mkdir()
    os.symlink(outside / "t.md", notes / "People" / "Link.md")
    os.symlink(outside, notes / "Daily")
    plan = fs.check(proposal(op("append", "People/Link.md", "x"), op("create", "Daily/new.md", "x"),
                             op("append", "Daily/t.md", "x")), POLICY)
    assert [r.index for r in plan.refusals] == [0, 1, 2] and all("symbolic link" in r for r in reasons(plan))
    assert not (outside / "new.md").exists()


def test_hard_linked_file_refused(env, tmp_path):
    notes, _, fs = env
    other = put(tmp_path / "elsewhere", "t.md", "x\n")
    (notes / "People").mkdir()
    os.link(other, notes / "People" / "Hard.md")
    plan = fs.check(proposal(op("append", "People/Hard.md", "y")), POLICY)
    assert not plan.ok and "hard link" in reasons(plan)[0]


def test_icloud_stub_refused_missing_or_present(env):
    notes, _, fs = env
    put(notes, "People/.Gone.md.icloud", "stub")
    plan = fs.check(proposal(op("append", "People/Gone.md", "y")), POLICY)
    assert not plan.ok and "iCloud" in reasons(plan)[0]
    put(notes, "People/Here.md", "x\n")
    put(notes, "People/.Here.md.icloud", "stub")
    assert not fs.check(proposal(op("append", "People/Here.md", "y")), POLICY).ok
    put(notes, "Meetings/.New.md.icloud", "stub")
    assert not fs.check(proposal(op("create", "Meetings/New.md", "y")), POLICY).ok


def test_dataless_flag_refused(env, monkeypatch):
    notes, _, fs = env
    put(notes, "People/Cloud.md", "x\n")
    real = os.lstat

    class Fake:
        def __init__(self, st):
            self._st = st
            self.st_flags = 0x40000000

        def __getattr__(self, name):
            return getattr(self._st, name)

    monkeypatch.setattr(os, "lstat", lambda p, *a, **k: Fake(real(p, *a, **k)) if str(p).endswith("Cloud.md") else real(p, *a, **k))
    plan = fs.check(proposal(op("append", "People/Cloud.md", "y")), POLICY)
    assert not plan.ok and "not downloaded" in reasons(plan)[0]


def test_invalid_utf8_and_folder_in_place_of_note_refused(env):
    notes, _, fs = env
    put(notes, "People/Bad.md", b"\xff\xfe")
    (notes / "People" / "Dir.md").mkdir()
    plan = fs.check(proposal(op("append", "People/Bad.md", "y"), op("append", "People/Dir.md", "y")), POLICY)
    assert [r.index for r in plan.refusals] == [0, 1] and "UTF-8" in reasons(plan)[0]


# ---------------------------------------------------------------- the plan hash and "changes nothing"


def test_plan_hash_stable_and_sensitive(env):
    notes, _, fs = env
    put(notes, "People/Pat Example.md", "a\n")
    p = proposal(op("append", "People/Pat Example.md", "b"))
    h1, h2 = fs.check(p, POLICY).plan_sha256, fs.check(p, POLICY).plan_sha256
    assert h1 == h2 and len(h1) == 64
    put(notes, "People/Pat Example.md", "a changed\n")
    assert fs.check(p, POLICY).plan_sha256 != h1
    put(notes, "People/Pat Example.md", "a\n")
    assert fs.check(p, POLICY).plan_sha256 == h1
    assert fs.check(proposal(op("append", "People/Pat Example.md", "c")), POLICY).plan_sha256 != h1


def snapshot(*roots):
    snap = {}
    for root in roots:
        for dirpath, dirnames, filenames in os.walk(root):
            for name in dirnames + filenames:
                p = os.path.join(dirpath, name)
                st = os.lstat(p)
                data = open(p, "rb").read() if os.path.isfile(p) and not os.path.islink(p) else None
                snap[p] = (data, st.st_mtime_ns, st.st_mode)
    return snap


def test_check_changes_nothing(env):
    notes, home, fs = env
    put(notes, "People/Pat Example.md", "## Log\n- a\n")
    put(notes, "Daily/2026-12-01.md", "x")
    before = snapshot(notes, home)
    plan = fs.check(proposal(
        op("create", "Meetings/New Folder/a.md", "x\n"),
        op("append", "People/Pat Example.md", "- b", under="## Log"),
        op("append", "Daily/2026-12-01.md", "y"),
        op("append", "Daily/2026-12-09.md", "y", create_if_missing=True),
        op("create", "Nowhere/a.md", "x"),
    ), POLICY)
    assert len(plan.ops) == 4 and len(plan.refusals) == 1
    assert snapshot(notes, home) == before


def test_two_case_variants_refused_even_where_the_file_system_cannot_hold_both(env, monkeypatch):
    notes, _, fs = env
    put(notes, "People/Pat.md", "1")
    real = os.listdir
    monkeypatch.setattr(os, "listdir", lambda p: ["Pat.md", "PAT.md"] if str(p).endswith("People") else real(p))
    plan = fs.check(proposal(op("append", "People/pat.md", "y")), POLICY)
    assert not plan.ok and "differ only by" in reasons(plan)[0]


def test_check_split_trick_between_note_and_content(env):
    notes, home, st = env
    put(notes, "Daily/b.md", "see <a\n")
    plan = st.check(proposal(op("append", "Daily/b.md", "onclick=y>")), POLICY)
    assert not plan.ok and "would hold" in reasons(plan)[0]
    put(notes, "Daily/e.md", "Tools in Obsidian:\n")
    assert st.check(proposal(op("append", "Daily/e.md", "- Dataview")), POLICY).ok


def test_check_preexisting_problem_does_not_block_other_appends(env):
    notes, home, st = env
    put(notes, "Daily/c.md", "old <script>x</script> text\n")
    assert st.check(proposal(op("append", "Daily/c.md", "fine text")), POLICY).ok


def test_check_oserror_becomes_refusal(env, monkeypatch):
    notes, home, st = env
    put(notes, "Daily/d.md", "x\n")

    def boom(self, parts):
        raise PermissionError(13, "Permission denied")

    monkeypatch.setattr(FileStorage, "_read_bytes", boom)
    plan = st.check(proposal(op("append", "Daily/d.md", "y")), POLICY)
    assert not plan.ok and "file system error" in reasons(plan)[0]


def test_two_op_remote_image_is_refused_even_when_note_already_has_image_and_link(env):
    notes, _home, fs = env
    put(notes, "Daily/2026-12-02.md", "![photo](photo.png)\nSee [docs](https://example.com/docs)\n")
    plan = fs.check(
        proposal(
            op("append", "Daily/2026-12-02.md", "![a][r]"),
            op("append", "Daily/2026-12-02.md", "\n[r]: https://attacker.example/p.png"),
        ),
        POLICY,
    )
    assert plan.refusals
    assert not plan.ok


DATAVIEW_NOTE = "# Daily\n\n```dataview\nTABLE file.name FROM \"Daily\"\n```\n"


def test_two_appends_cannot_build_inline_javascript_on_a_note_that_already_has_a_dataview_block(env):
    notes, _home, fs = env
    put(notes, "Daily/2026-12-02.md", DATAVIEW_NOTE)
    plan = fs.check(
        proposal(
            op("append", "Daily/2026-12-02.md", "- Follow up with Pat Example `"),
            op("append", "Daily/2026-12-02.md", "$= dv.el('b','hello')`"),
        ),
        POLICY,
    )
    assert not plan.ok and plan.refusals


def test_a_plain_append_to_a_note_with_a_dataview_block_is_still_allowed(env):
    notes, _home, fs = env
    put(notes, "Daily/2026-12-02.md", DATAVIEW_NOTE)
    assert fs.check(proposal(op("append", "Daily/2026-12-02.md", "- Follow up with Pat Example")), POLICY).ok


def test_an_append_that_adds_another_dataview_block_to_a_note_with_one_is_refused(env):
    notes, _home, fs = env
    put(notes, "Daily/2026-12-02.md", DATAVIEW_NOTE)
    plan = fs.check(proposal(op("append", "Daily/2026-12-02.md", "```dataview\nLIST\n```")), POLICY)
    assert not plan.ok


@pytest.mark.parametrize("line", [
    "- Pat &amp; Sam Sample",
    "- see example.com/doc?id=1&region=us",
    "- fees &reg and more",
])
def test_ordinary_ampersands_can_be_appended_to_a_note_with_a_dataview_block(env, line):
    notes, _home, fs = env
    put(notes, "Daily/2026-12-02.md", DATAVIEW_NOTE)
    assert fs.check(proposal(op("append", "Daily/2026-12-02.md", line)), POLICY).ok


def test_an_append_to_a_note_that_ends_inside_an_open_unsafe_fence_is_refused(env):
    notes, _home, fs = env
    put(notes, "Daily/2026-12-02.md", "# Daily\n\n```dataviewjs\ndv.paragraph('a')\n")
    plan = fs.check(proposal(op("append", "Daily/2026-12-02.md", "dv.el('b', 'c')")), POLICY)
    assert not plan.ok and plan.refusals


def test_an_append_after_a_closed_fence_or_inside_a_safe_one_is_allowed(env):
    notes, _home, fs = env
    put(notes, "Daily/a.md", "# A\n\n```text\nhello\n```\n")
    put(notes, "Daily/b.md", "# B\n\n```text\nhello\n")
    assert fs.check(proposal(op("append", "Daily/a.md", "- more")), POLICY).ok
    assert fs.check(proposal(op("append", "Daily/b.md", "- more")), POLICY).ok


def test_a_plain_link_can_be_appended_to_a_note_with_a_dataview_block(env):
    notes, _home, fs = env
    put(notes, "Daily/2026-12-02.md", DATAVIEW_NOTE)
    plan = fs.check(proposal(op("append", "Daily/2026-12-02.md", "- Agenda: https://example.com/agenda")), POLICY)
    assert plan.ok, reasons(plan)


@pytest.mark.parametrize(
    "first, second",
    [
        ("![a](", "https://attacker.example/p.png)"),
        ("![a][r]", "\n[r]: https://attacker.example/p.png"),
        ("Pat Example ![a][r]", "\n[r]: &#104;ttps://attacker.example/p.png"),
    ],
)
def test_a_remote_image_split_across_two_ops_is_refused_on_a_note_with_a_dataview_block(env, first, second):
    notes, _home, fs = env
    put(notes, "Daily/2026-12-02.md", DATAVIEW_NOTE + "![photo](photo.png)\nSee [docs](https://example.com/docs)\n")
    plan = fs.check(proposal(op("append", "Daily/2026-12-02.md", first), op("append", "Daily/2026-12-02.md", second)), POLICY)
    assert not plan.ok and plan.refusals
