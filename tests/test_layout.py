"""Layout: on every Lookout page, at phone and desktop widths, nothing runs off its card and nothing scrolls sideways.

Drives the demo rig (tools/demo_video.py, invented notes, 127.0.0.1 only) in headless Chrome. Skipped when there is no Chrome.
The check finds any text whose drawn box runs past the edge of the nearest bordered box around it (or past the screen), and any
sideways scroll. A self-test shows the check does flag a nowrap link squeezed in a flex row, and does not flag a sound one.
"""

import json
import sys
import urllib.parse
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from tools import demo_video as dv  # noqa: E402

WIDTHS = ((320, 844, 2), (375, 844, 2), (390, 844, 2), (1280, 800, 1))
PAGES = ["/today", "/changes", "/more", "/status", "/jobs", "/sources", "/privacy", "/setup", "/voice"]

CHECK_JS = r"""(() => { const out = {sw: document.documentElement.scrollWidth, vw: document.documentElement.clientWidth, bad: []};
  const boxOf = el => { for (let e = el; e && e !== document.body; e = e.parentElement) { const s = getComputedStyle(e);
      if (parseFloat(s.borderRightWidth) > 0 && e.getBoundingClientRect().width > 120) return e; } return document.body; };
  const w = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
  for (let n = w.nextNode(); n; n = w.nextNode()) { if (!n.textContent.trim()) continue; const p = n.parentElement;
    if (!p || p.closest('.sr, [hidden], details:not([open]) > :not(summary)')) continue;
    const r = document.createRange(); r.selectNodeContents(n); const rr = r.getBoundingClientRect(); if (!rr.width) continue;
    const b = boxOf(p).getBoundingClientRect(); const over = Math.round(rr.right - b.right);
    if (over > 1 || rr.right > out.vw + 1) out.bad.push([p.tagName + '.' + (p.className || ''), n.textContent.trim().slice(0, 40), over]); }
  out.bad = out.bad.slice(0, 12); return JSON.stringify(out); })()"""

OPEN_DETAILS_JS = "document.querySelectorAll('details').forEach(x => { x.open = true; })"


def check(driver) -> list[str]:
    """Open every details, run the check, and return one line per problem (empty when the page is fine)."""
    driver.cdp.js(OPEN_DETAILS_JS)
    r = json.loads(driver.cdp.js(CHECK_JS))
    lines = [f"sideways scroll: page is {r['sw']}px wide on a {r['vw']}px screen"] if r["sw"] > r["vw"] else []
    lines += [f"{el} {text!r} runs {over}px past its box" for el, text, over in r["bad"]]
    return lines


@pytest.fixture(scope="module")
def browser(tmp_path_factory):
    exe = dv.find_chrome()
    if not exe:
        pytest.skip("no Chrome or Chromium installed")
    base = tmp_path_factory.mktemp("layout")
    (base / "rig").mkdir()
    with dv.Rig(base / "rig") as rig:
        try:
            chrome = dv.Chrome(exe, base / "profile")
        except RuntimeError:
            pytest.skip("this Chrome would not start headless here")
        with chrome:
            driver = dv.ChromeDriver(chrome, rig.base)
            driver.pair(rig.pair_url())
            rig.run_job("meeting-notes.daily", "meeting")
            rig.run_job("morning-brief.daily", "brief")
            yield rig, driver


def _targets(rig, driver) -> list[str]:
    """Every page to check, in an order that leaves the notes ready for the later ones."""
    pages = ["/", f"/?ask={rig.asks['meeting']}", f"/?ask={rig.asks['brief']}"]
    driver.open("/today")  # a ticked line, so a done line is checked too
    driver.press(dv.Press(r"/check$"))
    pages.append("/today")
    driver.open(f"/?ask={rig.asks['meeting']}")  # a yes, so Changes has something
    driver.press(dv.Press(r"/asks/[^/]+/answer$", "option", "yes"))
    pages += PAGES
    driver.open("/today")
    href = driver.cdp.js("(document.querySelector('a.add-note') || {}).getAttribute && "
                         "document.querySelector('a.add-note').getAttribute('href')")
    assert href and href.startswith("/note?item="), "Today shows no Add a note link"
    pages.append(href)
    return pages


def test_no_page_runs_off_its_card_at_any_width(browser):
    rig, driver = browser
    pages = _targets(rig, driver)
    failures = []
    for width, height, scale in WIDTHS:
        driver.set_viewport(width, height, scale)
        for page in pages:
            driver.open(page)
            failures += [f"{page} at {width}px: {line}" for line in check(driver)]
    assert not failures, "layout problems:\n" + "\n".join(failures)


def test_the_column_starts_under_the_title_on_a_computer(browser):
    _, driver = browser
    driver.set_viewport(1280, 800, 1)
    for page in ("/today", "/changes", "/more", "/status", "/jobs", "/sources", "/privacy", "/setup"):
        driver.open(page)
        got = json.loads(driver.cdp.js(
            "JSON.stringify({tab: document.querySelector('.tab').getBoundingClientRect().left, "
            "card: (document.querySelector('.page > .card, .page > .rows, .page > h2, .page > form, .page > p') || {getBoundingClientRect: () => ({left: -1})})"
            ".getBoundingClientRect().left})"))
        assert got["card"] >= 0 and abs(got["card"] - got["tab"]) <= 1, f"{page}: column at {got['card']}px, title at {got['tab']}px"


NARROW = (
    "<!doctype html><meta name=viewport content='width=device-width'><body style='margin:0'>"
    "<div style='border:2px solid #000;width:200px;padding:4px'>"
    "<div style='display:flex'><span style='white-space:nowrap'>{text}</span></div></div>"
)


def _show(driver, text: str) -> None:
    driver.cdp.call("Page.navigate", url="data:text/html," + urllib.parse.quote(NARROW.format(text=text)))
    driver.cdp.wait_for("document.readyState === 'complete' && document.body !== null")


def test_the_check_flags_a_nowrap_link_squeezed_in_a_row(browser):
    _, driver = browser
    driver.set_viewport(375, 844, 2)
    _show(driver, "An unbreakable run of words that is far wider than the card around it")
    problems = check(driver)
    assert any("past its box" in p for p in problems)


def test_the_check_passes_a_link_that_fits(browser):
    _, driver = browser
    driver.set_viewport(375, 844, 2)
    _show(driver, "Add a note")
    assert check(driver) == []
