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
Company feeds: Norvestor (Personio's documented public XML feed), Tacto, Alan, Taktile, Nabla, Qonto (Ashby), Voyado, Estrid (Teamtailor), Cloudflare, Datadog, Qube Research, Man Group, DV Trading (Greenhouse). Pages: START Global, Techarena, Hack-Nation, TUM.ai, ellipsis Ventures, Schroders.
Student Competitions now gets one filtered request a run (bachelor or open to everyone; Europe or global; four subjects).

## Out, 23 Dec 2026
- Hackathon Hub (hackathonhub.eu): terms ban automated access without written consent. Don't fetch.
- Startskott: HTTP 429 on robots.txt. Fidelity: legal page refused, terms unclear. Luma: only "publicly supported interfaces". Backbone Ventures: needs scripts.
