const get = (id) => document.getElementById(id);
const rows = [...document.querySelectorAll("article")];
const filters = ["kind", "field", "place", "due"];
function apply() {
  const words = get("q").value.toLowerCase().split(/\s+/).filter(Boolean);
  const active = words.length || get("new").checked || filters.some((f) => get(f).value);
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
    group.querySelector(".count").textContent = shown === total ? total : `${shown} of ${total}`;
  }
}
get("filters").addEventListener("input", apply);
