# Sources
Checked 2026-12-23. "Approved" = robots.txt allows the address **and** the terms allow it (or the publisher offers the feed for machines to read). The fetcher rechecks robots.txt on every run.

## Approved: not one company's own job feed
| Source | Address | robots.txt | Terms |
|---|---|---|---|
| AISafety.com (training, events, jobs) | aisafety.com/api/v1 | ok | public read-only API, CC-BY-4.0, credit required ([docs](https://www.aisafety.com/developers)) |
| Student Competitions | studentcompetitions.com/api/v1 | ok | automated access allowed only through the public API, 60 requests/min, no downloading the whole database ([terms §7–8](https://studentcompetitions.com/terms)): one filtered query a run |
| Arbetsförmedlingen | jobsearch.api.jobtechdev.se | none | job ads are published as open data, APIs free for anyone ([page](https://arbetsformedlingen.se/om-webbplatsen/apier-och-oppna-data)) |
| LINC (Lund finance society), jobs | linclund.com category feed | ok | no terms page; publishes the RSS feed |
| HankInvest (Hanken finance society) | hankinvest.org/blog-feed.xml | ok | no terms page; publishes the RSS feed |
| Major League Hacking | mlh.com/seasons/2027/events | ok | personal, non-commercial use allowed, nothing on bots ([terms](https://mlh.io/terms)) |
| ETHGlobal | ethglobal.com/events | ok | terms cover events only, nothing on bots ([terms](https://ethglobal.com/terms)) |
| Himalayas | himalayas.app/jobs/api | ok | scraping banned, public API explicitly allowed (§30A, [terms](https://himalayas.app/terms)) |
| Jobicy | jobicy.com/api/jobs | ok | public API, credit and link required, at most hourly ([docs](https://jobi.cy/apidocs)) |

## Approved: programme and competition pages (read as a visitor would, one request each)
| Source | Address | Terms |
|---|---|---|
| BCG Sweden | careers.bcg.com/global/en/locations/sweden | personal, non-commercial viewing and one copy allowed, nothing on bots ([terms](https://www.bcg.com/about/terms-of-use)) |
| University of Maribor case competition | konferenca.fov.um.si | no terms page, public call for applications |

## Approved: company job feeds
Documented public endpoints, made for reading published jobs without a login.

| Platform | Why it's fine |
|---|---|
| Greenhouse | [Job Board API](https://developers.greenhouse.io/job-board.html), GET needs no key |
| Lever | [Postings API](https://github.com/lever/postings-api): "all job postings in the published state are publicly viewable. These jobs may be scraped by third parties" |
| Ashby | [Public job posting API](https://developers.ashbyhq.com/docs/public-job-posting-api) |
| Teamtailor | [RSS feed guide](https://support.teamtailor.com/en/articles/11171756-rss-feed-how-to-guide): meant for sharing jobs elsewhere. Each career site's own robots.txt is checked |

The companies themselves are listed under `sources:` in `config.yaml`.

A robots.txt that only shuts out Claude's bots by name doesn't count as a no since 25 Dec 2026: this tool isn't one of them. The rules for everyone (`*`) do.

## Out
| Source | Why |
|---|---|
| LinkedIn | its user agreement bans scraping |
| Norrsken and Antler job boards | run by Getro, whose [terms](https://www.getro.com/terms) ban crawling and scraping by "manual or automated means" |
| Y Combinator | [terms](https://www.ycombinator.com/legal) ban "data mining, robots, scraping" |
| Devpost | [terms](https://info.devpost.com/terms) ban scripts and robots |
| SmartRecruiters API, Remotive API, Norrsken VC's site | robots.txt says no |
| Bright Network, EQT Ventures' board, Verdane, ULI Hines competition | HTTP 403 |
| Contest Watchers | allowed, but only art and design contests |
| EU Careers traineeships | allowed, but for university graduates |
| 80,000 Hours, EA Opportunities | the list is loaded by a script, no open feed; AISafety.com carries part of it |
| McKinsey, Opportunity Desk | timed out |

## Unclear, so skipped
| Source | What's unclear |
|---|---|
| The Hub | [terms](https://thehub.io/terms) allow viewing for personal use but forbid to "copy, save or otherwise reproduce" without written consent |
| Arbeitnow | the API is offered freely, but the site terms allow only "temporary viewing". Mostly German-language jobs, so little is lost |

## Added 23 Dec 2026 (M5)
Company feeds: Norvestor (Personio's documented public XML feed), Tacto, Alan, Taktile, Nabla, Qonto (Ashby), Estrid (Teamtailor), Cloudflare, Datadog, Qube Research, Man Group, DV Trading (Greenhouse). Pages: START Global, Techarena, Hack-Nation, TUM.ai, ellipsis Ventures, Schroders.
Student Competitions now gets one filtered request a run (bachelor or open to everyone; Europe or global; four subjects).

## Out, 23 Dec 2026
- Hackathon Hub (hackathonhub.eu): terms ban automated access without written consent. Don't fetch.
- Startskott: HTTP 429 on robots.txt. Fidelity: legal page refused, terms unclear. Backbone Ventures: needs scripts.

## Added 24 Dec 2026 (M7)
Approved, events (one request a run, at most five for a calendar in several pages):
| Source | Address | robots.txt | Terms |
|---|---|---|---|
| dev.events | dev.events/EU/SE/Stockholm/tech | ok | no terms page found; publishes its events as schema.org data and offers feeds ([about](https://dev.events/about)) |
| AI Sweden | ai.se/en/events | ok | no terms page found, public calendar. Partner-only events are skipped |
| Apart Research | apartresearch.com/sprints | ok | no site terms found, only terms for submissions and prizes |
| Two universities' event calendars, set in my.yaml | the page addresses only; the feeds that robots.txt disallows aren't used | ok | one allows personal, non-commercial use with the source named; the other allows linking and citing, and asks for an agreement before texts are republished (nothing is republished here). Nothing on bots |

Approved, company feeds: SEB (Lever's Postings API, its EU address), Maven Securities (Greenhouse), Centigo and Norrsken Foundation (Teamtailor). Same platforms and reasons as above.

Content signals: a robots.txt may say what its pages may be used for. `search=no` (links and short excerpts, which is what this list is) or `ai-input=no` now counts as a no, checked by the fetcher.

Out:
- Pareto Securities, and Voyado and Polestar, which were read until now: `Content-Signal: search=no, ai-train=no, ai-input=no`.
- Citadel Securities: [terms](https://www.citadelsecurities.com/terms-of-use/) ban using the site to "spider, crawl, or scrape".
- Bain: [terms](https://www.bain.com/about/terms/) ban "any robot, spider, scraper or other automated means". Quantt and QuantVault: terms ban scraping and automated access.
- Nordea: robots.txt disallows the job feed. Goldman Sachs: HTTP 403 on its terms. McKinsey: timed out again.

Unclear, so skipped: G-Research, whose [terms](https://www.gresearch.com/terms/) allow private, non-commercial use but forbid to "reproduce" any text.

## Added 24 Dec 2026 (M10)
"No terms page" means that none was linked from the page or the front page, so the approval rests on robots.txt and on the list being public.

Approved, lists and calendars (one request a run each):
| Source | Address | robots.txt | Terms |
|---|---|---|---|
| Internradar | internradar.eu/open-roles.json | ok | "Open data, MIT licence." ([about](https://internradar.eu/about/)). Judged on titles. Its rows from sites under Out are left out |
| Veleta Finance | veletafinance.com/data/internships.json | ok | "The full list is free to use with a link back to veletafinance.com." ([method](https://veletafinance.com/about/methodology/)). Each row links there. Its deadlines are shown as Veleta's: 1 of 4 compared was wrong |
| Sveriges Ingenjörer | sverigesingenjorer.se/kalendarium | ok | no terms page, public calendar. Only events open to non-members |
| IVA | iva.se/det-iva-gor/evenemang | ok | no terms page, public calendar: "Våra evenemang är öppna för alla." |

Approved, company pages (read as a visitor would, one request each):
| Source | Address | robots.txt | Terms |
|---|---|---|---|
| Söderberg & Partners | soderbergpartners.se/karriar/lediga-tjanster | ok | no terms page, public list of jobs |
| Ericsson | ericsson.com, summer internship in Sweden | ok | may be viewed, copied and distributed for personal, non-commercial use ([legal](https://www.ericsson.com/en/legal)) |
| Scania | scania.com, two summer programmes | ok | "may be used under the Creative Commons 3.0 license" ([legal](https://www.scania.com/group/en/home/admin/misc/legal.html)) |
| Scale Capital | scalecapital.com/career | ok | no terms page, public ad |

Approved, company feeds (Teamtailor, same reason as above): Swedbank, ABG Sundal Collier, Industrifonden, Norrsken Launcher, Clearwater, Capega, German-Swedish Chamber of Commerce.

Out, or not used:
- Were out only because robots.txt names ClaudeBot, which stopped counting on 25 Dec 2026: Opportunities for Youth, Summer Schools in Europe, LauzHack, Nomura's job board, Sumbee. Each needs its terms checked before it's used.
- Terms ban robots, or copying without consent: Praktik.se, Jobbspåret (own key only), Redeye, Superscout, BEST, JOIN, OffCycle, Your Finance Job, Intervyo.
- HTTP 403: Citadel, J.P. Morgan's job board, M&G, Stockholm Chamber of Commerce, RISE, H&M, JobTeaser, Monster. HTTP 405: DoraHacks. HTTP 429: HWR Berlin, EA Forum.
- Fidelity International, G-Research's and Citi's Workday boards, Bright Network: out as sources, so rows in Internradar and Veleta that link there are left out too.
- wiks-sq's list on GitHub: open licence, but over half of it is SmartRecruiters. Freehire: carries LinkedIn's ads.
- ML Contests: the [terms](https://mlcontests.com/terms/) forbid copying, though its GitHub file has an open licence. JobDrop's list on GitHub: no licence.
- Ashby's API answers 401 for robots.txt. It stays, since Ashby documents the API as public.

## Added 25 Dec 2026 (M11)

| Source | What is read | robots.txt | Terms |
|---|---|---|---|
| Luma, Stockholm | its iCal feed for the city, one request. Never its pages | allowed on the feed's address | access only through "publicly supported interfaces" ([terms](https://luma.com/terms)). The feed is one: Luma [documents](https://help.luma.com/p/ical-syncing) subscribing to a city's calendar |
| lablab.ai (Starfield Labs) | its page of hackathons, one request | allowed; only names Claude's bots | nothing on bots or copying |

Approved, company feeds (Ashby, Greenhouse and Lever, same platforms and reasons as above): Snowflake, Skydio, Modal, Redpine, Pinterest, MongoDB, Asana, HelloFresh, Da Vinci Derivatives, QuantCo.

## Added 1 Jan 2027 (M12)

| Source | What is read | robots.txt | Terms |
|---|---|---|---|
| Internradar | the same file as before, one request, but now its internships in every country it has | allowed for everyone | "Open data, MIT licence." (read again 1 Jan). Rows on sites under Out are still left out |
| Garda Capital Partners, Scandit, Proton | Greenhouse's Job Board API | as above | as above |
| Sonar | Lever's Postings API | as above | as above |

Out: `vanshb03/Summer2027-Internships` on GitHub. The licence is open (MIT), but all 3,177 active rows link through the list's own shortener, so nobody can see which ads are on sites that have said no, or which ones the company feeds already have.

This file covers the sources in `config.yaml`. The terms of any source you add in your own `my.yaml` are yours to check.
