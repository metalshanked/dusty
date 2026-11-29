import { Model } from "vosk-browser";

const modelPath = "/static/voice/model.tar.gz";
const captureLimitMs = 8000;

function task<T>(signal: AbortSignal, timeout: number, message: string,
                 start: (resolve: (value: T) => void, reject: (error: Error) => void) => void): Promise<T> {
  return new Promise((resolve, reject) => {
    signal.throwIfAborted();
    const abort = () => fail(new DOMException("Recording cancelled", "AbortError"));
    const done = () => {
      clearTimeout(timer);
      signal.removeEventListener("abort", abort);
    };
    const fail = (error: Error) => { done(); reject(error); };
    const timer = setTimeout(() => fail(new Error(message)), timeout);
    signal.addEventListener("abort", abort, { once: true });
    try {
      start(value => { done(); resolve(value); }, fail);
    } catch (error) {
      done();
      reject(error);
    }
  });
}

async function capture(signal: AbortSignal, onRecording: (stop: () => void) => void): Promise<Blob> {
  const stream = await navigator.mediaDevices.getUserMedia({
    audio: { channelCount: 1, echoCancellation: true, noiseSuppression: true },
  });
  try {
    signal.throwIfAborted();
    const recorder = new MediaRecorder(stream);
    const stop = () => { if (recorder.state === "recording") recorder.stop(); };
    const parts: Blob[] = [];
    recorder.addEventListener("dataavailable", event => parts.push(event.data));
    const timer = setTimeout(stop, captureLimitMs);
    try {
      return await task<Blob>(signal, captureLimitMs + 3000, "The microphone did not finish recording.", (resolve, fail) => {
        recorder.addEventListener("stop", () => resolve(new Blob(parts, { type: recorder.mimeType })), { once: true });
        recorder.addEventListener("error", () => fail(new Error("The microphone could not record.")), { once: true });
        recorder.start();
        onRecording(stop);
      });
    } finally {
      clearTimeout(timer);
      stop();
    }
  } finally {
    stream.getTracks().forEach(track => track.stop());
  }
}

async function transcribe(model: Model, audio: AudioBuffer, signal: AbortSignal): Promise<string> {
  const recognizer = new model.KaldiRecognizer(audio.sampleRate);
  try {
    return await task<string>(signal, 15000, "Local speech recognition timed out.", (resolve, fail) => {
      const parts: string[] = [];
      let finalRequested = false;
      const finish = () => {
        if (finalRequested) return;
        finalRequested = true;
        recognizer.retrieveFinalResult();
      };
      recognizer.on("partialresult", finish);
      recognizer.on("result", message => {
        if (message.event !== "result") return;
        parts.push(message.result.text);
        if (finalRequested) resolve(parts.filter(Boolean).join(" ").trim());
        else finish();
      });
      recognizer.on("error", () => fail(new Error("Local speech recognition could not read the recording.")));
      recognizer.acceptWaveform(audio);
    });
  } finally {
    recognizer.remove();
  }
}

export async function recognizeCommand(
  signal: AbortSignal,
  onRecording: (stop: () => void) => void,
  onDecoding: () => void,
): Promise<string> {
  signal.throwIfAborted();
  const model = new Model(new URL(modelPath, location.origin).href, -2);
  try {
    await task<void>(signal, 25000, "The local English speech model did not load.", (resolve, fail) => {
      model.on("load", result => {
        if (result.event === "load" && result.result) resolve();
        else fail(new Error("The local English speech model is unavailable."));
      });
      model.on("error", () => fail(new Error("The local English speech model could not start.")));
    });
    const clip = await capture(signal, onRecording);
    onDecoding();
    const decoder = new OfflineAudioContext(1, 1, 16000);
    const audio = await decoder.decodeAudioData(await clip.arrayBuffer());
    return await transcribe(model, audio, signal);
  } finally {
    model.terminate();
  }
}
