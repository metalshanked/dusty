import { api, blankVideo, describeDevice, devicePath, el, initDevicePage, lastCameraTest, saveCameraTest, setCameraAction } from "./device-workspace.js";
import { cameraUnlock } from "./camera-pattern.js";
import { cameraOffer, desktopControls } from "./desktop-camera.js";
import { refreshVolume } from "./camera-volume.js";
const unlock = cameraUnlock();
let generation = 0, state, cameraResult, connection;
function cameraFeedback(phase, message) {
  const labels = {unavailable:"Remote Viewing unavailable", locked:"Camera locked", checking:"Checking unlock…", unlocked:"Camera unlocked",
    connecting:"Connecting live video…", live:"Live video", stopping:"Closing camera…", error:"Camera could not connect"};
  const viewer = el("camera-viewer");
  viewer.dataset.phase = phase;
  viewer.dataset.opening = String(["checking","unlocked","connecting","stopping"].includes(phase));
  el("camera-state").textContent = labels[phase];
  el("video-status").textContent = message;
  if (phase === "live") setCameraAction(el("stop"), "End live view", "stop");
  else if (phase === "stopping") setCameraAction(el("stop"), "Closing…", "clock");
  else setCameraAction(el("stop"), "Cancel connection", "x");
}
function controls() {
  const ready = Boolean(state);
  el("camera-auth").disabled = !ready || !state.camera || !!connection;
  el("focus-unlock").hidden = el("camera-auth").disabled;
  el("start").disabled = el("camera-auth").disabled || !unlock.ready();
  el("stop").hidden = !connection;
  el("stop").disabled = !connection || el("camera-viewer").dataset.phase === "stopping";
  el("device").disabled = !!connection;
}
el("preview-form").addEventListener("unlockchange", controls);
el("focus-unlock").onclick = () => {
  if (el("camera-panel").hidden) el("camera-panel-toggle").click();
  const field = el("pin").disabled ? el("pattern-box").querySelector("button") : el("pin");
  el("camera-auth").scrollIntoView({block:"nearest"});
  field.focus({preventScroll:true});
};
async function refresh(reset = false) {
  const current = ++generation;
  void refreshVolume();
  state = null;
  if (reset) { cameraResult = lastCameraTest(); cameraFeedback("locked", ""); }
  controls();
  try {
    const data = await api(devicePath() + "/camera-info");
    if (current !== generation) return;
    state = data;
    el("identity").textContent = describeDevice(data);
    if (!data.camera) cameraFeedback("unavailable", "Dusty could not detect Remote Viewing on this vacuum.");
    else if (el("camera-viewer").dataset.phase === "unavailable") cameraFeedback("locked", "");
  } catch (error) {
    if (current === generation) el("identity").textContent = error.message;
  } finally { controls(); }
}
function startCamera(event) {
  event.preventDefault();
  if (el("start").disabled) return;
  let credential = unlock.take();
  if (!credential) return;
  const start = performance.now(), result = blankVideo(), priorStop = cameraResult.stopped && cameraResult.frames > 0;
  const ws = new WebSocket((location.protocol === "https:" ? "wss://" : "ws://") + location.host + devicePath() + "/preview");
  const video = el("video");
  let pc, audio, firstAt, lastFrames = 0, lastAdvance = start, offerSent = false, answerReady = false, failed = false;
  let stopping = false, petSearch = false, deadline = start + 60000;
  const candidates = [], remoteCandidates = [], media = new MediaStream();
  const startingQuality = el("camera-quality").value;
  cameraResult = result; connection = ws;
  saveCameraTest(result);
  result.stage = "connecting"; cameraFeedback("checking", "Contacting the vacuum to verify your unlock…"); controls();
  el("camera-stats").textContent = "";
  const send = obj => { if (ws.readyState === WebSocket.OPEN) ws.send(JSON.stringify(obj)); };
  const mapUrl = devicePath() + "/map";
  const tools = desktopControls(send, image => api(mapUrl + (image ? "?img=" + encodeURIComponent(image) : ""),
    {signal:AbortSignal.timeout(15000)}));
  const fail = message => {
    if (failed || stopping) return;
    failed = true; result.stage = "failed"; cameraFeedback("error", message); ws.close();
  };
  let readingStats = false;
  const timer = setInterval(async () => {
    const tick = performance.now();
    if (stopping || failed) return;
    if (firstAt === undefined && tick > deadline) {
      fail(answerReady ? "The vacuum answered, but no video frames arrived. Check the network connection and try again." :
        "The camera did not complete setup. Close any other viewer, then restart the preview."); return;
    }
    if (firstAt !== undefined && tick - lastAdvance > 18000) {
      fail("Video stopped arriving from the vacuum. Start live video to reconnect."); return;
    }
    if (answerReady) send({type: "heartbeat", connected: pc?.connectionState === "connected"});
    if (!pc || pc.connectionState !== "connected" || readingStats) return;
    readingStats = true;
    try {
      const stats = await pc.getStats();
      if (connection !== ws || failed || stopping) return;
      for (const item of stats.values()) {
        if (item.type !== "inbound-rtp" || item.kind !== "video") continue;
        const frames = item.framesDecoded ?? video.getVideoPlaybackQuality?.().totalVideoFrames;
        if (!(frames > lastFrames)) continue;
        const now = performance.now();
        lastAdvance = now; lastFrames = result.frames = frames;
        if (firstAt === undefined) {
          firstAt = now; result.firstFrameMs = Math.round(now-start); result.reopened = priorStop;
          video.hidden = false; cameraFeedback("live", "Live video connected.");
          send({type:"first_frame", connected:true});
          tools.ready(media, audio, petSearch);
        }
        result.observedMs = Math.round(now-firstAt);
        result.stage = "receiving frames";
        tools.frame(item.frameWidth || video.videoWidth, item.frameHeight || video.videoHeight);
        el("camera-stats").textContent = result.frames + " frames decoded · " + Math.floor(result.observedMs/1000) + " s observed";
      }
    } catch { /* The peer can close during getStats. */ } finally { readingStats = false; }
  }, 1000);
  ws.onopen = () => { send({pin: credential, quality:startingQuality}); credential = ""; };
  let delivery = Promise.resolve();
  async function receive(data) {
    if (connection !== ws) return;
    if (data.error) { failed = true; result.stage = "failed"; cameraFeedback("error", data.error); return; }
    if ("stopped" in data) { result.stopped = data.stopped; return; }
    if (data.ack) { tools.ack(data); return; }
    if (stopping || failed) return;
    if (data.progress) {
      cameraFeedback(data.phase || el("camera-viewer").dataset.phase, data.progress);
      return;
    }
    if (data.iceServer) {
      petSearch = data.petSearch === true;
      cameraFeedback("connecting", "Unlock accepted. Preparing live audio and video…");
      pc = new RTCPeerConnection({iceServers:[data.iceServer]});
      video.srcObject = media;
      pc.ontrack = event => { media.addTrack(event.track); video.play().catch(() => {}); };
      pc.onconnectionstatechange = () => {
        if (pc.connectionState === "failed") fail("The media connection failed. Check the browser and vacuum networks and try again.");
      };
      pc.onicecandidate = event => {
        if (!event.candidate) return;
        const c = event.candidate.toJSON();
        if (offerSent) send({candidate:c}); else candidates.push(c);
      };
      const offer = await cameraOffer(pc);
      audio = offer.audio;
      send({sdp:offer.sdp});
      offerSent = true;
      for (const c of candidates.splice(0)) send({candidate:c});
    } else if (data.answer) {
      await pc.setRemoteDescription(data.answer); answerReady = true;
      deadline = performance.now() + 35000;
      cameraFeedback("connecting", "Vacuum answered. Waiting for the first video frame…");
      for (const c of remoteCandidates.splice(0)) await pc.addIceCandidate(c);
      send({type:"heartbeat", connected:pc.connectionState === "connected"});
    } else if (data.candidate) {
      if (answerReady) await pc.addIceCandidate(data.candidate);
      else remoteCandidates.push(data.candidate);
    }
  }
  ws.onmessage = event => { delivery = delivery.then(() => receive(JSON.parse(event.data))).catch(error =>
    fail(/browser|H\.264/i.test(error.message) ? error.message : "Browser could not negotiate the video connection.")); };
  ws.onerror = () => fail("Camera signaling connection failed.");
  let stopTimer;
  el("stop").onclick = () => {
    if (stopping) return;
    tools.muteLocalMicrophone();
    stopping = true; el("stop").disabled = true; cameraFeedback("stopping", "Stopping the preview…");
    if (ws.readyState === WebSocket.OPEN) { send({type:"stop"}); stopTimer = setTimeout(() => ws.close(), 10000); }
    else ws.close();
  };
  ws.onclose = () => {
    credential = "";
    clearTimeout(stopTimer); clearInterval(timer); tools.close(); pc?.close(); video.srcObject = null; video.hidden = true;
    if (!failed) cameraFeedback(result.stopped || stopping ? "locked" : "error",
      result.stopped ? "Robot confirmed preview stopped." : "Connection closed. Preview stop unconfirmed.");
    if (!result.frames && !failed) result.stage = "closed without frames";
    saveCameraTest(result);
    connection = null; controls();
    if (failed && !el("camera-auth").disabled) {
      const field = el("pin").disabled ? el("pattern-box").querySelector("button") : el("pin");
      if (document.activeElement === document.body || el("preview-form").contains(document.activeElement)) {
        field.focus({preventScroll:true});
      }
    }
  };
}
el("preview-form").onsubmit = startCamera;
window.addEventListener("pagehide", () => { unlock.reset(); if (connection) { saveCameraTest(cameraResult); connection.close(); } });
document.addEventListener("visibilitychange", () => { if (document.hidden) unlock.reset(); });
if (["#inbox", "#device-schedules", "#report", "#rooms", "#routines", "#map"].includes(location.hash)) {
  location.replace("/device-tools" + location.hash);
} else {
  initDevicePage(refresh, controls, unlock.reset);
  window.addEventListener("focus", refreshVolume);
}
