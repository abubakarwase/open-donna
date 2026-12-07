/* layout-probe.js: PROBE_JS add-on. Rules 2–6 from the OpenDonna layout plan.
 * Same console format as geometry.js: [geometry] FAIL ...
 * Uses window.__geoFig. Ignores defs/marker/ghost paths.
 */
(function () {
  var N = (window.__geoFig | 0), out = [];
  function log(s) { console.log('[geometry] ' + s); }
  function run() {
    var fig = document.querySelectorAll('figure.fig')[N];
    if (!fig) { log('FAIL fig ' + (N + 1) + ' missing'); return; }
    var tag = 'fig ' + (N + 1);
    function fail(rule, msg) { out.push(rule); log('FAIL ' + tag + ' ' + rule + ': ' + msg); }
    var svgs = fig.querySelectorAll('svg.dg');
    Array.prototype.forEach.call(svgs, function (svg) {
      var sc = svg.getScreenCTM();
      if (!sc || !svg.getBoundingClientRect().width) return;
      var inv = sc.inverse();
      function box(el) {
        var b = el.getBBox(), m = inv.multiply(el.getScreenCTM());
        var xs = [], ys = [];
        [[b.x, b.y], [b.x + b.width, b.y], [b.x, b.y + b.height], [b.x + b.width, b.y + b.height]].forEach(function (p) {
          var q = new DOMPoint(p[0], p[1]).matrixTransform(m); xs.push(q.x); ys.push(q.y);
        });
        return { x0: Math.min.apply(0, xs), x1: Math.max.apply(0, xs), y0: Math.min.apply(0, ys), y1: Math.max.apply(0, ys) };
      }
      function ptOf(el, x, y) {
        var m = inv.multiply(el.getScreenCTM());
        var q = new DOMPoint(x, y).matrixTransform(m);
        return { x: q.x, y: q.y };
      }
      function distPtRect(p, r) {
        var dx = Math.max(r.x0 - p.x, 0, p.x - r.x1);
        var dy = Math.max(r.y0 - p.y, 0, p.y - r.y1);
        return Math.sqrt(dx * dx + dy * dy);
      }
      function inside(p, r, pad) {
        return p.x > r.x0 - pad && p.x < r.x1 + pad && p.y > r.y0 - pad && p.y < r.y1 + pad;
      }
      function nearEdge(p, r, tol) {
        var onX = p.x >= r.x0 - tol && p.x <= r.x1 + tol;
        var onY = p.y >= r.y0 - tol && p.y <= r.y1 + tol;
        if (!onX || !onY) return false;
        var dL = Math.abs(p.x - r.x0), dR = Math.abs(p.x - r.x1);
        var dT = Math.abs(p.y - r.y0), dB = Math.abs(p.y - r.y1);
        return Math.min(dL, dR, dT, dB) <= tol;
      }
      function overlap(a, b, px, py) {
        return a.x0 - px < b.x1 && a.x1 + px > b.x0 && a.y0 - py < b.y1 && a.y1 + py > b.y0;
      }
      function borderDist(p, r) {
        return Math.min(Math.abs(p.x - r.x0), Math.abs(p.x - r.x1), Math.abs(p.y - r.y0), Math.abs(p.y - r.y1));
      }
      function fullyIn(n, p, inset) {
        return n.x0 >= p.x0 + inset && n.x1 <= p.x1 - inset && n.y0 >= p.y0 + inset && n.y1 <= p.y1 - inset;
      }
      function fullyOut(n, p, gap) {
        return n.x1 <= p.x0 - gap || n.x0 >= p.x1 + gap || n.y1 <= p.y0 - gap || n.y0 >= p.y1 + gap;
      }

      var nodes = [];
      svg.querySelectorAll('g.fl.node').forEach(function (g) {
        var r = g.querySelector('rect');
        if (r) nodes.push({ el: g, id: g.id || '', b: box(r) });
      });
      var planes = [];
      svg.querySelectorAll('rect.pl-g, rect.pl-h').forEach(function (r) {
        planes.push({ el: r, cls: r.className.baseVal || r.getAttribute('class') || '', b: box(r) });
      });
      var pills = [];
      svg.querySelectorAll('g.fl.pill, g.pill').forEach(function (g) {
        var r = g.querySelector('rect');
        if (r) pills.push({ el: g, id: g.id || '', b: box(r), read: (g.className.baseVal || '').indexOf('k-read') >= 0 });
      });

      var edges = [];
      svg.querySelectorAll('path.e').forEach(function (p) {
        if (p.classList.contains('ghost')) return;
        if (p.closest('defs') || p.closest('marker')) return;
        var len = p.getTotalLength();
        if (len < 1) return;
        var m = inv.multiply(p.getScreenCTM()), pts = [];
        for (var s = 0; s <= len; s += 1) {
          var q = p.getPointAtLength(s);
          var pt = new DOMPoint(q.x, q.y).matrixTransform(m);
          pts.push({ x: pt.x, y: pt.y });
        }
        var a0 = p.getPointAtLength(0), a1 = p.getPointAtLength(len);
        edges.push({
          el: p, id: p.id || 'path', pts: pts, len: len,
          start: new DOMPoint(a0.x, a0.y).matrixTransform(m),
          end: new DOMPoint(a1.x, a1.y).matrixTransform(m)
        });
      });

      // Rule 2: endpoints on node edges
      edges.forEach(function (e) {
        var okS = nodes.some(function (n) { return nearEdge(e.start, n.b, 3.5); });
        var okE = nodes.some(function (n) { return nearEdge(e.end, n.b, 3.5); });
        if (!okS) fail('ep', e.id + ' start not on a node edge (' + e.start.x.toFixed(1) + ',' + e.start.y.toFixed(1) + ')');
        if (!okE) fail('ep', e.id + ' end not on a node edge (' + e.end.x.toFixed(1) + ',' + e.end.y.toFixed(1) + ')');
      });

      // Rule 3: no line through/under a node (mid-path, skip near endpoints)
      edges.forEach(function (e) {
        nodes.forEach(function (n) {
          var hit = 0;
          for (var i = 0; i < e.pts.length; i++) {
            var p = e.pts[i];
            // skip near start/end attachment
            if (distPtRect(p, { x0: e.start.x - 1, x1: e.start.x + 1, y0: e.start.y - 1, y1: e.start.y + 1 }) < 8) continue;
            if (distPtRect(p, { x0: e.end.x - 1, x1: e.end.x + 1, y0: e.end.y - 1, y1: e.end.y + 1 }) < 8) continue;
            if (inside(p, n.b, -0.5)) hit++;
          }
          if (hit > 4) fail('thru', e.id + ' passes through node ' + (n.id || 'rect') + ' (' + hit + ' samples)');
        });
      });

      // Rule 4: lines ≥ 16 from plane borders they run *beside* (parallel runs only; crossings OK)
      edges.forEach(function (e) {
        planes.forEach(function (pl) {
          var sides = [
            { name: 'top', d: function (p) { return Math.abs(p.y - pl.b.y0); },
              par: function (a, b) { return Math.abs(a.y - b.y) < 0.5 && Math.abs(a.x - b.x) > 0.5; } },
            { name: 'bot', d: function (p) { return Math.abs(p.y - pl.b.y1); },
              par: function (a, b) { return Math.abs(a.y - b.y) < 0.5 && Math.abs(a.x - b.x) > 0.5; } },
            { name: 'left', d: function (p) { return Math.abs(p.x - pl.b.x0); },
              par: function (a, b) { return Math.abs(a.x - b.x) < 0.5 && Math.abs(a.y - b.y) > 0.5; } },
            { name: 'right', d: function (p) { return Math.abs(p.x - pl.b.x1); },
              par: function (a, b) { return Math.abs(a.x - b.x) < 0.5 && Math.abs(a.y - b.y) > 0.5; } }
          ];
          sides.forEach(function (side) {
            var run = 0, best = 0, minD = 999;
            for (var i = 1; i < e.pts.length; i++) {
              var a = e.pts[i - 1], b = e.pts[i];
              var da = side.d(a), db = side.d(b);
              // beside: within 16 of this border, parallel, and spanning along the border (inside width)
              var along = (side.name === 'top' || side.name === 'bot')
                ? (a.x >= pl.b.x0 - 2 && a.x <= pl.b.x1 + 2)
                : (a.y >= pl.b.y0 - 2 && a.y <= pl.b.y1 + 2);
              if (da < 16 && db < 16 && side.par(a, b) && along) {
                run++;
                if (Math.min(da, db) < minD) minD = Math.min(da, db);
                if (run > best) best = run;
              } else { run = 0; }
            }
            if (best >= 16) fail('border', e.id + ' runs within ' + minD.toFixed(1) + ' of plane ' + side.name + ' (need ≥16)');
          });
        });
      });

      // Rule 5: pill ≥ 8 clear of nodes/borders; MCP read pills ≥ 12 from plane border
      pills.forEach(function (pill) {
        var mcpRead = pill.read && (pill.id || '').indexOf('mcp-') === 0;
        var borderNeed = mcpRead ? 12 : 8;
        nodes.forEach(function (n) {
          if (overlap(pill.b, n.b, 8, 8))
            fail('pill', (pill.id || 'pill') + ' within 8 of node ' + (n.id || ''));
        });
        planes.forEach(function (pl) {
          var cx = (pill.b.x0 + pill.b.x1) / 2, cy = (pill.b.y0 + pill.b.y1) / 2;
          var d = borderDist({ x: cx, y: cy }, pl.b);
          var pad = borderNeed;
          var near =
            (pill.b.y0 < pl.b.y0 + pad && pill.b.y1 > pl.b.y0 - pad && pill.b.x1 > pl.b.x0 && pill.b.x0 < pl.b.x1) ||
            (pill.b.y0 < pl.b.y1 + pad && pill.b.y1 > pl.b.y1 - pad && pill.b.x1 > pl.b.x0 && pill.b.x0 < pl.b.x1) ||
            (pill.b.x0 < pl.b.x0 + pad && pill.b.x1 > pl.b.x0 - pad && pill.b.y1 > pl.b.y0 && pill.b.y0 < pl.b.y1) ||
            (pill.b.x0 < pl.b.x1 + pad && pill.b.x1 > pl.b.x1 - pad && pill.b.y1 > pl.b.y0 && pill.b.y0 < pl.b.y1);
          if (near && d < borderNeed)
            fail('pill', (pill.id || 'pill') + ' within ' + d.toFixed(1) + ' of plane border (need ≥' + borderNeed + ')');
        });
      });

      // Rule 6: node fully inside or outside each plane (≥ 16 inset / gap)
      nodes.forEach(function (n) {
        planes.forEach(function (pl) {
          var inn = fullyIn(n.b, pl.b, 16);
          var out = fullyOut(n.b, pl.b, 0); // outside or touching outside
          // straddling or too close inside
          var intersects = !(n.b.x1 < pl.b.x0 || n.b.x0 > pl.b.x1 || n.b.y1 < pl.b.y0 || n.b.y0 > pl.b.y1);
          if (intersects && !inn) {
            // check if mostly outside (straddle)
            var insetOk = n.b.x0 >= pl.b.x0 + 16 && n.b.x1 <= pl.b.x1 - 16 && n.b.y0 >= pl.b.y0 + 16 && n.b.y1 <= pl.b.y1 - 16;
            if (!insetOk) fail('plane', (n.id || 'node') + ' not fully inside (≥16) or outside plane');
          }
        });
      });
    });
    log('done ' + tag + ': ' + out.length + ' findings');
  }
  function go() { try { run(); } catch (e) { log('FAIL error ' + e.message); log('done fig ' + (N + 1) + ': error'); } }
  if (document.readyState === 'complete') setTimeout(go, 350);
  else window.addEventListener('load', function () { setTimeout(go, 350); });
})();
