const get = (id) => document.getElementById(id);
const rows = [...document.querySelectorAll("article")];
const filters = ["kind", "field", "place", "due"];
const folds = [...document.querySelectorAll("details.fold[data-group]")];
let wasActive = false;
function apply() {
  const words = get("q").value.toLowerCase().split(/\s+/).filter(Boolean);
  const active = Boolean(words.length || get("new").checked || filters.some((f) => get(f).value));
  for (const row of rows) {
    const text = row.textContent.toLowerCase();
    row.hidden =
      filters.some((f) => get(f).value && row.dataset[f] !== get(f).value) ||
      (get("new").checked && !row.dataset.new) ||
      !words.every((w) => text.includes(w));
  }
  for (const group of document.querySelectorAll("[data-group]")) {
    const shown = group.querySelectorAll("article:not([hidden])").length;
    const total = group.querySelectorAll("article").length;
    group.hidden = active && !shown;
    const count = (group.matches("details") ? group : group.parentElement).querySelector(".count");
    count.textContent = shown === total ? total : `${shown} of ${total}`;
  }
  // A filter also searches what is folded away.
  if (active) for (const fold of folds) fold.open = !fold.hidden;
  else if (wasActive) for (const fold of folds) fold.open = false;
  wasActive = active;
  for (const line of document.querySelectorAll("li[data-for]")) {
    line.hidden = get(line.dataset.for).hidden;
  }
  for (const list of ["shortlist", "closing"].map(get)) {
    if (list) list.hidden = !list.querySelector("li:not([hidden])");
  }
}
function reveal() {
  const row = location.hash.startsWith("#o-") && get(location.hash.slice(1));
  if (!row) return;
  const fold = row.closest("details.fold");
  if (fold) fold.open = true;
  row.scrollIntoView();
}

// -- likes and dislikes: only on the served page, which has a token ------------------------------
const token = document.querySelector('meta[name="vote-token"]')?.content;
const KEEP = "career-watch";
// A fold is known by its section and its name: a vote can add one or take one away.
const foldName = (d) => `${d.closest("section").id} ${d.querySelector("h2, h3").textContent}`;
let hiding;
function say(text, undo) {
  const bar = get("said");
  bar.replaceChildren(text);
  if (undo) {
    const button = document.createElement("button");
    button.type = "button";
    button.textContent = "Undo";
    button.addEventListener("click", () => vote(undo.id, undo.vote, null));
    bar.append(button);
  }
  bar.hidden = false;
  clearTimeout(hiding); // what is hidden can still be undone further down the page
  if (undo) hiding = setTimeout(() => (bar.hidden = true), 12000);
}
async function vote(id, choice, done) {
  let answer;
  try {
    answer = await fetch("/vote", {
      method: "POST",
      headers: { "Content-Type": "application/json", "X-Vote-Token": token },
      body: JSON.stringify({ id, vote: choice }),
    });
  } catch {
    return say("Not saved: the page's server has stopped. Run uv run career-watch open again.");
  }
  if (answer.status === 403) return say("Not saved: reload the page and try again.");
  if (!answer.ok) return say(`Not saved: ${await answer.text()}`);
  // The server draws the page again. The filters, the open folds and the place on it are kept.
  const folds = [...document.querySelectorAll("details.fold")].map((d) => [foldName(d), d.open]);
  const chosen = filters.map((f) => [f, get(f).value, get(f).selectedOptions[0].text]);
  const kept = { q: get("q").value, chosen, onlyNew: get("new").checked, folds, y: scrollY, done };
  sessionStorage.setItem(KEEP, JSON.stringify(kept));
  history.scrollRestoration = "manual"; // for this reload only
  history.replaceState(null, "", location.pathname);
  location.reload();
}
function restore() {
  const kept = JSON.parse(sessionStorage.getItem(KEEP) || "null");
  sessionStorage.removeItem(KEEP);
  if (!kept) return;
  get("q").value = kept.q;
  for (const [f, value, name] of kept.chosen) {
    // The last row of a kind takes the choice with it, but the filter is still on.
    if (![...get(f).options].some((o) => o.value === value)) get(f).add(new Option(name, value));
    get(f).value = value;
  }
  get("new").checked = kept.onlyNew;
  apply();
  const folds = new Map(kept.folds); // one that has come back since is as `apply` left it
  for (const d of document.querySelectorAll("details.fold")) d.open = folds.get(foldName(d)) ?? d.open;
  scrollTo(0, kept.y);
  addEventListener("load", () => setTimeout(() => (history.scrollRestoration = "auto")));
  if (kept.done) say(kept.done.text, kept.done.undo);
}
if (token) {
  document.addEventListener("click", (event) => {
    const button = event.target.closest("button[data-vote]");
    if (!button) return;
    const { id, vote: choice } = button.dataset;
    const row = button.closest("article, li");
    const title = row.querySelector(".title, a, .name").textContent;
    const pressed = row.querySelector('[aria-pressed="true"]');
    const before = pressed ? "like" : row.closest("#hidden") ? "dislike" : null;
    const gone = row.closest("#shortlist"); // liked, but no longer listed: it can't come back
    const next = choice === "like" && pressed ? null : choice || null;
    const did = { like: "On the shortlist", dislike: "Hidden", null: "Vote removed" }[next];
    vote(id, next, { text: `${did}: ${title}`, undo: gone ? null : { id, vote: before } });
  });
  restore();
}

get("filters").addEventListener("input", apply);
addEventListener("hashchange", reveal);
reveal();
