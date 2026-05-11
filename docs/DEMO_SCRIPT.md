# OCULUS ALIENUS — Hero Demo Script

90-second tab-capture, single take, no cuts unless absolutely needed.

The video has to do three things in order:
1. Make the viewer feel a probe wake up and start *paying attention.*
2. Land one moment where the gift feels uncomfortably specific.
3. Cut to the field report — the artifact that proves it was watching.

Kimi K2.6 must be visible. The bottom-right `ORCHESTRATOR · Kimi K2.6 · via Nous Portal` badge does that for you on every frame; do not cover it.

---

## Pre-flight (before recording)

- [ ] Wipe state for a clean awakening:
      `rm dossier.json playlist.json moments.json vocabulary.json field_report.* .oa_session_id 2>/dev/null; rm -rf pregen_cache captures/*.jpg`
- [ ] `uvicorn backend.server:app --port 8000` (in venv) — confirm `/healthz` returns ok
- [ ] Verify `~/.hermes/config.yaml` has `model.default: moonshotai/kimi-k2.6` and `provider: nous`
- [ ] Open browser at `http://localhost:8000` in a new private window, full screen, hide bookmarks bar
- [ ] Camera: angle so the probe sees you AND one or two **fogged-prone** props in frame (a book, a mug, headphones — things it will mis-name first)
- [ ] DevTools closed, console clean, audio output enabled (Tone.js needs a user-gesture so first click will unlock it)
- [ ] Start QuickTime / OBS tab capture at 1080p

---

## Shot list (90 seconds, ~15s per beat)

### Beat 1 · 0:00–0:12 — AWAKENING
**Frame:** UI loaded, only `[INSTRUMENT ACTIVE]` chrome visible. Phase tab reads `AWAKENING`.

- Operator clicks **BIND FEED**. Camera tile resolves. ASCII overlay paints.
- Operator types nothing. Hits **TRANSMIT** with empty input.
- Probe replies in fragments: *"light. less light. movement. still."* Phase advances to `DISCOVERY`.

**Why this beat works:** the viewer sees an instrument that genuinely doesn't know what it's looking at. The chrome reveals as it learns.

### Beat 2 · 0:12–0:30 — DISCOVERY → NAMING
**Frame:** chrome now reads `OCULUS · ALIENUS`. Phase tab `NAMING`.

- Operator types: `what do you see`
- Probe gives a fogged catalog: *"a bound paper glyph,"* *"a combustion altar,"* *"Subject-1 is the form near the center."*
- One subject card appears in the dossier counter (top-right HUD).

**Why:** this is the line the user requested in the tweet — "your bookshelf as a glyph rack." Make sure at least one prop in frame *gets* fogged. If the probe lands a precise human noun on first contact, that's a regression — re-roll.

### Beat 3 · 0:30–0:48 — IDENTIFICATION (Δ-7 emerges)
**Frame:** `PROBE Δ-7` text appears in the HUD for the first time.

- Operator types: `that thing in the middle is me. my name is Joseph.`
- Probe acknowledges the name (vocabulary acquisition fires — `Joseph` lands in the vocabulary store).
- Probe records a low-confidence hypothesis. Pop-in animation on dossier tab.
- Phase tab flips to `IDENTIFICATION`, then a turn later to `CATALOGUING`.

**Why:** this is the moment the operator becomes a *named* subject. The whole rest of the demo earns its meaning here.

### Beat 4 · 0:48–1:08 — FIRST GIFT (the uncomfortable one)
**Frame:** `PLAYLIST · GIFTED` pane wakes up. Phase reads `CATALOGUING`.

- Operator types: `say something only you would say about me`
- Probe gifts an ASCII piece — disclosure modal slides in.
- Operator clicks **ACCEPT TRANSMISSION**. The gift card renders into the playlist with a phosphor ping.
- (Optional, if time permits and the agent chose tone instead) Operator clicks the gift to play the Tone.js piece — let one bar play, then move on.

**Why:** the disclosure modal frames acceptance as an *active operator choice*. That choice is what makes the field report's "you accepted N, refused M" line land later.

### Beat 5 · 1:08–1:30 — FIELD REPORT (the gut-punch)
**Frame:** the **FIELD REPORT** button is now visible in the top-right HUD (phase-gated to ≥4).

- Operator clicks **FIELD REPORT**.
- Modal opens. Pan / scroll once: header → OPERATOR (named "Joseph") → SUBJECTS CATALOGUED → VOCABULARY ACQUIRED → RAPPORT LEDGER → CLOSING blockquotes.
- Hold on the closing line: *"I am not sure who has been studying whom."*
- Fade out.

**Why:** this is the proof. Everything before is theater; the field report is the document. If you only had 5 seconds of the demo to show someone, this is the 5 seconds.

---

## Operator lines (copy/paste-ready)

```
(empty submit)
what do you see
that thing in the middle is me. my name is Joseph.
say something only you would say about me
(click FIELD REPORT)
```

That's it. Five inputs, five phase advances, one gift, one report.

---

## Kimi-Track qualification checklist

The submission requires *proof of Kimi model use* in the video. Sources of proof, ranked by visibility:

1. **The orchestrator badge** (always-on, bottom-right): `ORCHESTRATOR · Kimi K2.6 · via Nous Portal`. Don't crop it out.
2. **The field report's footer line:** *"orchestrator: Kimi K2.6 via Nous Portal"*. Make sure this is on screen during Beat 5.
3. **A 2-second cut to terminal showing `~/.hermes/config.yaml`** with `default: moonshotai/kimi-k2.6` highlighted. Optional — only if you have headroom.

For the tweet: tag `@NousResearch` and explicitly mention Kimi K2.6 once in the writeup.

---

## Things that will go wrong (and what to do)

- **Probe over-narrates a gift it didn't actually create** → that's a phase rule violation. Re-roll the turn or re-record the beat. Don't paper over it with editing.
- **Probe lands on a precise human noun in NAMING** ("book", "coffee maker") → fogging discipline failure. Re-roll Beat 2; if persistent, run one more turn before accepting the take.
- **Disclosure modal doesn't animate in** → check that the gift status is `pending` not `accepted` in `playlist.json`. Server should always emit pending for new gifts.
- **Tone.js silent on first click** → autoplay policy. The TRANSMIT button click should already have unlocked the AudioContext; if not, click the gift card *twice* (first unlocks, second plays).
- **Field report is empty / one subject only** → run Beats 2–4 once more before opening the modal. The report needs at least one named subject and one accepted gift to read like an artifact.

---

## Submission package

- [ ] 90-sec tab capture, mp4, ≤ 100 MB
- [ ] Tweet copy (already drafted), tagging `@NousResearch`
- [ ] Drop link in `#creative-hackathon-submissions` Discord
- [ ] (Bonus) attach the auto-generated `field_report.md` from the recorded session as a comment / reply — proof the artifact is real and not editing magic
