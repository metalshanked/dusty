import { cruisePicker } from "./camera-cruise.js";
import { captureStream } from "./camera-capture.js";
import { setCameraAction } from "./device-workspace.js";

const el = id => document.getElementById(id);
const viewer = el("camera-viewer"), video = el("video"), quality = el("camera-quality");
const notice = message => { el("camera-notice").textContent = message; };
const full = el("camera-fullscreen");
const panel = el("camera-panel"), toggle = el("camera-panel-toggle");
const mediaTools = viewer.querySelector(".camera-media"), readout = viewer.querySelector(".camera-readout");
const monitor = viewer.querySelector(".camera-monitor");
monitor.append(mediaTools, readout);
function showPanel(open) {
  panel.hidden = !open;
  toggle.setAttribute("aria-expanded", String(open));
  setCameraAction(toggle, open ? "Hide controls" : "Show controls", open ? "panel-close" : "panel-open");
}
toggle.onclick = () => showPanel(panel.hidden);
full.hidden = !document.fullscreenEnabled;
full.onclick = async () => {
  try {
    if (document.fullscreenElement === viewer) await document.exitFullscreen();
    else await viewer.requestFullscreen();
  } catch { notice("Full screen is unavailable in this browser window."); }
};
document.addEventListener("fullscreenchange", () => {
  const fullscreen = document.fullscreenElement === viewer;
  setCameraAction(full, fullscreen ? "Exit full screen" : "Full screen", fullscreen ? "collapse" : "expand");
  toggle.hidden = !fullscreen;
  (fullscreen ? panel : monitor).append(mediaTools, readout);
  showPanel(!fullscreen || !viewer.classList.contains("is-viewing"));
  (fullscreen ? toggle : full).focus({preventScroll:true});
});

// The mobile offer has an audio section first even when the microphone is off.
export async function cameraOffer(peer) {
  const audio = peer.addTransceiver("audio", {direction:"sendrecv"});
  const camera = peer.addTransceiver("video", {direction:"recvonly"});
  const codecs = kind => RTCRtpReceiver.getCapabilities(kind)?.codecs || [];
  const audioCodecs = codecs("audio").filter(c => /audio\/(opus|telephone-event)$/i.test(c.mimeType));
  const videoCodecs = codecs("video").filter(c =>
    (/video\/H264$/i.test(c.mimeType) && /(?:^|;)packetization-mode=1(?:;|$)/i.test(c.sdpFmtpLine || "")) ||
    /video\/(rtx|red|ulpfec)$/i.test(c.mimeType));
  if (!audioCodecs.some(c => /opus$/i.test(c.mimeType)) || !videoCodecs.some(c => /H264$/i.test(c.mimeType))) {
    throw new Error("This browser needs H.264 and Opus support for the Roborock camera.");
  }
  if (!camera.setCodecPreferences) throw new Error("Update your browser to negotiate the Roborock camera codecs.");
  audio.setCodecPreferences(audioCodecs);
  camera.setCodecPreferences(videoCodecs);
  const offer = await peer.createOffer();
  await peer.setLocalDescription(offer);
  return {audio, sdp:offer.sdp.replace(/^a=extmap-allow-mixed\r?\n/gm, "")};
}

const qualityStatus = el("quality-status"), resolution = el("camera-resolution");
const preset = () => quality.selectedOptions[0].textContent;
function preselect() {
  qualityStatus.textContent = preset() + " will be requested when you unlock the camera.";
}
quality.onchange = preselect;

export function desktopControls(send, loadMap) {
  const requests = new Map();
  let nextId = 0, active = false, closed = false, busy = false, steering = false, listening = false;
  let microphone, remoteStream, sender, petSupported;
  let accepted = preset(), comparison, dimensions = "";
  qualityStatus.textContent = "Opening with the " + accepted + " preset…";
  resolution.textContent = "";
  let manual = false, cruising = false, cruiseTimer, trip = 0;
  const picker = cruisePicker(loadMap, point => run(async () => {
    picker.message("Checking the destination with the vacuum…");
    try { await command("cruise", point); }
    catch (error) { if (!closed) picker.message(error.message); return; }
    if (closed) return;
    cruising = true;
    picker.collapse();
    picker.message("Destination sent. Waiting for the vacuum to move…");
    watchCruise(++trip);
  })(), () => run(async () => {
    await command("stop-cruise"); endCruise("Cruise stopped.");
  })());
  function endCruise(message) {
    ++trip; clearTimeout(cruiseTimer); cruising = false; picker.message(message);
  }
  function watchCruise(current) {
    cruiseTimer = setTimeout(async () => {
      if (closed || trip !== current) return;
      try {
        const state = await command("cruise-status");
        if (closed || trip !== current) return;
        if (state === "ended") { endCruise("Cruise ended."); render(); void picker.refreshRobot(); return; }
        if (state === "moving") {
          picker.message("Cruising to the selected destination.");
          await picker.refreshRobot();
        }
      } catch {
        if (!closed && trip === current) picker.message("Travel status unavailable. You can still stop the cruise.");
      }
      if (!closed && trip === current) watchCruise(current);
    }, 3000);
  }
  el("camera-mode-cruise").onclick = () => { if (!steering) { manual = false; render(); } };
  el("camera-mode-manual").onclick = () => { if (!cruising) { manual = true; render(); } };
  const buttons = ["listen", "talk", "steering", "dock", "pet"];
  notice("");
  function render() {
    viewer.classList.toggle("is-viewing", active);
    el("camera-navigation").hidden = !active;
    for (const name of buttons) el("camera-" + name).disabled = !active || busy;
    el("camera-talk").disabled ||= !navigator.mediaDevices?.getUserMedia || !sender;
    el("camera-listen").disabled ||= !remoteStream?.getAudioTracks().length;
    quality.disabled = !active || busy;
    el("camera-pet").hidden = !petSupported || steering || cruising;
    el("camera-mode-cruise").disabled = busy || steering;
    el("camera-mode-manual").disabled = busy || cruising;
    el("camera-mode-manual").setAttribute("aria-pressed", String(manual));
    el("camera-mode-cruise").setAttribute("aria-pressed", String(!manual));
    el("manual-panel").hidden = !manual; el("cruise-panel").hidden = manual;
    picker.render(!active || busy || steering, cruising);
    el("camera-drive").hidden = !steering;
    for (const button of el("camera-drive").querySelectorAll("button")) button.disabled = !active || busy;
    for (const [id, pressed] of [["listen",listening],["talk",!!microphone],["steering",steering]]) {
      el("camera-" + id).setAttribute("aria-pressed", String(!!pressed));
    }
    setCameraAction(el("camera-steering"), steering ? "End steering" : "Enable steering", steering ? "stop" : "controller");
    setCameraAction(el("camera-talk"), microphone ? "Mute microphone" : "Talk", microphone ? "mic" : "mic-off");
    setCameraAction(el("camera-listen"), listening ? "Mute speaker" : "Listen", listening ? "volume" : "volume-off");
  }
  function command(action, value) {
    if (closed) return Promise.reject(new Error("The camera has closed."));
    const id = ++nextId;
    return new Promise((resolve, reject) => {
      const timer = setTimeout(() => { requests.delete(id); reject(new Error("The camera control timed out.")); }, action === "cruise" ? 25000 : 12000);
      requests.set(id, (error, result) => { clearTimeout(timer); error ? reject(new Error(error)) : resolve(result); });
      send({type:"heartbeat", connected:true});
      send({type:"control", id, action, value});
    });
  }
  function run(fn) {
    return async () => {
      if (!active || busy || closed) return;
      busy = true; render(); notice("");
      try { await fn(); }
      catch (error) { if (!closed) notice(error.message || "Camera control unavailable."); }
      finally { busy = false; if (!closed) render(); }
    };
  }
  quality.onchange = run(async () => {
    const requested = preset(), previousSize = dimensions;
    comparison = null;
    qualityStatus.textContent = "Requesting " + requested + " from the vacuum…";
    try {
      await command("quality", quality.value);
      if (closed) return;
      accepted = requested;
      comparison = {previousSize, since: performance.now()};
      qualityStatus.textContent = accepted + " preset accepted. Checking incoming frames…";
    } catch (error) {
      if (closed) return;
      qualityStatus.textContent = error.message + " Last accepted preset: " + accepted + ". " + requested + " is selected for your next unlock.";
    }
  });
  el("camera-listen").onclick = run(async () => {
    const next = !listening;
    if (!microphone) await command("voice", next);
    listening = next; video.muted = !next;
    if (next) await video.play();
  });
  el("camera-talk").onclick = run(async () => {
    if (microphone) {
      microphone.stop(); microphone = null; await sender.replaceTrack(null);
      if (!listening) await command("voice", false);
      return;
    }
    const input = await navigator.mediaDevices.getUserMedia({audio:{echoCancellation:true},video:false});
    const [track] = input.getAudioTracks();
    try {
      if (closed) throw new Error("Camera closed");
      if (!listening) await command("voice", true);
      if (closed) throw new Error("Camera closed");
      await sender.replaceTrack(track);
      if (closed || document.hidden) throw new Error("The viewer is no longer in the foreground.");
      microphone = track;
    } catch (error) {
      track.stop();
      if (!closed && !listening) await command("voice", false).catch(() => {});
      throw error;
    }
  });
  el("camera-steering").onclick = run(async () => {
    await command("steering", !steering); steering = !steering;
    if (steering) el("camera-drive").hidden = false;
  });
  const arrows = {ArrowUp:"forward", ArrowDown:"back", ArrowLeft:"left", ArrowRight:"right"};
  const pad = el("camera-drive");
  for (const button of pad.querySelectorAll("button")) {
    button.onclick = run(() => command("move", button.dataset.move));
  }
  pad.onkeydown = event => {
    if (!arrows[event.key]) return;
    event.preventDefault();
    if (!event.repeat && steering) void run(() => command("move", arrows[event.key]))();
  };
  el("camera-pet").onclick = run(async () => {
    if (confirm("Start a pet search? The vacuum will move around your home.")) {
      await command("pet", true); notice("Pet search started.");
    }
  });
  el("camera-dock").onclick = run(async () => {
    await command("dock", true); steering = false;
    if (cruising) endCruise("Returning to dock.");
    notice("Return to dock requested.");
  });
  render();
  function muteLocalMicrophone() {
    if (!microphone) return;
    microphone.stop(); microphone = null;
    sender?.replaceTrack(null).catch(() => {});
    if (!listening && !closed) command("voice", false).catch(() => {});
    if (!closed) render();
  }
  const visibility = () => { if (document.hidden) muteLocalMicrophone(); };
  document.addEventListener("visibilitychange", visibility);
  return {
    muteLocalMicrophone,
    ready(stream, transceiver, pet) {
      remoteStream = stream; sender = transceiver?.sender; petSupported = pet;
      if (!active) {
        active = true; captureStream(stream); render(); void picker.load();
        qualityStatus.textContent = accepted + " preset accepted.";
      }
    },
    frame(width, height) {
      if (!width || !height) return;
      const size = width + " × " + height;
      if (dimensions !== size) {
        dimensions = size;
        resolution.textContent = "Receiving " + size;
      }
      if (comparison) {
        const changed = comparison.previousSize !== size;
        if (changed || performance.now() - comparison.since >= 8000) {
          const message = accepted + (changed ? " preset accepted. Frame size changed to " : " preset accepted. Frame size is still ") + size + ".";
          if (qualityStatus.textContent !== message) qualityStatus.textContent = message;
        }
      }
    },
    ack(data) { requests.get(data.ack)?.(data.controlError, data.result); requests.delete(data.ack); },
    close() {
      closed = true; active = false; clearTimeout(cruiseTimer); picker.close();
      if (document.fullscreenElement === viewer) showPanel(true);
      document.removeEventListener("visibilitychange", visibility);
      for (const finish of requests.values()) finish("Camera closed");
      requests.clear(); microphone?.stop(); microphone = null; listening = steering = false;
      captureStream(null);
      resolution.textContent = ""; qualityStatus.textContent = ""; quality.onchange = preselect;
      video.muted = true; render(); quality.disabled = false;
    },
  };
}
