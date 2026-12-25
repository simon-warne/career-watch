"""One opening, as its source states it. Nothing here is inferred."""

import dataclasses
from dataclasses import dataclass
from datetime import date

from career_watch.deadlines import UNKNOWN, Deadline


@dataclass
class Opening:
    title: str
    org: str
    url: str
    source: str  # the name in config.yaml
    text: str = ""  # the listing's description, as plain text
    places: list[str] = dataclasses.field(default_factory=list)  # as written; empty = not stated
    remote: bool = False
    deadline: Deadline = UNKNOWN
    kind: str | None = None  # only when the source itself says so
    field: str = "other"  # the source's field in config.yaml
    hours: str | None = None  # "part_time" or "full_time", when stated as data
    starts: date | None = None
    ends: date | None = None
    posted: date | None = None
    funded: bool = False  # a stipend or covered costs, stated as data
    entry_bar: str | None = None  # Low, Mid or High, when the source rates it
    levels: list[str] = dataclasses.field(default_factory=list)  # study levels, stated as data
    more_urls: list[str] = dataclasses.field(default_factory=list)  # e.g. the employer's own link
    board: bool = False  # from a board, so the organiser's own listing wins on conflicts
    only_my_fields: bool = False  # the source's setting in config.yaml
    title_only: bool = False  # the source gives no description, so only the title could be judged
    label: str = ""  # the source's own label on it, such as "Partner exclusive"
    skip: str = ""  # why it isn't for me: "not open to you" or "cancelled"
    also: list[str] = dataclasses.field(default_factory=list)  # titles sharing one application
    links: list[tuple[str, str]] = dataclasses.field(default_factory=list)  # (source, url)

    def __post_init__(self):
        if not self.links:
            self.links = [(self.source, self.url)]
