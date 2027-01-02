"""The demo page in real browsers. Needs the running system and Playwright:

    pip install -r requirements-browser.txt
    playwright install chromium firefox webkit
    docker compose up --build -d
    python -m pytest tests/browser

BROWSERS=chrome,msedge uses the browsers that are already on this computer. A browser that is not
installed is skipped. The tests reset the PAYROLL system and the one-time codes.

On Windows, WebKit runs in Docker: Playwright's WebKit for Windows has no Ed25519, but Safari and WebKit on
Linux do. The first run downloads the image (3.5 GB on disk)."""
import importlib.metadata
import json
import os
import re
import subprocess
import sys
import time
import urllib.error
import urllib.request
import pytest
from sqlalchemy import create_engine, text
from rejoinguard.intake.enroll import add_staff
from scripts.local import local_url, rejoinguard_url

playwright = pytest.importorskip("playwright.sync_api", reason="Playwright is not installed")
expect, Error = playwright.expect, playwright.Error
SITE = os.environ.get("DEMO_SITE", "http://localhost:8000")
# WebKit reports a request that a reload has cancelled as an error of the page, in these words
CANCELLED = re.compile(re.escape(SITE.split(":", 1)[1][1:]) + r"/\S+ due to access control checks\.")
BROWSERS = os.environ.get("BROWSERS", "chromium,firefox,webkit").split(",")
SCREENS = {"desktop": {"viewport": {"width": 1280, "height": 900}}, "small laptop": {"viewport": {"width": 1024, "height": 700}},
           "tablet": {"viewport": {"width": 768, "height": 1024}, "has_touch": True},
           "phone": {"viewport": {"width": 360, "height": 740}, "has_touch": True, "device_scale_factor": 3}}

def running():
    try: return urllib.request.urlopen(SITE + "/demo", timeout=3).status == 200
    except OSError: return False

pytestmark = pytest.mark.skipif(not running(), reason=f"the system is not running at {SITE} with DEMO_PAGE=1")

@pytest.fixture(scope="module")
def play():
    with playwright.sync_playwright() as p: yield p

def docker(*args):
    r = subprocess.run(["docker", *args], capture_output=True, text=True, encoding="utf-8", timeout=900)
    assert r.returncode == 0, f"docker {args[0]}: {r.stderr}"
    return r.stdout.strip()

@pytest.fixture(scope="module")
def linux_webkit(play):
    """WebKit in a container. "<loopback>" lets it reach localhost on this computer, so the page has its usual address."""
    version = importlib.metadata.version("playwright")
    box = docker("run", "--rm", "-d", "--init", "--ipc=host", "-p", "127.0.0.1::3000", f"mcr.microsoft.com/playwright:v{version}-noble",
                 "npx", "-y", f"playwright@{version}", "run-server", "--port", "3000", "--host", "0.0.0.0")
    try:
        address = docker("port", box, "3000").splitlines()[0]
        for left in range(60, -1, -1):          # the server needs a few seconds to start
            try: b = play.webkit.connect(f"ws://{address}/", expose_network="<loopback>", timeout=10000); break
            except Error:
                if left == 0: raise
                time.sleep(1)
        yield b
        b.close()
    finally: docker("stop", "-t", "2", box)

@pytest.fixture(scope="module", params=BROWSERS)
def browser(play, request):
    name = request.param
    if name == "webkit" and sys.platform == "win32":
        yield request.getfixturevalue("linux_webkit")
        return
    try: b = play.chromium.launch(channel=name) if name in ("chrome", "msedge") else getattr(play, name).launch()
    except Error as e: pytest.skip(f"{name} is not available: {str(e).splitlines()[0]}")
    yield b
    b.close()

@pytest.fixture(scope="module")
def access():
    return create_engine(local_url("postgres", "POSTGRES_PASSWORD", "access"))

@pytest.fixture(autouse=True)
def reset(access):
    """Closes what earlier tests left behind, and gives PAYROLL one administrator and four places."""
    token = staff()["REVIEWER"]
    for _ in range(60):
        waiting = [o for o in ask_api(token, "/api/v1/quarantine")["operations"] if o["reason_code"] != "BOUND_AMBIGUOUS"
                   or o["blocking"]]
        for o in waiting:
            try: ask_api(token, "/api/v1/review/" + o["operation_uid"], {"kind": "CLOSURE", "justification": "test"})
            except urllib.error.HTTPError as e:
                if e.code != 409: raise         # 409: the worker has closed it in the meantime
        if not waiting: break
        time.sleep(0.5)
    with access.begin() as c:
        c.execute(text("DELETE FROM system_admins WHERE system_id = 'PAYROLL' AND username <> 'root-admin'"))
        c.execute(text("UPDATE systems SET admin_limit = 4 WHERE system_id = 'PAYROLL'"))
        c.execute(text("UPDATE access_codes SET used_by = NULL, used_at = NULL"))

def staff():
    db = create_engine(rejoinguard_url())
    return {role: add_staff(db, "t1", role, hours=1) for role in ("ADMIN", "REVIEWER")}

def ask_api(token, path, body=None):
    r = urllib.request.Request(SITE + path, json.dumps(body).encode() if body is not None else None,
                               {"Authorization": f"Bearer {token}", "Content-Type": "application/json"})
    return json.load(urllib.request.urlopen(r, timeout=10))

class Demo:
    def __init__(self, context, tokens=None, link=True):
        self.context, self.tokens, self.problems = context, tokens or staff(), []
        self.page = context.new_page()
        self.watch(self.page)
        self.page.goto(SITE + "/demo" + (f"#admin={self.tokens['ADMIN']}&reviewer={self.tokens['REVIEWER']}" if link else ""))
        self.message = self.page.locator("#message")
        if link: expect(self.page.locator("#work")).to_be_visible(timeout=15000)
    def watch(self, page): page.on("pageerror", lambda e: self.problems.append(str(e)))
    def reload(self, page=None):
        """Reloads. Only what WebKit says about requests cancelled by this reload is not a problem of the page."""
        page, before = page or self.page, len(self.problems)
        page.reload()
        if self.context.browser.browser_type.name == "webkit":
            self.problems[before:] = [p for p in self.problems[before:] if not CANCELLED.fullmatch(p)]
    def laptop(self, letter): return self.page.locator("#laptop" + letter)
    def ask(self, letter, kind, value, code=None):
        box = self.laptop(letter)
        box.locator("select").first.select_option(kind)
        if code: box.locator("select").nth(1).select_option(code)
        box.locator("input").fill(str(value))
        box.get_by_role("button", name="Sign and save").click()
    def row(self, letter, words): return self.laptop(letter).locator("li", has_text=words)
    def press(self, letter, name): self.laptop(letter).get_by_role("button", name=name).click()
    def held(self, words): return self.page.locator("#held li", has_text=words)
    def admin(self, name): return self.page.locator("#places .place", has_text=name)

@pytest.fixture
def context(browser):
    c = browser.new_context(**SCREENS["desktop"])
    yield c
    c.close()

@pytest.fixture
def demo(context):
    d = Demo(context)
    yield d
    assert d.problems == []

# ---- features

def test_link_starts_the_demo_and_hides_the_tokens(demo):
    expect(demo.message).to_contain_text("Ready")
    assert demo.page.url == SITE + "/demo"
    expect(demo.page.locator("#free")).to_have_text("1 of 4 places used")

def test_tokens_can_be_pasted(context):
    d = Demo(context, link=False)
    d.page.get_by_label("Administrator token").fill(d.tokens["ADMIN"])
    d.page.get_by_label("Reviewer token").fill(d.tokens["REVIEWER"])
    d.page.get_by_role("button", name="Set up two laptops").click()
    expect(d.page.locator("#work")).to_be_visible()

def test_wrong_tokens_give_a_clear_answer(context):
    d = Demo(context, link=False)
    d.page.get_by_label("Administrator token").fill("wrong"); d.page.get_by_label("Reviewer token").fill("wrong")
    d.page.get_by_role("button", name="Set up two laptops").click()
    expect(d.message).to_contain_text("not accepted")
    expect(d.page.locator("#setup")).to_be_visible()

def test_every_kind_of_request(demo):
    demo.ask("A", "grant_admin", "field-asha")
    expect(demo.row("A", "Give admin access to field-asha")).to_contain_text("Done")
    expect(demo.admin("field-asha")).to_contain_text("added by laptop A")
    demo.ask("A", "revoke_admin", "field-asha")
    expect(demo.row("A", "Remove admin access from field-asha")).to_contain_text("Done")
    expect(demo.admin("field-asha")).to_have_count(0)
    demo.ask("A", "redeem", "field-asha", "CODE-1002")
    expect(demo.row("A", "Use CODE-1002")).to_contain_text("Done")
    demo.ask("B", "redeem", "field-ravi", "CODE-1002")
    expect(demo.row("B", "Use CODE-1002")).to_contain_text("already used")
    demo.ask("B", "raise_limit", 2)
    expect(demo.held("Raise the limit by 2")).to_be_visible()
    demo.held("Raise the limit by 2").get_by_role("button", name="Approve").click()
    expect(demo.page.locator("#free")).to_have_text("1 of 6 places used")

@pytest.mark.parametrize("kind,value,why", [("grant_admin", "ceo", "more than this laptop may do"), ("revoke_admin", "root-admin", "more than this laptop may do"),
    ("grant_admin", "Bad Name", "not a valid user name"), ("revoke_admin", "field-nobody", "not an administrator"), ("raise_limit", 50, "more than this laptop may do")])
def test_refusals_say_why(demo, kind, value, why):
    demo.ask("A", kind, value)
    expect(demo.laptop("A").locator("li").first).to_contain_text("Refused: " + why)

def test_page_never_runs_text_as_code(demo):
    demo.ask("A", "grant_admin", "<img src=x onerror=alert(1)>")
    expect(demo.laptop("A").locator("li").first).to_contain_text("<img src=x")
    assert demo.laptop("A").locator("img").count() == 0

# ---- the whole story

def test_the_story_from_the_readme(demo):
    demo.press("A", "Online")
    demo.ask("A", "raise_limit", 2)
    expect(demo.row("A", "Raise the limit")).to_contain_text("Saved on the laptop")
    demo.press("A", "Offline")
    expect(demo.held("Raise the limit by 2")).to_be_visible()
    demo.ask("B", "grant_admin", "field-ravi")
    expect(demo.row("B", "field-ravi")).to_contain_text("Done")            # passes the held request
    expect(demo.row("A", "Raise the limit")).to_contain_text("a reviewer must approve it")
    demo.press("A", "forge")
    expect(demo.message).to_contain_text("the signature does not match")
    demo.press("A", "resend")
    expect(demo.message).to_contain_text("Nothing happened twice")
    demo.press("A", "Report as stolen")
    expect(demo.message).to_contain_text("locked out")
    expect(demo.held("the laptop was reported stolen")).to_be_visible()
    demo.held("Raise the limit by 2").get_by_role("button", name="Reject it").click()
    expect(demo.row("A", "Raise the limit")).to_contain_text("sent from a stolen laptop")
    demo.press("A", "resend")
    expect(demo.message).to_contain_text("can no longer log in")
    expect(demo.admin("field-evil")).to_have_count(0)
    expect(demo.page.locator("#log")).to_contain_text("CONTAIN_DEVICE")
    expect(demo.page.locator("#log")).to_contain_text("SIG_INVALID")

def test_work_survives_a_reload(demo):
    demo.press("A", "Online")
    demo.ask("A", "grant_admin", "field-asha")
    expect(demo.row("A", "field-asha")).to_contain_text("Saved on the laptop")
    demo.reload()
    expect(demo.row("A", "field-asha")).to_contain_text("Done")            # after a reload it is online again

def test_server_away_and_back(demo):
    demo.context.route("**/api/**", lambda r: r.abort()); demo.context.route("**/demo/state", lambda r: r.abort())
    demo.ask("A", "grant_admin", "field-asha")
    expect(demo.message).to_contain_text("cannot be reached")
    expect(demo.row("A", "field-asha")).to_contain_text("Saved on the laptop")
    demo.press("A", "forge")
    expect(demo.message).not_to_contain_text("no longer log in")            # it is the server that is away
    demo.context.unroute("**/api/**"); demo.context.unroute("**/demo/state")
    expect(demo.row("A", "field-asha")).to_contain_text("Done", timeout=10000)
    expect(demo.message).not_to_contain_text("cannot be reached")           # the warning must go away again

def test_nothing_is_sent_after_going_offline(context):
    """An update that began while the laptop was online must not send work that was made after going offline."""
    def slow_reading(route):
        answer, start = route.fetch(), "async unsent() {"
        code = answer.text()
        assert code.count(start) == 1
        route.fulfill(response=answer, body=code.replace(start, start + """
            if (window.hold && this.ids.clientId.startsWith("laptop-a-")) { window.reading = true; await window.hold; }"""))
    context.route("**/demo/sdk.js", slow_reading)
    d = Demo(context)
    d.page.evaluate("() => { window.hold = new Promise(go => { window.release = () => { window.hold = null; go(); }; }); }")
    d.page.wait_for_function("window.reading")
    d.press("A", "Online")
    d.ask("A", "grant_admin", "field-asha")
    d.page.evaluate("window.release()")
    expect(d.row("A", "field-asha")).to_contain_text("Saved on the laptop")
    d.page.wait_for_timeout(2500)
    expect(d.row("A", "field-asha")).to_contain_text("Saved on the laptop")
    d.press("A", "Offline")
    expect(d.row("A", "field-asha")).to_contain_text("Done")
    assert d.problems == []

def test_reviewer_page_shows_held_requests(demo):
    """The daily limit of 3. PAYROLL has 3 free places, so two are given back in between."""
    def add(name): demo.ask("A", "grant_admin", name)
    for n in range(3): add(f"field-{n}"); expect(demo.row("A", f"field-{n}")).to_contain_text("Done")
    for n in range(2): demo.ask("A", "revoke_admin", f"field-{n}"); expect(demo.admin(f"field-{n}")).to_have_count(0)
    add("field-four")
    held = demo.held("field-four")
    expect(held).to_contain_text("more changes than this laptop may make in a day without a reviewer")
    expect(held).to_contain_text("3 without a reviewer, 0 allowed by a reviewer")
    expect(held.get_by_role("button")).to_have_text(["Allow", "Decline", "Decline and report the laptop"])
    expect(demo.row("A", "field-four")).to_contain_text("Held")
    demo.ask("B", "grant_admin", "field-other")
    expect(demo.row("B", "field-other")).to_contain_text("Done")            # laptop B is not held up
    held.get_by_role("button", name="Allow").click()
    expect(demo.row("A", "field-four")).to_contain_text("Done")
    add("field-five")
    expect(demo.held("field-five")).to_contain_text("3 without a reviewer, 1 allowed by a reviewer")
    demo.held("field-five").get_by_role("button", name="Decline", exact=True).click()
    expect(demo.row("A", "field-five")).to_contain_text("the reviewer said no")
    add("field-six")
    demo.held("field-six").get_by_role("button", name="Decline and report the laptop").click()
    expect(demo.message).to_contain_text("Laptop A is locked out")
    expect(demo.laptop("A").locator(".note")).to_be_visible()
    expect(demo.row("A", "field-six")).to_contain_text("the reviewer said no")
    expect(demo.admin("field-six")).to_have_count(0)
    expect(demo.page.locator("#log")).to_contain_text("HELD_BEFORE_QUEUE")

def test_reviewer_page_shows_what_is_unusual(demo):
    """The list is invented, because the risk check is off in the demo."""
    row = {"operation_uid": "00000000-0000-0000-0000-000000000001", "client_id": "other", "action": "grant_admin", "resource_id": "PAYROLL",
           "payload": {"user": "field-odd"}, "reason_code": "RISK_REVIEW", "blocking": False, "before_queue": True, "free_used_24h": 2, "allowed_24h": 0,
           "unusual": ["8 new administrators today, usually about 1.", "<b>This device never changed this system before.</b>"]}
    demo.page.route("**/api/v1/quarantine", lambda route: route.fulfill(json={"operations": [row]}))
    held = demo.held("field-odd")
    expect(held).to_contain_text("unusual for this laptop")
    for words in row["unusual"]: expect(held).to_contain_text(words)        # as text, never as HTML
    expect(held.get_by_role("button")).to_have_text(["Allow", "Decline", "Decline and report the laptop"])

# ---- things that go wrong in real life

def test_a_laptop_reported_somewhere_else_does_not_freeze_the_page(demo):
    demo.ask("A", "raise_limit", 1)
    expect(demo.held("Raise the limit by 1")).to_be_visible()
    name = demo.page.evaluate("JSON.parse(sessionStorage.getItem('rejoinguard-access-demo')).laptops.A.name")
    ask_api(demo.tokens["ADMIN"], f"/api/v1/admin/clients/{name}/contain", {})
    expect(demo.laptop("A").locator(".note")).to_be_visible()
    expect(demo.held("the laptop was reported stolen")).to_be_visible()
    demo.ask("B", "grant_admin", "field-ravi")
    expect(demo.row("B", "field-ravi")).to_contain_text("Done")
    expect(demo.admin("field-ravi")).to_be_visible()

def test_expired_staff_login_shows_the_form_again(demo):
    demo.page.evaluate("""() => { const k = 'rejoinguard-access-demo', s = JSON.parse(sessionStorage.getItem(k));
        s.admin = s.reviewer = 'expired'; sessionStorage.setItem(k, JSON.stringify(s)); }""")
    demo.reload()
    expect(demo.page.locator("#setup")).to_be_visible()
    expect(demo.message).to_contain_text("not accepted")

def test_requests_of_other_applications_are_readable(demo):
    from sdk.python.offline_client import OfflineClient
    import tempfile, uuid
    name = "scanner-" + uuid.uuid4().hex[:6]
    d = OfflineClient(tempfile.mkdtemp() + "/d.db", "t1", "textile-wms", name, password="only-for-tests")
    token = ask_api(demo.tokens["ADMIN"], "/api/v1/admin/clients", {"application_id": "textile-wms", "client_id": name,
        "public_key": d.public_key().hex(), "grants": [{"action": "receipt", "resource_type": "sku_stock", "resource_scope": "*", "limits": {"max_receipt": 900}}]})["token"]
    d.record("receipt", "sku_stock", "SKU-A", {"quantity": 500})
    ask_api(token, "/api/v1/operations/sync", {"operations": d.unsent()})
    row = demo.page.locator("#held li", has_text=name)
    expect(row).to_be_visible()
    expect(row).not_to_contain_text("undefined")
    expect(row).to_contain_text("SKU-A")
    row.get_by_role("button", name="Decline").click()
    expect(row).to_have_count(0)

def test_buttons_stay_in_place_while_the_page_updates(demo):
    """A click takes longer than an update, so a button must not be replaced meanwhile."""
    demo.ask("A", "raise_limit", 1)
    expect(demo.held("Raise the limit by 1")).to_be_visible()
    button = demo.held("Raise the limit by 1").get_by_role("button", name="Decline").element_handle()
    demo.page.wait_for_timeout(4000)
    assert button.evaluate("b => b.isConnected")
    button.click()
    expect(demo.row("A", "Raise the limit")).to_contain_text("the reviewer said no")

def test_new_laptops_again_and_again(demo):
    def slowly(route): time.sleep(0.15); route.continue_()
    demo.context.route("**/api/**", slowly)
    seen = demo.page.evaluate_handle("""() => { const seen = []; new MutationObserver(() => seen.push(document.getElementById('message').textContent))
        .observe(document.getElementById('message'), { childList: true, characterData: true, subtree: true }); return seen; }""")
    for _ in range(6):
        demo.page.get_by_role("button", name="Start with two new laptops").click()
        demo.page.wait_for_timeout(700)
    demo.context.unroute("**/api/**")
    expect(demo.message).to_contain_text("Ready")
    expect(demo.laptop("A")).to_contain_text("No requests yet")
    demo.page.wait_for_timeout(2500)
    assert [m for m in seen.json_value() if "Ready" not in m] == []
    demo.ask("A", "grant_admin", "field-asha")
    expect(demo.row("A", "field-asha")).to_contain_text("Done")

def test_two_tabs_with_the_same_laptops(demo):
    saved = demo.page.evaluate("sessionStorage.getItem('rejoinguard-access-demo')")
    other = demo.context.new_page(); demo.watch(other)
    other.goto(SITE + "/demo"); other.evaluate("s => sessionStorage.setItem('rejoinguard-access-demo', s)", saved); demo.reload(other)
    expect(other.locator("#work")).to_be_visible()
    demo.ask("A", "grant_admin", "field-one")
    box = other.locator("#laptopA"); box.locator("input").fill("field-two"); box.get_by_role("button", name="Sign and save").click()
    for name in ("field-one", "field-two"):
        for page in (demo.page, other): expect(page.locator("#places .place", has_text=name)).to_be_visible()

def test_the_page_is_never_an_old_copy(demo):
    assert "no-store" in demo.page.request.get(SITE + "/demo").headers.get("cache-control", "")

def test_an_old_browser_gets_an_explanation(context):
    context.add_init_script("Object.defineProperty(crypto.subtle, 'generateKey', { value: async () => { throw new DOMException('Unrecognized name.', 'NotSupportedError'); } })")
    tokens = staff(); page = context.new_page()
    page.goto(SITE + f"/demo#admin={tokens['ADMIN']}&reviewer={tokens['REVIEWER']}")
    expect(page.locator("#message")).to_contain_text(re.compile("browser", re.I))

# ---- every screen, and people who use a keyboard

@pytest.mark.parametrize("screen", SCREENS)
def test_fits_every_screen(browser, screen):
    context = browser.new_context(**SCREENS[screen]); d = Demo(context)
    d.ask("A", "grant_admin", "field-with-a-rather-long-name-that-must-wrap-somewhere-0123456"); d.ask("B", "raise_limit", 1)
    expect(d.row("A", "field-with")).to_contain_text("Done")
    expect(d.held("Raise the limit")).to_be_visible()
    assert d.page.evaluate("document.documentElement.scrollWidth <= innerWidth"), "the page scrolls sideways"
    small = d.page.evaluate("""() => [...document.querySelectorAll('button')].filter(b => b.offsetParent)
        .map(b => [b.textContent, b.getBoundingClientRect()]).filter(([, r]) => r.height < 24 || r.left < 0 || r.right > innerWidth + 1).map(([t]) => t)""")
    assert small == [] and d.problems == []
    context.close()

def test_keyboard_and_names(demo):
    box = demo.laptop("A"); box.locator("input").fill("field-key"); box.locator("input").press("Enter")
    expect(demo.row("A", "field-key")).to_contain_text("Done")
    unnamed = demo.page.evaluate("""() => [...document.querySelectorAll('input,select')].filter(e => !e.labels?.length && !e.ariaLabel).length""")
    assert unnamed == 0
    expect(box.get_by_role("button", name="Online")).to_have_attribute("aria-pressed", re.compile("true|false"))
