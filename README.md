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
| Google Analytics 4 | Picks the pages: your top 25 by views |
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
3. Create a service account with no project roles. Save its JSON key here as
   `google-key.json`.
4. Add the service account's email as a **Viewer** in GA4 and a **Restricted** user
   in Search Console.
5. Save your settings and test access, using your numeric GA4 property ID:

```
py serposaurus.py --check --site https://www.example.org --ga-property 123456789
```

`google-key.json` is a credential. Git ignores it, but also restrict who can read the folder.

## Run

```
py serposaurus.py                    everything
py serposaurus.py --same-pages       reuse the last page list, for before and after
py serposaurus.py --only gsc pa11y   selected tools
py serposaurus.py --verbose          show raw tool output
py serposaurus.py --no-dino          plain output
```

Scheduled runs and redirected output skip the animation automatically.
`--help` lists every option.

## Results

Each run gets a dated folder in `reports/`:

- `scorecard.csv`: one row per page, all metrics side by side
- `search-opportunities.csv`: queries ranking 4th to 20th, often the easiest wins
- `search-queries.csv` and `search-pages.csv`: Search Console data
- `pa11y-issues.csv`: each WCAG error with its page and element
- Full reports from each tool, plus `log.txt`

`history.csv` gains one row per run. Averages can shift when the top pages change, so use
`--same-pages` for strict comparisons. SiteOne's score appears only in its own report.

Only audit websites you are authorized to test. The crawl is limited to 3 requests per
second by default; a firewall may still challenge it.
