// Runs the web page's script in Node with a tiny fake DOM, at a fixed time,
// with an area chosen, and prints what the page would show as JSON.
// Usage: node page_harness.js index.html 2026-12-22T20:00:00+05:30 gachibowli
const fs = require("fs");
const [, , file, nowIso, areaId, query] = process.argv;
const html = fs.readFileSync(file, "utf8");
const script = html.split("<script>")[1].split("</script>")[0];

const FIXED = new Date(nowIso).getTime();
const RealDate = Date;
class FakeDate extends RealDate {
  constructor(...a) { super(...(a.length ? a : [FIXED])); }
  static now() { return FIXED; }
}
const els = {};
const el = id => els[id] || (els[id] = {
  id, innerHTML: "", textContent: "", value: "", hidden: false, dataset: {},
  listeners: {}, addEventListener(t, f) { this.listeners[t] = f; }, blur() {}, focus() {},
});
const document = { getElementById: el, activeElement: null, addEventListener() {} };
const window = {};
const storage = { water_area: areaId || null };
const localStorage = {
  getItem: k => storage[k] || null, setItem: (k, v) => { storage[k] = v; }, removeItem: k => { delete storage[k]; },
};
const fn = new Function("document", "window", "localStorage", "Date", "setInterval", "setTimeout", script + "\n;return window.__water;");
const api = fn(document, window, localStorage, FakeDate, () => 0, () => 0);
const strip = s => s.replace(/<[^>]+>/g, " ").replace(/\s+/g, " ").trim();
// Optionally type a query in the area box and press Enter.
if (query) {
  els.area.value = query;
  els.area.listeners.keydown({ key: "Enter", preventDefault() {} });
}
const firstWa = (els.mine.innerHTML.match(/wa\.me\/\?text=([^"]+)"/) || [])[1];
console.log(JSON.stringify({
  updated: els.updated.textContent,
  mine: strip(els.mine.innerHTML),
  upcoming: strip(els.upcoming.innerHTML),
  recent: strip(els.recent.innerHTML).slice(0, 400),
  share: firstWa ? decodeURIComponent(firstWa) : null,
  recentShare: (m => m ? decodeURIComponent(m[1]) : null)(els.recent.innerHTML.match(/class="btn wa soft"[^>]*href="https:\/\/wa\.me\/\?text=([^"]+)"/)),
  recentButton: els.recent.innerHTML.includes("Share update"),
  fold: ["Tatti Khana", "Thattikhana", "S.R. Nagar", "Peerjadiguda"].map(api.fold),
  suggest: api.suggestions("gachi").map(p => p.name),
  chosen: storage.water_area || null,
  hint: strip(els.hint.innerHTML),
  fresh: strip(els.fresh.innerHTML),
  freshClass: els.fresh.className || "",
}, null, 1));
