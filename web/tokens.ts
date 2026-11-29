import { api } from "./api";
import { $, errorMessage } from "./dom";

interface TokenInfo { id: string; name: string; access: "read" | "control"; expires: number }
const path = "/api/settings/tokens";
const panel = $<HTMLDetailsElement>("#local-api");
const form = $<HTMLFormElement>("#token-form");
const value = $<HTMLInputElement>("#token-value");
const feedback = $("#token-feedback");
const list = $("#token-list");
const local = ["localhost", "127.0.0.1", "[::1]"].includes(location.hostname);

function conceal() {
  value.value = "";
  $("#token-reveal").hidden = true;
}

async function refresh() {
  const tokens = await api<TokenInfo[]>(path);
  list.replaceChildren();
  if (!tokens.length) list.textContent = "No active tokens.";
  for (const token of tokens) {
    const item = document.createElement("li");
    const description = document.createElement("span");
    description.textContent = `${token.name} · ${token.access === "read" ? "Read only" : "Read and control"} · Expires ${new Date(token.expires * 1000).toLocaleDateString()}`;
    const revoke = document.createElement("button");
    revoke.className = "btn-soft btn-secondary danger";
    revoke.textContent = "Revoke";
    revoke.setAttribute("aria-label", `Revoke ${token.name}`);
    revoke.onclick = async () => {
      revoke.disabled = true;
      try {
        await api<void>(`${path}/${token.id}`, { method: "DELETE" });
        conceal();
        feedback.textContent = `${token.name} revoked.`;
        await refresh();
      } catch (err) { feedback.textContent = errorMessage(err); }
      finally { revoke.disabled = false; }
    };
    item.append(description, revoke);
    list.append(item);
  }
}

panel.addEventListener("toggle", () => {
  conceal();
  feedback.textContent = "";
  if (!panel.open) return;
  $("#token-address").textContent = local ? location.origin : "Open Settings on localhost to manage tokens.";
  form.hidden = !local;
  if (local) void refresh().catch(err => { feedback.textContent = errorMessage(err); });
});

form.addEventListener("submit", async event => {
  event.preventDefault();
  const submit = form.querySelector("button")!;
  const data = new FormData(form);
  submit.disabled = true;
  conceal();
  try {
    const created = await api<TokenInfo & { token: string }>(path, {
      method: "POST", body: { name: data.get("name"), access: data.get("access") },
    });
    if (panel.open && !$("#tab-settings").hidden) {
      value.value = created.token;
      $("#token-reveal").hidden = false;
      value.focus();
      value.select();
    }
    feedback.textContent = `${created.name} created. Store the token in your script’s secret store.`;
    form.reset();
    await refresh();
  } catch (err) { feedback.textContent = errorMessage(err); }
  finally { submit.disabled = false; }
});

$("#copy-token").onclick = async () => {
  try {
    await navigator.clipboard.writeText(value.value);
    feedback.textContent = "Token copied.";
  } catch {
    value.focus(); value.select();
    feedback.textContent = "Press Ctrl+C or Command+C to copy the selected token.";
  }
};
$("#hide-token").onclick = conceal;
window.addEventListener("pagehide", conceal);
new MutationObserver(() => { if ($("#tab-settings").hidden) panel.open = false; })
  .observe($("#tab-settings"), { attributes: true, attributeFilter: ["hidden"] });
