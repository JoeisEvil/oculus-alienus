/**
 * tone-engine.js — plays a generative spec from the probe forever.
 *
 * Inspired by music.js (Diatribe Machine) — pad + arp, weighted random chord
 * walk, effects chain. Takes a `spec` object (the server-side gift_tone.py
 * output's `spec` field) and runs indefinitely until stop().
 */

const OculusTone = (() => {
  let engine = null;    // currently-playing engine instance

  // Normalize any spec shape into the canonical flat form the engine expects.
  // Handles both flat (current gift_tone.py: effects.reverb_decay) and nested
  // (legacy/agent-authored: effects.reverb.decay). Any missing field gets a
  // defensive default rather than crashing downstream.
  function normalizeSpec(s) {
    s = s || {};
    const pad = s.pad || {};
    const arp = s.arp || {};
    const fx = s.effects || {};

    // pad envelope: either pad.envelope OR flat pad.attack/decay/sustain/release
    const padEnv = pad.envelope || {
      attack: pad.attack ?? 4,
      decay: pad.decay ?? 2,
      sustain: pad.sustain ?? 0.6,
      release: pad.release ?? 5,
    };

    const reverbDecay = fx.reverb_decay ?? fx.reverb?.decay ?? 8;
    const reverbWet = fx.reverb_wet ?? fx.reverb?.wet ?? 0.6;
    const delayTime = fx.delay_time ?? fx.delay?.time ?? "4n.";
    const delayFeedback = fx.delay_feedback ?? fx.delay?.feedback ?? 0.3;

    return {
      bpm: s.bpm || 40,
      key: s.key || "A",
      mood: s.mood || "patient",
      chord_progression: s.chord_progression?.length
        ? s.chord_progression
        : [{ name: "Am7", notes: ["A2", "E3", "G3", "C4"], weight: 2 }],
      pad_change_interval: s.pad_change_interval ?? 8,
      arp_note_interval: s.arp_note_interval ?? 2,
      pad: {
        oscillator: pad.oscillator || pad.type || "sine",
        envelope: padEnv,
        volume: pad.volume ?? -14,
      },
      arp: {
        oscillator: (arp.oscillator || arp.type || "triangle") === "square" ? "triangle" : (arp.oscillator || arp.type || "triangle"),
        harmonicity: arp.harmonicity ?? 2,
        modulation_index: arp.modulation_index ?? arp.modulationIndex ?? 1.5,
        volume: arp.volume ?? -22,
      },
      effects: {
        reverb_decay: reverbDecay,
        reverb_wet: reverbWet,
        delay_time: delayTime,
        delay_feedback: delayFeedback,
      },
    };
  }

  class GenerativeEngine {
    constructor(spec) {
      this.spec = normalizeSpec(spec);
      this.currentChordIndex = 0;
      this.beatCount = 0;
      this.pad = null;
      this.arp = null;
      this.reverb = null;
      this.delay = null;
      this.padWidener = null;
      this.padReverb = null;
      this.padVibrato = null;
      this.arpLFO = null;
      this.arpLFOGain = null;
      this.masterGain = null;
      this.loop = null;
      this.started = false;
    }

    async start() {
      if (this.started) return;
      await Tone.start();

      const s = this.spec;

      // shared effects chain
      this.reverb = new Tone.Reverb({ decay: s.effects.reverb_decay, wet: s.effects.reverb_wet }).toDestination();
      this.delay = new Tone.FeedbackDelay({
        delayTime: s.effects.delay_time,
        feedback: s.effects.delay_feedback,
        wet: 0.2,
      }).connect(this.reverb);
      this.masterGain = new Tone.Gain(0.6).connect(this.delay);

      // pad chain — evolving reverb + widener + vibrato
      this.padReverb = new Tone.Reverb({ decay: 20, preDelay: 0.1, wet: 0 }).connect(this.masterGain);
      this.padWidener = new Tone.StereoWidener({ width: 0 }).connect(this.padReverb);
      this.padVibrato = new Tone.Vibrato({ frequency: 0.15, depth: 0, wet: 1 }).connect(this.padWidener);

      this.pad = new Tone.PolySynth(Tone.Synth, {
        maxPolyphony: 6,
        oscillator: { type: s.pad.oscillator },
        envelope: s.pad.envelope,
        volume: s.pad.volume,
      }).connect(this.padVibrato);
      this.padVibrato.depth.rampTo(0.08, 8);

      // arp chain
      this.arp = new Tone.FMSynth({
        harmonicity: s.arp.harmonicity,
        modulationIndex: s.arp.modulation_index,
        oscillator: { type: s.arp.oscillator === "square" ? "triangle" : s.arp.oscillator },
        modulation: { type: "sine" },
        envelope: { attack: 0.4, decay: 1.5, sustain: 0.1, release: 3 },
        modulationEnvelope: { attack: 0.1, decay: 0.8, sustain: 0.2, release: 2 },
        volume: s.arp.volume,
      }).connect(this.masterGain);

      this.arpLFOGain = new Tone.Gain(0).connect(this.arp.detune);
      this.arpLFO = new Tone.LFO({ frequency: 0.4, min: -8, max: 8 }).connect(this.arpLFOGain).start();
      this.arpLFOGain.gain.rampTo(1, 1);

      Tone.getTransport().bpm.value = s.bpm;
      this.loop = new Tone.Loop((time) => this._onBeat(time), "2n");
      this.loop.start(0);
      Tone.getTransport().start();
      this.started = true;
    }

    _onBeat(time) {
      const s = this.spec;
      const chord = s.chord_progression[this.currentChordIndex];

      if (this.beatCount % s.pad_change_interval === 0) {
        this.padWidener.width.cancelScheduledValues(time);
        this.padWidener.width.setValueAtTime(0, time);
        this.padReverb.wet.cancelScheduledValues(time);
        this.padReverb.wet.setValueAtTime(0, time);
        this.pad.releaseAll(time);
        this.pad.triggerAttackRelease(chord.notes, "2m", time);
        const widenTime = time + 6;
        this.padWidener.width.setValueAtTime(0, widenTime);
        this.padWidener.width.linearRampToValueAtTime(0.8, widenTime + 4);
        const releaseTime = time + Tone.Time("2m").toSeconds();
        this.padReverb.wet.setValueAtTime(0, releaseTime);
        this.padReverb.wet.linearRampToValueAtTime(1, releaseTime + 3);
        this._advanceChord();
      }

      if (this.beatCount % s.arp_note_interval === 0) {
        const notes = chord.notes;
        const note = notes[Math.floor(Math.random() * notes.length)];
        const octaveChar = note[note.length - 1];
        if (!isNaN(parseInt(octaveChar))) {
          const octave = parseInt(octaveChar) + 2;
          const shifted = note.slice(0, -1) + octave;
          this.arp.triggerAttackRelease(shifted, "2n", time);
        }
      }
      this.beatCount++;
    }

    _advanceChord() {
      const prog = this.spec.chord_progression;
      const weights = prog.map((c, i) => {
        const dist = Math.abs(i - this.currentChordIndex);
        return (c.weight || 1) / (1 + dist * 0.3);
      });
      const total = weights.reduce((a, b) => a + b, 0);
      let r = Math.random() * total;
      for (let i = 0; i < weights.length; i++) {
        r -= weights[i];
        if (r <= 0) { this.currentChordIndex = i; return; }
      }
    }

    stop() {
      if (!this.started) return;
      try { Tone.getTransport().stop(); } catch (e) {}
      try { Tone.getTransport().cancel(0); } catch (e) {}
      try { this.loop?.stop(); this.loop?.dispose(); } catch (e) {}
      try { this.pad?.releaseAll(); this.pad?.dispose(); } catch (e) {}
      try { this.arp?.dispose(); } catch (e) {}
      try { this.arpLFO?.stop(); this.arpLFO?.dispose(); } catch (e) {}
      try { this.arpLFOGain?.dispose(); } catch (e) {}
      try { this.padVibrato?.dispose(); } catch (e) {}
      try { this.padWidener?.dispose(); } catch (e) {}
      try { this.padReverb?.dispose(); } catch (e) {}
      try { this.delay?.dispose(); } catch (e) {}
      try { this.reverb?.dispose(); } catch (e) {}
      try { this.masterGain?.dispose(); } catch (e) {}
      this.started = false;
    }
  }

  return {
    async play(spec) {
      if (engine) engine.stop();
      engine = new GenerativeEngine(spec);
      await engine.start();
    },
    stop() {
      if (engine) { engine.stop(); engine = null; }
    },
    isPlaying() {
      return !!engine?.started;
    },
  };
})();
