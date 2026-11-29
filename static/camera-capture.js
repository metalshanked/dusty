import { setCameraAction } from "./device-workspace.js";

const el = id => document.getElementById(id);
const record = el("camera-record"), photo = el("camera-photo"), clock = el("record-clock");
const clipStatus = el("clip-status"), photoStatus = el("photo-status");
const maxDuration = 5 * 60 * 1000;
let stream, recorder, savingPhoto = false;

function duration(ms) {
  const seconds = Math.floor(ms / 1000);
  return Math.floor(seconds / 60) + ":" + String(seconds % 60).padStart(2, "0");
}

function download(kind, blob, extension) {
  const link = el(kind + "-download");
  if (link.href) URL.revokeObjectURL(link.href);
  link.href = URL.createObjectURL(blob);
  link.download = "Dusty-" + kind + "-" + new Date().toISOString().replace(/[:.]/g, "-") + "." + extension;
  link.hidden = false;
  link.click();
}

function render() {
  const recording = recorder?.state === "recording";
  record.disabled = recorder ? !recording : !stream || typeof MediaRecorder === "undefined";
  record.setAttribute("aria-pressed", String(!!recording));
  if (recording) setCameraAction(record, "Stop & save clip", "stop");
  else if (recorder) setCameraAction(record, "Preparing clip…", "clock");
  else setCameraAction(record, "Record clip", "record");
  photo.disabled = !stream || savingPhoto;
  setCameraAction(photo, savingPhoto ? "Preparing photo…" : "Save photo", savingPhoto ? "clock" : "photo");
}

photo.onclick = async () => {
  if (!stream || savingPhoto) return;
  savingPhoto = true;
  render();
  try {
    const canvas = document.createElement("canvas"), video = el("video");
    canvas.width = video.videoWidth;
    canvas.height = video.videoHeight;
    if (!canvas.width || !canvas.height) throw new Error();
    canvas.getContext("2d").drawImage(video, 0, 0);
    const blob = await new Promise(resolve => canvas.toBlob(resolve, "image/jpeg", .94));
    if (!blob?.size) throw new Error();
    download("photo", blob, "jpg");
    photoStatus.textContent = "Photo download started · JPEG · " + canvas.width + " × " + canvas.height;
  } catch {
    photoStatus.textContent = "Couldn’t capture this frame. Try again when the video is playing.";
  } finally {
    savingPhoto = false;
    render();
  }
};

function finishClip() {
  if (recorder?.state !== "recording") return;
  recorder.stop();
  clock.hidden = true;
  clipStatus.textContent = "Preparing clip for download…";
  render();
}

record.onclick = () => {
  if (recorder) { finishClip(); return; }
  if (!stream) return;
  try {
    const rec = new MediaRecorder(new MediaStream(stream.getVideoTracks()));
    const chunks = [];
    let failed = false;
    rec.ondataavailable = event => { if (event.data.size) chunks.push(event.data); };
    rec.onerror = () => { failed = true; };
    rec.start(1000);
    recorder = rec;
    const start = performance.now();
    const tick = () => { clock.textContent = "Recording  " + duration(performance.now() - start); };
    const timer = setInterval(tick, 250), limit = setTimeout(finishClip, maxDuration);
    tick();
    clock.hidden = false;
    clipStatus.textContent = "Recording video only. The clip saves automatically at 5:00.";
    rec.onstop = () => {
      clearInterval(timer);
      clearTimeout(limit);
      clock.hidden = true;
      try {
        if (failed || !chunks.length) throw new Error();
        const type = chunks[0].type || rec.mimeType;
        const ext = type.includes("mp4") ? "mp4" : "webm";
        const blob = new Blob(chunks, {type});
        download("clip", blob, ext);
        const size = blob.size < 1024 * 1024 ? Math.ceil(blob.size / 1024) + " KB" : (blob.size / (1024 * 1024)).toFixed(1) + " MB";
        clipStatus.textContent = "Clip download started · " + duration(performance.now() - start) + " · " + ext.toUpperCase() + " · " + size;
      } catch {
        clipStatus.textContent = "Couldn’t save this recording. Start a new clip and let a few frames arrive.";
      } finally {
        recorder = null;
        render();
      }
    };
  } catch {
    clipStatus.textContent = "This browser couldn’t start recording the video stream.";
  }
  render();
};

export function captureStream(media) {
  if (!media) finishClip();
  stream = media;
  if (media && typeof MediaRecorder === "undefined") clipStatus.textContent = "Clip recording is unavailable in this browser.";
  render();
}
