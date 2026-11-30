// A dog's woof, made of two short barks (no sound file). Browsers only allow sound after a tap,
// so the page calls woofReady() from one.
let ears = null;
function woofReady() {
  try { ears ??= new (window.AudioContext || window.webkitAudioContext)(); if (ears.state === "suspended") ears.resume(); } catch { ears = null; }
}
function bark(at, pitch, loud) {
  const out = ears.createGain(), throat = ears.createBiquadFilter(), voice = ears.createOscillator();
  voice.type = "sawtooth";
  voice.frequency.setValueAtTime(pitch * 1.1, at);
  voice.frequency.linearRampToValueAtTime(pitch * 1.7, at + 0.04);  // up...
  voice.frequency.exponentialRampToValueAtTime(pitch * 0.6, at + 0.2);  // ...and down
  throat.type = "bandpass"; throat.Q.value = 1.1;
  throat.frequency.setValueAtTime(500, at);
  throat.frequency.linearRampToValueAtTime(1300, at + 0.05);
  throat.frequency.exponentialRampToValueAtTime(350, at + 0.2);
  out.gain.setValueAtTime(0.0001, at);
  out.gain.exponentialRampToValueAtTime(loud, at + 0.02);
  out.gain.exponentialRampToValueAtTime(0.0001, at + 0.24);
  const n = Math.floor(ears.sampleRate * 0.08), buf = ears.createBuffer(1, n, ears.sampleRate), d = buf.getChannelData(0);
  for (let i = 0; i < n; i++) d[i] = (Math.random() * 2 - 1) * (1 - i / n) * 0.5;  // the breath at the start
  const breath = ears.createBufferSource(); breath.buffer = buf;
  voice.connect(throat); breath.connect(throat); throat.connect(out); out.connect(ears.destination);
  voice.start(at); voice.stop(at + 0.26); breath.start(at);
}
function woof() {
  if (!ears) return false;
  const now = ears.currentTime + 0.02;
  bark(now, 190, 0.9); bark(now + 0.3, 170, 0.8);
  return true;
}
