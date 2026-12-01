/* Interactive 3D globe on a 2D canvas (no libraries): dotted Earth, drag to spin,
   and an animated flight arc when a trip route is set. */
(function (root) {
  'use strict';

  var RAD = Math.PI / 180;
  var TWO_PI = Math.PI * 2;
  var MAX_TILT = 1.25;             // radians; how far the globe can be tipped up or down
  var AUTO_SPIN = 0.0022;          // radians per frame when idle
  var ARC_POINTS = 72;

  var data = root.TRAVELMIND_LAND;

  // ---------- land dots (same grid formula as scripts/make_land_mask.py) ----------
  function unit(latDeg, lonDeg) {
    var lat = latDeg * RAD;
    var lon = lonDeg * RAD;
    return [Math.cos(lat) * Math.sin(lon), Math.sin(lat), Math.cos(lat) * Math.cos(lon)];
  }

  function buildLandDots() {
    if (!data || !data.bits) return new Float32Array(0);
    var binary = atob(data.bits);
    var out = [];
    var index = 0;
    var rows = Math.floor(180 / data.step);
    for (var i = 0; i < rows; i++) {
      var lat = 90 - data.step * (i + 0.5);
      var count = Math.max(1, Math.floor(360 * Math.cos(lat * RAD) / data.step + 0.5));
      for (var j = 0; j < count; j++, index++) {
        var isLand = (binary.charCodeAt(index >> 3) >> (7 - (index & 7))) & 1;
        if (isLand) {
          var v = unit(lat, -180 + (j + 0.5) * 360 / count);
          out.push(v[0], v[1], v[2]);
        }
      }
    }
    return new Float32Array(out);
  }

  // ---------- great-circle arc, lifted off the surface ----------
  function arcBetween(a, b) {
    var dot = Math.max(-1, Math.min(1, a[0] * b[0] + a[1] * b[1] + a[2] * b[2]));
    var omega = Math.acos(dot);
    var sin = Math.sin(omega) || 1e-6;
    var height = 0.05 + 0.3 * (omega / Math.PI);
    var points = [];
    for (var i = 0; i <= ARC_POINTS; i++) {
      var t = i / ARC_POINTS;
      var wa = Math.sin((1 - t) * omega) / sin;
      var wb = Math.sin(t * omega) / sin;
      var lift = 1 + height * Math.sin(Math.PI * t);
      points.push([
        (wa * a[0] + wb * b[0]) * lift,
        (wa * a[1] + wb * b[1]) * lift,
        (wa * a[2] + wb * b[2]) * lift
      ]);
    }
    return points;
  }

  function midpoint(a, b) {
    var m = [a[0] + b[0], a[1] + b[1], a[2] + b[2]];
    var len = Math.sqrt(m[0] * m[0] + m[1] * m[1] + m[2] * m[2]);
    return len < 1e-6 ? a : [m[0] / len, m[1] / len, m[2] / len];
  }

  function toLatLon(v) {
    return { lat: Math.asin(Math.max(-1, Math.min(1, v[1]))), lon: Math.atan2(v[0], v[2]) };
  }

  function shortestAngle(from, to) {
    return ((to - from + Math.PI) % TWO_PI + TWO_PI) % TWO_PI - Math.PI;
  }

  // ---------- the globe ----------
  function create(canvas, options) {
    options = options || {};
    var ctx = canvas.getContext('2d');
    var reducedMotion = window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches;
    var land = buildLandDots();

    var view = { lon: 77 * RAD, lat: 20 * RAD, width: 0, height: 0, dpr: 1 };
    var target = null;                // {lat, lon} the camera is easing towards
    var route = null;                 // {origin, destination, arc, plane}
    var drag = { active: false, x: 0, y: 0, vx: 0, vy: 0, last: 0 };
    var phase = 0;                    // plane progress 0..1.35 (the extra lets the pin pulse at the end)
    var running = false;
    var frame = 0;
    var dirty = true;

    // --- sizing ---
    function resize() {
      var rect = canvas.getBoundingClientRect();
      view.dpr = Math.min(window.devicePixelRatio || 1, 2);
      view.width = Math.max(1, rect.width);
      view.height = Math.max(1, rect.height);
      canvas.width = Math.round(view.width * view.dpr);
      canvas.height = Math.round(view.height * view.dpr);
      dirty = true;
    }

    // --- projection ---
    function rotate(x, y, z) {
      var cl = Math.cos(view.lon), sl = Math.sin(view.lon);
      var cp = Math.cos(view.lat), sp = Math.sin(view.lat);
      var x1 = x * cl - z * sl;
      var z1 = x * sl + z * cl;
      return [x1, y * cp - z1 * sp, y * sp + z1 * cp];
    }

    function project(v, radius, cx, cy) {
      var p = rotate(v[0], v[1], v[2]);
      var visible = p[2] > 0 || (p[0] * p[0] + p[1] * p[1]) > 1;
      return { x: cx + radius * p[0], y: cy - radius * p[1], z: p[2], visible: visible };
    }

    // --- drawing ---
    function drawBody(cx, cy, radius) {
      var glow = ctx.createRadialGradient(cx, cy, radius * 0.92, cx, cy, radius * 1.32);
      glow.addColorStop(0, 'rgba(90, 190, 255, 0.55)');
      glow.addColorStop(1, 'rgba(90, 190, 255, 0)');
      ctx.fillStyle = glow;
      ctx.beginPath(); ctx.arc(cx, cy, radius * 1.32, 0, TWO_PI); ctx.fill();

      var ocean = ctx.createRadialGradient(cx - radius * 0.38, cy - radius * 0.42, radius * 0.1, cx, cy, radius);
      ocean.addColorStop(0, '#3f9cff');
      ocean.addColorStop(0.55, '#1457c9');
      ocean.addColorStop(1, '#06205e');
      ctx.fillStyle = ocean;
      ctx.beginPath(); ctx.arc(cx, cy, radius, 0, TWO_PI); ctx.fill();
    }

    function drawGraticule(cx, cy, radius) {
      ctx.lineWidth = 1;
      ctx.strokeStyle = 'rgba(255, 255, 255, 0.11)';
      var step, i, k;
      for (i = -150; i <= 180; i += 30) {          // meridians
        ctx.beginPath();
        var pen = false;
        for (k = -90; k <= 90; k += 6) {
          var a = project(unit(k, i), radius, cx, cy);
          if (a.z > 0) { pen ? ctx.lineTo(a.x, a.y) : ctx.moveTo(a.x, a.y); pen = true; } else { pen = false; }
        }
        ctx.stroke();
      }
      for (i = -60; i <= 60; i += 30) {            // parallels
        ctx.beginPath();
        var up = false;
        for (step = -180; step <= 180; step += 6) {
          var b = project(unit(i, step), radius, cx, cy);
          if (b.z > 0) { up ? ctx.lineTo(b.x, b.y) : ctx.moveTo(b.x, b.y); up = true; } else { up = false; }
        }
        ctx.stroke();
      }
    }

    function drawLand(cx, cy, radius) {
      var cl = Math.cos(view.lon), sl = Math.sin(view.lon);
      var cp = Math.cos(view.lat), sp = Math.sin(view.lat);
      var base = Math.max(1.4, radius / 105);
      ctx.fillStyle = '#e9f6ff';
      for (var i = 0; i < land.length; i += 3) {
        var x = land[i], y = land[i + 1], z = land[i + 2];
        var x1 = x * cl - z * sl;
        var z1 = x * sl + z * cl;
        var z2 = y * sp + z1 * cp;
        if (z2 <= 0.02) continue;
        var y2 = y * cp - z1 * sp;
        var size = base * (0.55 + 0.75 * z2);
        ctx.globalAlpha = 0.28 + 0.72 * Math.pow(z2, 0.8);
        ctx.fillRect(cx + radius * x1 - size / 2, cy - radius * y2 - size / 2, size, size);
      }
      ctx.globalAlpha = 1;
    }

    function drawLimb(cx, cy, radius) {
      var shade = ctx.createRadialGradient(cx, cy, radius * 0.55, cx, cy, radius);
      shade.addColorStop(0, 'rgba(2, 10, 40, 0)');
      shade.addColorStop(1, 'rgba(2, 10, 40, 0.55)');
      ctx.fillStyle = shade;
      ctx.beginPath(); ctx.arc(cx, cy, radius, 0, TWO_PI); ctx.fill();
      ctx.strokeStyle = 'rgba(150, 210, 255, 0.55)';
      ctx.lineWidth = 1.2;
      ctx.beginPath(); ctx.arc(cx, cy, radius, 0, TWO_PI); ctx.stroke();
    }

    function strokeArc(points, upTo, cx, cy, radius) {
      var pen = false;
      ctx.beginPath();
      for (var i = 0; i <= upTo; i++) {
        var p = project(points[i], radius, cx, cy);
        if (p.visible) { pen ? ctx.lineTo(p.x, p.y) : ctx.moveTo(p.x, p.y); pen = true; } else { pen = false; }
      }
      ctx.stroke();
    }

    function pin(latLon, color, label, cx, cy, radius, pulse) {
      var p = project(latLon.vec, radius, cx, cy);
      if (p.z <= 0) return;
      if (pulse) {
        var ring = (phase * 2) % 1;
        ctx.strokeStyle = color;
        ctx.globalAlpha = 1 - ring;
        ctx.lineWidth = 2;
        ctx.beginPath(); ctx.arc(p.x, p.y, 5 + ring * 16, 0, TWO_PI); ctx.stroke();
        ctx.globalAlpha = 1;
      }
      ctx.fillStyle = '#fff';
      ctx.beginPath(); ctx.arc(p.x, p.y, 6.5, 0, TWO_PI); ctx.fill();
      ctx.fillStyle = color;
      ctx.beginPath(); ctx.arc(p.x, p.y, 4.2, 0, TWO_PI); ctx.fill();
      if (label) {
        ctx.font = '600 12px system-ui, -apple-system, "Segoe UI", sans-serif';
        var w = ctx.measureText(label).width + 14;
        var bx = p.x + 10, by = p.y - 24;
        ctx.fillStyle = 'rgba(6, 20, 60, 0.82)';
        ctx.beginPath();
        if (ctx.roundRect) ctx.roundRect(bx, by, w, 20, 10); else ctx.rect(bx, by, w, 20);
        ctx.fill();
        ctx.fillStyle = '#fff';
        ctx.textBaseline = 'middle';
        ctx.fillText(label, bx + 7, by + 10);
      }
    }

    function drawRoute(cx, cy, radius) {
      if (!route) return;
      var arc = route.arc;
      if (arc) {
        var progress = Math.min(phase, 1);
        var upTo = Math.floor(progress * ARC_POINTS);
        ctx.lineCap = 'round';
        ctx.setLineDash([4, 7]);
        ctx.strokeStyle = 'rgba(255, 255, 255, 0.35)';
        ctx.lineWidth = 2;
        strokeArc(arc, ARC_POINTS, cx, cy, radius);
        ctx.setLineDash([]);
        ctx.strokeStyle = '#ffb703';
        ctx.lineWidth = 3;
        ctx.shadowColor = 'rgba(255, 183, 3, 0.9)';
        ctx.shadowBlur = 10;
        strokeArc(arc, upTo, cx, cy, radius);
        ctx.shadowBlur = 0;

        // the plane
        var i = Math.min(upTo, ARC_POINTS - 1);
        var here = project(arc[i], radius, cx, cy);
        var next = project(arc[i + 1], radius, cx, cy);
        if (here.visible) {
          ctx.save();
          ctx.translate(here.x, here.y);
          ctx.rotate(Math.atan2(next.y - here.y, next.x - here.x));
          ctx.fillStyle = '#fff';
          ctx.shadowColor = 'rgba(255, 255, 255, 0.9)';
          ctx.shadowBlur = 12;
          ctx.beginPath();
          ctx.moveTo(11, 0); ctx.lineTo(-7, -7); ctx.lineTo(-3, 0); ctx.lineTo(-7, 7);
          ctx.closePath(); ctx.fill();
          ctx.restore();
        }
      }
      if (route.origin) pin(route.origin, '#ffffff', route.origin.name, cx, cy, radius, false);
      pin(route.destination, '#ff6b4a', route.destination.name, cx, cy, radius, true);
    }

    function render() {
      var ratio = view.dpr;
      ctx.setTransform(ratio, 0, 0, ratio, 0, 0);
      ctx.clearRect(0, 0, view.width, view.height);
      var cx = view.width / 2;
      var cy = view.height / 2;
      var radius = Math.min(view.width, view.height) / 2 * 0.72;  // leaves room for the glow inside the canvas
      drawBody(cx, cy, radius);
      drawGraticule(cx, cy, radius);
      drawLand(cx, cy, radius);
      drawLimb(cx, cy, radius);
      drawRoute(cx, cy, radius);
      dirty = false;
    }

    // --- motion ---
    function step() {
      var moved = false;
      var now = performance.now();

      if (drag.active) {
        moved = true;
      } else if (Math.abs(drag.vx) > 1e-4 || Math.abs(drag.vy) > 1e-4) {
        view.lon += drag.vx; view.lat = Math.max(-MAX_TILT, Math.min(MAX_TILT, view.lat + drag.vy));
        drag.vx *= 0.94; drag.vy *= 0.94;
        moved = true;
      } else if (target && now - drag.last > 1800) {
        var dLon = shortestAngle(view.lon, target.lon);
        var dLat = target.lat - view.lat;
        if (Math.abs(dLon) > 1e-3 || Math.abs(dLat) > 1e-3) {
          view.lon += dLon * 0.07; view.lat += dLat * 0.07;
          moved = true;
        }
      } else if (!target && !reducedMotion && now - drag.last > 1200) {
        view.lon += AUTO_SPIN;
        moved = true;
      }

      if (route && !reducedMotion) {
        phase += 0.0048;
        if (phase > 1.35) phase = 0;
        moved = true;
      }
      if (moved || dirty) render();
    }

    function loop() {
      if (!running) return;
      step();
      frame = requestAnimationFrame(loop);
    }

    function start() {
      if (running) return;
      running = true;
      frame = requestAnimationFrame(loop);
    }
    function stop() {
      running = false;
      cancelAnimationFrame(frame);
    }

    // --- pointer interaction ---
    function onDown(e) {
      drag.active = true; drag.x = e.clientX; drag.y = e.clientY; drag.vx = 0; drag.vy = 0; drag.last = performance.now();
      canvas.setPointerCapture(e.pointerId);
      canvas.classList.add('grabbing');
    }
    function onMove(e) {
      if (!drag.active) return;
      var dx = e.clientX - drag.x, dy = e.clientY - drag.y;
      drag.x = e.clientX; drag.y = e.clientY;
      var k = 2.4 / Math.min(view.width, view.height);
      view.lon -= dx * k;
      view.lat = Math.max(-MAX_TILT, Math.min(MAX_TILT, view.lat + dy * k));
      drag.vx = -dx * k * 0.6; drag.vy = dy * k * 0.6;
      drag.last = performance.now();
      dirty = true;
      if (reducedMotion) render();
    }
    function onUp(e) {
      if (!drag.active) return;
      drag.active = false; drag.last = performance.now();
      canvas.classList.remove('grabbing');
      try { canvas.releasePointerCapture(e.pointerId); } catch (err) { /* already released */ }
    }
    canvas.addEventListener('pointerdown', onDown);
    canvas.addEventListener('pointermove', onMove);
    canvas.addEventListener('pointerup', onUp);
    canvas.addEventListener('pointercancel', onUp);

    // --- lifecycle ---
    var observer = null;
    if (window.ResizeObserver) {
      observer = new ResizeObserver(function () { resize(); if (reducedMotion) render(); });
      observer.observe(canvas);
    } else {
      window.addEventListener('resize', resize);
    }
    var io = null;
    if (window.IntersectionObserver) {
      io = new IntersectionObserver(function (entries) { entries[0].isIntersecting ? start() : stop(); });
      io.observe(canvas);
    }
    document.addEventListener('visibilitychange', function () { document.hidden ? stop() : start(); });

    resize();
    render();
    if (!reducedMotion) start();

    // --- public API ---
    function point(place) {
      return { name: place.name, lat: place.lat, lon: place.lon, vec: unit(place.lat, place.lon) };
    }

    return {
      /** Show a trip: {origin: {name,lat,lon}|null, destination: {name,lat,lon}} (or null to clear). */
      setRoute: function (value) {
        if (!value || !value.destination || value.destination.lat == null) { this.clearRoute(); return; }
        var destination = point(value.destination);
        var origin = value.origin && value.origin.lat != null ? point(value.origin) : null;
        route = { origin: origin, destination: destination, arc: origin ? arcBetween(origin.vec, destination.vec) : null };
        var focus = toLatLon(origin ? midpoint(origin.vec, destination.vec) : destination.vec);
        target = focus;
        phase = 0;
        drag.last = 0;
        dirty = true;
        if (reducedMotion) { phase = 1; render(); }
      },
      clearRoute: function () {
        route = null; target = null; dirty = true;
        if (reducedMotion) render();
      },
      stop: stop,
      start: start,
      getState: function () {
        return { lonDeg: view.lon / RAD, latDeg: view.lat / RAD, hasRoute: !!route, landDots: land.length / 3, width: view.width, height: view.height };
      }
    };
  }

  root.TravelGlobe = { create: create };
})(typeof window !== 'undefined' ? window : globalThis);
