"""Tests for tools/leakscan.py. Every datum here is invented; planted leaks are assembled from
pieces so this file never contains a literal the scanner would flag."""
import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
SCANNER = str(ROOT / "tools" / "leakscan.py")

# invented names for the names-file tests
TERM_PERSON = "Quentin " + "Fakename"
TERM_PLACE = "Zorblatt " + "Farm"
PIECES = ("quentin", "fakename", "zorblatt")
BAD_EMAIL = "pat" + "@" + "corp" + ".test"
OK_EMAIL = "dev" + "@" + "example.com"
SESSION = "Claude-" + "Session: 123"


def run(args, cwd, names=None, stdin=""):
    env = dict(os.environ)
    env.pop("MIDSTORY_NAMES_FILE", None)
    env["HOME"] = str(cwd)
    env["GIT_CONFIG_GLOBAL"] = os.devnull
    env["GIT_CONFIG_NOSYSTEM"] = "1"
    if names is not None:
        env["MIDSTORY_NAMES_FILE"] = str(names)
    p = subprocess.run([sys.executable, SCANNER] + list(args), cwd=str(cwd), env=env,
                       input=stdin, capture_output=True, text=True)
    return p.returncode, p.stdout, p.stderr


def scan_text(tmp_path, text, name="note.md"):
    (tmp_path / name).write_text(text, encoding="utf-8")
    return run(["--paths", name, "--generic-only"], tmp_path)


def rules(out):
    found = set()
    for line in out.splitlines():
        parts = line.split(": ")
        if len(parts) >= 3 and not line.startswith("leakscan"):
            found.add(parts[1])
    return found


# ---- generic rules: one planted leak each -------------------------------------------------

# key: (planted text, expected rule id)
PLANTS = {
    "home-mac": ("see " + "/Us" + "ers/" + "pat" + "/notes", "home-path"),
    "home-linux": ("see " + "/ho" + "me/" + "pat" + "/notes", "home-path"),
    "home-wsl": ("see " + "/mnt/c/" + "Us" + "ers/" + "pat" + "/x", "home-path"),
    "home-ostree": ("see " + "/var/" + "ho" + "me/" + "pat" + "/x", "home-path"),
    "home-windows": ("see " + "C:" + "\\Us" + "ers\\" + "pat" + "\\x", "home-path"),
    "home-windows-json": ("see " + "C:" + "\\\\Us" + "ers\\\\" + "pat", "home-path"),
    "home-windows-slash": ("see " + "d:/Us" + "ers/" + "pat" + "/x", "home-path"),
    "home-volume": ("see " + "/Vol" + "umes/" + "PatsDisk" + "/x", "home-path"),
    "home-tilde-user": ("see " + "~" + "pat" + "/notes", "home-path"),
    "ts-name": ("host box." + "tail1234" + ".ts" + ".net", "tailnet"),
    "cgnat-ip": ("ssh " + ".".join(["100", "101", "5", "9"]), "tailnet"),
    "ip-192": ("at " + ".".join(["192", "168", "1", "20"]), "tailnet"),
    "ip-10": ("at " + ".".join(["10", "2", "3", "4"]), "tailnet"),
    "ip-172": ("at " + ".".join(["172", "20", "3", "4"]), "tailnet"),
    "email-github-noreply": ("by 123+bot" + "@users." + "noreply.github.com", "email"),
    "email": ("write to " + BAD_EMAIL, "email"),
    "tok-ant": ("key " + "sk-" + "ant-" + "a1b2c3d4e5f6g7h8", "secret"),
    "tok-sk": ("key " + "sk-" + "A" * 30, "secret"),
    "tok-ghp": ("t " + "gh" + "p_" + "a" * 24, "secret"),
    "tok-pat": ("t " + "github" + "_pat_" + "a" * 24, "secret"),
    "tok-xox": ("t " + "xo" + "xb-" + "1234567890-abc", "secret"),
    "tok-akia": ("t " + "AK" + "IA" + "A" * 16, "secret"),
    "tok-aiza": ("t " + "AI" + "za" + "b" * 35, "secret"),
    "hex": ("t " + "ab12" * 10, "secret"),
    "b64": ("t " + "Ab3" * 25, "secret"),
    "pem": ("-----BEGIN " + "RSA PRIVATE" + " KEY-----", "secret"),
    "phone-parens": ("call " + "(415) " + "123" + "-4567", "phone"),
    "phone-dashes": ("call " + "415" + "-123-" + "4567", "phone"),
    "phone-intl": ("call " + "+44 " + "20 7946 " + "0958", "phone"),
    "phone-uk-national": ("call " + "020 " + "1234 " + "5678", "phone"),
    "phone-uk-mobile": ("call " + "07000 " + "000000", "phone"),
    "zip": ("lives in " + "Springfield, " + "IL " + "62704", "postcode"),
    "zip4": ("send to " + "CA " + "94110" + "-1234", "postcode"),
    "uk-postcode": ("at " + "SW1A " + "2AA", "postcode"),
    "ca-postcode": ("at " + "K1A " + "0B1", "postcode"),
    "web-address": ("see https://" + "git" + "hub.com/pat", "web-address"),
    "web-address-port": ("see http://" + "pats-site.dev:8080/x", "web-address"),
    "street-lane": ("lives at " + "42 " + "Birch " + "Lane", "street-address"),
    "street-road": ("lives at " + "9 " + "Cedar " + "Road", "street-address"),
    "ssh-target": ("run " + "ssh " + "pat" + "ty@" + "buildbox", "ssh-target"),
    "scp-target": ("scp f.txt " + "pat" + "ty@" + "nas:/srv/x", "ssh-target"),
    "rsync-target": ("rsync -a d/ " + "pat" + "ty@" + "nas2:~/d", "ssh-target"),
    "dot-local": ("open " + "pats-mini" + "." + "local", "local-host"),
    "dot-lan": ("open " + "nas" + "." + "lan" + " now", "local-host"),
    "dot-internal": ("open " + "db1" + "." + "internal", "local-host"),
    "dot-home-arpa": ("open " + "tv" + "." + "home" + "." + "arpa", "local-host"),
    "mac-machine": ("host " + "Pat" + "-MacBook" + "-Pro", "machine-name"),
    "mac-possessive": ("on " + "Pat" + "\u2019s " + "MacBook", "machine-name"),
    "win-machine": ("host " + "DESK" + "TOP-" + "AB12CD3", "machine-name"),
    "session-line": (SESSION, "session-link"),
    "session-url": ("https://claude.ai/" + "code/session_" + "01abc", "session-link"),
}


@pytest.mark.parametrize("key", sorted(PLANTS))
def test_planted_leak_caught(tmp_path, key):
    text, rule = PLANTS[key]
    code, out, _ = scan_text(tmp_path, text + "\n")
    assert code == 1, out
    assert rule in rules(out), out


def test_secret_output_is_masked(tmp_path):
    token = "sk-" + "A" * 30
    code, out, _ = scan_text(tmp_path, "k " + token + "\n")
    assert code == 1 and token not in out


def test_leak_in_file_name_caught(tmp_path):
    code, out, _ = scan_text(tmp_path, "hello\n", name=BAD_EMAIL + ".txt")
    assert code == 1 and "email" in rules(out) and "file name" in out


PLACEHOLDER_OK = "\n".join([
    "/Us" + "ers/you/x", "/Us" + "ers/USER/x", "/ho" + "me/user/x", "/Us" + "ers/example/x",
    "/Us" + "ers/me/x", "/Us" + "ers/name/x", "/Us" + "ers/...", "/Us" + "ers/<name>/x",
    "/ho" + "me/$USER/x",
    "127.0.0.1", "192.0.2.7", "198.51.100.9", "203.0.113.5", "8.8.8.8",
    "pat" + "@" + "example.com", "pat" + "@" + "example.org", "pat" + "@" + "example.net",
    "noreply" + "@" + "anthropic.com",
    "sha256:" + "ab" * 32, "sha512:" + "cd" * 64,
    "released 2026-12-01 at 10:30:45, v1.2.3, 2026-12-01T10:00:00+01:00",
    "100 Main St", "7 Example Way", "3 Elm Street", "5 Maple Ave", "1 Oak Rd", "2 Sample Dr",
    "Step 3 then 4 days", "call 555-" + "0142 or " + "(212) " + "555-" + "0100",
    "call 020 " + "7946 0958", "call 07700 " + "900123", "Springfield, IL 00000", "ZIP CA 12345", "at XX1 1XX",
    "https://example.com/x", "https://a.example.com", "http://localhost:8080", "http://127.0.0.1:9", "https://ntfy.sh/x",
    "https://api.wisprflow.ai/v1", "https://lokalbot.com", "https://www.lokalbot.com/x", "https://x.test/y", "file at a.b.c",
    "https://login.tailscale.com/a/x", "https://tailscale.com/download",
    "~/notes and ~5 min and ~weekly", "C:" + "\\Us" + "ers\\you\\x", "/Vol" + "umes/Example/x", "~user/x",
    "docs/ho" + "me/page and var/ho" + "me/x", "ssh user@host", "scp a.txt you@server:/tmp/x", "ssh -p 22 user@example.com", "see notes.local.md and CLAUDE.local",
    "threading.local()", "Apple's iPhone and your-MacBook-Pro", "foo@bar baz without a command",
    "",
])


def test_placeholders_pass(tmp_path):
    code, out, _ = scan_text(tmp_path, PLACEHOLDER_OK)
    assert code == 0, out


def _ts(*parts):
    return ".".join(parts)


RESERVED_TS_HOSTS = [_ts("mac", "tail0000", "ts", "net"), _ts("desk-example", "tail1111", "ts", "net"),
                     _ts("pat-mac", "example", "ts", "net"), _ts("a", "b", "tail0000", "ts", "net")]
LOOKALIKE_TS_HOSTS = [_ts("box", "tail1234", "ts", "net"), _ts("mac", "tail00000", "ts", "net"),
                      _ts("mac", "xtail0000", "ts", "net"), _ts("mac", "tail0000", "ts", "net", "evil", "com"),
                      _ts("xtail0000", "ts", "net"), _ts("mac", "tail0000x", "ts", "net"),
                      _ts("tail0000", "ts", "net"), _ts("mac", "example", "ts", "net", "evil", "com"),
                      _ts("100", "64", "1", "2")]


# tailscale.com is a listed host: it and its subdomains pass, and nothing that only looks like it.
LOOKALIKE_TAILSCALE_URLS = ["https://" + _ts("login", "tailscale", "com", "evil", "net") + "/a/x",
                            "https://" + _ts("eviltailscale", "com") + "/x", "https://" + _ts("tailscale", "co") + "/x",
                            "https://" + _ts("tailscale", "com-evil", "net") + "/x"]


@pytest.mark.parametrize("url", LOOKALIKE_TAILSCALE_URLS)
def test_lookalike_tailscale_addresses_are_still_caught(tmp_path, url):
    code, out, _ = scan_text(tmp_path, "see %s\n" % url)
    assert code == 1 and "web-address" in rules(out), out


@pytest.mark.parametrize("host", RESERVED_TS_HOSTS)
def test_reserved_invented_tailnets_pass_both_rules(tmp_path, host):
    code, out, _ = scan_text(tmp_path, "host %s and https://%s/pair/x and https://%s:8765/\n" % (host, host, host))
    assert code == 0, out


@pytest.mark.parametrize("host", LOOKALIKE_TS_HOSTS)
def test_lookalike_tailnets_are_still_caught(tmp_path, host):
    code, out, _ = scan_text(tmp_path, "host %s\n" % host)
    assert code == 1 and "tailnet" in rules(out), out
    code, out, _ = scan_text(tmp_path, "see https://%s/x\n" % host)
    assert code == 1, out


def test_a_bare_ts_net_web_address_is_caught(tmp_path):
    code, out, _ = scan_text(tmp_path, "see https://" + _ts("ts", "net") + "/pair/x\n")
    assert code == 1 and "web-address" in rules(out), out


def test_lock_file_hashes_pass(tmp_path):
    code, out, _ = scan_text(tmp_path, "hash = " + "ab12" * 10 + "\n", name="uv.lock")
    assert code == 0, out


def test_rule_docs_may_name_session_line(tmp_path):
    code, out, _ = scan_text(tmp_path, "Never add a `Claude-" + "Session:` line.\n")
    assert code == 0, out


# ---- images -------------------------------------------------------------------------------

def _jpeg(tag):
    tiff = (b"MM\x00*" + (8).to_bytes(4, "big") + (1).to_bytes(2, "big")
            + tag.to_bytes(2, "big") + (3).to_bytes(2, "big") + (1).to_bytes(4, "big")
            + (0).to_bytes(4, "big") + (0).to_bytes(4, "big"))
    body = b"Exif\x00\x00" + tiff
    return b"\xff\xd8\xff\xe1" + (len(body) + 2).to_bytes(2, "big") + body + b"\xff\xd9"


def test_exif_gps_caught(tmp_path):
    (tmp_path / "p.jpg").write_bytes(_jpeg(0x8825))
    code, out, _ = run(["--paths", "p.jpg", "--generic-only"], tmp_path)
    assert code == 1 and "exif-gps" in out


def test_exif_without_gps_is_a_warning_and_the_image_needs_an_allow_entry(tmp_path):
    (tmp_path / "p.jpg").write_bytes(_jpeg(0x0112))
    code, out, _ = run(["--paths", "p.jpg", "--generic-only"], tmp_path)
    assert code == 1 and "binary-file" in rules(out) and "exif-warn" in out
    (tmp_path / ".leakscan-allow").write_text("p.jpg binary-file  # invented test image\n")
    code, out, _ = run(["--paths", "p.jpg", "--generic-only"], tmp_path)
    assert code == 0 and "exif-warn" in out, out


def test_binary_file_is_a_finding_unless_allowed(tmp_path):
    (tmp_path / "b.bin").write_bytes(b"\x00\x01" + b"sk-" + b"A" * 30)
    code, out, _ = run(["--paths", "b.bin", "--generic-only"], tmp_path)
    assert code == 1 and "b.bin:0: binary-file" in out, out
    (tmp_path / ".leakscan-allow").write_text("b.bin binary-file  # invented fixture\n")
    code, out, _ = run(["--paths", "b.bin", "--generic-only"], tmp_path)
    assert code == 0, out


@pytest.mark.parametrize("name,data", [
    ("doc.pdf", b"%PDF-1.4\n1 0 obj\x00\x01\x02"), ("x.zip", b"PK\x03\x04\x00\x00"),
    ("x.sqlite", b"SQLite format 3\x00" + b"\x00" * 8), ("x.png", b"\x89PNG\r\n\x1a\n" + b"\x00" * 12),
    ("latin.txt", b"caf\xe9 \xff\xfe"),
])
def test_binary_kinds_are_findings(tmp_path, name, data):
    (tmp_path / name).write_bytes(data)
    code, out, _ = run(["--paths", name, "--generic-only"], tmp_path)
    assert code == 1 and "binary-file" in rules(out), out


def test_utf16_text_with_bom_is_decoded_and_scanned(tmp_path):
    (tmp_path / "u.txt").write_bytes(("write to " + BAD_EMAIL + "\n").encode("utf-16"))
    code, out, _ = run(["--paths", "u.txt", "--generic-only"], tmp_path)
    assert code == 1 and "email" in rules(out) and "binary-file" not in rules(out), out
    (tmp_path / "ok.txt").write_bytes("all fine here\n".encode("utf-16-le").join([b"\xff\xfe", b""]))
    code, out, _ = run(["--paths", "ok.txt", "--generic-only"], tmp_path)
    assert code == 0, out


# ---- names --------------------------------------------------------------------------------

@pytest.fixture
def names_file(tmp_path_factory):
    d = tmp_path_factory.mktemp("names")
    f = d / "names.txt"
    f.write_text("# people\n" + TERM_PERSON + "\n\n# places\n" + TERM_PLACE + "\n", encoding="utf-8")
    f.chmod(0o600)
    return f


def assert_no_term(*outs):
    for o in outs:
        low = o.lower()
        for piece in PIECES:
            assert piece not in low


def test_names_in_body_across_lines_and_in_file_name(tmp_path, names_file):
    (tmp_path / "a.md").write_text("met " + TERM_PERSON.upper() + " today\n")
    (tmp_path / "b.md").write_text("at the zorblatt\nfarm gate\n")
    (tmp_path / "c.md").write_text("zorblatt_farm and " + TERM_PERSON.replace(" ", "-") + "\n")
    (tmp_path / "Quentin_Fakename.txt").write_text("nothing here\n")
    (tmp_path / "ok.md").write_text("Quentin alone is fine, Farm too\n")
    code, out, err = run(["--paths", "."], tmp_path, names=names_file)
    assert code == 1
    assert "a.md:1: names: category 'people' (names file line 2)" in out
    assert "b.md:1: names: category 'places' (names file line 5)" in out
    assert "c.md:1:" in out
    assert "[name].txt:0: names" in out
    assert "ok.md" not in out
    assert_no_term(out, err)


def test_names_joined_by_dot_or_nothing(tmp_path, names_file):
    forms = {"dot.md": "quentin.fakename", "none.md": "quentinfakename", "camel.md": "QuentinFakename",
             "dotplace.md": "Zorblatt.Farm", "caps.md": "ZORBLATTFARM"}
    for name, text in forms.items():
        (tmp_path / name).write_text("see " + text + " here\n")
    (tmp_path / "ok.md").write_text("quentinfakenamesake and xquentinfakename\n")
    code, out, err = run(["--paths", "."], tmp_path, names=names_file)
    assert code == 1
    for name in forms:
        assert name + ":1: names" in out, out
    assert "ok.md" not in out
    assert_no_term(out, err)


def test_names_disguised_in_text(tmp_path, names_file):
    zw = "\u200b"
    forms = {
        "zerowidth.md": "Quen" + zw + "tin Fakename",
        "softhyphen.md": "Quentin Fake\u00adname",
        "fullwidth.md": "\uff31uentin \uff26akename",
        "cyrillic.md": "Qu\u0435ntin Fakenam\u0435",
        "percent.md": "Quentin%20Fakename",
        "entity.md": "&#81;uentin Fakename",
        "uescape.md": "\\u0051uentin Fakename",
        "base64.md": "token " + __import__("base64").b64encode(TERM_PERSON.encode()).decode(),
    }
    for name, text in forms.items():
        (tmp_path / name).write_text("see " + text + " here\n")
    code, out, err = run(["--paths", "."], tmp_path, names=names_file)
    assert code == 1
    for name in forms:
        assert name + ":1: names" in out, (name, out)
    assert_no_term(out, err)


def test_names_with_accents_match_without_and_the_reverse(tmp_path):
    f = tmp_path / "names.txt"
    f.write_text("Jos\u00e9 " + "Zorblatt\nZoe " + "Fakename\n", encoding="utf-8")
    f.chmod(0o600)
    (tmp_path / "a.md").write_text("see Jose Zorblatt\n", encoding="utf-8")
    (tmp_path / "b.md").write_text("see Zo\u00eb Fakename\n", encoding="utf-8")
    (tmp_path / "c.md").write_text("see Jose Other\n", encoding="utf-8")
    code, out, err = run(["--paths", "a.md", "b.md", "c.md"], tmp_path, names=f)
    assert code == 1 and "a.md:1: names" in out and "b.md:1: names" in out and "c.md" not in out, out
    assert_no_term(out, err)


@pytest.mark.parametrize("text", [
    "pat" + "%4" + "0corp.test", "pat" + "&#6" + "4;corp.test", "pat" + "&#x4" + "0;corp.test",
    "pat" + "\\" + "u0040corp.test", "pat" + chr(0xFF20) + "corp.test",
    "pat" + "@" + "co\u200b" + "rp.test", "pat" + "@" + "c\u043e" + "rp.test",
    "see " + __import__("base64").b64encode(BAD_EMAIL.encode()).decode(),
])
def test_disguised_email_caught(tmp_path, text):
    code, out, _ = scan_text(tmp_path, text + "\n")
    assert code == 1 and "email" in rules(out), out


def test_names_whole_word_only(tmp_path, names_file):
    (tmp_path / "a.md").write_text("Xquentin fakenamey\n")
    code, out, _ = run(["--paths", "a.md"], tmp_path, names=names_file)
    assert code == 0, out


def test_names_in_tree_mode_never_printed(tmp_path, names_file):
    repo = make_repo(tmp_path / "r")
    commit(repo, {"n.md": "hi " + TERM_PLACE + "\n"}, "add note")
    code, out, err = run(["--tree", "HEAD", "--generic-only"], repo)
    assert code == 0
    code, out, err = run(["--tree", "HEAD"], repo, names=names_file)
    assert code == 1 and "names" in out
    assert_no_term(out, err)


def test_names_in_commit_message_caught(tmp_path, names_file):
    repo = make_repo(tmp_path / "r")
    sha = commit(repo, {"a.md": "fine\n"}, "visit " + TERM_PLACE)
    code, out, err = run(["--pre-push"], repo, names=names_file, stdin=push_line(sha))
    assert code == 1 and "/message" in out and "names" in rules(out)
    assert_no_term(out, err)


def test_group_readable_names_file_refused(tmp_path, names_file):
    names_file.chmod(0o640)
    (tmp_path / "a.md").write_text("fine\n")
    code, out, err = run(["--paths", "a.md"], tmp_path, names=names_file)
    assert code == 2 and "chmod" in err
    assert_no_term(out, err)
    names_file.chmod(0o604)
    assert run(["--paths", "a.md"], tmp_path, names=names_file)[0] == 2


def test_missing_names_file_is_error_unless_generic_only(tmp_path):
    (tmp_path / "a.md").write_text("fine\n")
    code, _, _ = run(["--paths", "a.md"], tmp_path, names=tmp_path / "nope.txt")
    assert code == 2
    code, _, _ = run(["--paths", "a.md", "--generic-only"], tmp_path, names=tmp_path / "nope.txt")
    assert code == 0


# ---- .leakscan-allow ----------------------------------------------------------------------

def test_allow_file_for_generic_rule(tmp_path):
    (tmp_path / "doc.md").write_text("mail " + BAD_EMAIL + "\n")
    assert run(["--paths", "doc.md", "--generic-only"], tmp_path)[0] == 1
    (tmp_path / ".leakscan-allow").write_text("doc.md email  # invented, test fixture\n")
    code, out, _ = run(["--paths", "doc.md", "--generic-only"], tmp_path)
    assert code == 0, out
    # a different rule in the same file is still caught
    (tmp_path / "doc.md").write_text("mail " + BAD_EMAIL + "\nip " + ".".join(["10", "1", "1", "1"]) + "\n")
    code, out, _ = run(["--paths", "doc.md", "--generic-only"], tmp_path)
    assert code == 1 and "tailnet" in out


@pytest.mark.parametrize("entry", ["* email", "*.md email", "**/a.md email", "[a]* email", "?.md email"])
def test_allow_file_refuses_catch_all_globs(tmp_path, entry):
    (tmp_path / "a.md").write_text("write to " + BAD_EMAIL + "\n")
    (tmp_path / ".leakscan-allow").write_text(entry + "  # too broad\n")
    code, out, _ = run(["--paths", "a.md", "--generic-only"], tmp_path)
    assert code == 1 and "email" in rules(out) and "allow-file" in rules(out), out


def test_allow_file_keeps_narrow_globs(tmp_path):
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs" / "a.md").write_text("write to " + BAD_EMAIL + "\n")
    (tmp_path / ".leakscan-allow").write_text("docs/*.md email  # invented\n")
    code, out, _ = run(["--paths", "docs/a.md", "--generic-only"], tmp_path)
    assert code == 0, out


def test_allow_file_cannot_allow_names(tmp_path, names_file):
    (tmp_path / "a.md").write_text("met " + TERM_PERSON + "\n")
    (tmp_path / ".leakscan-allow").write_text("a.md names  # nope\n")
    code, out, err = run(["--paths", "a.md"], tmp_path, names=names_file)
    assert code == 1 and "names: category" in out and "cannot be allowed" in out
    assert_no_term(out, err)


def _blob(data):
    import hashlib
    return hashlib.sha1(b"blob %d\x00" % len(data) + data).hexdigest()


def test_allow_entry_for_one_exact_version_covers_that_content_only(tmp_path):
    body = "mail " + BAD_EMAIL + "\n"
    (tmp_path / "doc.md").write_text(body)
    (tmp_path / ".leakscan-allow").write_text("doc.md@%s email  # reviewed old version\n" % _blob(body.encode()))
    code, out, _ = run(["--paths", "doc.md", "--generic-only"], tmp_path)
    assert code == 0, out
    # any change to the file is a new version: scanned as usual
    (tmp_path / "doc.md").write_text(body + "more\n")
    code, out, _ = run(["--paths", "doc.md", "--generic-only"], tmp_path)
    assert code == 1 and "email" in rules(out), out
    # the same content under another path is not covered either
    (tmp_path / "doc.md").write_text(body)
    (tmp_path / "other.md").write_text(body)
    code, out, _ = run(["--paths", "doc.md", "other.md", "--generic-only"], tmp_path)
    assert code == 1 and "other.md:1: email" in out and "doc.md:1" not in out, out


def test_a_blob_id_after_at_passes_only_in_the_allow_file(tmp_path):
    hexid = "b" * 20 + "0123456789abcdef0123"
    (tmp_path / ".leakscan-allow").write_text("doc.md@%s email  # reviewed\n" % hexid)
    (tmp_path / "doc.md").write_text("token x@%s\n" % hexid)
    code, out, _ = run(["--paths", ".leakscan-allow", "doc.md", "--generic-only"], tmp_path)
    assert code == 1 and "doc.md:1: secret" in out and ".leakscan-allow:1" not in out, out


@pytest.mark.parametrize("suffix", ["@abc123", "@" + "A" * 40, "@" + "a" * 39])
def test_allow_entry_with_a_bad_version_id_is_refused(tmp_path, suffix):
    (tmp_path / "doc.md").write_text("mail " + BAD_EMAIL + "\n")
    (tmp_path / ".leakscan-allow").write_text("doc.md%s email  # bad id\n" % suffix)
    code, out, _ = run(["--paths", "doc.md", "--generic-only"], tmp_path)
    assert code == 1 and "email" in rules(out) and "allow-file" in rules(out), out


def test_exact_version_entry_cannot_allow_names(tmp_path, names_file):
    body = "met " + TERM_PERSON + "\n"
    (tmp_path / "a.md").write_text(body)
    (tmp_path / ".leakscan-allow").write_text("a.md@%s names  # nope\n" % _blob(body.encode()))
    code, out, err = run(["--paths", "a.md"], tmp_path, names=names_file)
    assert code == 1 and "names: category" in out and "cannot be allowed" in out
    assert_no_term(out, err)


# ---- git: pre-push, tree, worktree --------------------------------------------------------

def git(repo, *args, env=None):
    e = dict(os.environ, GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1")
    if env:
        e.update(env)
    return subprocess.run(["git"] + list(args), cwd=str(repo), env=e, check=True,
                          capture_output=True, text=True).stdout.strip()


def make_repo(path, email=OK_EMAIL):
    path.mkdir(parents=True, exist_ok=True)
    git(path, "init", "-q", "-b", "main")
    git(path, "config", "user.name", "Dev Example")
    git(path, "config", "user.email", email)
    git(path, "config", "--add", "leakscan.allowedEmail", email)
    return path


def commit(repo, files, msg, author_email=None):
    for name, body in files.items():
        p = repo / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(body)
        git(repo, "add", name)
    env = {"GIT_AUTHOR_EMAIL": author_email} if author_email else None
    git(repo, "commit", "-q", "-m", msg, env=env)
    return git(repo, "rev-parse", "HEAD")


def push_line(sha, remote_sha="0" * 40):
    return "refs/heads/main %s refs/heads/main %s\n" % (sha, remote_sha)


def test_pre_push_clean_passes(tmp_path):
    repo = make_repo(tmp_path / "r")
    sha = commit(repo, {"a.md": "Pat Example likes Example Corp\n"}, "first note")
    code, out, err = run(["--pre-push", "--generic-only"], repo, stdin=push_line(sha))
    assert code == 0, out + err


def test_pre_push_catches_bad_author_and_session_line(tmp_path):
    repo = make_repo(tmp_path / "r")
    commit(repo, {"a.md": "fine\n"}, "first note")
    sha = commit(repo, {"b.md": "fine too\n"}, "second\n\n" + SESSION, author_email=BAD_EMAIL)
    code, out, err = run(["--pre-push", "--generic-only"], repo, stdin=push_line(sha))
    assert code == 1
    assert "identity" in rules(out) and "session-link" in rules(out), out
    assert "/author:0: identity" in out and "/message:" in out


def test_github_noreply_is_fine_only_as_the_commit_identity(tmp_path):
    noreply = "123+bot" + "@users." + "noreply.github.com"
    repo = make_repo(tmp_path / "r", email=noreply)
    sha = commit(repo, {"a.md": "fine\n"}, "note")
    code, out, _ = run(["--pre-push", "--generic-only"], repo, stdin=push_line(sha))
    assert code == 0, out
    sha = commit(repo, {"b.md": "by " + noreply + "\n"}, "second")
    code, out, _ = run(["--pre-push", "--generic-only"], repo, stdin=push_line(sha))
    assert code == 1 and "b.md:1: email" in out, out


def test_pre_push_scans_tag_message_tagger_and_ref_names(tmp_path):
    repo = make_repo(tmp_path / "r")
    sha = commit(repo, {"a.md": "fine\n"}, "note")
    git(repo, "tag", "-a", "v1", "-m", "release\n\n" + SESSION, env={"GIT_COMMITTER_EMAIL": BAD_EMAIL})
    tag = git(repo, "rev-parse", "v1")
    git(repo, "tag", BAD_EMAIL.replace("@", "-at-") + "-" + "x", sha)
    line = "refs/tags/v1 %s refs/tags/v1 %s\n" % (tag, "0" * 40)
    code, out, _ = run(["--pre-push", "--generic-only"], repo, stdin=line)
    assert code == 1, out
    assert "/message:" in out and "session-link" in rules(out) and "tag-" in out and "/tagger:0: identity" in out, out
    line = "refs/heads/" + "pat" + "@" + "corp" + ".test " + sha + " refs/heads/x " + "0" * 40 + "\n"
    code, out, _ = run(["--pre-push", "--generic-only"], repo, stdin=line)
    assert code == 1 and "ref-name:1: email" in out, out


def test_pre_push_skips_commits_the_remote_has(tmp_path):
    repo = make_repo(tmp_path / "r")
    old = commit(repo, {"a.md": "fine\n"}, SESSION)
    new = commit(repo, {"b.md": "fine\n"}, "second")
    code, out, _ = run(["--pre-push", "--generic-only"], repo, stdin=push_line(new, old))
    assert code == 0, out


def test_pre_push_scans_the_pushed_tree(tmp_path):
    repo = make_repo(tmp_path / "r")
    sha = commit(repo, {"a.md": "ip " + ".".join(["192", "168", "0", "9"]) + "\n"}, "note")
    code, out, _ = run(["--pre-push", "--generic-only"], repo, stdin=push_line(sha))
    assert code == 1 and "a.md:1: tailnet" in out


def test_pre_push_empty_allowed_list_fails_and_no_identity_skips(tmp_path):
    repo = make_repo(tmp_path / "r")
    sha = commit(repo, {"a.md": "fine\n"}, "note")
    git(repo, "config", "--unset-all", "leakscan.allowedEmail")
    code, out, _ = run(["--pre-push", "--generic-only"], repo, stdin=push_line(sha))
    assert code == 1 and "identity" in out
    code, out, _ = run(["--pre-push", "--no-identity", "--generic-only"], repo, stdin=push_line(sha))
    assert code == 0, out


def test_pre_push_ref_deletion_and_no_input(tmp_path):
    repo = make_repo(tmp_path / "r")
    commit(repo, {"a.md": "fine\n"}, "note")
    assert run(["--pre-push", "--generic-only"], repo, stdin="")[0] == 0
    line = "(delete) %s refs/heads/x %s\n" % ("0" * 40, "1" * 40)
    assert run(["--pre-push", "--generic-only"], repo, stdin=line)[0] == 0


def _bare(path):
    path.mkdir(parents=True)
    git(path, "init", "-q", "--bare", "-b", "main")
    return path


def test_pre_push_new_remote_scans_all_history(tmp_path):
    repo = make_repo(tmp_path / "r")
    leaky = "ip " + ".".join(["192", "168", "0", "9"]) + "\n"
    commit(repo, {"gone.md": leaky}, "first\n\n" + SESSION)
    git(repo, "rm", "-q", "gone.md")
    git(repo, "commit", "-q", "-m", "remove it")
    tip = commit(repo, {"b.md": "fine\n"}, "third")
    bare = _bare(tmp_path / "new.git")
    git(repo, "remote", "add", "fresh", str(bare))
    code, out, _ = run(["--pre-push", "--generic-only", "fresh", str(bare)], repo, stdin=push_line(tip))
    assert code == 1
    assert "gone.md:1: tailnet" in out, out          # added and removed before the tip
    assert "session-link" in rules(out), out         # message of the oldest commit


def test_pre_push_reviewed_old_version_passes_and_new_content_is_still_caught(tmp_path):
    repo = make_repo(tmp_path / "r")
    old = "host " + ".".join(["192", "168", "0", "9"]) + "\n"
    commit(repo, {"t.md": old}, "first")
    commit(repo, {"t.md": "host nas-example.internal\n"}, "reword it")
    entry = "t.md@%s tailnet  # reviewed old version\n" % _blob(old.encode())
    tip = commit(repo, {".leakscan-allow": entry}, "allow the reviewed old version")
    bare = _bare(tmp_path / "new.git")
    git(repo, "remote", "add", "fresh", str(bare))
    code, out, err = run(["--pre-push", "--generic-only", "fresh", str(bare)], repo, stdin=push_line(tip))
    assert code == 0, out + err
    # a new leak in the same file, even the same rule, is a new version and is caught
    tip2 = commit(repo, {"t.md": "host " + ".".join(["192", "168", "0", "10"]) + "\n"}, "new leak")
    code, out, _ = run(["--pre-push", "--generic-only", "fresh", str(bare)], repo, stdin=push_line(tip2))
    assert code == 1 and "t.md:1: tailnet" in out, out


def test_pre_push_only_the_target_remotes_refs_count(tmp_path):
    repo = make_repo(tmp_path / "r")
    old = commit(repo, {"a.md": "fine\n"}, SESSION)
    git(repo, "remote", "add", "origin", str(_bare(tmp_path / "o.git")))
    git(repo, "remote", "add", "fresh", str(_bare(tmp_path / "f.git")))
    git(repo, "push", "-q", "origin", "main")        # origin now has the old commit (tracking ref made)
    new = commit(repo, {"b.md": "fine\n"}, "second")
    ok, out, _ = run(["--pre-push", "--generic-only", "origin", "x"], repo, stdin=push_line(new, old))
    assert ok == 0, out
    code, out, _ = run(["--pre-push", "--generic-only", "fresh", "x"], repo, stdin=push_line(new))
    assert code == 1 and "session-link" in rules(out), out


def test_hook_passes_remote_arguments(tmp_path):
    repo = make_repo(tmp_path / "r")
    (repo / "tools").mkdir()
    (repo / "tools" / "leakscan.py").write_text(Path(SCANNER).read_text())
    (repo / ".githooks").mkdir()
    hook = repo / ".githooks" / "pre-push"
    hook.write_text((ROOT / ".githooks" / "pre-push").read_text())
    hook.chmod(0o755)
    git(repo, "config", "core.hooksPath", ".githooks")
    names = tmp_path / "names.txt"
    names.write_text("Zorblatt " + "Quux\n")
    names.chmod(0o600)
    env = dict(MIDSTORY_NAMES_FILE=str(names), HOME=str(tmp_path))
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "first\n\n" + SESSION)
    commit(repo, {"b.md": "fine\n"}, "second")
    bare = _bare(tmp_path / "n.git")
    git(repo, "remote", "add", "fresh", str(bare))
    p = subprocess.run(["git", "push", "fresh", "main"], cwd=str(repo), capture_output=True, text=True,
                       env=dict(os.environ, GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1", **env))
    assert p.returncode != 0 and "session-link" in p.stdout + p.stderr, p.stdout + p.stderr


def test_pre_push_dates_flag_checks_offsets(tmp_path):
    repo = make_repo(tmp_path / "r")
    utc = {"GIT_AUTHOR_DATE": "2026-12-01T10:00:00+0000", "GIT_COMMITTER_DATE": "2026-12-01T10:00:00+0000"}
    local = {"GIT_AUTHOR_DATE": "2026-12-01T10:00:00+0100", "GIT_COMMITTER_DATE": "2026-12-01T10:00:00+0000"}
    (repo / "a.md").write_text("fine\n")
    git(repo, "add", "a.md")
    git(repo, "commit", "-q", "-m", "one", env=utc)
    good = git(repo, "rev-parse", "HEAD")
    (repo / "b.md").write_text("fine\n")
    git(repo, "add", "b.md")
    git(repo, "commit", "-q", "-m", "two", env=local)
    bad = git(repo, "rev-parse", "HEAD")
    code, out, _ = run(["--pre-push", "--generic-only", "--dates"], repo, stdin=push_line(good))
    assert code == 0, out
    code, out, _ = run(["--pre-push", "--generic-only", "--dates"], repo, stdin=push_line(bad, good))
    assert code == 1 and "/author:0: commit-date" in out and "/committer" not in out, out
    code, out, _ = run(["--pre-push", "--generic-only"], repo, stdin=push_line(bad, good))   # off by default
    assert code == 0, out


def test_worktree_sees_untracked_but_not_ignored(tmp_path):
    repo = make_repo(tmp_path / "r")
    commit(repo, {".gitignore": "secret.txt\n", "a.md": "fine\n"}, "note")
    bad = "see " + "/Us" + "ers/pat/x\n"
    (repo / "new.md").write_text(bad)
    (repo / "secret.txt").write_text(bad)
    code, out, _ = run(["--worktree", "--generic-only"], repo)
    assert code == 1 and "new.md:1: home-path" in out and "secret.txt" not in out


def test_hook_and_setup_script(tmp_path):
    hook = ROOT / ".githooks" / "pre-push"
    assert os.access(hook, os.X_OK)
    assert "tools/leakscan.py --pre-push" in hook.read_text()
    repo = make_repo(tmp_path / "r")
    git(repo, "config", "--unset-all", "leakscan.allowedEmail")
    (repo / "tools").mkdir()
    (repo / "tools" / "dev-setup.sh").write_text((ROOT / "tools" / "dev-setup.sh").read_text())
    env = dict(os.environ, GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1")
    for _ in range(2):
        subprocess.run(["sh", "tools/dev-setup.sh"], cwd=str(repo), check=True,
                       capture_output=True, env=env)
    assert git(repo, "config", "--get", "core.hooksPath") == ".githooks"
    assert git(repo, "config", "--get-all", "leakscan.allowedEmail") == OK_EMAIL


# ---- the real repo ------------------------------------------------------------------------

def test_real_repo_is_clean():
    code, out, err = run(["--tree", "HEAD", "--generic-only", "--no-identity"], ROOT)
    assert code == 0, out + err
    code, out, err = run(["--worktree", "--generic-only"], ROOT)
    assert code == 0, out + err


def test_pre_push_allowed_identity_name_is_not_a_names_finding(tmp_path, names_file):
    # The owner's name may be in the names file (to catch it in content) and is also the commit author:
    # an author whose email is allowed is checked by email only.
    repo = make_repo(tmp_path / "r")
    git(repo, "config", "user.name", TERM_PERSON)
    sha = commit(repo, {"a.md": "Pat Example likes Example Corp\n"}, "first note")
    code, out, err = run(["--pre-push"], repo, names=names_file, stdin=push_line(sha))
    assert code == 0, out + err
    # the same name from an email that isn't allowed is still caught, and never printed
    sha2 = commit(repo, {"b.md": "fine\n"}, "second", author_email="other" + "@" + "example.org")
    code, out, err = run(["--pre-push"], repo, names=names_file, stdin=push_line(sha2))
    assert code == 1 and "names" in rules(out) and "identity" in rules(out), out
    assert_no_term(out, err)


# ---- a large names file: same matches as one big alternation, and fast --------------------

def _load_scanner_module():
    import importlib.util
    spec = importlib.util.spec_from_file_location("leakscan_under_test", SCANNER)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _invented_terms(count, seed=7):
    import random
    rnd = random.Random(seed)
    cons, vow = "bcdfghjklmnprstvwz", "aeiou"

    def word():
        return rnd.choice(cons).upper() + "".join(rnd.choice(vow + cons) for _ in range(rnd.randint(4, 9)))
    return [word() + (" " + word() if i % 2 else "") for i in range(count)]


def _write_names(path, terms, extra=()):
    path.write_text("# invented\n" + "\n".join(list(terms) + list(extra)) + "\n", encoding="utf-8")
    path.chmod(0o600)
    return path


def _reference_scan(words_lists, text):
    """The scanner's original matcher: every term in one case-insensitive alternation."""
    import re
    import unicodedata
    sep = r"(?:[ \t]*\r?\n[ \t]*(?:(?:#+|//|>+|\*|;|--)[ \t]*)?|[ \t_\-.]{1,3})"
    mod = _load_scanner_module()
    orig = list(range(len(words_lists)))
    words_lists = list(words_lists)
    for i, words in enumerate(list(words_lists)):   # extra forms: joined with no separator, accents dropped
        for extra in mod.name_variants(words):
            words_lists.append(extra)
            orig.append(i)
    parts = ["(?P<n%d>%s)" % (i, sep.join(re.escape(w) for w in words)) for i, words in enumerate(words_lists)]
    rx = re.compile(r"(?<![^\W_])(?:%s)(?![^\W_])" % "|".join(parts), re.IGNORECASE)
    text = unicodedata.normalize("NFC", text)
    seen, out = set(), []
    for m in rx.finditer(text):
        idx = orig[int(m.lastgroup[1:])]
        key = (text.count("\n", 0, m.start()) + 1, idx + 1)
        if key not in seen:
            seen.add(key)
            out.append(key)
    return out


def test_large_names_file_matches_like_one_alternation():
    import random
    mod = _load_scanner_module()
    words_lists = [t.split() for t in _invented_terms(2500)]
    words_lists += [["zq" + "xhandle"], ["+1", "zq" + "xterm"], ["José", "Zq" + "xaccent"],
                    ["kel" + "vin"], ["Zq" + "x", "Zq" + "xfoo"], ["Zq" + "x"], ["@zq" + "xat"]]
    names = mod.Names([(w, "c", i + 1) for i, w in enumerate(words_lists)])
    rnd = random.Random(3)
    pool = [" ".join(w) for w in rnd.sample(words_lists, 60)]
    pool += ["zq" + "xhandle", "@zq" + "xat", "+1 zq" + "xterm", "JOSÉ ZQ" + "XACCENT", "K" + "elvin",
             "zq" + "x", "zq" + "xfoo", "zq" + "xfoos", "xzq" + "x", "zq" + "x_zq" + "xfoo"]
    glue = [" ", "\n", "\n# ", "-", "_", "  ", ".", ",", "", "x", "\n\n", "\t"]
    for _ in range(300):
        text = ""
        for _ in range(rnd.randint(1, 12)):
            piece = rnd.choice(pool)
            piece = rnd.choice([piece, piece.upper(), piece.lower(), piece.swapcase()])
            text += rnd.choice(glue) + piece
        got = [(ln, nl) for ln, _c, nl in names.scan(text)]
        assert got == _reference_scan(words_lists, text), repr(text)


def test_large_names_file_cli_planted_term(tmp_path):
    names = _write_names(tmp_path / "n.txt", _invented_terms(2500), extra=["Zq" + "xplanted Zq" + "xperson"])
    (tmp_path / "hit.md").write_text("met zq" + "xPLANTED\nZQ" + "XPERSON today\n")
    (tmp_path / "miss.md").write_text("xzq" + "xplanted zq" + "xpersons zq" + "xplanted2\nzq" + "xplanted\n")
    code, out, err = run(["--paths", "hit.md", "miss.md"], tmp_path, names=names)
    assert code == 1, out + err
    assert "hit.md:1: names: category 'invented' (names file line 2502)" in out, out
    assert "miss.md" not in out
    assert "zqx" not in (out + err).lower()


def test_blob_cache_gives_same_findings_as_scanning_each_tree(tmp_path):
    names = _write_names(tmp_path / "n.txt", _invented_terms(300), extra=[TERM_PERSON])
    repo = make_repo(tmp_path / "r")
    commit(repo, {"keep.md": "met " + TERM_PERSON + "\n", "b.md": "fine\n"}, "one")
    commit(repo, {"b.md": "still fine\n"}, "two")
    c3 = commit(repo, {"b.md": "met " + TERM_PERSON.upper() + "\n"}, "three")
    stdin = push_line(c3)
    code, out, err = run(["--pre-push"], repo, names=names, stdin=stdin)
    assert code == 1, out + err
    mine = ("keep.md", "b.md")
    pushed = [l for l in out.splitlines() if l.startswith(mine)]
    _c, tree_out, _e = run(["--tree", c3], repo, names=names)
    assert pushed == [l for l in tree_out.splitlines() if l.startswith(mine)] and len(pushed) == 2
    # a tip listed twice in the hook input is scanned once and reports the same lines
    _c, out2, _e = run(["--pre-push"], repo, names=names, stdin=stdin + stdin.replace("main", "other"))
    assert [l for l in out2.splitlines() if l.startswith(mine)] == pushed
    assert_no_term(out, out2, err)


def test_worktree_scan_with_2500_terms_is_fast(tmp_path):
    import time
    names = _write_names(tmp_path / "n.txt", _invented_terms(2500))
    repo = make_repo(tmp_path / "r")
    body = "".join("Pat Example wrote note %d about Example Corp and the plan for the week.\n" % i
                   for i in range(40))
    for i in range(200):
        (repo / ("note%03d.md" % i)).write_text(body)
    start = time.monotonic()
    code, out, err = run(["--worktree"], repo, names=names)
    elapsed = time.monotonic() - start
    assert code == 0, out + err
    assert elapsed < 5, "worktree scan took %.1fs" % elapsed


GH = "https://" + "git" + "hub.com/"
UPLOAD = GH + "user-attachments/assets/" + "b4beb4b9-b4ac-4cfe-af08-fb081072b73b"


@pytest.mark.parametrize("text", [UPLOAD, "watch: " + UPLOAD + " (three minutes)", "[video](" + UPLOAD + ")", UPLOAD + ".",
                                  "<video src=\"" + UPLOAD + "\">"])
def test_a_github_upload_address_is_fine(tmp_path, text):
    code, out, _ = scan_text(tmp_path, text + "\n")
    assert code == 0, out


@pytest.mark.parametrize("text", [
    GH + "pat",                                                     # a username
    GH + "user-attachments/assets/not-a-random-id",
    UPLOAD + "/pat",                                                # anything after the id
    UPLOAD + "?from=pat",
    UPLOAD + "#pat",
    UPLOAD + ".evil",
    UPLOAD.replace("b4beb4b9", "B4BEB4B9"),
    UPLOAD.replace("https://", "http://"),
    UPLOAD.replace("https://", "https://pat@"),                     # a login in the address
    UPLOAD.replace(GH, "https://" + "git" + "hub.com.pats-site.dev/"),
])
def test_other_github_addresses_still_count(tmp_path, text):
    code, out, _ = scan_text(tmp_path, "see " + text + "\n")
    assert code == 1 and "web-address" in rules(out), out
