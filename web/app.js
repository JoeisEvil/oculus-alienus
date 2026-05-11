// OCULUS ALIENUS — frontend client
// - Binds the local camera via getUserMedia, renders as ASCII on a canvas
//   with phosphor tint
// - Captures the latest frame as a JPEG (via a hidden offscreen canvas) on each
//   operator turn and uploads it alongside the text
// - Push-to-talk mic using MediaRecorder → /api/listen → populates the input
// - Streams probe prose over WebSocket with a typewriter effect

const $ = (sel) => document.querySelector(sel);

const crtRoot = document.querySelector(".crt");
const dialoguePane = document.querySelector(".dialogue-pane");
const noiseCanvas = document.getElementById("noise-field");
console.log("[app] boot", {
  crtRoot: !!crtRoot,
  dialoguePane: !!dialoguePane,
  noiseCanvas: !!noiseCanvas,
  NoiseField: typeof NoiseField,
});
const noiseField = noiseCanvas ? NoiseField.create(noiseCanvas) : null;
console.log("[app] noiseField =", !!noiseField);

// Noise intensity driver — ramps during thinking, with a drift bonus carried from
// the last probe transmission so the field runs "hotter" when the probe is on edge.
let thinkingStartedAt = null;
let driftCarry = 0;      // 0..1, applied on top of base intensity
let rampRafId = null;
let proseStreaming = false;

function beginThinking() {
  console.log("[app] beginThinking", { noiseField: !!noiseField, dialoguePane: !!dialoguePane });
  if (!noiseField) return;
  thinkingStartedAt = performance.now();
  proseStreaming = false;
  dialoguePane?.classList.add("thinking");
  noiseField.start();
  const ramp = () => {
    if (thinkingStartedAt === null) return;
    const elapsed = (performance.now() - thinkingStartedAt) / 1000;
    // base ramp: 0.55 → 0.95 over 45 seconds — visible from frame one
    let v = Math.min(0.95, 0.55 + elapsed / 50);
    v += driftCarry * 0.2;                 // drift edge runs hotter
    v = Math.max(0, Math.min(1.0, v));
    if (proseStreaming) v = 0.22;           // softens while the probe is speaking
    noiseField.setIntensity(v);
    rampRafId = requestAnimationFrame(ramp);
  };
  rampRafId = requestAnimationFrame(ramp);
}

function endThinking() {
  if (!noiseField) return;
  thinkingStartedAt = null;
  if (rampRafId) { cancelAnimationFrame(rampRafId); rampRafId = null; }
  noiseField.stop();
  dialoguePane?.classList.remove("thinking");
}

// ---- signal-drift detection ----
//
// Heuristic: score the accumulated probe prose for drift markers.
// Threshold of 2+ markers flips the CRT into .drifting for a few seconds.

function scoreDrift(text) {
  if (!text) return 0;
  let score = 0;
  // multiple ellipses (3+ dots clusters, 2+ occurrences)
  if ((text.match(/\.{3,}/g) || []).length >= 2) score++;
  // trailing hyphen/dash mid-word or at end of line
  if (/[a-z]-\s*$/im.test(text) || /—\s*$/m.test(text)) score++;
  // ALL CAPS word (≥4 chars) that isn't a subject ref or known noun
  const caps = text.match(/\b[A-Z]{4,}\b/g) || [];
  const suspicious = caps.filter(
    (w) => !/^SUBJECT|^PROBE|^OPERATOR|^DELTA|^CYCLE|^ERROR|^LOG|^JSON$/.test(w),
  );
  if (suspicious.length >= 1) score++;
  // repeated adjacent word
  if (/\b(\w{3,})\s+\1\b/i.test(text)) score++;
  // fake coordinates / readings (decimal/letter combo)
  if (/\b\d{1,3}\.\d{2,}\s*[NSEW]?\b/.test(text)) score++;
  // very short mid-paragraph fragments (<4 chars standalone line)
  const lines = text.split("\n").map((s) => s.trim()).filter(Boolean);
  if (lines.filter((l) => l.length > 0 && l.length <= 4).length >= 2) score++;
  // unfinished sentence (ends with comma, hyphen, no terminal punct and >40 chars)
  if (/[,\-—]\s*$/.test(text.trim()) || /^[^.!?]{60,}$/.test(text.trim())) score++;
  return score;
}

let driftFadeTimer = null;
function applyDriftEffect(active) {
  if (!crtRoot) return;
  if (active) {
    crtRoot.classList.add("drifting");
    if (driftFadeTimer) clearTimeout(driftFadeTimer);
    driftFadeTimer = setTimeout(() => crtRoot.classList.remove("drifting"), 6500);
  } else {
    crtRoot.classList.remove("drifting");
    if (driftFadeTimer) { clearTimeout(driftFadeTimer); driftFadeTimer = null; }
  }
}

const camPane = document.querySelector(".camera-pane");
const video = $("#cam-video");
const asciiCanvas = $("#cam-ascii");
const asciiCtx = asciiCanvas.getContext("2d");
const camToggle = $("#cam-toggle");
const camPlaceholder = $("#cam-placeholder");

const transmission = $("#transmission");
const form = $("#form");
const opInput = $("#op-input");
const submitBtn = $("#submit");
const micBtn = $("#mic");
const statusEl = $("#status");
const metaEl = $("#meta");

const playlistEl = $("#playlist");
const playlistPane = document.querySelector(".playlist-pane");
const plistCount = $("#plist-count");
const playlistEmpty = $("#playlist-empty");

// HUD tabs + operator identity HUD
const camStatusTab = $("#cam-status-tab");
const tacticTab = $("#tactic-tab");
const moodTab = $("#mood-tab");
const dossierTab = $("#dossier-tab");
const playlistTab = $("#playlist-tab");
const sessionTab = $("#session-tab");
const opName = $("#op-name");
const opSubject = $("#op-subject");
const opSightings = $("#op-sightings");
const opTactic = $("#op-tactic");
const giftModal = $("#gift-modal");
const giftClose = $("#gift-close");
const giftModalTitle = $("#gift-modal-title");
const giftModalMeta = $("#gift-modal-meta");
const giftModalArt = $("#gift-modal-art");
const giftModalRationale = $("#gift-modal-rationale");

// Disclosure modal (appears when a new PENDING gift arrives)
const disclosureModal = $("#disclosure-modal");
const disclosureTitle = $("#disclosure-title");
const disclosureMeta = $("#disclosure-meta");
const disclosureCoaxing = $("#disclosure-coaxing");
const disclosureRef = $("#disclosure-ref");
const disclosureAccept = $("#disclosure-accept");
const disclosureDecline = $("#disclosure-decline");

let ws = null;
let busy = false;
let currentProbeBody = null;

// ---- camera freeze/scan controls ----
function freezeCameraForScan() {
  // Pause the live ASCII render loop and apply the scanning visual.
  if (rafId) { cancelAnimationFrame(rafId); rafId = null; }
  if (camPane) camPane.classList.add("scanning");
}

function unfreezeCameraResume() {
  if (!camPane) return;
  camPane.classList.remove("scanning");
  // Hard-reset: always cancel any lingering rafId, then restart fresh if the
  // feed is still bound and producing frames. We defensively force-restart
  // even if rafId happened to not be null (race protection).
  if (rafId) {
    cancelAnimationFrame(rafId);
    rafId = null;
  }
  if (camPane.classList.contains("bound") && video && video.videoWidth > 0) {
    rafId = requestAnimationFrame(renderAscii);
  }
}

// ---- camera + ASCII ----
const ASCII_W = 80;
const ASCII_H = 40;
const GRADIENT = " .:;+*#%@";  // dim → bright
const offscreen = document.createElement("canvas");
offscreen.width = ASCII_W;
offscreen.height = ASCII_H;
const offCtx = offscreen.getContext("2d", { willReadFrequently: true });

// capture canvas used for uploads — we take a real frame from the video
const captureCanvas = document.createElement("canvas");
captureCanvas.width = 640;
captureCanvas.height = 480;
const captureCtx = captureCanvas.getContext("2d");

let rafId = null;

function renderAscii() {
  // Self-pause if the pane is in scanning mode — prevents the loop from
  // inadvertently overdrawing during a frozen/scan window. Keeps the loop
  // alive so resume is instant.
  if (camPane && camPane.classList.contains("scanning")) {
    rafId = requestAnimationFrame(renderAscii);
    return;
  }
  if (!video.videoWidth) {
    rafId = requestAnimationFrame(renderAscii);
    return;
  }
  // downscale video into offscreen
  offCtx.drawImage(video, 0, 0, ASCII_W, ASCII_H);
  const frame = offCtx.getImageData(0, 0, ASCII_W, ASCII_H).data;

  // draw to ascii canvas at display size
  const cw = asciiCanvas.clientWidth;
  const ch = asciiCanvas.clientHeight;
  if (asciiCanvas.width !== cw) asciiCanvas.width = cw;
  if (asciiCanvas.height !== ch) asciiCanvas.height = ch;

  asciiCtx.fillStyle = "#050805";
  asciiCtx.fillRect(0, 0, cw, ch);
  asciiCtx.fillStyle = "rgba(184, 255, 184, 0.95)";
  asciiCtx.font = `${Math.floor(ch / ASCII_H) * 1.1}px "Share Tech Mono", monospace`;
  asciiCtx.textBaseline = "top";

  const cellW = cw / ASCII_W;
  const cellH = ch / ASCII_H;
  for (let y = 0; y < ASCII_H; y++) {
    for (let x = 0; x < ASCII_W; x++) {
      const i = (y * ASCII_W + x) * 4;
      const lum = (frame[i] * 0.299 + frame[i + 1] * 0.587 + frame[i + 2] * 0.114) / 255;
      const gi = Math.min(GRADIENT.length - 1, Math.floor(lum * GRADIENT.length));
      const ch2 = GRADIENT[gi];
      asciiCtx.fillStyle = `rgba(184, 255, 184, ${0.35 + lum * 0.65})`;
      asciiCtx.fillText(ch2, x * cellW, y * cellH);
    }
  }
  rafId = requestAnimationFrame(renderAscii);
}

function updateCamStatusTab(bound) {
  if (!camStatusTab) return;
  if (bound) {
    camStatusTab.classList.remove("hud-tab--warn");
    camStatusTab.classList.add("hud-tab--live");
    camStatusTab.innerHTML = '<span class="dot"></span> LIVE';
  } else {
    camStatusTab.classList.remove("hud-tab--live");
    camStatusTab.classList.remove("hud-tab--warn");
    camStatusTab.innerHTML = '<span class="dot"></span> DARK';
  }
}

async function bindCamera() {
  try {
    const stream = await navigator.mediaDevices.getUserMedia({
      video: { width: 1280, height: 720 },
      audio: false,
    });
    video.srcObject = stream;
    await video.play();
    camPane.classList.add("bound");
    camToggle.textContent = "UNBIND";
    if (!rafId) rafId = requestAnimationFrame(renderAscii);
    metaEl.textContent = "visual feed bound";
    updateCamStatusTab(true);
  } catch (e) {
    appendError(`camera bind failed: ${e.message}`);
    updateCamStatusTab(false);
  }
}

function unbindCamera() {
  if (video.srcObject) {
    video.srcObject.getTracks().forEach((t) => t.stop());
    video.srcObject = null;
  }
  if (rafId) { cancelAnimationFrame(rafId); rafId = null; }
  camPane.classList.remove("bound");
  camToggle.textContent = "BIND FEED";
  metaEl.textContent = "visual feed unbound";
  updateCamStatusTab(false);
}

function captureFrameB64() {
  if (!video.videoWidth) return null;
  captureCanvas.width = video.videoWidth;
  captureCanvas.height = video.videoHeight;
  captureCtx.drawImage(video, 0, 0);
  // dataURL → strip prefix
  return captureCanvas.toDataURL("image/jpeg", 0.8).split(",", 2)[1];
}

// Produce an ASCII-text snapshot of the current video frame at a given grid
// size. Uses the same luminance → palette mapping as the live renderer.
function captureFrameAscii(cols = 100, rows = 44) {
  if (!video.videoWidth) return null;
  const off = document.createElement("canvas");
  off.width = cols;
  off.height = rows;
  const oc = off.getContext("2d", { willReadFrequently: true });
  oc.drawImage(video, 0, 0, cols, rows);
  const frame = oc.getImageData(0, 0, cols, rows).data;
  const lines = [];
  for (let y = 0; y < rows; y++) {
    let line = "";
    for (let x = 0; x < cols; x++) {
      const i = (y * cols + x) * 4;
      const lum = (frame[i] * 0.299 + frame[i + 1] * 0.587 + frame[i + 2] * 0.114) / 255;
      const gi = Math.min(GRADIENT.length - 1, Math.floor(lum * GRADIENT.length));
      line += GRADIENT[gi];
    }
    lines.push(line);
  }
  return lines.join("\n");
}

camToggle.addEventListener("click", () => {
  if (camPane.classList.contains("bound")) unbindCamera();
  else bindCamera();
});

// ---- mic / push-to-talk ----
let mediaRecorder = null;
let micStream = null;
let recording = false;
let audioChunks = [];

async function startRecording() {
  if (recording) return;
  try {
    micStream = await navigator.mediaDevices.getUserMedia({ audio: true });
    mediaRecorder = new MediaRecorder(micStream, { mimeType: "audio/webm" });
    audioChunks = [];
    mediaRecorder.ondataavailable = (e) => { if (e.data.size > 0) audioChunks.push(e.data); };
    mediaRecorder.onstop = async () => {
      const blob = new Blob(audioChunks, { type: "audio/webm" });
      micStream.getTracks().forEach((t) => t.stop());
      micStream = null;
      setStatus("UPLINK · TRANSCRIBING", "live");
      try {
        const form = new FormData();
        form.append("audio", blob, "speech.webm");
        const r = await fetch("/api/listen", { method: "POST", body: form });
        if (!r.ok) throw new Error(`transcribe failed: HTTP ${r.status}`);
        const { transcript } = await r.json();
        opInput.value = transcript || "";
        opInput.focus();
      } catch (err) {
        appendError(`transcribe error: ${err.message}`);
      } finally {
        setStatus("UPLINK · IDLE");
      }
    };
    mediaRecorder.start();
    recording = true;
    micBtn.classList.add("recording");
    micBtn.textContent = "● REC";
    setStatus("UPLINK · RECORDING", "live");
  } catch (e) {
    appendError(`mic bind failed: ${e.message}`);
  }
}

function stopRecording() {
  if (!recording) return;
  recording = false;
  micBtn.classList.remove("recording");
  micBtn.textContent = "⏵ HOLD";
  if (mediaRecorder && mediaRecorder.state === "recording") mediaRecorder.stop();
}

// push-to-talk: mousedown/up + touch
micBtn.addEventListener("mousedown", (e) => { e.preventDefault(); startRecording(); });
micBtn.addEventListener("mouseup", (e) => { e.preventDefault(); stopRecording(); });
micBtn.addEventListener("mouseleave", stopRecording);
micBtn.addEventListener("touchstart", (e) => { e.preventDefault(); startRecording(); });
micBtn.addEventListener("touchend", (e) => { e.preventDefault(); stopRecording(); });

// ---- playlist ----
const knownGiftIds = new Set();

function gradeTypeLabel(g) {
  return (g.type || "gift").toUpperCase();
}

let playingGiftId = null;

function refreshPlayingIndicator() {
  playlistEl.querySelectorAll(".gift-card").forEach((c) => {
    if (c.dataset.giftId === playingGiftId) c.classList.add("playing");
    else c.classList.remove("playing");
  });
}

function renderGiftCard(g, { animate = false } = {}) {
  const card = document.createElement("div");
  card.className = "gift-card" + (animate ? " new" : "");
  card.dataset.giftId = g.id;
  const typeClass = g.type === "tone" ? "is-tone" : "";
  card.innerHTML = `
    <div class="gift-type ${typeClass}">${gradeTypeLabel(g)} · ${g.style || ""}</div>
    <div class="gift-title"></div>
    <div class="gift-subject"></div>
  `;
  card.querySelector(".gift-title").textContent = g.title || "(untitled)";
  const subj = g.subject_name ? `${g.subject_id} · ${g.subject_name}` : g.subject_id;
  card.querySelector(".gift-subject").textContent = subj || "";
  card.addEventListener("click", () => openGiftModal(g));
  return card;
}

function prependGift(g, { animate } = { animate: true }) {
  if (knownGiftIds.has(g.id)) return;
  knownGiftIds.add(g.id);
  const card = renderGiftCard(g, { animate });
  playlistEl.prepend(card);
  plistCount.textContent = knownGiftIds.size;
  if (playlistTab) playlistTab.innerHTML = `<span class="dot"></span> ${knownGiftIds.size} GIFTS`;
  playlistPane.classList.add("has-gifts");
  if (animate) setTimeout(() => card.classList.remove("new"), 1400);
}

function openGiftModal(g) {
  giftModalTitle.textContent = g.title || "(untitled)";
  const when = g.created_at ? new Date(g.created_at).toLocaleString() : "";
  const subj = g.subject_name ? `${g.subject_id} · ${g.subject_name}` : g.subject_id || "";
  giftModalMeta.textContent = [g.type?.toUpperCase() || "", g.style || "", subj, when].filter(Boolean).join(" · ");

  // Remove any previous tone controls we injected
  const prevControls = document.getElementById("tone-controls-inj");
  if (prevControls) prevControls.remove();

  if (g.type === "ascii") {
    giftModalArt.style.display = "";
    giftModalArt.textContent = g.art || "";
  } else if (g.type === "tone" && g.spec) {
    giftModalArt.style.display = "none";
    giftModalArt.textContent = "";
    const wrap = document.createElement("div");
    wrap.id = "tone-controls-inj";

    const spec = g.spec;
    const chords = (spec.chord_progression || []).map((c) => c.name).join(" → ");
    wrap.innerHTML = `
      <div class="tone-controls">
        <button class="tone-play-btn" id="tone-play-${g.id}">▶ PLAY</button>
        <span>${spec.mood?.toUpperCase() || ""} · ${spec.key || ""} · ${spec.bpm || ""} BPM</span>
      </div>
      <div class="tone-spec-mini">
        <span>PAD: ${spec.pad?.oscillator || "?"}</span>
        <span>ARP: ${spec.arp?.oscillator || "?"}</span>
        <span>REV: ${spec.effects?.reverb_decay ?? "?"}s</span>
        <span>DLY: ${spec.effects?.delay_time || "?"}</span>
      </div>
      <div class="tone-spec-mini" style="margin-top: 8px;">
        <span style="flex: 1; border: none; padding-left: 0; font-size: 13px; color: var(--phosphor);">
          ${chords}
        </span>
      </div>
    `;
    giftModalArt.parentNode.insertBefore(wrap, giftModalArt.nextSibling);

    const btn = wrap.querySelector(".tone-play-btn");
    const playing = playingGiftId === g.id;
    btn.classList.toggle("playing", playing);
    btn.textContent = playing ? "■ STOP" : "▶ PLAY";
    btn.addEventListener("click", async () => {
      if (playingGiftId === g.id) {
        OculusTone.stop();
        playingGiftId = null;
        btn.classList.remove("playing");
        btn.textContent = "▶ PLAY";
        setMoodWash(null);
      } else {
        try {
          await OculusTone.play(spec);
          playingGiftId = g.id;
          btn.classList.add("playing");
          btn.textContent = "■ STOP";
          setMoodWash(spec.mood);
        } catch (e) {
          appendError(`tone playback failed: ${e.message}`);
          return;
        }
      }
      refreshPlayingIndicator();
    });
  }

  giftModalRationale.textContent = g.rationale || "";
  giftModal.setAttribute("aria-hidden", "false");
}

function closeGiftModal() {
  giftModal.setAttribute("aria-hidden", "true");
}

giftClose.addEventListener("click", closeGiftModal);
giftModal.addEventListener("click", (e) => { if (e.target === giftModal) closeGiftModal(); });
document.addEventListener("keydown", (e) => {
  if (e.key === "Escape") { closeGiftModal(); }
});

// ---- disclosure modal: pending-gift gate ----
let pendingGift = null;

function openDisclosure(gift) {
  pendingGift = gift;
  const refShort = (gift.id || "").split("-").slice(-1)[0]?.toUpperCase() || "—";
  disclosureRef.textContent = `REF ${refShort}`;
  disclosureTitle.textContent = gift.title || "(untitled transmission)";
  const subj = gift.subject_name ? `${gift.subject_id} · ${gift.subject_name}` : gift.subject_id || "";
  disclosureMeta.textContent = [gift.type?.toUpperCase() || "", gift.style || "", subj].filter(Boolean).join(" · ");
  disclosureCoaxing.textContent = gift.coaxing || gift.rationale || "The transmission is prepared. Acceptance is the only confirmation I accept.";
  disclosureAccept.disabled = false;
  disclosureDecline.disabled = false;
  disclosureModal.setAttribute("aria-hidden", "false");
}

function closeDisclosure() {
  disclosureModal.setAttribute("aria-hidden", "true");
  pendingGift = null;
}

async function handleAccept() {
  if (!pendingGift) return;
  disclosureAccept.disabled = true;
  disclosureDecline.disabled = true;
  try {
    const r = await fetch(`/api/gifts/${encodeURIComponent(pendingGift.id)}/accept`, { method: "POST" });
    if (!r.ok) throw new Error(`accept failed: HTTP ${r.status}`);
    const updated = await r.json();
    const toOpen = { ...pendingGift, ...updated };
    closeDisclosure();
    // add to playlist with arrival animation
    prependGift(toOpen, { animate: true });
    // auto-open the detail modal so the operator gets the payoff immediately
    setTimeout(() => openGiftModal(toOpen), 260);
  } catch (e) {
    appendError(`accept error: ${e.message}`);
    closeDisclosure();
  }
}

async function handleDecline() {
  if (!pendingGift) return;
  disclosureAccept.disabled = true;
  disclosureDecline.disabled = true;
  try {
    await fetch(`/api/gifts/${encodeURIComponent(pendingGift.id)}/decline`, { method: "POST" });
  } catch (e) { /* swallow */ }
  closeDisclosure();
}

disclosureAccept.addEventListener("click", handleAccept);
disclosureDecline.addEventListener("click", handleDecline);
disclosureModal.addEventListener("click", (e) => {
  // clicking the backdrop does NOT close — operator must make a choice
  // (intentional: the whole point of the modal is that refusing is also an act)
});

async function loadPlaylist() {
  try {
    const r = await fetch("/api/playlist");
    if (!r.ok) return;
    const d = await r.json();
    const gifts = d.gifts || [];
    // newest first
    gifts.slice().reverse().forEach((g) => prependGift(g, { animate: false }));
  } catch (e) { /* ignore */ }
}

// ---- captured moments ----
const momentsGrid = document.getElementById("moments-grid");
const momentsCount = document.getElementById("moments-count");
const momentModal = document.getElementById("moment-modal");
const momentModalClose = document.getElementById("moment-close");
const momentModalImg = document.getElementById("moment-modal-img");
const momentModalAscii = document.getElementById("moment-modal-ascii");
const momentModalMeta = document.getElementById("moment-modal-meta");
const momentModalInput = document.getElementById("moment-modal-input");
const momentModalProse = document.getElementById("moment-modal-prose");

const knownMomentIds = new Set();

function openMomentModal(m) {
  // Render ASCII if we have it, fall back to JPEG for legacy/missing entries
  if (m.ascii) {
    momentModalImg.style.display = "none";
    momentModalAscii.style.display = "block";
    momentModalAscii.textContent = m.ascii;
  } else {
    momentModalImg.style.display = "block";
    momentModalAscii.style.display = "none";
    momentModalImg.src = m.image_url;
  }
  const when = m.created_at ? new Date(m.created_at).toLocaleString() : "";
  const phase = (m.phase || "").toUpperCase();
  const tactic = (m.tactic || "").toUpperCase().replace(/_/g, " ");
  momentModalMeta.textContent = [phase, tactic, when].filter(Boolean).join(" · ");
  momentModalInput.textContent = m.operator_input ? `OPERATOR: "${m.operator_input}"` : "";
  momentModalProse.textContent = m.prose || "(no transmission recorded)";
  momentModal.setAttribute("aria-hidden", "false");
}
function closeMomentModal() { momentModal.setAttribute("aria-hidden", "true"); }
momentModalClose?.addEventListener("click", closeMomentModal);
momentModal?.addEventListener("click", (e) => { if (e.target === momentModal) closeMomentModal(); });

function prependMoment(m, { animate = false } = {}) {
  if (!momentsGrid) return;
  if (knownMomentIds.has(m.id)) return;
  knownMomentIds.add(m.id);
  const thumb = document.createElement("div");
  thumb.className = "moment-thumb" + (animate ? " new" : "");
  thumb.dataset.momentId = m.id;
  const refShort = (m.id || "").slice(-6).toUpperCase();
  if (m.ascii) {
    const pre = document.createElement("pre");
    pre.className = "moment-thumb-ascii";
    pre.textContent = m.ascii;
    thumb.appendChild(pre);
  } else {
    const img = document.createElement("img");
    img.src = m.image_url;
    img.alt = "captured moment";
    thumb.appendChild(img);
  }
  const tag = document.createElement("div");
  tag.className = "moment-tag";
  tag.textContent = refShort;
  thumb.appendChild(tag);
  thumb.addEventListener("click", () => openMomentModal(m));
  momentsGrid.prepend(thumb);
  if (momentsCount) momentsCount.textContent = knownMomentIds.size;
  if (animate) setTimeout(() => thumb.classList.remove("new"), 1100);
}

async function loadMoments() {
  try {
    const r = await fetch("/api/moments");
    if (!r.ok) return;
    const d = await r.json();
    const list = d.moments || [];
    list.slice().reverse().forEach((m) => prependMoment(m, { animate: false }));
  } catch (e) { /* ignore */ }
}

// ---- phase reveal: element visibility gated by current phase ----
function applyPhase(phaseIndex) {
  if (phaseIndex == null) return;
  if (crtRoot) crtRoot.setAttribute("data-phase-index", String(phaseIndex));
  document.querySelectorAll("[data-phase-min]").forEach((el) => {
    const need = parseInt(el.getAttribute("data-phase-min") || "0", 10);
    if (phaseIndex >= need) el.classList.add("phase-revealed");
    else el.classList.remove("phase-revealed");
  });
  // also update the phase chip in the hud
  const phaseTab = document.getElementById("phase-tab");
  if (phaseTab) {
    const labels = ["AWAKENING", "DISCOVERY", "NAMING", "IDENTIFICATION", "CATALOGUING", "COMPLICITY"];
    phaseTab.classList.remove("hud-tab--amber", "hud-tab--cyan", "hud-tab--live", "hud-tab--warn");
    if (phaseIndex >= 5) phaseTab.classList.add("hud-tab--amber");
    else if (phaseIndex >= 4) phaseTab.classList.add("hud-tab--live");
    else if (phaseIndex >= 2) phaseTab.classList.add("hud-tab--cyan");
    phaseTab.innerHTML = `<span class="dot"></span> ${labels[phaseIndex] || ""}`;
  }
}

// ---- operator HUD (dossier-derived identity + rapport telemetry) ----
async function refreshOperatorHud() {
  try {
    const r = await fetch("/api/dossier");
    if (!r.ok) return;
    const d = await r.json();
    applyPhase(d.phase_index ?? 0);
    if (opName) opName.textContent = d.operator?.name?.toUpperCase() || "UNKNOWN";
    if (opSubject) opSubject.textContent = d.operator?.id || "—";
    if (opSightings) opSightings.textContent = d.operator ? `x${d.operator.occurrences}` : "—";
    if (opTactic) opTactic.textContent = (d.last_tactic || "—").toUpperCase().replace(/_/g, " ");
    if (dossierTab) dossierTab.innerHTML = `<span class="dot"></span> ${d.total_subjects} SUBJECTS`;
    if (tacticTab && d.last_tactic) {
      tacticTab.classList.remove("hud-tab--amber", "hud-tab--warn", "hud-tab--cyan", "hud-tab--live");
      const t = d.last_tactic;
      if (t === "drift")            tacticTab.classList.add("hud-tab--warn");
      else if (t === "gift_ascii" || t === "gift_tone") tacticTab.classList.add("hud-tab--amber");
      else if (t === "callback")    tacticTab.classList.add("hud-tab--cyan");
      else                          tacticTab.classList.add("hud-tab--live");
      tacticTab.innerHTML = `<span class="dot"></span> ${t.toUpperCase().replace(/_/g, " ")}`;
    }
  } catch (e) { /* ignore */ }
}

// ---- mood color wash ----
const MOOD_RGB = {
  patient:   [110, 180, 255],   // cool blue
  reverent:  [180, 150, 255],   // violet
  unsettled: [255, 120, 80],    // red-amber
  curious:   [120, 230, 200],   // cyan-green
  mourning:  [255, 180, 100],   // warm amber
};

function setMoodWash(mood) {
  const root = document.querySelector(".crt");
  if (!root) return;
  if (!mood || !MOOD_RGB[mood]) {
    root.classList.remove("mood-active");
    root.style.setProperty("--mood-intensity", "0");
    if (moodTab) {
      moodTab.classList.remove("hud-tab--amber", "hud-tab--cyan", "hud-tab--live");
      moodTab.innerHTML = '<span class="dot"></span> SILENT';
    }
    return;
  }
  const [r, g, b] = MOOD_RGB[mood];
  root.style.setProperty("--mood-r", r);
  root.style.setProperty("--mood-g", g);
  root.style.setProperty("--mood-b", b);
  root.style.setProperty("--mood-intensity", "1");
  root.classList.add("mood-active");
  if (moodTab) {
    moodTab.classList.remove("hud-tab--amber", "hud-tab--cyan", "hud-tab--live");
    moodTab.classList.add("hud-tab--amber");
    moodTab.innerHTML = `<span class="dot"></span> ${mood.toUpperCase()}`;
  }
}

// ---- transmission rendering ----
function setStatus(text, cls = "") {
  statusEl.textContent = text;
  statusEl.className = "status " + cls;
}

function appendOperator(text) {
  const turn = document.createElement("div");
  turn.className = "turn";
  turn.innerHTML = `<div class="who">OPERATOR</div><div class="body"></div>`;
  turn.querySelector(".body").textContent = text;
  transmission.appendChild(turn);
  transmission.scrollTop = transmission.scrollHeight;
}

function startProbeReply() {
  const turn = document.createElement("div");
  turn.className = "turn";
  turn.innerHTML = `<div class="who probe">PROBE Δ-7</div><div class="body streaming"></div>`;
  transmission.appendChild(turn);
  transmission.scrollTop = transmission.scrollHeight;
  currentProbeBody = turn.querySelector(".body");
}

function appendProbeToken(text) {
  if (!currentProbeBody) startProbeReply();
  currentProbeBody.textContent += text;
  transmission.scrollTop = transmission.scrollHeight;
}

function endProbeReply() {
  if (currentProbeBody) {
    // check drift score on the final accumulated text and maybe glitch the CRT
    const text = currentProbeBody.textContent || "";
    const score = scoreDrift(text);
    if (score >= 2) {
      applyDriftEffect(true);
      driftCarry = Math.min(1, driftCarry + 0.5); // carries into next thinking cycle
    } else {
      driftCarry = Math.max(0, driftCarry - 0.2); // decay
    }
    currentProbeBody.classList.remove("streaming");
  }
  currentProbeBody = null;
}

function appendError(text) {
  const turn = document.createElement("div");
  turn.className = "turn";
  turn.innerHTML = `<div class="who" style="color: var(--warn);">CARRIER LOST</div><div class="body" style="color: var(--warn);"></div>`;
  turn.querySelector(".body").textContent = text;
  transmission.appendChild(turn);
  transmission.scrollTop = transmission.scrollHeight;
}

function setBusy(b) {
  busy = b;
  submitBtn.disabled = b;
  opInput.disabled = b;
  micBtn.disabled = b;
  if (b) setStatus("UPLINK · ACTIVE", "live");
  else setStatus("UPLINK · IDLE");
}

// ---- WebSocket ----
function connectWS() {
  const proto = location.protocol === "https:" ? "wss:" : "ws:";
  ws = new WebSocket(`${proto}//${location.host}/ws/session`);

  ws.onopen = () => {
    setStatus("UPLINK · IDLE");
    metaEl.textContent = "session bound";
  };

  ws.onmessage = (ev) => {
    const msg = JSON.parse(ev.data);
    switch (msg.type) {
      case "tick_start":
        beginThinking();
        break;
      case "observation": {
        const subj = (msg.data?.subjects || []).length;
        const novelty = msg.data?.novelty_score?.toFixed?.(2) ?? "?";
        metaEl.textContent = `obs · subjects=${subj} · novelty=${novelty} · lat=${msg.data?.latency_ms ?? "?"}ms`;
        break;
      }
      case "dossier": {
        const matched = msg.data?.matched?.length ?? 0;
        const isNew = msg.data?.new?.length ?? 0;
        metaEl.textContent += ` · matched=${matched} new=${isNew}`;
        break;
      }
      case "gift": {
        // legacy / auto-accepted gift path
        if (msg.data) prependGift(msg.data, { animate: true });
        break;
      }
      case "gift_pending": {
        // new pending gift — fire the disclosure modal
        if (msg.data) openDisclosure(msg.data);
        break;
      }
      case "moment": {
        // captured frame paired with the probe's response — archive it
        if (msg.data) prependMoment(msg.data, { animate: true });
        break;
      }
      case "prose_token":
        if (!proseStreaming) {
          proseStreaming = true;      // noise field stills while prose streams
          startProbeReply();          // only start the visible reply block once
        }
        appendProbeToken(msg.text);
        break;
      case "tick_end":
        // Camera state restoration first so a throw in any later handler
        // can't leave the camera frozen.
        unfreezeCameraResume();
        endProbeReply();
        endThinking();
        setBusy(false);
        opInput.focus();
        refreshOperatorHud();
        break;
      case "error":
        unfreezeCameraResume();
        endProbeReply();
        endThinking();
        appendError(msg.message);
        setBusy(false);
        opInput.focus();
        break;
    }
  };

  ws.onclose = () => {
    setStatus("UPLINK · DOWN", "error");
    metaEl.textContent = "reconnecting in 2s…";
    setTimeout(connectWS, 2000);
  };

  ws.onerror = () => {
    setStatus("UPLINK · ERROR", "error");
  };
}

form.addEventListener("submit", (e) => {
  e.preventDefault();
  if (busy || ws?.readyState !== WebSocket.OPEN) return;
  const text = opInput.value.trim();
  if (text) appendOperator(text);
  setBusy(true);
  const frame_b64 = captureFrameB64();
  const frame_ascii = frame_b64 ? captureFrameAscii(100, 44) : null;
  // If a frame was captured, freeze the camera display + run the scan effect
  // until tick_end clears it.
  if (frame_b64) freezeCameraForScan();
  ws.send(JSON.stringify({
    type: "turn",
    operator_input: text,
    do_observe: !!frame_b64,
    frame_b64: frame_b64 || null,
    frame_ascii: frame_ascii || null,
  }));
  opInput.value = "";
});

document.addEventListener("keydown", (e) => {
  if (e.key === "Escape") {
    if (momentModal?.getAttribute("aria-hidden") === "false") closeMomentModal();
    if (reportModal?.getAttribute("aria-hidden") === "false") closeReportModal();
  }
});

// ---- FIELD REPORT — end-of-session archival modal ----
const reportBtn = document.getElementById("field-report-btn");
const reportModal = document.getElementById("report-modal");
const reportClose = document.getElementById("report-close");
const reportBody = document.getElementById("report-body");
const reportRef = document.getElementById("report-ref");
const reportDownload = document.getElementById("report-download");
let _lastReportMd = "";

function _renderReportMarkdown(md) {
  // Tiny markdown → HTML converter scoped to the field report's expected shapes.
  const esc = (s) => s.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");
  const lines = md.split("\n");
  const out = [];
  let i = 0;
  let inUl = false;
  let inTable = false;
  const closeUl = () => { if (inUl) { out.push("</ul>"); inUl = false; } };
  const closeTable = () => { if (inTable) { out.push("</table>"); inTable = false; } };
  const inline = (s) => esc(s)
    .replace(/`([^`]+)`/g, "<code>$1</code>")
    .replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>")
    .replace(/\*([^*]+)\*/g, "<em>$1</em>");
  while (i < lines.length) {
    const line = lines[i];
    if (/^---\s*$/.test(line)) { closeUl(); closeTable(); out.push("<hr/>"); i++; continue; }
    if (/^# /.test(line)) { closeUl(); closeTable(); out.push(`<h1>${inline(line.slice(2))}</h1>`); i++; continue; }
    if (/^## /.test(line)) { closeUl(); closeTable(); out.push(`<h2>${inline(line.slice(3))}</h2>`); i++; continue; }
    if (/^### /.test(line)) { closeUl(); closeTable(); out.push(`<h3>${inline(line.slice(4))}</h3>`); i++; continue; }
    if (/^> /.test(line)) {
      closeUl(); closeTable();
      const buf = [];
      while (i < lines.length && /^>\s?/.test(lines[i])) { buf.push(lines[i].replace(/^>\s?/, "")); i++; }
      out.push(`<blockquote>${inline(buf.join(" ").trim())}</blockquote>`);
      continue;
    }
    if (/^- /.test(line)) {
      closeTable();
      if (!inUl) { out.push("<ul>"); inUl = true; }
      out.push(`<li>${inline(line.slice(2))}</li>`);
      i++; continue;
    }
    if (/^\|/.test(line)) {
      closeUl();
      if (!inTable) { out.push("<table>"); inTable = true; }
      const cells = line.split("|").slice(1, -1).map(c => c.trim());
      // header divider row?
      if (cells.every(c => /^:?-+:?$/.test(c))) { i++; continue; }
      const tag = (out[out.length - 1] || "").includes("<table>") ? "th" : "td";
      out.push("<tr>" + cells.map(c => `<${tag}>${inline(c)}</${tag}>`).join("") + "</tr>");
      i++; continue;
    }
    if (line.trim() === "") { closeUl(); closeTable(); i++; continue; }
    closeUl(); closeTable();
    out.push(`<p>${inline(line)}</p>`);
    i++;
  }
  closeUl(); closeTable();
  return out.join("\n");
}

async function openReportModal() {
  reportModal.setAttribute("aria-hidden", "false");
  reportBody.innerHTML = '<div class="report-empty">composing the record…</div>';
  try {
    const res = await fetch("/api/field-report");
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    const data = await res.json();
    _lastReportMd = data.markdown || "";
    reportBody.innerHTML = _renderReportMarkdown(_lastReportMd);
    const ref = (data.payload?.generated_at || "").replace(/[-:T]/g, "").slice(0, 14);
    if (reportRef) reportRef.textContent = `REF · ${ref || "—"}`;
  } catch (err) {
    reportBody.innerHTML = `<div class="report-empty">transmission failed — ${String(err)}</div>`;
  }
}

function closeReportModal() {
  reportModal.setAttribute("aria-hidden", "true");
}

reportBtn?.addEventListener("click", openReportModal);
reportClose?.addEventListener("click", closeReportModal);
reportModal?.addEventListener("click", (e) => { if (e.target === reportModal) closeReportModal(); });
reportDownload?.addEventListener("click", () => {
  if (!_lastReportMd) return;
  const blob = new Blob([_lastReportMd], { type: "text/markdown" });
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = `oculus-alienus-field-report-${Date.now()}.md`;
  document.body.appendChild(a);
  a.click();
  a.remove();
  URL.revokeObjectURL(url);
});

// ---- custom cursor: probe reticle that contracts on hover ----
(function initCustomCursor() {
  const cursorEl = document.getElementById("custom-cursor");
  if (!cursorEl) return;
  const HOTSPOT = 12; // svg is 24px; hotspot at 12 → offset by (size/2 - HOTSPOT) in px
  const HALF = 14; // cursor element is 28px wide, center is 14px

  window.addEventListener("pointermove", (e) => {
    // Position so the Δ apex (center of svg) sits on the pointer location
    cursorEl.style.transform = `translate3d(${e.clientX - HALF}px, ${e.clientY - HALF}px, 0)`;
    if (!cursorEl.classList.contains("visible")) cursorEl.classList.add("visible");
  }, { passive: true });

  window.addEventListener("mouseleave", () => cursorEl.classList.remove("visible"));
  window.addEventListener("blur",       () => cursorEl.classList.remove("visible"));

  const HOVER_SELECTOR = [
    "button",
    ".gift-card",
    ".moment-thumb",
    ".tone-play-btn",
    ".disclosure-btn",
    "input",
    "textarea",
    "a",
    "[role='button']",
    "[data-hoverable]",
  ].join(", ");

  document.addEventListener("pointerover", (e) => {
    if (e.target.closest(HOVER_SELECTOR)) cursorEl.classList.add("hover");
  }, { passive: true });
  document.addEventListener("pointerout", (e) => {
    if (e.target.closest(HOVER_SELECTOR)) cursorEl.classList.remove("hover");
  }, { passive: true });

  window.addEventListener("pointerdown", () => {
    cursorEl.classList.add("press");
    // Re-trigger the spin animation by removing+re-adding in a frame
    cursorEl.classList.remove("click-spin");
    // force reflow to restart animation if clicked in quick succession
    void cursorEl.offsetWidth;
    cursorEl.classList.add("click-spin");
  });
  window.addEventListener("pointerup",   () => cursorEl.classList.remove("press"));

  // Clean up the spin class when the animation completes so it can be retriggered
  const cornersNode = cursorEl.querySelector(".corners");
  cornersNode?.addEventListener("animationend", () => {
    cursorEl.classList.remove("click-spin");
  });
})();

connectWS();
loadPlaylist();
loadMoments();
refreshOperatorHud();
