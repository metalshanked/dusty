import { api, devicePath } from "./api";
import { $, errorMessage } from "./dom";
import { doAction } from "./panels";
import { S } from "./state";

interface Preview {
  title: string;
  detail: string;
  confirmation: string;
}

const dialog = $<HTMLDialogElement>("#assistant-dialog");
const form = $<HTMLFormElement>("#assistant-form");
const field = $<HTMLInputElement>("#assistant-text");
const preview = $<HTMLButtonElement>("#assistant-preview");
const send = $<HTMLButtonElement>("#assistant-send");
const voice = $<HTMLButtonElement>("#assistant-voice");
const voiceLabel = $("span", voice);
const panel = $("#assistant-plan");
const feedback = $("#assistant-message");
const supportsMic = window.isSecureContext && typeof navigator.mediaDevices?.getUserMedia === "function"
  && typeof MediaRecorder === "function" && typeof OfflineAudioContext === "function"
  && typeof Worker === "function" && typeof WebAssembly === "object";
let micAvailable = false;
let plan: (Preview & { text: string; duid: string }) | null = null;
let voiceSession: AbortController | null = null;
let stopAudio: (() => void) | null = null;
let busy = false;

function notice(text = "", error = false) {
  feedback.textContent = text;
  feedback.dataset.error = String(error);
}

function clearPreview() {
  plan = null;
  panel.hidden = true;
}

function controls() {
  field.disabled = busy || !!voiceSession;
  preview.disabled = field.disabled;
  send.disabled = field.disabled;
  voice.disabled = !micAvailable || busy || (!!voiceSession && !stopAudio);
}

$("#open-assistant").onclick = () => {
  dialog.showModal();
  notice();
};
$("#assistant-close").onclick = () => dialog.close();
dialog.addEventListener("close", () => {
  voiceSession?.abort();
  clearPreview();
  field.value = "";
  notice();
});
field.addEventListener("input", () => { clearPreview(); notice(); });
controls();

if (supportsMic) {
  fetch("/static/voice/model.tar.gz", { method: "HEAD" }).then(response => {
    micAvailable = response.ok && Number(response.headers.get("Content-Length")) > 0;
    voice.hidden = !micAvailable;
    $("#assistant-voice-hint").hidden = !micAvailable;
    controls();
  }).catch(() => {});
}

form.onsubmit = async event => {
  event.preventDefault();
  if (busy || voiceSession) return;
  const text = field.value.trim();
  const duid = S.duid;
  clearPreview();
  if (!text || !duid) {
    notice("Type a command and select a vacuum.", true);
    return;
  }
  busy = true;
  controls();
  notice("Checking the command…");
  try {
    const result = await api<Preview>(devicePath("assistant/preview"), { method: "POST", body: { text } });
    if (!dialog.open || field.value.trim() !== text || S.duid !== duid) return;
    plan = { ...result, text, duid };
    $("#assistant-plan-title").textContent = plan.title;
    $("#assistant-plan-detail").textContent = plan.detail;
    panel.hidden = false;
    notice("Review the command before sending.");
  } catch (error) {
    if (dialog.open) notice(errorMessage(error), true);
  } finally {
    busy = false;
    controls();
  }
};

send.onclick = async () => {
  const chosen = plan;
  if (!chosen || busy || voiceSession) return;
  clearPreview();
  if (chosen.duid !== S.duid || chosen.text !== field.value.trim()) {
    notice("The command or vacuum changed. Preview it again.", true);
    return;
  }
  busy = true;
  controls();
  notice("Sending command…");
  try {
    await doAction("assistant", { text: chosen.text, confirmation: chosen.confirmation }, { quiet: true });
    if (dialog.open) {
      field.value = "";
      notice(`Command sent. ${chosen.title}.`);
    }
  } catch (error) {
    if (dialog.open) notice(errorMessage(error), true);
  } finally {
    busy = false;
    controls();
  }
};

voice.onclick = async () => {
  if (voiceSession) {
    stopAudio?.();
    return;
  }
  if (!micAvailable || busy) return;
  clearPreview();
  const session = new AbortController();
  voiceSession = session;
  controls();
  notice("Preparing local speech recognition…");
  try {
    const { recognizeCommand } = await import("./assistant-voice");
    const text = await recognizeCommand(session.signal, stop => {
      stopAudio = stop;
      voiceLabel.textContent = "Stop listening";
      notice("Listening for up to 8 seconds…");
      controls();
    }, () => {
      stopAudio = null;
      voiceLabel.textContent = "Use mic";
      notice("Transcribing on this device…");
      controls();
    });
    if (!dialog.open || session.signal.aborted) return;
    if (text) field.value = text.slice(0, field.maxLength);
    notice(text ? "Check the transcript, then select Preview." : "No speech detected. Try again or type a command.", !text);
  } catch (error) {
    if (dialog.open && !session.signal.aborted) {
      const denied = error instanceof DOMException && error.name === "NotAllowedError";
      notice(denied ? "Allow microphone access to speak a command, or type it." : errorMessage(error), true);
    }
  } finally {
    stopAudio = null;
    voiceSession = null;
    voiceLabel.textContent = "Use mic";
    controls();
    if (dialog.open) field.focus();
  }
};
