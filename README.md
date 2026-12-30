# SERPosaurus

A search and site health check with teeth. One Python script that finds your most
visited pages, audits them with open source tools, and puts the results side by side.
A dinosaur walks across your terminal while it works.

```
          .---.
         ( o  _\
 __    __/ .-'v
 \ `--'   /w
  `-.__  /
      /_ \_
```

## What it runs

| Tool | What it checks |
|---|---|
| Google Analytics 4 | Picks the pages: your top 25 by views, without dated events |
| Google Search Console | Clicks, impressions, click rate and position |
| [Unlighthouse](https://unlighthouse.dev) | Lighthouse scores, mobile and desktop |
| [SiteOne Crawler](https://crawler.siteone.io) | Broken links and technical issues, whole site |
| [GEO Optimizer](https://github.com/Auriti-Labs/geo-optimizer-skill) | Readiness for AI search |
| [Pa11y CI](https://github.com/pa11y/pa11y-ci) | WCAG 2 AA errors |

## Set up

You need Python 3.10+, Node.js 24 LTS and Google Chrome. The commands below are for
Windows; elsewhere, use `python3` instead of `py` and install SiteOne Crawler yourself.

1. Install the tools into this folder: `py serposaurus.py --setup`
2. In Google Cloud, enable the **Google Analytics Data API** and the
   **Google Search Console API**.
3. Set up sign-in with one or both of these. With both, GA4 uses the key and Search
   Console uses your own sign-in; with one, it is used for both.
   - **Service account:** save its JSON key here as `google-key.json`, then add its email
     as a **Viewer** in GA4 and, if it is your only sign-in, a **Restricted** user in
     Search Console.
   - **As yourself:** create an OAuth client of type **Desktop app** and save its JSON
     here as `google-login.json`. Enable the APIs in that client's project too.
4. Save your settings and test access, using your numeric GA4 property ID. The first
   time you sign in as yourself, this opens your browser:

```
py serposaurus.py --check --site https://www.example.org --ga-property 123456789
```

If your OAuth app is External and still in Testing, Google ends the sign-in after 7 days.
Publish the app to keep scheduled runs working.

`google-key.json`, `google-login.json` and `google-token.json` are credentials. Git ignores
them, but also restrict who can read the folder.

## Run

```
py serposaurus.py                    everything
py serposaurus.py --same-pages       reuse the last page list, for before and after
py serposaurus.py --include-events   let dated event pages into the top 25
py serposaurus.py --only gsc pa11y   selected tools
py serposaurus.py --verbose          show raw tool output
py serposaurus.py --no-dino          plain output
```

Scheduled runs and redirected output skip the animation automatically.
`--help` lists every option.

## Results

Each run gets a dated folder in `reports/`:

- `scorecard.csv`: one row per page, all metrics side by side
  (`search_counted_at` appears when Google files a page's searches under another address)
- `search-opportunities.csv`: queries ranking 4th to 20th, often the easiest wins
- `events.csv`: dated event and exhibit pages, with status, views and searches
- `search-queries.csv` and `search-pages.csv`: Search Console data
- `pa11y-issues.csv`: each WCAG error with its page and element
- Full reports from each tool, plus `log.txt`

An event is a page with a date under a `calendar`, `event` or `events` section, such as
`/calendar/2026/12/18/solstice`. Dated blog posts are not treated as events. The
`event_date` column in `search-opportunities.csv` marks events there too.

Dated exhibits, such as `/exhibits/2026/11/19/photo-ark`, are flagged but stay in the top 25,
because they run for months. Their date is the opening day.

If two addresses share one canonical page, they count as one page.

`history.csv` gains one row per run. Averages can shift when the top pages change, so use
`--same-pages` for strict comparisons. SiteOne's score appears only in its own report.

## Your analytics stay clean

Speed tests load your analytics and ad tags, because tags affect speed, but block the
requests that report visits and conversions. Accessibility tests skip the tags entirely.
After each run, SERPosaurus checks its speed reports and warns you if a known tracking
request got through. Tags it doesn't know about aren't covered. To allow everything, add
`--live-tracking`.

Only audit websites you are authorized to test. The crawl is limited to 3 requests per
second by default; a firewall may still challenge it.
