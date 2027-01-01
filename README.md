# career-watch

One ranked, deduplicated list of openings for a student: internships, spring weeks, fellowships, VC and startup roles, part-time work, case competitions and hackathons. Each has its link and its deadline, and a deadline the source doesn't state is shown as unknown, never guessed.

It reads job feeds, boards and programme pages, scores what fits you, and writes a local web page. No accounts, no AI model, no hosting.

## Use it
Needs [uv](https://docs.astral.sh/uv/).

```
cp my.example.yaml my.yaml    # your degrees, languages and calendar; git ignores this file
uv run career-watch           # reads the sources and writes the list
uv run career-watch open      # shows it in your browser, with buttons to like and dislike
```

- **Like** puts an opening on a shortlist at the top. **Dislike** hides it; undo is at the bottom of the page. After 20 votes the run may suggest a change of points, with the count behind it. It never changes them itself.
- The page is served to your own computer only, until you press Ctrl+C. `output/index.html` is the same page as a plain file, without buttons.
- Internships abroad have a section of their own. In `my.yaml` you say where you may work (`work_rights`) and which summer you aim for (`international`): ads that refuse what you would need are left out, and those for an earlier round are folded with a list of employers to watch.
- `output/openings.md` says what is new and what closes soon, for your own notes or routines. `hub_file` in `my.yaml` puts it somewhere else. A box ticked there, moved under its last heading, becomes a vote at the next run.
- On a Mac, `./scripts/install_sunday_run.sh` makes a new list every Sunday at 06:23 (`--uninstall` stops that).

- `config.yaml` holds the sources, words and points. Every opening shows the points it got and why.
- `--fresh` reads pages again that were already read today.

## How it behaves towards sources
- Every source's terms and robots.txt were read first: [docs/SOURCES.md](docs/SOURCES.md) says what is in, what is out and why. Check them yourself before you add one or run this often.
- GET requests only, a pause between requests to the same site, pages kept for the day. A refusal is final. No LinkedIn, no logins, no getting around blocks.

## Limits
- The list is only as good as its sources: many company feeds leave the deadline out, and boards may list closed roles. Always check the original page before you rely on a date.
- The words and places are chosen for a student in Stockholm. Change them in `config.yaml`.

## Tests
`./scripts/check.sh`. The parser tests run on saved pages, which aren't in the public repo because they are other people's content. Without them those tests are skipped; `scripts/save_fixtures.py` saves new ones, whose counts may differ.

## Licence
[MIT](LICENSE), for the code. The listings belong to their publishers.
