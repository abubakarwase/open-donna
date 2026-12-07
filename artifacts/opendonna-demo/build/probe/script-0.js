
/*!
 * living-diagrams · flow engine v1
 *
 * Turns a static SVG diagram into a live one. Light travels along each arrow the way data moves,
 * nodes ripple when light reaches them, waiting nodes breathe, and a step-through walkthrough
 * tells one concrete run. Vanilla JS, no dependencies. Markup contract and design rules: SKILL.md.
 *
 *   LivingFlow({
 *     prefix: 'lf',                         // every id in the figure starts with `${prefix}-`
 *     steps: [{ k, tags, on, chains, text, ms }],
 *     intro: 'Caption shown at rest',
 *     rest: [{ edges: ['in'], delay: 700, gap: 4200 }],   // soft ambient light at rest (read/write edges, or the main path when there are none)
 *     always: ['c-otel'],                   // keys lit in every step (cross-cutting concerns)
 *     onStep: function (n, api) {},         // counters, indicators, label swaps. n = 0 at rest
 *     onArrive: function (n, edge, api) {}  // runs when light reaches the end of `edge`. Return false to stop that chain
 *   });
 *
 * Step fields
 *   k       'read' | 'write' | 'flow' (default). Tints the step bar segment and the caption number.
 *   tags    short words shown on the caption, e.g. ['harness', 'read'].
 *   on      space-separated element keys to light, e.g. 'n-api x-stripe p-in c-otel'. Chain edges are added for you.
 *   chains  each chain is an array of edge names relayed in order, or an object:
 *           { edges: [...], burst: 4, stagger: 170 }   several beams on the first edge (fan-out)
 *           { edges: [...], cyclic: true, pace: 0.62 } runs around until onArrive returns false
 *           { edges: [...], repeat: 1 }                runs once, then the step holds still (a pause)
 *           { edges: [...], gap: 1300 }                ms between repeats (default 1300)
 *   ms      how long the step lasts while playing (default 4200).
 */
(function (global) {
  'use strict';

  var NS = 'http://www.w3.org/2000/svg';
  // A beam is five stacked dashes of one color: a soft halo, then a tail that fades behind a bright core.
  // [length at full scale, stroke width, opacity]. Stacking the alphas gives a smooth falloff with no SVG filter.
  var LAYERS = [[24, 8, 0.13], [64, 2.2, 0.12], [42, 2.3, 0.22], [24, 2.4, 0.45], [11, 2.6, 1]];

  function clamp(v, a, b) { return Math.max(a, Math.min(b, v)); }
  function ease(t) { return t < 0.5 ? 4 * t * t * t : 1 - Math.pow(-2 * t + 2, 3) / 2; }
  function each(list, fn) { Array.prototype.forEach.call(list, fn); }
  function cls(el, name, on) { if (!el) return; if (on) el.classList.add(name); else el.classList.remove(name); }
  function warn(msg) { if (global.console) global.console.warn('[living-diagrams] ' + msg); }
  function mk(tag, attrs, parent) {
    var el = document.createElementNS(NS, tag);
    for (var k in attrs) el.setAttribute(k, attrs[k]);
    if (parent) parent.appendChild(el);
    return el;
  }

  function LivingFlow(cfg) {
    cfg = cfg || {};
    var P = cfg.prefix || 'lf';
    function $(key) { return document.getElementById(P + '-' + key); }
    var svg = $('svg'), ui = $('ui');
    if (!svg || !svg.querySelector || !document.createElementNS) return null;
    // No `${prefix}-ui` block means an ambient figure: soft light at rest, no walkthrough.
    var hasUI = !!ui;
    if (!hasUI) cfg.steps = [];

    // Timing. Travel time grows with the square root of arrow length, so short hops slow down
    // and long runs do not drag. The tail scales with the arrow, so a short arrow never carries a
    // streak longer than itself.
    var BASE = cfg.baseMs || 380, ROOT = cfg.perRootMs || 62, HOLD = cfg.holdMs || 110;
    var STEP_MS = cfg.stepMs || 4200, GAP = cfg.gapMs || 1300;
    function beamDur(L) { return BASE + ROOT * Math.sqrt(L); }
    function beamTail(L) { return clamp(L * 0.55, 16, 64); }
    var MARK = { read: 'url(#' + P + '-mkr)', write: 'url(#' + P + '-mkw)', flow: 'url(#' + P + '-mka)' };

    var mq = global.matchMedia ? global.matchMedia('(prefers-reduced-motion: reduce)') : null;
    var canMove = typeof global.requestAnimationFrame === 'function';
    function still() { return !canMove || !!(mq && mq.matches); }

    var traceLayer = $('traces'), beamLayer = $('beams'), ringLayer = $('rings');
    if (!traceLayer || !beamLayer || !ringLayer) { warn('missing ' + P + '-traces, -beams or -rings group'); return null; }
    var vb = svg.viewBox && svg.viewBox.baseVal;
    var VB = vb && vb.width ? { x: vb.x, y: vb.y, w: vb.width, h: vb.height } : { x: 0, y: 0, w: 4000, h: 4000 };

    // ---- edges ----
    var cut = P.length + 3; // `${P}-e-`
    var edges = {};
    each(svg.querySelectorAll('.edge'), function (el) {
      var L = 0, dash = '';
      try { L = el.getTotalLength(); } catch (err) { L = 0; }
      try { dash = global.getComputedStyle(el).strokeDasharray; } catch (err) { dash = ''; }
      if (!(L > 0) || typeof el.getPointAtLength !== 'function') canMove = false;
      edges[el.id.slice(cut)] = {
        el: el, d: el.getAttribute('d'), L: L, k: el.getAttribute('data-k') || 'flow',
        to: el.getAttribute('data-to'), m0: el.getAttribute('marker-end'), dash: dash && dash !== 'none' ? dash : ''
      };
    });

    // ---- steps ----
    var STEPS = cfg.steps || [], REST = cfg.rest || [], ALWAYS = cfg.always || [];
    STEPS.forEach(function (S, i) {
      S.k = S.k || 'flow';
      S.ms = S.ms || STEP_MS;
      S.tags = S.tags || [];
      S.chains = (S.chains || []).map(function (c) { return Array.isArray(c) ? { edges: c } : c; });
      S.set = {};
      S.edgeIds = [];
      ALWAYS.concat((S.on || '').split(/\s+/)).forEach(function (key) { if (key) S.set[key] = true; });
      S.chains.forEach(function (c) {
        c.edges.forEach(function (e) {
          if (!edges[e]) warn('step ' + (i + 1) + ': no edge "' + P + '-e-' + e + '"');
          S.set['e-' + e] = true;
          if (S.edgeIds.indexOf(e) < 0) S.edgeIds.push(e);
        });
      });
      Object.keys(S.set).forEach(function (key) { if (!$(key)) warn('step ' + (i + 1) + ': no element "' + P + '-' + key + '"'); });
    });

    var flEls = svg.querySelectorAll('.fl');
    var playBtn = $('play'), track = $('track'), countEl = $('count');
    var cap = $('cap'), capNum = $('num'), capTags = $('tags'), capText = $('text');
    var keyCut = P.length + 1;

    var cur = 0, playing = false, elapsed = 0, capBusy = false;
    var beams = [], runners = [], traces = {}, rings = {}, waits = [], maskN = 0;
    var raf = 0, last = 0, visible = !('IntersectionObserver' in global);

    // ---- rings: a ripple when light reaches a node, a slow breath while a node waits ----
    function ring(key) {
      if (rings[key]) return rings[key];
      var g = $(key), r = g && (g.tagName.toLowerCase() === 'rect' ? g : g.querySelector('rect'));
      if (!r) return null;
      var w = +r.getAttribute('width'), h = +r.getAttribute('height');
      var el = mk('rect', { x: r.getAttribute('x'), y: r.getAttribute('y'), width: w, height: h, rx: r.getAttribute('rx') || 6, 'class': 'ring', 'vector-effect': 'non-scaling-stroke' }, ringLayer);
      return (rings[key] = { el: el, sx: (w + 18) / w, sy: (h + 18) / h });
    }
    function pulse(key, k) {
      if (still()) return;
      var R = ring(key);
      if (!R || !R.el.animate) return;
      R.el.setAttribute('class', 'ring k-' + k);
      R.el.animate([{ opacity: 0.85, transform: 'scale(1,1)' }, { opacity: 0, transform: 'scale(' + R.sx + ',' + R.sy + ')' }],
        { duration: 850, easing: 'cubic-bezier(.16,1,.3,1)' });
    }
    function startWait(key, k) {
      if (still()) return;
      var R = ring(key);
      if (!R || !R.el.animate) return;
      var mx = 1 + (R.sx - 1) * 0.35, my = 1 + (R.sy - 1) * 0.35;
      R.el.setAttribute('class', 'ring k-' + k);
      waits.push(R.el.animate([
        { opacity: 0, transform: 'scale(1,1)' },
        { opacity: 0.7, transform: 'scale(' + mx + ',' + my + ')', offset: 0.3 },
        { opacity: 0, transform: 'scale(' + R.sx + ',' + R.sy + ')' }
      ], { duration: 2000, delay: 500, iterations: Infinity, easing: 'cubic-bezier(.33,0,.25,1)' }));
    }

    var api = {
      el: $,
      still: still,
      step: function () { return cur; },
      cls: function (key, name, on) { cls($(key), name, on); },
      text: function (key, str, blip) {
        var el = $(key);
        if (!el || el.textContent === str) return;
        el.textContent = str;
        if (blip && !still() && el.animate) {
          el.animate([{ opacity: 0.1, transform: 'translateY(4px)' }, { opacity: 1, transform: 'translateY(0)' }],
            { duration: 420, easing: 'cubic-bezier(.22,1,.36,1)' });
        }
      },
      pulse: function (key, k) { pulse(key, k || 'flow'); },
      wait: function (key, k) { startWait(key, k || 'write'); }
    };

    // ---- traces: the arrow lights up behind the beam. A dashed arrow stays dashed when lit:
    // a dashed copy sits under a mask, and the mask's stroke is what draws on. ----
    function makeTrace(id) {
      var E = edges[id], wrap = mk('g', {}, traceLayer), rev;
      if (E.dash) {
        var mid = P + '-mask-' + (++maskN);
        var m = mk('mask', { id: mid, maskUnits: 'userSpaceOnUse', x: VB.x, y: VB.y, width: VB.w, height: VB.h }, wrap);
        rev = mk('path', { d: E.d, fill: 'none', stroke: '#fff', 'stroke-width': 10 }, m);
        mk('path', { d: E.d, 'class': 'trace k-' + E.k, mask: 'url(#' + mid + ')' }, wrap).style.strokeDasharray = E.dash;
      } else {
        rev = mk('path', { d: E.d, 'class': 'trace k-' + E.k }, wrap);
      }
      rev.setAttribute('stroke-dasharray', E.L + ' ' + (E.L + 4));
      rev.setAttribute('stroke-dashoffset', E.L);
      return { el: rev, wrap: wrap, claimed: false };
    }

    // ---- beams ----
    function spawn(id, o) {
      var E = edges[id];
      if (!E) return;
      var g = mk('g', { 'class': 'beam k-' + E.k }, beamLayer);
      g.style.opacity = 0;
      var tail = beamTail(E.L), sc = tail / 64, ps = [], lens = [];
      for (var i = 0; i < LAYERS.length; i++) {
        var s = Math.max(4, LAYERS[i][0] * sc);
        lens.push(s);
        ps.push(mk('path', { d: E.d, 'stroke-width': LAYERS[i][1], opacity: LAYERS[i][2], 'stroke-dasharray': s + ' ' + (E.L + s + tail + 8), 'stroke-dashoffset': s }, g));
      }
      var dots = [mk('circle', { r: 6.5, 'class': 'bh' }, g), mk('circle', { r: 2.9, 'class': 'bd' }, g), mk('circle', { r: 1.1, 'class': 'bg' }, g)];
      beams.push({
        E: E, g: g, ps: ps, lens: lens, tail: tail, dots: dots, t: -(o.delay || 0),
        dur: beamDur(E.L) * (o.soft ? 1.35 : 1) * (o.pace || 1),
        soft: !!o.soft, arrive: o.arrive || null, arrived: false, trace: o.trace || null, fade: 1, dying: false
      });
    }
    function adv(b, dt) {
      b.t += dt;
      if (b.dying) { b.fade -= dt / 240; if (b.fade <= 0) return false; }
      if (b.t < 0) return true;
      var E = b.E, T = b.tail, u = Math.min(1, b.t / b.dur), p = ease(u) * (E.L + T);
      for (var i = 0; i < b.ps.length; i++) b.ps[i].setAttribute('stroke-dashoffset', b.lens[i] - p);
      var hp = Math.min(p, E.L), pt = E.el.getPointAtLength(hp);
      var hf = p <= E.L ? 1 : Math.max(0, 1 - (p - E.L) / 14);
      var op = [0.22 * hf, hf, 0.9 * hf];
      for (var j = 0; j < 3; j++) {
        b.dots[j].setAttribute('cx', pt.x);
        b.dots[j].setAttribute('cy', pt.y);
        b.dots[j].setAttribute('opacity', op[j]);
      }
      b.g.style.opacity = clamp(p / 8, 0, 1) * clamp((E.L + T - p) / 14, 0, 1) * b.fade * (b.soft ? 0.55 : 1);
      if (b.trace) { b.trace.setAttribute('stroke-dashoffset', E.L - hp); if (hp >= E.L) b.trace = null; }
      if (!b.arrived && p >= E.L) { b.arrived = true; if (b.arrive) b.arrive(); }
      return u < 1;
    }

    // ---- runners relay light along a chain of edges ----
    function run(c, rest) { runners.push({ c: c, i: 0, cycle: 0, wait: c.delay || 0, pending: true, rest: !!rest, dead: false }); }
    function fire(r) {
      var c = r.c, idx = r.i, id = c.edges[idx], n = c.burst || 1;
      for (var k = 0; k < n; k++) {
        var tr = null;
        if (!r.rest && traces[id] && !traces[id].claimed) { traces[id].claimed = true; tr = traces[id].el; }
        spawn(id, { delay: k * (c.stagger || 0), pace: c.pace, soft: r.rest, trace: tr, arrive: arriver(r, id, idx, k === n - 1) });
      }
    }
    function arriver(r, id, idx, lastOne) {
      return function () {
        if (r.dead) return;
        if (!r.rest) {
          var E = edges[id];
          if (E.to) pulse(E.to, E.k);
          E.el.setAttribute('marker-end', MARK[E.k]);
        }
        if (!lastOne) return;
        if (!r.rest && cfg.onArrive && cfg.onArrive(cur, id, api) === false) return;
        var c = r.c;
        if (idx + 1 < c.edges.length) { r.i = idx + 1; r.wait = HOLD; }
        else if (c.cyclic) { r.i = 0; r.wait = HOLD; }
        else {
          r.cycle++;
          if (r.cycle >= (c.repeat || Infinity)) return;
          r.i = 0;
          r.wait = c.gap != null ? c.gap : GAP;
        }
        r.pending = true;
      };
    }
    function clearRun() {
      runners.forEach(function (r) { r.dead = true; });
      runners = [];
      beams.forEach(function (b) { b.dying = true; b.arrive = null; b.trace = null; });
      Object.keys(traces).forEach(function (id) {
        var el = traces[id].wrap;
        el.classList.add('out');
        setTimeout(function () { if (el.parentNode) el.parentNode.removeChild(el); }, 500);
      });
      traces = {};
      Object.keys(edges).forEach(function (id) { edges[id].el.setAttribute('marker-end', edges[id].m0); });
      waits.forEach(function (a) { a.cancel(); });
      waits = [];
    }

    // ---- step bar and caption ----
    var segs = [];
    STEPS.forEach(function (S, i) {
      var b = document.createElement('button');
      b.type = 'button';
      b.className = 'seg k-' + S.k;
      b.setAttribute('aria-label', 'Step ' + (i + 1) + (S.tags.length ? ': ' + S.tags.join(', ') : ''));
      var bar = document.createElement('span'), fill = document.createElement('span');
      bar.className = 'bar';
      fill.className = 'fill';
      bar.appendChild(fill);
      b.appendChild(bar);
      track.appendChild(b);
      b.addEventListener('click', function () { go(i + 1); });
      segs.push({ btn: b, fill: fill });
    });
    if (track) track.style.gridTemplateColumns = 'repeat(' + Math.max(1, STEPS.length) + ',minmax(0,1fr))';
    function pad(n) { return (n < 10 ? '0' : '') + n; }
    function segUpdate() {
      segs.forEach(function (s, i) {
        var n = i + 1;
        cls(s.btn, 'cur', n === cur);
        if (n === cur) s.btn.setAttribute('aria-current', 'step'); else s.btn.removeAttribute('aria-current');
        s.fill.style.transform = 'scaleX(' + (n < cur ? 1 : n === cur ? (playing ? 0 : 1) : 0) + ')';
      });
      if (countEl) countEl.textContent = cur ? pad(cur) + ' / ' + STEPS.length : STEPS.length + ' steps';
    }
    function fillCap() {
      var S = STEPS[cur - 1];
      if (capNum) {
        capNum.textContent = S ? pad(cur) : '00';
        capNum.className = 'flow-num ' + (S ? 'k-' + S.k : 'is-rest');
      }
      capTags.textContent = '';
      if (S) {
        // The step number leads the tag line in body color; the bar already shows the count.
        var st = document.createElement('span');
        st.className = 'flow-tag step';
        st.textContent = 'Step ' + cur;
        capTags.appendChild(st);
      }
      (S ? S.tags : ['walkthrough']).forEach(function (t) {
        var s = document.createElement('span');
        s.className = 'flow-tag' + (t === 'read' ? ' k-read' : t === 'write' ? ' k-write' : '');
        s.textContent = t;
        capTags.appendChild(s);
      });
      capText.textContent = S ? S.text : (cfg.intro || '');
    }
    function caption(anim) {
      if (!cap) return;
      if (!anim || still() || !cap.animate) { if (!capBusy) fillCap(); return; }
      if (capBusy) return;
      capBusy = true;
      var out = cap.animate([{ opacity: 1, transform: 'translateY(0)' }, { opacity: 0, transform: 'translateY(-5px)' }],
        { duration: 150, easing: 'cubic-bezier(.4,0,1,1)', fill: 'forwards' });
      // Swap on a timer, not on onfinish: onfinish can stall when frames stop, which would freeze the caption.
      setTimeout(function () {
        fillCap();
        cap.animate([{ opacity: 0, transform: 'translateY(7px)' }, { opacity: 1, transform: 'translateY(0)' }],
          { duration: 420, easing: 'cubic-bezier(.22,1,.36,1)' });
        out.cancel();
        capBusy = false;
      }, 150);
    }

    // ---- render one step ----
    function render(anim) {
      clearRun();
      var S = STEPS[cur - 1];
      cls(svg, 'flow-on', !!S);
      each(flEls, function (el) { cls(el, 'on', !!(S && S.set[el.id.slice(keyCut)])); });
      segUpdate();
      caption(anim);
      if (cfg.onStep) cfg.onStep(cur, api);
      if (!S) {
        if (!still()) REST.forEach(function (c) { run(c, true); });
      } else {
        S.edgeIds.forEach(function (id) { if (edges[id]) traces[id] = makeTrace(id); });
        if (still()) {
          Object.keys(traces).forEach(function (id) {
            traces[id].el.setAttribute('stroke-dashoffset', 0);
            edges[id].el.setAttribute('marker-end', MARK[edges[id].k]);
          });
        } else {
          S.chains.forEach(function (c) { run(c, false); });
        }
      }
      kick();
    }
    function go(n) {
      n = clamp(n, 0, STEPS.length);
      var changed = n !== cur;
      cur = n;
      elapsed = 0;
      if (!cur && playing) setPlaying(false);
      render(changed);
    }
    function setPlaying(v) {
      playing = v;
      if (!hasUI) return;
      cls(playBtn, 'is-playing', v);
      playBtn.setAttribute('aria-label', v ? 'Pause' : 'Play the walkthrough');
      cls(track, 'live', v);
      if (v) kick();
    }

    // ---- one clock for everything. It stops when nothing moves and while the figure is off-screen. ----
    function kick() {
      if (!raf && visible && typeof global.requestAnimationFrame === 'function') {
        last = global.performance.now();
        raf = global.requestAnimationFrame(frame);
      }
    }
    function frame(now) {
      raf = 0;
      var dt = clamp(now - last, 0, 64);
      last = now;
      if (playing && cur) {
        var S = STEPS[cur - 1];
        elapsed += dt;
        segs[cur - 1].fill.style.transform = 'scaleX(' + Math.min(1, elapsed / S.ms) + ')';
        if (elapsed >= S.ms) { if (cur < STEPS.length) go(cur + 1); else setPlaying(false); }
      }
      for (var i = 0; i < runners.length; i++) {
        var r = runners[i];
        if (r.pending && !r.dead) { r.wait -= dt; if (r.wait <= 0) { r.pending = false; fire(r); } }
      }
      var list = beams;
      beams = [];
      for (var j = 0; j < list.length; j++) {
        if (adv(list[j], dt)) beams.push(list[j]);
        else if (list[j].g.parentNode) list[j].g.parentNode.removeChild(list[j].g);
      }
      var busy = playing || beams.length > 0;
      for (var k = 0; !busy && k < runners.length; k++) if (runners[k].pending) busy = true;
      if (busy && visible && !raf) raf = global.requestAnimationFrame(frame);
    }

    // ---- controls ----
    if (hasUI) {
    playBtn.addEventListener('click', function () {
      if (playing) { setPlaying(false); return; }
      var restart = cur === 0 || cur === STEPS.length;
      setPlaying(true);
      if (restart) go(1);
    });
    $('prev').addEventListener('click', function () { go(cur - 1); });
    $('next').addEventListener('click', function () { go(cur + 1); });
    $('reset').addEventListener('click', function () { setPlaying(false); go(0); });
    ui.addEventListener('keydown', function (e) {
      if (e.key === 'ArrowRight') { e.preventDefault(); go(cur + 1); }
      else if (e.key === 'ArrowLeft') { e.preventDefault(); go(cur - 1); }
    });
    }
    if ('IntersectionObserver' in global) {
      new global.IntersectionObserver(function (entries) {
        visible = entries[entries.length - 1].isIntersecting;
        if (visible) kick();
      }, { threshold: 0.05 }).observe(svg);
    }
    if (mq) {
      var onMotion = function () { go(cur); };
      if (mq.addEventListener) mq.addEventListener('change', onMotion);
      else if (mq.addListener) mq.addListener(onMotion);
    }
    render(false);

    return {
      go: go,
      play: function () { if (!playing && playBtn) playBtn.click(); },
      pause: function () { setPlaying(false); },
      api: api
    };
  }

  global.LivingFlow = LivingFlow;
})(window);

