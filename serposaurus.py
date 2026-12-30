"""SERPosaurus: a search and site health check with teeth.

Pulls the top pages from GA4 and search results data from Google Search Console,
then audits those pages with Unlighthouse, GEO Optimizer and Pa11y CI, and crawls
the wider site with SiteOne Crawler.

  py serposaurus.py --setup                     install or update the tools
  py serposaurus.py --check --site https://www.example.org --ga-property 123456789
                                                save your site, test Google access
  py serposaurus.py                             run everything
  py serposaurus.py --same-pages                reuse the last page list
  py serposaurus.py --include-events            let dated event pages into the top pages
  py serposaurus.py --only gsc pa11y            run selected tools
  py serposaurus.py --verbose                   show raw tool output
  py serposaurus.py --no-dino                   no fun allowed

Needs Python 3.10+, Node.js 24 LTS and Google Chrome. Google access is read-only and
uses one or both of these files, saved next to this script:
  google-key.json     service account key, preferred for GA4
  google-login.json   OAuth desktop client, preferred for Search Console; --check
                      opens a browser to sign in as you
With only one file, it is used for both.
Everything stays in this folder. Only audit websites you are authorized to test.
"""
import argparse
import csv
import hashlib
import json
import os
import platform
import random
import re
import shutil
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
import venv
import zipfile
from datetime import date, datetime, timedelta
from html import unescape
from pathlib import Path
from urllib.parse import quote, urljoin, urlsplit

BASE = Path(__file__).resolve().parent
TOOLS, REPORTS = BASE / "tools", BASE / "reports"
PAGES, HISTORY = BASE / "pages.txt", BASE / "history.csv"
WINDOWS = os.name == "nt"
SETTINGS, KEY = BASE / "settings.json", BASE / "google-key.json"
LOGIN, TOKEN = BASE / "google-login.json", BASE / "google-token.json"
GEO = TOOLS / "geo" / ("Scripts/geo.exe" if WINDOWS else "bin/geo")
VENV_PYTHON = GEO.with_name("python.exe" if WINDOWS else "python")
SITEONE_API = "https://api.github.com/repos/janreges/siteone-crawler/releases/latest"
GA_API = "https://analyticsdata.googleapis.com/v1beta/properties/{}:runReport"
GSC_API = "https://www.googleapis.com/webmasters/v3/sites"
SCOPES = ["https://www.googleapis.com/auth/analytics.readonly",
          "https://www.googleapis.com/auth/webmasters.readonly"]
FIELDS = ["date", "site", "pages", "pages_changed", "google_from", "google_to",
          "search_clicks", "search_impressions", "search_ctr", "search_position",
          "mobile_score", "mobile_performance", "mobile_accessibility", "mobile_seo",
          "desktop_score", "desktop_performance", "desktop_accessibility", "desktop_seo",
          "geo_score", "wcag_errors", "pages_not_tested"]
# Lighthouse's own standard conditions. Unlighthouse would otherwise test desktop pages on a
# slow phone connection and mobile pages without a slower phone processor.
THROTTLING = {
    "mobile": {"rttMs": 150, "throughputKbps": 1638.4, "cpuSlowdownMultiplier": 4,
               "requestLatencyMs": 562.5, "downloadThroughputKbps": 1474.56,
               "uploadThroughputKbps": 675},
    "desktop": {"rttMs": 40, "throughputKbps": 10240, "cpuSlowdownMultiplier": 1,
                "requestLatencyMs": 0, "downloadThroughputKbps": 0, "uploadThroughputKbps": 0},
}
PAGE_FIELDS = ["page", "event_date", "ga_views", "search_clicks", "search_impressions", "search_ctr",
               "search_position", "search_counted_at", "mobile_score",
               "mobile_performance", "mobile_seo",
               "desktop_score", "desktop_performance", "desktop_seo", "geo_score",
               "wcag_errors"]
EVENT_FIELDS = ["event", "type", "date", "status", "dates_seen", "ga_views", "search_clicks",
                "search_impressions", "page"]
# A date under a calendar, events or exhibits section. Dated blog posts must not match.
DATED_PATH = re.compile(r"/(calendar|events?|(?:[\w-]+-)?exhibit(?:ion)?s?)/(?:.*/)?"
                        r"(\d{4})/(\d{1,2})(?:/(\d{1,2})(?:/([^/]+))?)?(/.*)?$", re.I)
# Requests that report a visit or a conversion. Speed tests still load the tags' own code,
# so scores stay realistic, but tests must not add to anyone's ad or visitor numbers.
TRACKING = ["*google-analytics.com/*collect*", "*analytics.google.com/*",
            "*googletagmanager.com/*collect*", "*doubleclick.net/*", "*googleadservices.com/*",
            "*google.com/pagead/*", "*google.com/ccm/*", "*google.com/rmkt/*",
            "*google.com/ads/*", "*google.com/measurement/*", "*facebook.com/tr*",
            "*analytics.tiktok.com/api/*", "*tiktokw.us/*", "*clarity.ms/collect*",
            "*c.clarity.ms/*", "*.run.app/events*", "*/cdn-cgi/rum*"]
# Accessibility results do not depend on tags, so those tests skip the tag hosts entirely.
TAG_HOSTS = ["*.googletagmanager.com", "*.google-analytics.com", "analytics.google.com",
             "*.analytics.google.com", "*.doubleclick.net", "*.googleadservices.com",
             "connect.facebook.net", "*.facebook.com", "*.tiktok.com", "*.tiktokw.us",
             "*.clarity.ms", "*.cloudflareinsights.com", "*.run.app"]
ALL = ["gsc", "unlighthouse", "siteone", "geo", "pa11y"]


BANNER = r"""
                .-----.
               ( o   __\        S E R P o s a u r u s
     __      __/  .-'vv          ---------------------
     \ `----'    /^^^            Sniffing out search
      `-.___    /w               problems since the
           /_ \_                 Late Cretaceous
"""
BODY = [r"          .---.  ", r"         ( o  _\ ", r" __    __/ .-'v  ",
        r" \ `--'   /w     ", r"  `-.__  /       "]
LEGS = [r"      /_ \_      ", r"      _\ /_      "]
FACTS = [
    "T. rex lived closer in time to us than to Stegosaurus.",
    "Velociraptor was about the size of a turkey, and it had feathers.",
    "Birds are living dinosaurs. The pigeon outside is judging your page speed.",
    "Parasaurolophus had a hollow crest and may have used it to make low calls.",
    "Triceratops could have up to 800 teeth, stacked in batteries.",
    "Euoplocephalus even had armored eyelids.",
    "Diplodocus had about 80 bones in its tail.",
    "Fossilized poop is called coprolite. So is some HTML.",
    "Dunkleosteus was not a dinosaur. It was an armored fish that lived over "
    "100 million years before them.",
    "Pterosaurs were not dinosaurs either, but they were close relatives.",
]
STAGES = {
    "gsc": "Tracking footprints through Search Console",
    "unlighthouse": "Racing the raptors through Lighthouse",
    "siteone": "Sending a long-necked crawler across the site",
    "geo": "Asking whether the robots can read our fossils",
    "pa11y": "Checking that every visitor can use the site",
}
FUN, VERBOSE = True, False


class Dino:
    """A dinosaur that walks across the terminal while a tool works.

    Animates only in a real terminal; scheduled runs and pipes get plain text.
    """
    HEIGHT = len(BODY) + 4

    def __init__(self):
        size = shutil.get_terminal_size()
        self.width = min(size.columns - 1, 90)
        self.live = (FUN and not VERBOSE and sys.stdout.isatty()
                     and self.width >= 50 and size.lines > self.HEIGHT + 2)
        self.note, self.stop = "", threading.Event()

    def __enter__(self):
        if self.live:
            os.system("")  # switches on ANSI codes in older Windows consoles
            self.facts = random.sample(FACTS, len(FACTS))
            self.began = time.time()
            sys.stdout.write("\x1b[?25l" + "\n" * self.HEIGHT)
            self.thread = threading.Thread(target=self.walk, daemon=True)
            self.thread.start()
        return self

    def __exit__(self, *_):
        if self.live:
            self.stop.set()
            self.thread.join()
            sys.stdout.write(f"\x1b[{self.HEIGHT}A\x1b[J\x1b[?25h")
            sys.stdout.flush()

    def say(self, line):
        """Pass on one line of tool output."""
        line = re.sub(r"\x1b\[[0-9;?]*[A-Za-z]", "", line)
        clean = "".join(c for c in line if " " <= c <= "~").strip()
        if self.live:
            self.note = clean if len(clean) > 3 else self.note  # ignore spinners
        elif VERBOSE or not FUN or not sys.stdout.isatty():
            print("   ", clean)

    def frame(self, tick):
        seconds, art = int(time.time() - self.began), BODY + [LEGS[tick // 2 % 2]]
        span = self.width + len(art[0])
        x = tick % span - len(art[0])
        rows = [(" " * x + a if x >= 0 else a[-x:]) for a in art]
        ground = "".join("_.__,___"[(i + 3 * (i // 8)) % 8] for i in range(self.width))
        fact = self.facts[seconds // 10 % len(self.facts)]
        rows += [ground, f" {seconds // 60}:{seconds % 60:02}  {self.note}", " " + fact]
        return [r[:self.width] for r in rows]

    def walk(self):
        tick = 0
        while not self.stop.wait(0.12):
            sys.stdout.write(f"\x1b[{self.HEIGHT}A" + "".join(
                f"\x1b[2K{r}\n" for r in self.frame(tick)))
            sys.stdout.flush()
            tick += 1


def verdict(score):
    """What the weaker of the two average performance scores says about survival."""
    for floor, words in ((90, "APEX PREDATOR. The herd parts before your site."),
                         (75, "HEALTHY HERD. A few stragglers to round up."),
                         (50, "ENDANGERED. Adapt soon."),
                         (0, "ASTEROID INBOUND. Start with the lowest scores.")):
        if score >= floor:
            return words


def fetch(url):
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (SERPosaurus)"})
    with urllib.request.urlopen(req, timeout=60) as r:
        return r.read()


def run(cmd, log, cwd=None):
    """Run a tool, keeping its output in the log file."""
    env = dict(os.environ, PYTHONUTF8="1", NO_COLOR="1")
    with open(log, "a", encoding="utf-8") as f, Dino() as dino:
        p = subprocess.Popen([str(c) for c in cmd], cwd=cwd, env=env,
                             stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        for raw in p.stdout:
            line = raw.decode("utf-8", "replace")
            dino.say(line)
            f.write(line)
        return p.wait()


def need(name):
    path = shutil.which(name)
    if not path:
        sys.exit(f"'{name}' was not found. Install Node.js 24 LTS from nodejs.org, "
                 "then open a new terminal and try again.")
    return path


def siteone():
    exe = "siteone-crawler.exe" if WINDOWS else "siteone-crawler"
    found = next((TOOLS / "siteone").rglob(exe), None) if (TOOLS / "siteone").exists() else None
    return found or shutil.which("siteone-crawler")


def chrome():
    for var in ("PROGRAMFILES", "PROGRAMFILES(X86)", "LOCALAPPDATA"):
        path = Path(os.environ.get(var, "")) / "Google/Chrome/Application/chrome.exe"
        if os.environ.get(var) and path.exists():
            return str(path)
    return shutil.which("google-chrome")


def setup():
    TOOLS.mkdir(exist_ok=True)
    log = TOOLS / "setup.log"
    problems = []

    print("\n== Unlighthouse and Pa11y CI")
    (TOOLS / "package.json").write_text('{"private": true}', encoding="utf-8")
    if run([need("npm"), "install", "unlighthouse@latest", "pa11y-ci@latest"], log, TOOLS):
        problems.append("Unlighthouse / Pa11y CI")

    print("\n== GEO Optimizer and Google sign-in library")
    if not GEO.exists():
        venv.create(TOOLS / "geo", with_pip=True)
    if run([VENV_PYTHON, "-m", "pip", "install", "-U", "geo-optimizer-skill",
            "google-auth", "google-auth-oauthlib", "requests"], log):
        problems.append("GEO Optimizer")

    print("\n== SiteOne Crawler")
    if WINDOWS:
        try:
            release = json.loads(fetch(SITEONE_API))
            arch = "arm64" if platform.machine().upper() == "ARM64" else "x64"
            names = {a["name"]: a["browser_download_url"] for a in release["assets"]}
            name = next((n for a in (arch, "x64") for n in names if n.endswith(f"win-{a}.zip")))
            data = fetch(names[name])
            print(f"    {name}\n    SHA-256 {hashlib.sha256(data).hexdigest()}")
            shutil.rmtree(TOOLS / "siteone", ignore_errors=True)
            archive = TOOLS / "siteone.zip"
            archive.write_bytes(data)
            with zipfile.ZipFile(archive) as z:
                z.extractall(TOOLS / "siteone")
            archive.unlink()
        except Exception as e:
            print(f"    Download failed: {e}")
    if not siteone():
        problems.append("SiteOne Crawler (unzip it by hand into tools/siteone from "
                        "github.com/janreges/siteone-crawler/releases)")

    if problems:
        sys.exit("\nNot installed:\n  - " + "\n  - ".join(problems) + f"\nDetails: {log}")
    print("\nSetup finished. Next: --check to test Google access.")


def signed_in_user(interactive):
    """The user's own Google sign-in, saved after the first time.

    Only --check may open a browser, so a scheduled run can never hang on a sign-in page.
    """
    from google.auth.exceptions import RefreshError
    from google.auth.transport.requests import Request
    from google.oauth2.credentials import Credentials
    creds = None
    if TOKEN.exists():
        creds = Credentials.from_authorized_user_file(str(TOKEN), SCOPES)
        if not creds.valid:
            try:
                creds.refresh(Request())
            except RefreshError:
                creds = None
    if not creds:
        if not interactive:
            raise RuntimeError("Google sign-in is missing or expired, run --check to sign in")
        try:
            from google_auth_oauthlib.flow import InstalledAppFlow
        except ImportError:
            raise RuntimeError("the sign-in library is missing, run --setup again")
        print("Opening your browser to sign in to Google...", flush=True)
        creds = InstalledAppFlow.from_client_secrets_file(str(LOGIN), SCOPES).run_local_server(
            port=0, timeout_seconds=300)
    TOKEN.touch(mode=0o600)
    TOKEN.write_text(creds.to_json(), encoding="utf-8")
    return creds


def google(service, interactive=False):
    """Signed-in, read-only session for "ga4" or "gsc".

    GA4 prefers the service account key and Search Console the user's own sign-in, because
    Search Console often refuses to add service accounts. Either file alone serves both.
    """
    from google.auth.transport.requests import AuthorizedSession
    from google.oauth2 import service_account
    if not KEY.exists() and not LOGIN.exists():
        raise RuntimeError(f"no {KEY.name} or {LOGIN.name} in {BASE}")
    if KEY.exists() and (service == "ga4" or not LOGIN.exists()):
        return AuthorizedSession(service_account.Credentials.from_service_account_file(
            str(KEY), scopes=SCOPES))
    return AuthorizedSession(signed_in_user(interactive))


def who(session):
    return getattr(session.credentials, "service_account_email", "your Google account")


def ask(session, url, body=None):
    r = session.request("POST" if body else "GET", url, json=body, timeout=60)
    if r.status_code != 200:
        try:
            reason = r.json()["error"]["message"]
        except (ValueError, KeyError, TypeError):
            reason = r.text[:300]
        raise RuntimeError(f"Google said {r.status_code}: {reason}")
    return r.json()


def page_key(url):
    """One key per page: ignore query strings, fragments and the trailing slash."""
    return urlsplit(url).path.rstrip("/") or "/"


def ga_pages(session, prop, site, start, end):
    """Most viewed addresses in GA4, as (address, views), best first."""
    data = ask(session, GA_API.format(prop), {
        "dateRanges": [{"startDate": start, "endDate": end}],
        "dimensions": [{"name": "pagePath"}],
        "metrics": [{"name": "screenPageViews"}],
        "dimensionFilter": {"filter": {"fieldName": "hostName", "stringFilter": {
            "matchType": "EXACT", "value": urlsplit(site).netloc}}},
        "orderBys": [{"metric": {"metricName": "screenPageViews"}, "desc": True}],
        "limit": 1000})
    views, address = {}, {}
    for r in data.get("rows", []):
        path = r["dimensionValues"][0]["value"]
        if path.startswith("/"):
            url = site + quote(path, safe="/%:@!$&'()*+;=-._~")
            address.setdefault(page_key(url), url)
            views[page_key(url)] = views.get(page_key(url), 0) + int(r["metricValues"][0]["value"])
    return [(address[k], v) for k, v in sorted(views.items(), key=lambda kv: -kv[1])]


def canonical(url):
    """The address a page tells Google to index, or None."""
    try:
        html = fetch(url).decode("utf-8", "replace")
    except OSError:
        return None
    for tag in re.findall(r"<link\b[^>]*>", html, re.I):
        href = re.search(r"""\bhref\s*=\s*["']([^"']+)""", tag, re.I)
        if href and re.search(r"""\brel\s*=\s*["']?canonical\b""", tag, re.I):
            return urljoin(url, unescape(href[1]))
    return None


def dated(url):
    """(type, date, name) for a time-bound page, else None.

    An exhibit's date is its opening day; an event's is the day it happens. The name is
    empty for month pages and for pages underneath an event, such as its FAQ.
    """
    m = DATED_PATH.search(urlsplit(url).path.rstrip("/"))
    if not m:
        return None
    section, year, month, day, name, deeper = m.groups()
    when = "-".join(p.zfill(2) for p in (year, month, day) if p)
    kind = "exhibit" if "exhibit" in section.lower() else "event"
    return kind, when, "" if deeper or not name else name


def event_date(url):
    found = dated(url)
    return found[1] if found else ""


def is_event(url):
    """Single-day events are kept out of the top pages. Exhibits run for months, so they stay."""
    found = dated(url)
    return bool(found) and found[0] == "event"


def event_rows(found, today):
    """Describe the event and exhibit pages in a list of (address, views)."""
    rows = {}
    for url, views in found:
        kind, when, name = dated(url) or ("", "", "")
        if not name:
            continue
        if when > today:
            status = "upcoming"
        elif kind == "exhibit":
            status = "opened"  # the address does not say when it closes
        else:
            status = "today" if when == today else "past"
        rows[page_key(url)] = {"event": name.replace("-", " "), "type": kind, "date": when,
                               "ga_views": views, "page": url, "status": status}
    names = [r["event"] for r in rows.values()]
    for r in rows.values():
        r["dates_seen"] = names.count(r["event"])
    return rows


def live_address(url):
    """Where a page really lives, or None if it is gone. Unclear answers keep the page."""
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (SERPosaurus)"})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return r.geturl()
    except urllib.error.HTTPError as e:
        return None if e.code in (404, 410) else url
    except OSError:
        return url


def top_pages(found, site, limit, include_events):
    """Top GA4 pages that still exist, following redirects within the site."""
    chosen, views, dropped = {}, {}, []
    for url, count in found:
        if len(chosen) == limit:
            break
        if is_event(url) and not include_events:
            continue
        final = live_address(url)
        if not final or urlsplit(final).netloc != urlsplit(site).netloc:
            dropped.append(url)
            continue
        final = final.split("#")[0].split("?")[0]
        # Two addresses for one page would fill two places and count its searches twice.
        main_address = canonical(final)
        if (main_address and page_key(main_address) != page_key(final)
                and urlsplit(main_address).netloc == urlsplit(site).netloc
                and live_address(main_address) == main_address):
            print(f"    {final} counts as {main_address}")
            final = main_address
        if is_event(final) and not include_events:
            continue
        chosen.setdefault(page_key(final), final)
        views[page_key(final)] = views.get(page_key(final), 0) + count
    if not chosen:
        raise RuntimeError(f"GA4 has no usable pages for {urlsplit(site).netloc}; "
                           "check the property ID and --site")
    if dropped:
        print("    Skipped (missing, or redirects to another site): " + ", ".join(dropped))
    return list(chosen.values()), views


def read_pages(site):
    if not PAGES.exists():
        return []
    lines = PAGES.read_text(encoding="utf-8-sig").splitlines()
    return [l.strip() for l in lines
            if l.strip() and urlsplit(l.strip()).netloc == urlsplit(site).netloc]


def gsc_property(session, site):
    """The Search Console property that covers the site, most specific first."""
    listed = [e["siteUrl"] for e in ask(session, GSC_API).get("siteEntry", [])
              if e.get("permissionLevel") != "siteUnverifiedUser"]
    host = urlsplit(site).netloc
    parts = host.split(".")
    wanted = [site + "/"] + ["sc-domain:" + ".".join(parts[i:]) for i in range(len(parts) - 1)]
    for w in wanted:
        if w in listed:
            return w
    raise RuntimeError(f"no Search Console access to {host}. This account can see: "
                       + (", ".join(listed) or "nothing"))


def gsc_query(session, prop, site, start, end, dimensions, limit=25000):
    data = ask(session, f"{GSC_API}/{quote(prop, safe='')}/searchAnalytics/query", {
        "startDate": start, "endDate": end, "dimensions": dimensions, "rowLimit": limit,
        "dimensionFilterGroups": [{"filters": [{
            "dimension": "page", "operator": "contains", "expression": site + "/"}]}]})
    return data.get("rows", [])


def save_csv(path, header, rows):
    with open(path, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        w.writerow(header)
        w.writerows(rows)


def run_gsc(out, site, pages, args, row, detail):
    session = google("gsc")
    prop = gsc_property(session, site)
    print(f"    Property {prop}, {args.start} to {args.end}")

    def get(*dims):
        return gsc_query(session, prop, site, args.start, args.end, list(dims))

    def nums(r):
        return [int(r["clicks"]), int(r["impressions"]), round(r["ctr"] * 100, 2),
                round(r["position"], 1)]
    head = ["clicks", "impressions", "ctr_percent", "position"]
    total = get()
    if not total:
        raise RuntimeError("Search Console returned no data for these dates")
    (row["search_clicks"], row["search_impressions"], row["search_ctr"],
     row["search_position"]) = nums(total[0])

    by_page = get("page")
    save_csv(out / "search-pages.csv", ["page"] + head, [r["keys"] + nums(r) for r in by_page])
    save_csv(out / "search-queries.csv", ["query"] + head,
             [r["keys"] + nums(r) for r in get("query")])
    # Already ranking just below the top spots: small improvements pay off most here.
    near = [r for r in get("page", "query") if 4 <= r["position"] <= 20 and r["impressions"] >= 50]
    near.sort(key=lambda r: -r["impressions"])
    save_csv(out / "search-opportunities.csv", ["page", "query"] + head + ["event_date"],
             [r["keys"] + nums(r) + [event_date(r["keys"][0])] for r in near])

    sums = {}
    for r in by_page:
        t = sums.setdefault(page_key(r["keys"][0]), [0, 0, 0.0])
        t[0] += r["clicks"]
        t[1] += r["impressions"]
        t[2] += r["position"] * r["impressions"]
    for key, d in detail.items():
        if key not in sums:  # Google files searches under the canonical address
            target = canonical(d["page"])
            if target and urlsplit(target).netloc == urlsplit(site).netloc and page_key(target) in sums:
                d["search_counted_at"] = target
                sums[key] = sums[page_key(target)]
                print(f"    {d['page']} is indexed as {target}")
    for key, d in list(detail.items()) + list(args.events.items()):
        clicks, shown, weighted = sums.get(key, (0, 0, 0))
        d["search_clicks"], d["search_impressions"] = int(clicks), int(shown)
        if shown:
            d["search_ctr"] = round(100 * clicks / shown, 2)
            d["search_position"] = round(weighted / shown, 1)
    print(f"    {row['search_clicks']} clicks, {row['search_impressions']} impressions, "
          f"{len(near)} opportunities")


def tracking_sent(folder):
    """Hosts that still received tracking requests during the speed tests, with counts."""
    patterns = [re.compile(re.escape(p).replace(r"\*", ".*")) for p in TRACKING]
    sent, checked = {}, 0
    for report in folder.rglob("lighthouse.html"):
        text = report.read_text(encoding="utf-8", errors="replace")
        start = text.find("__LIGHTHOUSE_JSON__ = ")
        if start < 0:
            continue
        data = json.JSONDecoder().raw_decode(text[start + 22:])[0]
        requests = data["audits"].get("network-requests", {}).get("details", {}).get("items", [])
        checked += bool(requests)
        for r in requests:
            if r.get("statusCode", -1) > 0 and any(p.fullmatch(r["url"]) for p in patterns):
                host = urlsplit(r["url"]).netloc
                sent[host] = sent.get(host, 0) + 1
    return sent, checked


def run_unlighthouse(out, site, pages, args, row, detail):
    script = TOOLS / "node_modules/unlighthouse/bin/unlighthouse-ci.mjs"
    paths = ",".join(urlsplit(p).path or "/" for p in pages)
    for device in ("mobile", "desktop"):
        folder = f"unlighthouse-{device}"
        config = out / f"{folder}.config.mjs"
        config.write_text("export default " + json.dumps({"lighthouseOptions": {
            "throttlingMethod": "simulate", "throttling": THROTTLING[device],
            "blockedUrlPatterns": [] if args.live_tracking else TRACKING}}, indent=2) + "\n",
            encoding="utf-8")
        code = run([need("node"), script, "--site", site, f"--{device}", "--urls", paths,
                    "--config-file", config.name, "--samples", args.samples, "--no-cache", "--reporter",
                    "csvExpanded", "--build-static", "--output-path", folder],
                   out / "log.txt", out)
        report = out / folder / "ci-result.csv"
        if not report.exists():
            raise RuntimeError(f"no {device} results (exit code {code})")
        with open(report, encoding="utf-8-sig", newline="") as f:
            rows = list(csv.DictReader(f))
        for col, key in (("Score", "score"), ("Performance", "performance"),
                         ("Accessibility", "accessibility"), ("SEO", "seo")):
            vals = [float(r[col]) for r in rows if r.get(col)]
            if vals:
                row[f"{device}_{key}"] = round(sum(vals) / len(vals), 1)
        for r in rows:
            d = detail.get(page_key(r["URL"]), {})
            d.update({f"{device}_score": r["Score"], f"{device}_performance": r["Performance"],
                      f"{device}_seo": r["SEO"]})
        if not args.live_tracking:
            sent, checked = tracking_sent(out / folder)
            if sent:
                print(f"    WARNING: {device} tests still sent tracking requests to "
                      + ", ".join(f"{h} ({n})" for h, n in sent.items()))
            elif checked:
                print(f"    {device}: no known tracking requests sent, {checked} reports checked")
            else:
                print(f"    {device}: could not confirm that tracking was blocked")


def run_siteone(out, site, pages, args, row, detail):
    exe = siteone()
    if not exe:
        raise RuntimeError("not installed, run --setup")
    report = out / "siteone.html"
    code = run([exe, f"--url={site}/", f"--max-reqs-per-sec={args.rate}", "--workers=2",
                f"--max-visited-urls={args.max_urls}", f"--output-html-report={report}",
                f"--output-json-file={out / 'siteone.json'}",
                f"--output-text-file={out / 'siteone.txt'}"], out / "log.txt", out)
    if not report.exists():
        raise RuntimeError(f"no report written (exit code {code})")


def run_geo(out, site, pages, args, row, detail):
    listing = out / "pages-tested.txt"
    report = out / "geo-all-pages.json"
    code = run([GEO, "audit", "--urls-file", listing, "--max-urls", len(pages),
                "--concurrency", 2, "--format", "json", "--output", report], out / "log.txt")
    if not report.exists():
        raise RuntimeError(f"no report written (exit code {code})")
    data = json.loads(report.read_text(encoding="utf-8"))
    row["geo_score"] = data.get("average_score", "")
    for r in data.get("pages", []):
        if not r.get("error"):
            detail.get(page_key(r["url"]), {})["geo_score"] = r["score"]
    run([GEO, "audit", "--url", site, "--format", "html", "--output",
         out / "geo-homepage.html"], out / "log.txt")


def run_pa11y(out, site, pages, args, row, detail):
    launch = {"args": list(args.chrome_arg)}
    if not args.live_tracking:
        launch["args"].append("--host-resolver-rules="
                              + ",".join(f"MAP {h} ~NOTFOUND" for h in TAG_HOSTS))
    if chrome():
        launch["executablePath"] = chrome()
    config = out / "pa11y-config.json"
    config.write_text(json.dumps({"defaults": {
        "standard": "WCAG2AA", "timeout": 60000, "concurrency": 1,
        "chromeLaunchConfig": launch}, "urls": pages}, indent=2), encoding="utf-8")
    report = out / "pa11y.json"
    with open(report, "wb") as f, open(out / "log.txt", "ab") as err, Dino() as dino:
        dino.say(f"Testing {len(pages)} pages")
        code = subprocess.run([need("node"), str(TOOLS / "node_modules/pa11y-ci/bin/pa11y-ci.js"),
                               "--config", str(config), "--json"], stdout=f, stderr=err).returncode
    try:
        results = json.loads(report.read_text(encoding="utf-8"))["results"]
    except (ValueError, KeyError):
        raise RuntimeError(f"no results (exit code {code})")
    failed, issues = [], []
    for url, found in results.items():
        real = [i for i in found if i.get("code")]
        if found and not real:
            failed.append(url)
        errors = [(url, i) for i in real if i.get("type") == "error"]
        issues += errors
        if url not in failed:
            detail.get(page_key(url), {})["wcag_errors"] = len(errors)
    save_csv(out / "pa11y-issues.csv", ["page", "wcag_code", "problem", "element", "html"],
             [[u, i["code"], i["message"], i["selector"], i["context"]] for u, i in issues])
    row["wcag_errors"], row["pages_not_tested"] = len(issues), len(failed)
    print(f"    {len(issues)} WCAG errors on {len(results) - len(failed)} pages")
    if len(failed) == len(results):
        row["wcag_errors"] = ""
        raise RuntimeError("no page could be loaded, see pa11y.json")
    if failed:
        print("    Could not test: " + ", ".join(failed))


def add_history(row):
    """Append a run, keeping older rows if the columns have changed since."""
    old = []
    if HISTORY.exists():
        with open(HISTORY, encoding="utf-8-sig", newline="") as f:
            old = list(csv.DictReader(f))
    with open(HISTORY, "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, FIELDS, extrasaction="ignore", restval="")
        w.writeheader()
        w.writerows(old + [row])


def check(args, prop, site):
    ok = True
    try:
        session = google("ga4", interactive=True)
        print(f"GA4 signs in with {who(session)}")
        if not prop:
            raise RuntimeError("add --ga-property followed by the numeric property ID")
        found = ga_pages(session, prop, site, args.start, args.end)
        if not found:
            raise RuntimeError(f"property {prop} has no page views for {urlsplit(site).netloc}")
        print(f"  GA4: ok, property {prop}, {len(found)} pages. Most viewed:")
        for url, views in found[:5]:
            print(f"  {views:>8}  {url}")
    except Exception as e:
        ok = False
        print(f"  GA4: FAILED: {e}")
    try:
        session = google("gsc", interactive=True)
        print(f"Search Console signs in with {who(session)}")
        print(f"  Search Console: ok, {gsc_property(session, site)}")
    except Exception as e:
        ok = False
        print(f"  Search Console: FAILED: {e}")
    sys.exit(0 if ok else 1)


def main():
    p = argparse.ArgumentParser(description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--setup", action="store_true", help="install or update the tools")
    p.add_argument("--check", action="store_true", help="test Google access and stop")
    p.add_argument("--ga-property", help="numeric GA4 property ID (saved for next time)")
    p.add_argument("--site", help="site address (saved for next time)")
    p.add_argument("--verbose", action="store_true", help="show raw tool output")
    p.add_argument("--no-dino", action="store_true", help="plain output")
    p.add_argument("--only", nargs="+", choices=ALL, default=ALL)
    p.add_argument("--pages", type=int, default=25, help="how many top GA4 pages to audit")
    p.add_argument("--same-pages", action="store_true", help="reuse pages.txt, skip GA4")
    p.add_argument("--include-events", action="store_true",
                   help="allow dated event pages in the top pages")
    p.add_argument("--live-tracking", action="store_true",
                   help="let tests send real analytics and ad requests")
    p.add_argument("--days", type=int, default=28, help="days of Google data")
    p.add_argument("--samples", type=int, default=3, help="Lighthouse runs per page")
    p.add_argument("--rate", type=int, default=3, help="SiteOne requests per second")
    p.add_argument("--max-urls", type=int, default=2000, help="SiteOne crawl limit")
    p.add_argument("--chrome-arg", action="append", default=[], help=argparse.SUPPRESS)
    args = p.parse_args()
    global FUN, VERBOSE
    FUN, VERBOSE = not args.no_dino, args.verbose
    inside = Path(sys.prefix).resolve() == (TOOLS / "geo").resolve()
    if FUN and (args.setup or inside):
        print(BANNER, flush=True)
    if args.setup:
        return setup()
    if not VENV_PYTHON.exists():
        sys.exit("Run this first: py serposaurus.py --setup")
    if not inside:
        # The Google library lives in the tools folder, so continue with that Python.
        sys.exit(subprocess.call([str(VENV_PYTHON), str(Path(__file__).resolve())] + sys.argv[1:]))

    settings = json.loads(SETTINGS.read_text(encoding="utf-8")) if SETTINGS.exists() else {}
    if args.ga_property:
        if not args.ga_property.isdigit():
            sys.exit("The GA4 property ID is a number, not the G-XXXX measurement ID.")
        settings["ga_property"] = args.ga_property
    if args.site:
        if urlsplit(args.site).scheme not in ("http", "https"):
            sys.exit("--site needs the full address, such as https://www.example.org")
        settings["site"] = args.site.rstrip("/")
    if args.ga_property or args.site:
        SETTINGS.write_text(json.dumps(settings, indent=2), encoding="utf-8")
    prop, site = settings.get("ga_property"), settings.get("site")
    if not site:
        sys.exit("Tell me which site to audit: --site https://www.example.org")
    # Search Console runs about three days behind, so both sources stop there.
    last = date.today() - timedelta(days=3)
    args.start, args.end = str(last - timedelta(days=args.days - 1)), str(last)
    if args.check:
        return check(args, prop, site)

    status, views, args.events = {}, {}, {}
    previous = pages = read_pages(site)
    if not args.same_pages:
        print(f"\n== Top {args.pages} pages from GA4, {args.start} to {args.end}")
        try:
            if not prop:
                raise RuntimeError("no property ID, run --check --ga-property <number>")
            found = ga_pages(google("ga4"), prop, site, args.start, args.end)
            args.events = event_rows(found, str(date.today()))
            pages, views = top_pages(found, site, args.pages, args.include_events)
            PAGES.write_text("\n".join(pages) + "\n", encoding="utf-8")
            status["ga4 pages"] = "ok"
        except Exception as e:
            status["ga4 pages"] = f"FAILED, used the last page list: {e}"
            if not previous:
                sys.exit(f"Could not get pages from GA4: {e}")
    if not pages:
        sys.exit("pages.txt is missing or empty. Run without --same-pages.")

    started = datetime.now()
    out = REPORTS / started.strftime("%Y-%m-%d_%H%M%S")
    out.mkdir(parents=True)
    (out / "pages-tested.txt").write_text("\n".join(pages) + "\n", encoding="utf-8")
    before, now = {page_key(u) for u in previous}, {page_key(u) for u in pages}
    row = {"date": started.strftime("%Y-%m-%d %H:%M"), "site": site, "pages": len(pages),
           "pages_changed": len(now - before) if before else "",
           "google_from": args.start, "google_to": args.end}
    detail = {page_key(u): {"page": u, "event_date": event_date(u), "ga_views": views.get(page_key(u), "")} for u in pages}
    if before and now != before:
        print("    New this time: " + (", ".join(sorted(now - before)) or "none"))
        print("    Dropped out:   " + (", ".join(sorted(before - now)) or "none"))

    if args.events:
        kept = "included in" if args.include_events else "kept out of"
        print(f"    {len(args.events)} event and exhibit pages found; events are {kept} the top pages. Most viewed:")
        for e in list(args.events.values())[:5]:
            print(f"    {e['ga_views']:>8}  {e['date']}  {e['status']:8}  {e['type']:7}  {e['event']}")

    jobs = {"gsc": run_gsc, "unlighthouse": run_unlighthouse, "siteone": run_siteone,
            "geo": run_geo, "pa11y": run_pa11y}
    for name in [n for n in ALL if n in args.only]:
        print(f"\n== {name}  ({datetime.now():%H:%M})")
        if FUN:
            print(f"    {STAGES[name]}...", flush=True)
        try:
            jobs[name](out, site, pages, args, row, detail)
            status[name] = "ok"
        except Exception as e:  # one broken tool must not stop the others
            status[name] = f"FAILED: {e}"

    save_csv(out / "scorecard.csv", PAGE_FIELDS,
             [[d.get(k, "") for k in PAGE_FIELDS] for d in detail.values()])
    if args.events:
        save_csv(out / "events.csv", EVENT_FIELDS,
                 [[e.get(k, "") for k in EVENT_FIELDS] for e in args.events.values()])
    add_history(row)

    print("\n== Summary")
    for name, result in status.items():
        print(f"  {name:15} {result}")
    for key in FIELDS[2:]:
        if row.get(key, "") != "":
            print(f"  {key:22} {row[key]}")
    speeds = [row[k] for k in ("mobile_performance", "desktop_performance") if row.get(k, "") != ""]
    if FUN and speeds:
        print(f"\n  Survival outlook: {verdict(min(speeds))}")
    if FUN and any(s != "ok" for s in status.values()):
        print("\n  Something went extinct along the way. Look for FAILED in the list above.")
    print(f"\nScorecard: {out / 'scorecard.csv'}\nTrend:     {HISTORY}")
    if any(s != "ok" for s in status.values()):
        sys.exit(1)


if __name__ == "__main__":
    main()
