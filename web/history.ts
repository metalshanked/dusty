import { api, devicePath } from "./api";
import { $, closest, esc, fmtArea, fmtDuration } from "./dom";
import { S } from "./state";

interface CleaningRun {
  id: string;
  begin: number;
  end: number;
  duration: number | null;
  area: number | null;
  complete: boolean | null;
  error: number | null;
  finish_reason: string | null;
  mode: string | null;
  mapped: boolean;
  mopped: boolean;
  has_layout: boolean;
  rooms: string[];
}

const dialog = $<HTMLDialogElement>("#history-dialog");
const list = $("#history-list");
const status = $("#history-status");
const refresh = $<HTMLButtonElement>("#history-refresh");
const format = new Intl.DateTimeFormat(undefined, {
  year: "numeric", month: "short", day: "numeric", hour: "numeric", minute: "2-digit", second: "2-digit",
});
let request = 0;

function row(run: CleaningRun, open: boolean): string {
  const start = new Date(run.begin * 1000);
  const finish = new Date(run.end * 1000);
  const outcome = run.complete === true ? "Completed" : run.complete === false ? "Incomplete" : "Status unavailable";
  const outcomeClass = run.complete === true ? " complete" : run.complete === false ? " incomplete" : "";
  const reason = run.finish_reason && !["unknown", "finished_cleaning"].includes(run.finish_reason)
    ? run.finish_reason.replaceAll("_", " ").replace(/ \d+$/, "") : "";
  const notes = [run.mode?.replaceAll("_", " "), reason, run.error ? `Robot error ${run.error}` : ""]
    .filter(Boolean).map(note => esc(String(note))).join(" · ");
  const map = run.mapped ? `
    <details class="history-path"${open ? " open" : ""}>
      <summary><svg class="i" aria-hidden="true"><use href="#i-map"/></svg> ${run.has_layout ? "View cleaning map" : "View saved path"}</summary>
      <div class="history-preview" data-path-url="${esc(devicePath(`history/${encodeURIComponent(run.id)}/map`))}"></div>
      <div class="history-map-key"><span>Cleaning coverage</span>${run.mopped ? "<span>Mop coverage</span>" : ""}</div>
    </details>` : '<p class="muted history-missing">Path unavailable · room coverage unverified</p>';
  return `
    <li class="history-run" data-run="${esc(run.id)}">
      <div class="history-run-head">
        <time datetime="${start.toISOString()}">${esc(format.format(start))}</time>
        <span class="history-outcome${outcomeClass}">${outcome}</span>
      </div>
      <dl class="history-metrics">
        <div><dt>Duration</dt><dd>${fmtDuration(run.duration)}</dd></div>
        <div><dt>Area</dt><dd>${fmtArea(run.area)}</dd></div>
        <div><dt>Ended</dt><dd><time datetime="${finish.toISOString()}">${esc(format.format(finish))}</time></dd></div>
      </dl>
      ${notes ? `<p class="muted history-notes">${notes}</p>` : ""}
      ${run.rooms.length ? `<p class="history-rooms">${run.rooms.map(esc).join(", ")}</p>` : ""}
      ${map}
    </li>`;
}

function loadMap(details: HTMLDetailsElement): void {
  const preview = details.querySelector<HTMLElement>("[data-path-url]");
  if (!details.open || !preview?.dataset.pathUrl || preview.childElementCount) return;
  const image = document.createElement("img");
  image.alt = "Cleaning coverage for this run";
  image.addEventListener("error", () => {
    if (image.parentElement !== preview) return;
    const message = document.createElement("p");
    message.textContent = "Couldn’t load this map. Refresh the list to try again.";
    image.replaceWith(message);
  }, { once: true });
  image.src = preview.dataset.pathUrl;
  preview.append(image);
}

async function load(): Promise<void> {
  const current = ++request;
  refresh.disabled = true;
  status.textContent = "Loading cleaning history…";
  try {
    const { runs } = await api<{ runs: CleaningRun[] }>(devicePath("history"));
    if (!dialog.open || current !== request) return;
    const expanded = new Set(Array.from(list.querySelectorAll(".history-path[open]"), el =>
      closest<HTMLElement>(el, "[data-run]")?.dataset.run));
    list.innerHTML = runs.length ? `<ol>${runs.map(run => row(run, expanded.has(run.id))).join("")}</ol>` : "";
    list.querySelectorAll<HTMLDetailsElement>(".history-path[open]").forEach(loadMap);
    status.textContent = runs.length === 0 ? "No cleaning runs have been imported yet."
      : `${runs.length} ${runs.length === 1 ? "run" : "runs"} · times shown in your browser’s time zone`;
  } catch (error) {
    if (dialog.open && current === request) {
      status.textContent = `Couldn’t load cleaning history. ${error instanceof Error ? error.message : ""}`;
    }
  } finally {
    if (current === request) refresh.disabled = false;
  }
}

document.addEventListener("click", event => {
  if (!closest(event.target, "[data-open-history]") || !S.duid || dialog.open) return;
  list.replaceChildren();
  dialog.showModal();
  void load();
});
refresh.addEventListener("click", () => void load());
list.addEventListener("toggle", event => {
  if (event.target instanceof HTMLDetailsElement) loadMap(event.target);
}, true);
