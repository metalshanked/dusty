const search = document.querySelector("#model-search");
const results = document.querySelector("#model-rows");
const message = document.querySelector("#matches");
const status = {
  tested: ["Tested with Dusty", "Maps and live video verified on this model."],
  sdk: ["Listed by python-roborock", "Dusty feature testing is pending."],
  identified: ["Model ID in the SDK", "The library identifies this model. Its Dusty features still need a device test."],
  b01: ["Unsupported B01 controls", "Dusty currently uses the SDK's V1 vacuum controls."],
  unknown: ["Unverified in Dusty", "Sign in to check whether Dusty recognizes this device."]
};
function normalize(text) {
  return text.toLowerCase().replace(/q\s*x\s*revo/g, "qxrevo").replace(/q\s*revo/g, "qrevo")
    .replace(/\bplus\b/g, "+").replace(/\s*\+\s*/g, "+ ").trim();
}
function cell(title, detail) {
  const td = document.createElement("td");
  td.textContent = title;
  if (detail) {
    const span = document.createElement("span");
    span.className = "detail";
    span.textContent = detail;
    td.append(span);
  }
  return td;
}
function mobileFeatures(model) {
  const details = document.createElement("details");
  details.className = "mobile-features";
  const summary = document.createElement("summary");
  summary.className = "btn-soft btn-secondary disclosure-button";
  summary.textContent = "Roborock app features";
  const list = document.createElement("dl");
  for (const [key, label] of Object.entries({maps:"Maps", rooms:"Room cleaning", routines:"Routines & schedules", live_view:"Live view"})) {
    const term = document.createElement("dt");
    term.textContent = label;
    const definition = document.createElement("dd");
    definition.textContent = model.mobile[key];
    list.append(term, definition);
  }
  const sources = document.createElement("ul");
  sources.className = "model-sources";
  sources.setAttribute("aria-label", "Sources for " + model.name);
  for (const [label, url] of Object.entries(model.sources)) {
    const item = document.createElement("li");
    const link = document.createElement("a");
    link.className = "btn-soft btn-secondary";
    link.href = url;
    link.target = "_blank";
    link.rel = "noopener noreferrer";
    link.textContent = label;
    item.append(link);
    sources.append(item);
  }
  details.append(summary, list, sources);
  return details;
}
function display(models) {
  const tokens = normalize(search.value).split(/\s+/).filter(Boolean);
  const matches = models.filter(model => {
    const text = normalize([model.name, model.id, model.retailer, ...(model.aliases || []),
      model.retailer === "Costco" ? model.name.replace(/^QX Revo/, "Q Revo") : "", "Roborock"].filter(Boolean).join(" "));
    return tokens.every(token => text.includes(token));
  });
  results.replaceChildren();
  for (const model of matches) {
    const tr = document.createElement("tr");
    const [label, explanation] = status[model.status || (model.id && !model.retailer ? "identified" : "unknown")];
    const support = cell(label, model.note || explanation);
    if (model.mobile) support.append(mobileFeatures(model));
    tr.append(cell(model.name, [model.retailer, model.id].filter(Boolean).join(" · ")), support);
    results.append(tr);
  }
  message.textContent = matches.length ? `${matches.length} model${matches.length === 1 ? "" : "s"}` :
    "No catalog match. Sign in to check the actual device, or search for its model ID.";
}
async function accountModels() {
  const auth = await fetch("/api/auth");
  if (!auth.ok || !(await auth.json()).logged_in) return;
  const back = document.querySelector("#back-to-dusty");
  back.href = "/?section=settings";
  back.querySelector("span").textContent = "Back to Settings";
  const response = await fetch("/api/devices");
  if (!response.ok) return;
  const devices = await response.json();
  if (!devices.length) return;
  for (const device of devices) {
    const li = document.createElement("li");
    const state = device.supported ? "Dusty recognizes the vacuum controls" : "No supported vacuum controls detected";
    const name = document.createElement("strong");
    name.textContent = device.name;
    const detail = document.createElement("span");
    detail.className = "detail";
    detail.textContent = [device.model, state].filter(Boolean).join(" · ");
    li.append(name, detail);
    document.querySelector("#account-list").append(li);
  }
  document.querySelector("#account-models").hidden = false;
}
accountModels().catch(() => {});
try {
  const response = await fetch("/static/models.json");
  if (!response.ok) throw new Error();
  const models = await response.json();
  search.addEventListener("input", () => display(models));
  display(models);
} catch { message.textContent = "The model directory could not load. Reload this page to try again."; }
