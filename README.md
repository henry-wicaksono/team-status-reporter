# Team Status Reporter

A local browser-based tool to compile weekly status reports for a GitHub team. It queries merged (Done) and open (WIP) pull requests via the GitHub GraphQL API and presents them as a nested Markdown report grouped by category (library prefix from PR titles).

## Requirements

- **Python 3.10+**
- **GitHub CLI** (`gh`) — installed and authenticated (`gh auth status`)

## Quick start

```bash
git clone https://github.com/henry-wicaksono/team-status-reporter.git
cd team-status-reporter
make start
```

Open **http://127.0.0.1:8765** in your browser.

> Alternatively: `python3 report_ui.py` if you don't have `make`.

## Usage

### Browser UI (recommended)

The UI lets you pick a repo, date range, base branches, and authors, then compiles a report with one click.

- **Default repo:** `GDP-ADMIN/gl-sdk`
- **Default authors:** loaded from `data/authors.txt` (created on first run)
- **Toggle grouping:** choose between "Status first" or "Category first" layout
- **Copy:** click "Copy markdown" to get the polished report
- **Save:** uses the `/api/save` endpoint to persist as markdown, JSON, or CSV

### CLI (standalone PR fetcher)

```bash
# Merged PRs for the past week
./merged_prs_report.py --start 2026-06-01 --end 2026-06-09

# JSON output
./merged_prs_report.py --start 2026-06-01 --end 2026-06-09 --format json

# Open (WIP) PRs
./merged_prs_report.py --status open --format json
```

Run `./merged_prs_report.py --help` for all options.

## How it works

1. The server invokes `merged_prs_report.py` as a subprocess, passing the user's chosen parameters.
2. The script queries the [GitHub GraphQL Search API](https://docs.github.com/en/graphql) via `gh api graphql`.
3. PR titles are parsed to extract a library/category name (e.g. from `feat(gllm-xxx): ...` → `gllm-xxx`).
4. Results are rendered as a nested Markdown list grouped either by **Status → Category** or **Category → Status**.
5. The UI exposes a copy-to-clipboard and a save-to-file endpoint.

## Project structure

```
team-status-reporter/
├── report_ui.py              # HTTP server + browser UI (single-file app)
├── merged_prs_report.py      # CLI script for gh GraphQL queries
├── data/
│   ├── authors.txt           # Persistent author list
│   ├── base_branches.txt     # Persistent base branch list
│   └── *.md / *.csv          # Saved reports (gitignored)
├── Makefile                  # Convenient `make start`
├── .gitignore
└── README.md
```

## Security

- **No stored credentials.** Authentication uses your local `gh` CLI session — no tokens are embedded in the code or stored on disk by this tool.
- Saved reports contain only public PR metadata (titles, numbers, URLs) pulled from a public repository.

## License

MIT
