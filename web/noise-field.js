/**
 * noise-field.js — Perlin-based ASCII blob noise for the probe's "thinking" state.
 *
 * Renders to a canvas layered behind the transmission pane. Intensity is driven
 * by probe state:
 *   - base 0 (invisible) when idle
 *   - ramps 0.2 → 0.95 during thinking, time-based
 *   - +0.2 bonus if the previous reply drifted
 *   - briefly stills (0.1) when the reply begins streaming
 *
 * Palette is shading-heavy: mostly ░▒▓█ with sparse punctuation in low-density
 * zones for that organic-breathing feel.
 */

const NoiseField = (() => {
  // --- Compact 3D Perlin noise (Ken Perlin improved, abbreviated) ---
  const _p = new Uint8Array(512);
  {
    const perm = new Uint8Array(256);
    for (let i = 0; i < 256; i++) perm[i] = i;
    // deterministic but "random-looking" shuffle — seed with a fixed constant
    let s = 1337;
    for (let i = 255; i > 0; i--) {
      s = (s * 1103515245 + 12345) & 0x7fffffff;
      const j = s % (i + 1);
      [perm[i], perm[j]] = [perm[j], perm[i]];
    }
    for (let i = 0; i < 512; i++) _p[i] = perm[i & 255];
  }

  function _fade(t) { return t * t * t * (t * (t * 6 - 15) + 10); }
  function _lerp(a, b, t) { return a + t * (b - a); }
  function _grad(h, x, y, z) {
    const u = h < 8 ? x : y;
    const v = h < 4 ? y : (h === 12 || h === 14 ? x : z);
    return ((h & 1) === 0 ? u : -u) + ((h & 2) === 0 ? v : -v);
  }
  function perlin(x, y, z) {
    const X = Math.floor(x) & 255, Y = Math.floor(y) & 255, Z = Math.floor(z) & 255;
    x -= Math.floor(x); y -= Math.floor(y); z -= Math.floor(z);
    const u = _fade(x), v = _fade(y), w = _fade(z);
    const A = _p[X] + Y, AA = _p[A] + Z, AB = _p[A + 1] + Z;
    const B = _p[X + 1] + Y, BA = _p[B] + Z, BB = _p[B + 1] + Z;
    return _lerp(
      _lerp(
        _lerp(_grad(_p[AA], x, y, z),       _grad(_p[BA], x - 1, y, z),       u),
        _lerp(_grad(_p[AB], x, y - 1, z),   _grad(_p[BB], x - 1, y - 1, z),   u), v
      ),
      _lerp(
        _lerp(_grad(_p[AA + 1], x, y, z - 1),     _grad(_p[BA + 1], x - 1, y, z - 1),     u),
        _lerp(_grad(_p[AB + 1], x, y - 1, z - 1), _grad(_p[BB + 1], x - 1, y - 1, z - 1), u), v
      ), w
    );
  }

  // --- Renderer ---
  class Field {
    constructor(canvas, opts = {}) {
      this.canvas = canvas;
      this.ctx = canvas.getContext("2d", { alpha: true });
      this.cellH = opts.cellH || 16;                     // row height in px
      this.cellW = opts.cellW || 10;                     // col width in px
      this.palette = [" ", " ", " ", "·", ".", ":", "░", "▒", "▓", "█"];
      this.t = 0;
      this.intensity = 0;         // target 0..1
      this.renderedIntensity = 0; // smoothed, drifts toward `intensity`
      this.raf = null;
      this.last = 0;
      this.cols = 0;
      this.rows = 0;
      this._ro = new ResizeObserver(() => this._resize());
      this._ro.observe(canvas);
      // delay first _resize until after layout settles
      requestAnimationFrame(() => this._resize());
      console.log("[noise] Field created", { canvas, rect: canvas.getBoundingClientRect() });
    }

    _resize() {
      const dpr = window.devicePixelRatio || 1;
      const rect = this.canvas.getBoundingClientRect();
      if (rect.width === 0 || rect.height === 0) {
        console.log("[noise] _resize skipped (zero size)", rect);
        return;
      }
      this.canvas.width = Math.floor(rect.width * dpr);
      this.canvas.height = Math.floor(rect.height * dpr);
      this.ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
      this.cols = Math.max(1, Math.floor(rect.width / this.cellW));
      this.rows = Math.max(1, Math.floor(rect.height / this.cellH));
      this.ctx.font = `${this.cellH}px "Share Tech Mono", monospace`;
      this.ctx.textBaseline = "top";
      console.log("[noise] _resize →", { cols: this.cols, rows: this.rows, w: rect.width, h: rect.height });
    }

    setIntensity(v) {
      this.intensity = Math.max(0, Math.min(1, v));
    }

    start() {
      if (this.running) return;
      this.running = true;
      // re-measure in case the pane resized while we were idle
      this._resize();
      console.log("[noise] start() dims=", this.cols, "x", this.rows, "intensity=", this.intensity);
      this.last = performance.now();
      const loop = (ts) => {
        const dt = Math.min(50, ts - this.last) / 1000;
        this.last = ts;
        const target = this.intensity;
        const approach = target > this.renderedIntensity ? 4 : 1.2;
        this.renderedIntensity += (target - this.renderedIntensity) * Math.min(1, dt * approach);
        this.t += dt * (0.18 + this.renderedIntensity * 0.9);
        this._draw();
        // exit only when explicitly stopped AND the fade has fully decayed
        if (!this.running && this.renderedIntensity < 0.005) {
          this.ctx.clearRect(0, 0, this.canvas.width, this.canvas.height);
          this.raf = null;
          return;
        }
        this.raf = requestAnimationFrame(loop);
      };
      if (this.raf) cancelAnimationFrame(this.raf);
      this.raf = requestAnimationFrame(loop);
    }

    stop() {
      // mark as stopping, let the RAF loop fade out and cleanly exit
      this.running = false;
      this.setIntensity(0);
    }

    _draw() {
      const { ctx, cols, rows, cellW, cellH, palette, t } = this;
      const I = this.renderedIntensity;
      const rect = this.canvas.getBoundingClientRect();
      ctx.clearRect(0, 0, rect.width, rect.height);
      if (I < 0.01) return;

      // Multi-octave perlin sample
      for (let y = 0; y < rows; y++) {
        for (let x = 0; x < cols; x++) {
          let n = perlin(x * 0.08, y * 0.12, t) * 0.65
                + perlin(x * 0.22, y * 0.28, t * 1.7) * 0.35;
          // normalize to 0..1
          let v = (n + 1) * 0.5;
          // bias by intensity — low intensity = mostly empty field
          v = Math.max(0, v * (0.55 + I * 1.1) - (1 - I) * 0.18);
          if (v < 0.04) continue;
          const idx = Math.min(palette.length - 1, Math.floor(v * palette.length));
          const ch = palette[idx];
          if (ch === " ") continue;
          // alpha tracks density with a strong phosphor glow
          const alpha = Math.min(1.0, 0.35 + v * 0.85);
          ctx.fillStyle = `rgba(184, 255, 184, ${alpha.toFixed(3)})`;
          ctx.fillText(ch, x * cellW, y * cellH);
        }
      }
    }
  }

  return {
    create(canvas, opts) { return new Field(canvas, opts); },
  };
})();
