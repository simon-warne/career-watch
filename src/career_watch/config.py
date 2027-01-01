"""Load config.yaml and say clearly what is wrong with it."""

import re
from pathlib import Path

import yaml

from career_watch.sources import PARSERS

NEEDED = (
    "me calendar points sections full_time title_points kinds never senior not_for_me fields "
    "places work_areas easy_forms language_words sources"
).split()


class ConfigError(Exception):
    pass


class _Loader(yaml.SafeLoader):
    """YAML silently keeps the last of two equal keys. Here that is an error."""

    def construct_mapping(self, node, deep=False):
        keys = [self.construct_object(k, deep=True) for k, _ in node.value]
        if twice := {str(k) for k in keys if keys.count(k) > 1}:
            raise ConfigError(f"line {node.start_mark.line + 1}: {', '.join(twice)} written twice")
        return super().construct_mapping(node, deep)


def load_config(path: str | Path, my: str | Path | None = None) -> dict:
    """config.yaml plus your own settings: my.yaml beside it, or else my.example.yaml."""
    beside = [Path(path).parent / name for name in ("my.yaml", "my.example.yaml")]
    my = my or next((p for p in beside if p.exists()), None)
    cfg = _read(path) | (_read(my) if my else {})
    for group in ("field", "place"):  # your own weights stay out of the public config.yaml
        if own := cfg.get(f"{group}_points"):
            if not isinstance(own, dict) or (wrong := {*own} - {*cfg["points"][group]}):
                said = own if not isinstance(own, dict) else wrong
                raise ConfigError(f"{my}: {group}_points: {said}")
            cfg["points"][group] |= own
    cfg["sources"] = (cfg.get("sources") or []) + (cfg.get("more_sources") or [])
    cfg["by_hand"] = (cfg.get("by_hand") or []) + (cfg.get("more_by_hand") or [])
    missing = [k for k in NEEDED if not cfg.get(k)]
    if missing:
        raise ConfigError(f"{path}: missing {', '.join(missing)}")
    placed = [k for s in cfg["sections"].values() for k in s["kinds"]]
    if wrong := {k for k in {*placed, *cfg["points"]["kind"]} if placed.count(k) != 1}:
        raise ConfigError(f"{path}: sections: {', '.join(sorted(wrong))} must stand in exactly one")
    for name, s in cfg["sections"].items():
        if "abroad" in s and not ({*s["abroad"]} <= {*placed} and s.get("shown") and s.get("new")):
            raise ConfigError(f"{path}: sections: {name} needs known kinds, shown and new")
    _check_abroad(my, cfg)
    names = [s.get("name") for s in cfg["sources"]]
    for s in cfg["sources"]:
        if s.get("type") not in PARSERS or not s.get("name"):
            raise ConfigError(f"{path}: source {s} needs a name and a known type")
        if s.get("field") not in cfg["points"]["field"]:
            raise ConfigError(f"{path}: {s['name']}: field must be one of points.field")
    twice = {n for n in names if names.count(n) > 1}
    if twice:
        raise ConfigError(f"{path}: source named twice: {', '.join(sorted(twice))}")
    for h in cfg.get("by_hand") or []:
        due = h.get("deadline")
        if (
            not h.get("url")
            or not h.get("read")
            or (
                due
                and not (
                    (due.get("day") and due.get("quote")) or (due.get("days") and due.get("field"))
                )
            )
        ):
            raise ConfigError(
                f"{path}: by_hand {h} needs url, read, and a deadline's day and quote"
            )
        if "points" in h and not h.get("why"):
            raise ConfigError(f"{path}: by_hand {h['url']}: points need a why")
    for word_list in ("never", "senior", "not_for_me", "easy_forms"):
        _check_words(path, word_list, cfg[word_list])
    for group in ("kinds", "fields", "places", "work_areas", "language_words"):
        for name, words in cfg[group].items():
            _check_words(path, f"{group}.{name}", words)
    cfg["hide"] = [str(h) for h in cfg.get("hide") or []]
    return cfg


def _check_abroad(my, cfg: dict) -> None:
    """Your work rights and the summer you aim for: a slip here would hide or show the wrong ads."""
    known = {"EU", "Switzerland", *cfg["work_areas"]}
    for right in cfg["me"].get("work_rights") or []:
        if right not in known and str(right).lower() not in cfg["places"]["outside"]:
            raise ConfigError(
                f"{my}: work_rights: {right} is none of {', '.join(sorted(known))} or "
                "places.outside"
            )
    target = (cfg.get("international") or {}).get("target")
    if target is not None and not re.fullmatch(r"summer 20\d\d", str(target)):
        raise ConfigError(f'{my}: international: target must be like "summer 2029", not {target}')


def _read(path: str | Path) -> dict:
    try:
        return yaml.load(Path(path).read_text(), _Loader) or {}
    except (OSError, yaml.YAMLError, ConfigError) as e:
        raise ConfigError(f"{path}: {e}") from e


def _check_words(path, where: str, words) -> None:
    # YAML reads a bare no/on/yes as true or false, which would never match anything.
    if not isinstance(words, list) or not all(isinstance(w, str) for w in words):
        raise ConfigError(f"{path}: {where} must be a list of words (quote no, yes, on, off)")
