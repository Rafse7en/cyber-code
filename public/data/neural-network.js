/**
 * Cyber-Code v10 3D Holographic Geodesic Neural Sphere
 * Visual geometry:
 * - Segmented 3D rotating cyan wireframe lattice shell patches
 * - Triangulated constellation hub network across the sphere surface
 * - Outer radial telemetry ticks projecting from the sphere rim
 * - Dense radiant cyan particle-burst core with additive glow
 * Performance:
 * - Cached CSS tokens (zero 60fps getComputedStyle)
 * - ResizeObserver sizing (zero 60fps getBoundingClientRect)
 * - Additive ('lighter') blending + radial gradient bloom (zero per-node shadowBlur)
 */
(function (global) {
  'use strict';

  const HUB_SPECS = [
    { id: 'nexus', label: 'Nexus Core', lat: 0.05, lon: 0.0, tab: 'chat' },
    { id: 'sec', label: 'sec-default', lat: 0.55, lon: -0.9, tab: 'policy' },
    { id: 'hipaa', label: 'hipaa-default', lat: 0.62, lon: 0.85, tab: 'policy' },
    { id: 'privacy', label: 'privacy', lat: -0.5, lon: -1.1, tab: 'policy' },
    { id: 'diff', label: 'diff.live', lat: -0.42, lon: 1.05, tab: 'mods' },
    { id: 'easel', label: 'easel.svg', lat: -0.82, lon: 0.15, tab: 'easel' },
    { id: 'mcp', label: 'mcp.client', lat: 0.84, lon: -0.1, tab: 'mcp' },
    { id: 'agents', label: 'AGENTS.md', lat: 0.12, lon: -2.2, tab: 'mods' },
    { id: 'tools', label: 'tool.exec', lat: -0.15, lon: 2.3, tab: 'mcp' },
    { id: 'api', label: 'engine.$', lat: 0.35, lon: 2.95, tab: 'api' },
  ];

  function sphToCart(r, lat, lon) {
    const cl = Math.cos(lat);
    return { x: r * cl * Math.cos(lon), y: r * Math.sin(lat), z: r * cl * Math.sin(lon) };
  }

  function createSphereModel() {
    let seed = 3777;
    const rand = () => {
      seed = (seed * 1664525 + 1013904223) >>> 0;
      return seed / 4294967296;
    };

    // 1. Segmented outer curved lattice patches (like Dyson/geodesic grid plates)
    const patchLines = [];
    const latBands = [
      [-1.18, -0.68, 5],
      [-0.58, -0.08, 7],
      [0.08, 0.58, 7],
      [0.68, 1.18, 5],
    ];
    for (const [latMin, latMax, count] of latBands) {
      const stepLon = (Math.PI * 2) / count;
      for (let i = 0; i < count; i++) {
        if (rand() < 0.16) continue; // intentional gaps between armor/grid plates
        const lon0 = i * stepLon + 0.08;
        const lon1 = (i + 1) * stepLon - 0.12;
        const rows = 4;
        const cols = 5;
        // Latitude arcs within patch
        for (let r = 0; r <= rows; r++) {
          const lat = latMin + ((latMax - latMin) * r) / rows;
          const pts = [];
          for (let c = 0; c <= cols; c++) {
            const lon = lon0 + ((lon1 - lon0) * c) / cols;
            pts.push(sphToCart(1.0, lat, lon));
          }
          patchLines.push({ pts, kind: 'lat' });
        }
        // Longitude ribs within patch
        for (let c = 0; c <= cols; c++) {
          const lon = lon0 + ((lon1 - lon0) * c) / cols;
          const pts = [];
          for (let r = 0; r <= rows; r++) {
            const lat = latMin + ((latMax - latMin) * r) / rows;
            pts.push(sphToCart(1.0, lat, lon));
          }
          patchLines.push({ pts, kind: 'lon' });
        }
      }
    }

    // 2. Triangulated geodesic constellation vertices + hub nodes
    const vertices = [];
    HUB_SPECS.forEach((h, idx) => {
      const p = sphToCart(0.95, h.lat, h.lon);
      vertices.push({ ...p, isHub: true, hubIdx: idx, id: h.id, label: h.label, tab: h.tab, phase: rand() * Math.PI * 2 });
    });
    for (let i = 0; i < 42; i++) {
      const u = rand() * 2 - 1;
      const lat = Math.asin(u);
      const lon = rand() * Math.PI * 2;
      const p = sphToCart(0.88 + rand() * 0.1, lat, lon);
      vertices.push({ ...p, isHub: false, hubIdx: i % HUB_SPECS.length, id: `v_${i}`, label: '', tab: '', phase: rand() * Math.PI * 2 });
    }

    // Connect nearby vertices into crisp triangulated constellation mesh
    const meshEdges = [];
    for (let i = 0; i < vertices.length; i++) {
      for (let j = i + 1; j < vertices.length; j++) {
        const a = vertices[i];
        const b = vertices[j];
        const dist = Math.hypot(a.x - b.x, a.y - b.y, a.z - b.z);
        if (dist < 0.68) {
          meshEdges.push({ a: i, b: j, isHubEdge: a.isHub || b.isHub, dist });
        }
      }
    }

    // 3. Outer radial telemetry ticks/spikes
    const spikes = [];
    for (let i = 0; i < 90; i++) {
      const u = rand() * 2 - 1;
      const lat = Math.asin(u);
      const lon = rand() * Math.PI * 2;
      const len = 0.07 + rand() * 0.14;
      spikes.push({
        inner: sphToCart(1.01, lat, lon),
        outer: sphToCart(1.01 + len, lat, lon),
        phase: rand() * Math.PI * 2,
      });
    }

    // 4. Dense central radiant particle cloud + scattered inner cavity sparks
    const coreParticles = [];
    for (let i = 0; i < 420; i++) {
      // Concentrated Gaussian-like burst near center (r in 0..0.38) + sparse halo up to 0.85
      const u = rand() * 2 - 1;
      const lat = Math.asin(u);
      const lon = rand() * Math.PI * 2;
      const isBurst = i < 290;
      const r = isBurst ? Math.pow(rand(), 1.65) * 0.36 : 0.34 + rand() * 0.52;
      const p = sphToCart(r, lat, lon);
      coreParticles.push({
        ...p,
        r,
        size: isBurst ? 1.0 + rand() * 1.6 : 0.7 + rand() * 1.1,
        alpha: isBurst ? 0.55 + rand() * 0.45 : 0.2 + rand() * 0.45,
        phase: rand() * Math.PI * 2,
        isBurst,
      });
    }

    return { patchLines, vertices, meshEdges, spikes, coreParticles };
  }

  function readTokens(canvas) {
    const cs = getComputedStyle(document.documentElement);
    const canvasStyle = getComputedStyle(canvas);
    const get = (name, fallback) => cs.getPropertyValue(name).trim() || fallback;
    const isLight = document.documentElement.getAttribute('data-theme') === 'light';
    return {
      isLight,
      bg: isLight ? get('--surface-inset', '#e2ecf4') : '#020508',
      cyan: isLight ? get('--neural-cyan', '#0e7490') : '#00f0ff',
      cyanDim: isLight ? '#0e7490' : '#0891b2',
      magenta: get('--neural-magenta', '#e879f9'),
      emerald: get('--neural-emerald', '#34d399'),
      textPrimary: get('--text-primary', '#e6f7ff'),
      font: `${canvasStyle.fontSize || '11px'} ${canvasStyle.fontFamily || 'monospace'}`,
    };
  }

  function attachNeuralCore(options) {
    const canvas = options.canvas;
    const statusEl = options.statusEl;
    const metricsEl = options.metricsEl;
    const onHubSelect = options.onHubSelect || null;
    const ctx = canvas.getContext('2d');
    const model = createSphereModel();

    let tokens = readTokens(canvas);
    let cssW = 280;
    let cssH = 280;
    let dpr = window.devicePixelRatio || 1;
    let rafId = null;
    let mode = 'idle';
    let paused = false;
    let rotY = 0.4;
    let rotX = 0.28;
    let lastTime = performance.now();
    let activeHubIndex = 0;
    let hoveredHubIndex = -1;
    let cycleTimers = [];
    let projectedHubs = [];

    const prefersReduced = () =>
      typeof window.matchMedia === 'function' &&
      window.matchMedia('(prefers-reduced-motion: reduce)').matches;

    function syncSize() {
      const rect = canvas.getBoundingClientRect();
      cssW = Math.max(200, Math.round(rect.width || 280));
      cssH = Math.max(200, Math.round(rect.height || 280));
      dpr = window.devicePixelRatio || 1;
      if (canvas.width !== cssW * dpr || canvas.height !== cssH * dpr) {
        canvas.width = cssW * dpr;
        canvas.height = cssH * dpr;
      }
    }

    if (typeof ResizeObserver === 'function') {
      const ro = new ResizeObserver(() => {
        syncSize();
        draw(performance.now());
      });
      ro.observe(canvas);
    }
    syncSize();

    function project3D(pt, cy, cx, R, sinY, cosY, sinX, cosX) {
      // Rotate around Y then X
      const x1 = pt.x * cosY - pt.z * sinY;
      const z1 = pt.x * sinY + pt.z * cosY;
      const y2 = pt.y * cosX - z1 * sinX;
      const z2 = pt.y * sinX + z1 * cosX;
      const persp = 2.8 / (2.8 - z2 * 0.65);
      return {
        x: cx + x1 * R * persp,
        y: cy + y2 * R * persp,
        z: z2,
        scale: persp,
      };
    }

    function resolveTopicHub(topic) {
      const q = String(topic || '').replace('/', '').toLowerCase();
      if (!q) return 0;
      const found = HUB_SPECS.findIndex((h) => h.id.includes(q) || h.label.toLowerCase().includes(q));
      if (found >= 0) return found;
      if (q.includes('mcp') || q.includes('tool')) return 6;
      if (q.includes('policy') || q.includes('sec')) return 1;
      return 0;
    }

    function draw(now) {
      const dt = Math.min(0.05, Math.max(0.001, (now - lastTime) / 1000));
      lastTime = now;

      if (!paused && !prefersReduced()) {
        const speedY = mode === 'thinking' ? 0.68 : mode === 'outputting' ? 0.92 : 0.18;
        const speedX = mode === 'thinking' ? 0.16 : 0.05;
        rotY += speedY * dt;
        rotX = 0.25 + Math.sin(now * 0.00045) * 0.22 + speedX * Math.sin(now * 0.001) * 0.1;
      }

      const sinY = Math.sin(rotY);
      const cosY = Math.cos(rotY);
      const sinX = Math.sin(rotX);
      const cosX = Math.cos(rotX);

      ctx.save();
      ctx.scale(dpr, dpr);

      // Deep space void background matching reference
      ctx.fillStyle = tokens.bg;
      ctx.fillRect(0, 0, cssW, cssH);

      const cx = cssW / 2;
      const cy = cssH / 2;
      const R = Math.min(cssW, cssH) * 0.39;

      const primaryColor =
        mode === 'thinking' ? tokens.cyan : mode === 'outputting' ? tokens.cyan : tokens.cyan;
      const accentColor =
        mode === 'thinking' ? tokens.magenta : mode === 'outputting' ? tokens.emerald : tokens.cyan;

      if (!tokens.isLight) {
        ctx.globalCompositeOperation = 'lighter';
      }

      // 1. Segmented curved wireframe lattice patches
      ctx.lineWidth = 0.65;
      for (const line of model.patchLines) {
        ctx.beginPath();
        let avgZ = 0;
        for (let i = 0; i < line.pts.length; i++) {
          const p = project3D(line.pts[i], cy, cx, R, sinY, cosY, sinX, cosX);
          avgZ += p.z;
          if (i === 0) ctx.moveTo(p.x, p.y);
          else ctx.lineTo(p.x, p.y);
        }
        avgZ /= line.pts.length;
        const depthAlpha = Math.max(0.08, Math.min(0.52, (avgZ + 1.15) * 0.25));
        ctx.strokeStyle = tokens.cyanDim;
        ctx.globalAlpha = mode === 'idle' ? depthAlpha : Math.min(0.75, depthAlpha * 1.45);
        ctx.stroke();
      }

      // 2. Outer radial spikes / data ticks
      ctx.lineWidth = 0.9;
      for (const sp of model.spikes) {
        const p1 = project3D(sp.inner, cy, cx, R, sinY, cosY, sinX, cosX);
        const p2 = project3D(sp.outer, cy, cx, R, sinY, cosY, sinX, cosX);
        // Emphasize silhouette/limb spikes just like reference
        const rimFactor = 1 - Math.abs(p1.z);
        if (rimFactor < 0.25) continue;
        const flicker = 0.55 + 0.45 * Math.sin(now * 0.004 + sp.phase);
        ctx.strokeStyle = mode === 'outputting' && flicker > 0.85 ? accentColor : primaryColor;
        ctx.globalAlpha = rimFactor * flicker * (mode === 'idle' ? 0.55 : 0.88);
        ctx.beginPath();
        ctx.moveTo(p1.x, p1.y);
        ctx.lineTo(p2.x, p2.y);
        ctx.stroke();
      }

      // 3. Project constellation vertices & draw triangulated wireframe mesh
      const projVerts = model.vertices.map((v) => project3D(v, cy, cx, R, sinY, cosY, sinX, cosX));
      projectedHubs = projVerts.slice(0, HUB_SPECS.length);

      for (const e of model.meshEdges) {
        const a = projVerts[e.a];
        const b = projVerts[e.b];
        const avgZ = (a.z + b.z) * 0.5;
        const alpha = Math.max(0.07, Math.min(0.72, (avgZ + 1.1) * 0.34));
        const isActiveEdge = e.a === activeHubIndex || e.b === activeHubIndex;
        ctx.strokeStyle = isActiveEdge && mode !== 'idle' ? accentColor : primaryColor;
        ctx.lineWidth = e.isHubEdge ? 0.95 : 0.55;
        ctx.globalAlpha = isActiveEdge ? Math.min(0.95, alpha * 1.5) : alpha;
        ctx.beginPath();
        ctx.moveTo(a.x, a.y);
        ctx.lineTo(b.x, b.y);
        ctx.stroke();
      }

      // Vertex nodes
      for (let i = 0; i < projVerts.length; i++) {
        const p = projVerts[i];
        const v = model.vertices[i];
        const depthAlpha = Math.max(0.18, Math.min(1, (p.z + 1.15) * 0.52));
        const rad = v.isHub ? 2.4 * p.scale : 1.15 * p.scale;
        ctx.fillStyle = i === activeHubIndex || i === hoveredHubIndex ? accentColor : primaryColor;
        ctx.globalAlpha = depthAlpha;
        ctx.beginPath();
        ctx.arc(p.x, p.y, rad, 0, Math.PI * 2);
        ctx.fill();
      }

      // 4. Radiant central plasma / particle-burst core
      const pulse = 1 + Math.sin(now * (mode === 'idle' ? 0.0025 : 0.009)) * (mode === 'idle' ? 0.06 : 0.14);
      const coreGrad = ctx.createRadialGradient(cx, cy, 1, cx, cy, R * 0.44 * pulse);
      coreGrad.addColorStop(0, tokens.isLight ? 'rgba(14,116,144,0.85)' : 'rgba(180,255,255,0.95)');
      coreGrad.addColorStop(0.32, tokens.isLight ? 'rgba(14,116,144,0.45)' : 'rgba(0,240,255,0.72)');
      coreGrad.addColorStop(0.68, tokens.isLight ? 'rgba(14,116,144,0.12)' : 'rgba(0,210,245,0.18)');
      coreGrad.addColorStop(1, 'rgba(0,0,0,0)');
      ctx.globalAlpha = 1;
      ctx.fillStyle = coreGrad;
      ctx.beginPath();
      ctx.arc(cx, cy, R * 0.46 * pulse, 0, Math.PI * 2);
      ctx.fill();

      // 420 dense sparkling core & inner-cavity particles
      const swirl = now * (mode === 'thinking' ? 0.0022 : mode === 'outputting' ? 0.003 : 0.0005);
      const sSin = Math.sin(swirl);
      const sCos = Math.cos(swirl);
      for (const pt of model.coreParticles) {
        const rx = pt.x * sCos - pt.z * sSin;
        const rz = pt.x * sSin + pt.z * sCos;
        const exp = mode === 'outputting' && pt.isBurst ? 1.12 : 1.0;
        const p = project3D({ x: rx * exp, y: pt.y * exp, z: rz * exp }, cy, cx, R, sinY, cosY, sinX, cosX);
        const tw = 0.65 + 0.35 * Math.sin(now * 0.006 + pt.phase);
        ctx.fillStyle = !pt.isBurst && mode === 'thinking' && tw > 0.9 ? accentColor : primaryColor;
        ctx.globalAlpha = Math.min(1, pt.alpha * tw);
        ctx.fillRect(p.x - pt.size * 0.5, p.y - pt.size * 0.5, pt.size, pt.size);
      }

      // 5. Crisp label for hovered/selected hub
      ctx.globalCompositeOperation = 'source-over';
      const labelIdx = hoveredHubIndex >= 0 ? hoveredHubIndex : activeHubIndex;
      const hp = projectedHubs[labelIdx];
      const hubSpec = HUB_SPECS[labelIdx];
      if (hp && hubSpec) {
        ctx.font = tokens.font;
        ctx.textBaseline = 'middle';
        const tw = ctx.measureText(hubSpec.label).width;
        const lx = hp.x + 8 + tw > cssW - 6 ? hp.x - tw - 8 : hp.x + 8;
        ctx.fillStyle = tokens.bg;
        ctx.globalAlpha = 0.85;
        ctx.fillRect(lx - 3, hp.y - 7, tw + 6, 14);
        ctx.globalAlpha = 1;
        ctx.fillStyle = tokens.textPrimary;
        ctx.fillText(hubSpec.label, lx, hp.y);
      }

      ctx.restore();

      const fluxPct = mode === 'outputting' ? 92 : mode === 'thinking' ? 74 : 28;
      if (statusEl) {
        statusEl.textContent = paused
          ? 'Paused'
          : mode === 'thinking'
            ? 'Thinking'
            : mode === 'outputting'
              ? 'Responding'
              : 'Active';
        statusEl.className = paused
          ? 'badge'
          : mode === 'thinking'
            ? 'badge badge-thinking'
            : mode === 'outputting'
              ? 'badge badge-success'
              : 'badge badge-accent';
      }
      if (metricsEl) {
        const cur = HUB_SPECS[labelIdx] || HUB_SPECS[0];
        metricsEl.textContent = `Activity: ${fluxPct}% | Focus: ${cur.label}`;
      }

      if (!paused && !prefersReduced()) {
        rafId = requestAnimationFrame(draw);
      } else {
        rafId = null;
      }
    }

    function setMode(nextMode, topic = '') {
      mode = nextMode;
      if (topic) activeHubIndex = resolveTopicHub(topic);
      if (rafId === null && !paused && !prefersReduced()) {
        lastTime = performance.now();
        rafId = requestAnimationFrame(draw);
      } else if (paused || prefersReduced()) {
        draw(performance.now());
      }
    }

    function runThoughtCycle(topic = '', onThinkingDone = null) {
      cycleTimers.forEach((id) => clearTimeout(id));
      cycleTimers = [];
      setMode('thinking', topic);
      cycleTimers.push(
        setTimeout(() => {
          if (onThinkingDone) onThinkingDone();
          setMode('outputting', topic);
        }, 700),
        setTimeout(() => {
          setMode('idle', topic);
        }, 1600),
      );
    }

    function findNearestHub(clientX, clientY) {
      const rect = canvas.getBoundingClientRect();
      const mx = clientX - rect.left;
      const my = clientY - rect.top;
      let best = -1;
      let bestDist = 22;
      projectedHubs.forEach((p, idx) => {
        const d = Math.hypot(mx - p.x, my - p.y);
        if (d < bestDist) {
          bestDist = d;
          best = idx;
        }
      });
      return best;
    }

    canvas.addEventListener('mousemove', (e) => {
      hoveredHubIndex = findNearestHub(e.clientX, e.clientY);
    });
    canvas.addEventListener('mouseleave', () => {
      hoveredHubIndex = -1;
    });
    canvas.addEventListener('click', (e) => {
      const hit = findNearestHub(e.clientX, e.clientY);
      const idx = hit >= 0 ? hit : activeHubIndex;
      activeHubIndex = idx;
      const hub = HUB_SPECS[idx];
      if (onHubSelect) onHubSelect(hub);
      runThoughtCycle(hub.id);
    });

    if (!prefersReduced()) {
      rafId = requestAnimationFrame(draw);
    } else {
      draw(performance.now());
    }

    return {
      hubs: HUB_SPECS,
      setMode,
      runThoughtCycle,
      selectHub(hubId) {
        activeHubIndex = resolveTopicHub(hubId);
        draw(performance.now());
      },
      setPaused(val) {
        paused = Boolean(val);
        if (!paused && !prefersReduced() && rafId === null) {
          lastTime = performance.now();
          rafId = requestAnimationFrame(draw);
        } else {
          draw(performance.now());
        }
      },
      refreshTokens() {
        tokens = readTokens(canvas);
        draw(performance.now());
      },
    };
  }

  global.CYBER_NEURAL_CORE = { attachNeuralCore };
})(window);
