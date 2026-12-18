(() => {
  const canvas = document.getElementById('field');
  const ctx = canvas.getContext('2d');
  if (!ctx || typeof AtlasSphere === 'undefined') return;

  const { V, Q, TAU, random, surface, clamp, ease, mix, ink, createMaterial } = AtlasSphere;
  const { sin, cos, floor, min, max, hypot, PI } = Math;
  const material = createMaterial(ctx);
  const { drawNode, skin } = material;
  const pause = document.querySelector('.motion-control');
  const dock = document.querySelector('.journey-dock');
  const contact = document.getElementById('contact');
  // Use the CSS breakpoint even when a native scrollbar narrows the drawing surface.
  const stacked = matchMedia('(max-width:800px)');
  const narrowGrid = matchMedia('(max-width:719px)');
  const reduced = matchMedia('(prefers-reduced-motion: reduce)');
  const atlas = document.getElementById('atlas-viewport');
  const orientation = { angle: new Q() };
  const pitch = new Q(), vertical = new V(0, 1, 0), horizontal = new V(1, 0, 0);
  const scenes = new Map(Array.from(document.querySelectorAll('[data-scene]'), e => [e.dataset.scene, { e }]));
  // Everything is laid out in document space. The backing store is only as large as the viewport.
  let w, h, scroll, atlasBox, trackPoints, anchors, currentEnd, contactTop, nib;
  let needsLayout = true, paused = false, lost = false, frame = 0, previous, time = 0, renderer;
  const box = e => {
    const r = e.getBoundingClientRect();
    return { x: r.x, y: r.y + scrollY, w: r.width, h: r.height };
  };
  const point = (r, x, y) => [r.x + r.w * x, r.y + r.h * y];
  const visible = (r, pad = 100) => r.y + r.h >= scroll - pad && r.y <= scroll + h + pad;
  const isStill = () => paused || reduced.matches;
  const verdict = document.getElementById('verdict');
  const caseNumber = document.getElementById('receipt-case');
  function showChecks(track, p) {
    // Hold each result for a distinct stretch of scroll. Neither step takes input.
    const phase = !track.pin ? 'both' : p < 56 ? 'sealed' : p < 78 ? 'original' : 'edited';
    if (verdict.dataset.phase !== phase) {
      verdict.dataset.phase = phase;
      caseNumber.textContent = phase === 'edited' ? 'CR-48' : 'CR-47';
    }
    const result = verdict.dataset.checked !== 'true' || !track.pin ? 'neutral' :
      p >= 81 ? 'fail' : p >= 59 && p < 78 ? 'pass' : 'neutral';
    if (verdict.dataset.result !== result) verdict.dataset.result = result;
  }
  const tracks = [...document.querySelectorAll('[data-track]')].map(e => ({
    e, stage: e.querySelector('.chapter-run'),
    cues: [...e.querySelectorAll('[data-cue]')].map(el => ({
      el, times: el.dataset.cue.split(' ').map(Number)
    }))
  }));
  for (const scene of scenes.values()) {
    scene.track = tracks.find(track => track.e.contains(scene.e));
    scene.cue = scene.track.cues.find(cue => cue.el.contains(scene.e));
  }
  const ramp = (p, a, b) => a === b ? 1 : ease((p - a) / (b - a));
  let needsScroll = true;
  function setCues(track, percent) {
    if (track.e.id === 'receipt') showChecks(track, percent);
    if (track.p === percent) return;
    track.p = percent;
    for (const cue of track.cues) {
      const {el, times: [a, b, c, d]} = cue;
      const enter = track.pin ? ramp(percent, a, b) : 1;
      const leave = track.pin && c !== undefined ? ramp(percent, c, d) : 0;
      const level = enter * (1 - leave);
      if (cue.level === level && cue.enter === enter) continue;
      cue.level = level;
      cue.enter = enter;
      el.style.setProperty('--in', enter);
      el.style.setProperty('--out', leave);
      el.style.setProperty('--show', level);
      el.toggleAttribute('data-away', level < .1);
    }
    if (track.e.id === 'policy') track.stage.style.setProperty('--highlight', ramp(percent, 44, 63));
    if (track.e.id === 'handoff') track.stage.style.setProperty('--settle', ramp(percent, 40, 54));
  }

  // A tab or deep link to a source, the verifier or an installation step
  // must reveal the corresponding beat before focus moves on.
  function showTarget(target) {
    const track = tracks.find(t => t.pin && t.e.contains(target));
    if (!track) return;
    const cue = track.cues.findLast(c => c.el.contains(target));
    if (cue && (cue.level < .99 || track.e.id === 'reality')) {
      const percent = track.e.id === 'reality' ? 25 : cue.times[1] + 4;
      scrollTo({top:track.rect.y + track.run * percent / 100, behavior:'instant'});
    }
  }
  document.addEventListener('focusin', e => {
    if (e.target.matches(':focus-visible') || e.target.closest('[data-away]')) showTarget(e.target);
  });
  const locateHash = () => {
    const target = document.getElementById(location.hash.slice(1));
    if (target) showTarget(target);
  };
  addEventListener('hashchange', locateHash);
  addEventListener('load', () => requestAnimationFrame(locateHash));
  function drift(center, limit) {
    if (isStill()) return 0;
    return max(-limit, min(limit, (scroll + h * .5 - center) * .15));
  }

  function layout() {
    needsLayout = false;
    w = canvas.clientWidth;
    h = canvas.clientHeight;
    // Half the backing pixels on phones, plus half the airborne particles and spark lanes.
    const density = min(devicePixelRatio || 1, 1.3) * (w < 600 ? Math.SQRT1_2 : 1);
    const pw = max(1, Math.round(w * density)), ph = max(1, Math.round(h * density));
    if (canvas.width !== pw || canvas.height !== ph) {
      canvas.width = pw;
      canvas.height = ph;
    }
    ctx.setTransform(pw / max(w, 1), 0, 0, ph / max(h, 1), 0, 0);
    // Overlapping shots share a grid cell. Measure their combined height in
    // pinned mode, then fall back to a normal sequence wherever it won't fit.
    const pin = !isStill() && !lost;
    for (const t of tracks) t.e.toggleAttribute('data-pin', pin);
    for (const t of tracks) {
      t.pin = pin && t.stage.offsetHeight <= h + 2;
      if (t.e.parentElement.id === 'install' && narrowGrid.matches) t.pin = false;
    }
    for (const t of tracks) t.e.toggleAttribute('data-pin', t.pin);
    for (const t of tracks) {
      t.rect = box(t.e);
      t.run = t.pin ? max(1, t.rect.h - t.stage.offsetHeight) : 0;
      t.p = null;
    }
    contactTop = box(contact).y;
    atlasBox = box(atlas);
    const radius = min(atlasBox.w * .403, atlasBox.h * .393);
    currentEnd = [atlasBox.x + atlasBox.w * .5, atlasBox.y + atlasBox.h * .5 - radius * .56];

    // Follow the negative space around each chapter and cross between frames.
    const margin = stacked.matches ? 10 : max(26, (w - box(contact).w) * .24);
    const lead = tracks[0], edge = i => [true,true,false,true,false,true,true][i] ? w - margin : margin;
    // Continue the pen stroke at the exact edge where the sticky photo lets go.
    nib = [w - margin, lead.rect.y + lead.rect.h];
    if (lead.pin) {
      const photo = lead.stage.querySelector('.hero-vista');
      const scale = max(photo.clientWidth / 1280, photo.clientHeight / 853);
      const x = photo.offsetLeft + photo.clientWidth / 2 + (617 - 640) * scale;
      const y = photo.offsetTop + (photo.clientHeight - 853 * scale) * (stacked.matches ? .68 : .5) + 501 * scale;
      const bottom = lead.stage.offsetHeight;
      const path = stacked.matches ?
        `M${x},${y} C${x - 14},${y + 22} ${w - margin},${y + 10} ${w - margin},${y + 84} V${bottom}` :
        `M${x},${y} C${x - 48},${y + 70} ${w - margin},${y + 42} ${w - margin},${bottom}`;
      lead.stage.querySelector('.pen-trace path').setAttribute('d', path);
    }
    trackPoints = [nib];
    tracks.forEach(({rect}, i) => {
      if (!i) return;
      trackPoints.push([edge(i), rect.y + min(158, .17 * h)]);
      trackPoints.push([edge(i), rect.y + rect.h - min(134, .13 * h)]);
    });
    trackPoints.push([w - margin, contactTop], [w - margin, contactTop + contact.offsetHeight], currentEnd);
    needsScroll = true;
  }

  function updateScroll() {
    needsScroll = false;
    scroll = scrollY;
    dock.toggleAttribute('data-at-contact', scroll + h >= contactTop);
    for (const t of tracks) {
      setCues(t, t.pin ? 100 * min(1, (scroll - t.rect.y) / t.run) : 100);
    }
    // Read sticky element positions only after a scroll or geometry change.
    for (const scene of scenes.values()) {
      scene.rect = visible(scene.track.rect) ? box(scene.e) : null;
      if (scene.rect && scene.e.dataset.scene === 'seal' && stacked.matches) {
        scene.panel = box(scene.e.nextElementSibling);
      }
      if (scene.rect && scene.e.dataset.scene === 'policy') {
        const [note, policy] = Array.from(scene.e.children, box);
        scene.bridge = stacked.matches ?
          {start: point(note,.5,1), end: point(policy,.5,0)} :
          {start: point(note,1,.5), end: point(policy,0,.5)};
      }
    }
    anchors = trackPoints.map(pt => pt === nib || pt === currentEnd ? pt :
      [pt[0], pt[1] + drift(pt[1], 48)]);
  }

  function reset() {
    ctx.globalAlpha = 1;
    ctx.globalCompositeOperation = 'source-over';
  }

  function stroke(path, color, strength, width = 1) {
    ctx.globalCompositeOperation = 'lighter';
    ctx.globalAlpha = clamp(strength);
    ctx.strokeStyle = ink(color);
    ctx.lineWidth = width;
    ctx.lineCap = 'round';
    ctx.stroke(path);
    reset();
  }

  function filament(path, color, strength, width = 1) {
    stroke(path, color, strength * .075, width * 12);
    stroke(path, color, strength * .22, width * 4);
    stroke(path, color, strength, width);
  }

  const lerpPoint = (a, b, t) => [mix(a[0], b[0], t), mix(a[1], b[1], t)];
  const cubic = ([a, b, c, d], t) => lerpPoint(
    lerpPoint(lerpPoint(a, b, t), lerpPoint(b, c, t), t),
    lerpPoint(lerpPoint(b, c, t), lerpPoint(c, d, t), t), t
  );
  function curve(a, b, bend = .2) {
    const [x, y] = a, dx = b[0] - x, dy = b[1] - y;
    return [a, [x + dx * .28 - dy * bend, y + dy * .28 + dx * bend],
      [x + dx * .68 - dy * bend, y + dy * .68 + dx * bend], b];
  }

  function trace(points, color, power, width = 1) {
    const path = new Path2D();
    path.moveTo(...points[0]);
    path.bezierCurveTo(...points[1], ...points[2], ...points[3]);
    filament(path, color, power, width);
  }

  function bead(x, y, r, color, alpha = 1, spin = 0, active = false) {
    drawNode({ x, y, r, col: color, index: spin, light: .85, lit: true, alpha, active }, time, w < 500);
    reset();
  }

  function orbit(x, y, rx, ry, tilt, color, alpha, start = 0, end = TAU, width = .8) {
    const path = new Path2D();
    path.ellipse(x, y, rx, ry, tilt, start, end);
    stroke(path, color, alpha, width);
  }

  function spark(points, progress, col, opacity = 1, radius = 3.2) {
    const end = clamp(progress), start = max(0, end - .13);
    const path = new Path2D();
    path.moveTo(...cubic(points, start));
    for (let i = 1; i <= 8; i++) path.lineTo(...cubic(points, mix(start, end, i / 8)));
    filament(path, col, .7 * opacity, 1.1);
    bead(...cubic(points, end), radius, col, opacity);
  }

  const drawNetwork = createHandoffArt({ctx, bead, stroke, trace, filament, orbit, spark, curve, cubic, reset, mist});
  const drawReceipt = createReceiptArt({ctx, bead, trace, curve, requestPaint});
  const rand = random(52319);
  const motes = Array.from({ length: 120 }, (_, index) => ({
    u: rand(), v: rand(), r: .4 + rand() ** 3 * 2.4, phase: rand() * TAU,
    color: ['teal', 'ice', 'gold', 'white'][index % 4]
  }));
  const atmosphere = surface(560, 420);
  {
    const ct = atmosphere.getContext('2d');
    for (const [x, y, r, col] of [[288, 187, 235, '#115d50'], [228, 223, 145, '#103745'], [365, 210, 115, '#405631']]) {
      const field = ct.createRadialGradient(x, y, 0, x, y, r);
      field.addColorStop(0, col);
      field.addColorStop(.52, col + '59');
      field.addColorStop(1, col + '00');
      ct.fillStyle = field;
      ct.fillRect(x - r, y - r, r * 2, r * 2);
    }
    for (const p of motes) {
      const x = 25 + p.u * 510, y = 16 + p.v * 390;
      const light = max(0, 1 - hypot((x - 280) / 310, (y - 210) / 225));
      ct.fillStyle = ink(p.color, light * (.16 + .28 * sin(p.phase) ** 2));
      ct.beginPath();
      ct.arc(x, y, p.r * .51, 0, TAU);
      ct.fill();
    }
  }

  function mist(x, y, rx, ry, opacity) {
    ctx.globalAlpha = opacity * .5;
    ctx.drawImage(atmosphere, x - rx, y - ry, rx * 2, ry * 2);
    reset();
  }

  function streamX(y, channel = 0) {
    const i = max(0, min(anchors.length - 2, anchors.findLastIndex(p => p[1] <= y)));
    const [a, ay] = anchors[i], [b, by] = anchors[i + 1];
    const u = clamp((y - ay) / max(1, by - ay));
    const intro = ease((y - nib[1]) / 390);
    const taper = intro * clamp((currentEnd[1] - y) / 325);
    const center = mix(a, b, ease(u));
    return center + taper * channel * min(74, w * .14, center * .68, (w - center) * .68) *
      (.8 * sin(.009 * y - time * .36) + .28 * sin(y * .025 + time * .52 + channel));
  }

  function drawCurrent() {
    const y0 = max(nib[1], scroll - 32), y1 = min(currentEnd[1], scroll + h + 30);
    if (y1 < y0) return;
    const mid = (y0 + y1) / 2;
    mist(streamX(mid), mid, min(650, w), h * .88, .43 * ease((mid - nib[1]) / 450));

    // Low-frequency ribbons give the current body. Fine strands and travelling sparks give it depth.
    const ribbons = w < 600 ? 1 : 2;
    for (let i = -ribbons; i <= ribbons; i++) {
      const channel = i * .38;
      const color = i === 0 ? 'gold' : i % 2 ? 'teal' : 'ice';
      const path = new Path2D();
      path.moveTo(streamX(y0, channel), y0);
      for (let y = y0 + 14; y < y1; y += 14) path.lineTo(streamX(y, channel), y);
      path.lineTo(streamX(y1, channel), y1);
      filament(path, color, i === 0 ? .35 : .13, i === 0 ? 1.05 : .72);
    }

    const dust = new Path2D();
    for (let i = 0; i < (w < 600 ? motes.length / 2 : motes.length); i++) {
      const p = motes[i];
      const y = scroll + ((p.u * 1760 + time * (8 + 16 * p.v) - scroll * (isStill() ? 1 : .85)) % 1760 + 1760) % 1760 - 200;
      if (y > y1 || y < max(nib[1] + 185, y0)) continue;
      const x = mix(p.v * w, streamX(y), .65) + cos(p.phase + time * .27) * 22;
      dust.moveTo(x + p.r * .43, y);
      dust.arc(x, y, p.r * .43, 0, TAU);
      if (i % 11 === 0) bead(x, y, p.r * 1.75, p.color, .55, i);
    }
    ctx.fillStyle = '#9ddbdb65';
    ctx.fill(dust);

    const flow = time * 52;
    for (let lane = 0; lane < (w < 600 ? 1 : 2); lane++) {
      const channel = lane ? -.38 : .38;
      const spacing = 384 + lane * 51, offset = (flow + 123 * lane) % spacing;
      const color = lane % 2 ? 'teal' : 'gold';
      for (let y = floor((y0 - offset) / spacing) * spacing + offset; y <= y1; y += spacing) {
        if (y < y0 || y < nib[1] + 38 || y > currentEnd[1] - 3) continue;
        const path = new Path2D();
        path.moveTo(streamX(y - 36, channel), y - 36);
        path.lineTo(streamX(y - 18, channel), y - 18);
        path.lineTo(streamX(y, channel), y);
        filament(path, color, .64, .75);
        bead(streamX(y, channel), y, 2.3, color, .73, lane);
      }
    }
  }
  function seal(x, y, r, lock, opacity = 1) {
    bead(x, y, r, 'teal', opacity, 4);
    const a = r < 16 ? -.08 : -.08 + .16 * sin(time * .6);
    orbit(x, y, r * 1.17, r * .34, a, 'white', .38 * opacity);
    orbit(x, y, r * 1.24, r * .38, a, 'gold', .9 * opacity, PI, PI + TAU * lock, 1.15);
    orbit(x, y, r * 1.32, r * .42, a, 'gold', .28 * opacity, PI, PI + TAU * lock, 3.5);
    const angle = PI + TAU * lock;
    bead(x + cos(angle) * r * 1.23, y + sin(angle) * r * .38, max(2, r * .115), 'gold', opacity, 1);
  }
  function pane(x, y, width, height, color, radius = 4) {
    const card = new Path2D();
    card.roundRect(x, y, width, height, radius);
    const glass = ctx.createLinearGradient(x, y, x + width, y + height);
    glass.addColorStop(0, '#325a59cf');
    glass.addColorStop(.52, '#10252ce3');
    glass.addColorStop(1, '#061316ef');
    ctx.fillStyle = glass;
    ctx.fill(card);
    stroke(card, color, .64, .8);
    const shine = new Path2D();
    shine.moveTo(x + radius, y + 1);
    shine.lineTo(x + width * .73, y + 1);
    stroke(shine, color, .36, 1);
  }

  function typeLines(x, y, lengths, color, gap = 7) {
    const path = new Path2D();
    lengths.forEach((length, i) => {
      path.moveTo(x, y + i * gap);
      path.lineTo(x + length, y + i * gap);
    });
    stroke(path, color, .34, 1.15);
  }

  // Six illustrations use a common coordinate space while remaining part of the one field.
  const slowSpark = (path, phase) => spark(path, (time * .085 + phase) % 1, 'gold', .74, 3);
  const onboarding = {
    cockpit() {
      pane(-57, -38, 118, 71, 'ice');
      typeLines(-46, -23, [25, 16, 20, 12, 19], 'ice');
      pane(-10, -25, 57, 44, 'teal');
      const path = curve([2, 5], [33, -10], .65);
      trace(path, 'teal', .87);
      slowSpark(path, .13);
      bead(7, 37, 5.6, 'ice', .91);
      orbit(6, 40, 35, 7, 0, 'teal', .45);
    },
    models() {
      for (let i = 0; i < 6; i++) orbit(0, 0, 48, 14 + i * 2, i * .58, i % 2 ? 'teal' : 'ice', .3);
      bead(0, 0, 19, 'teal', .91, 4);
      for (let i = 0; i < 3; i++) {
        const a = .45 + i * TAU / 3;
        const x = cos(a) * 52, y = sin(a) * 31;
        const spoke = curve([x, y], [0, 0], .37);
        trace(spoke, 'gold', .46);
        if (i === 2) slowSpark(spoke, .29);
        bead(x, y, 5 + i, 'gold', .94, i);
      }
    },
    import() {
      pane(-61, -13, 109, 49, 'teal', 6);
      for (let i = 0; i < 3; i++) {
        const y = -38 - i * 3;
        pane(-47 + i * 22, y, 32, 54, i === 2 ? 'gold' : 'ice');
        typeLines(-41 + i * 22, y + 8, [16, 10, 15], i === 2 ? 'gold' : 'ice');
      }
      pane(-55, -4, 110, 40, 'teal', 6);
      const route = curve([38, -18], [63, 23], -.55);
      trace(route, 'gold', .78);
      slowSpark(route, .45);
      bead(64, 24, 8, 'teal', .91);
    },
    inspect() {
      pane(-52, -37, 79, 67, 'ice');
      typeLines(-39, -22, [46, 34, 52, 39, 43, 26], 'ice');
      const x = 14;
      bead(x, -6, 20, 'ice', .65, 3);
      orbit(x, -6, 23, 23, 0, 'teal', .88, 0, TAU, 1.1);
      const witness = curve([x + 14, 11], [58, 34], -.15);
      trace(witness, 'gold', .86, 1.6);
      slowSpark(witness, .61);
      bead(58, 34, 6, 'gold', .9);
    },
    chat() {
      pane(-64, -35, 78, 35, 'ice', 7);
      typeLines(-54, -24, [28, 42, 22], 'ice', 5);
      pane(-11, 0, 77, 37, 'teal', 7);
      typeLines(0, 12, [43, 33, 37], 'teal', 5);
      const bridge = curve([-41, -2], [46, 4], .7);
      trace(bridge, 'teal', .9, 1.17);
      slowSpark(bridge, .77);
      bead(-45, -2, 7, 'ice', .88);
      bead(48, 4, 8, 'teal', .88);
    },
    agents() {
      const points = [[-53, 12], [-16, -24], [24, 18], [58, -16]];
      points.slice(1).forEach((b, i) => {
        const route = curve(points[i], b, i % 2 ? .25 : -.36);
        trace(route, i % 2 ? 'gold' : 'teal', .87, 1.3);
        if (i === 1) slowSpark(route, .93);
      });
      points.forEach(([x, y], i) => bead(x, y, 9.5, i % 2 ? 'ice' : 'teal', .94, i, i === 3));
      seal(24, 18, 12, 1, .7);
      orbit(6, 0, 72, 31, -.22, 'teal', .3);
    }
  };

  function drawOnboarding(r, scene) {
    const [x, y] = point(r, .51, .51), scale = min(r.w / 214, r.h / 117, 1.68);
    mist(x, y, 125 * scale, 68 * scale, .81);
    ctx.save();
    ctx.translate(x, y);
    ctx.scale(scale, scale);
    onboarding[scene]();
    ctx.restore();
  }

  function drawAtlas() {
    if (!visible(atlasBox) || reduced.matches || !skin.naturalWidth) {
      delete atlas.dataset.ready;
      return;
    }
    renderer ??= AtlasSphere.createRenderer(ctx, AtlasSphere.layout(AtlasSphere.buildAtlas()), material);
    const [x, y] = point(atlasBox, .5, .5);
    const r = min(atlasBox.w * .403, atlasBox.h * .393);
    orientation.angle.setFromAxisAngle(vertical, .11 * time);
    orientation.angle.premultiply(pitch.setFromAxisAngle(horizontal, .12 * sin(time * .24)));
    Object.assign(orientation, { x, y, r, small: atlasBox.w < 440 });
    const { projected } = renderer.drawOverview(orientation, time, { clear: false });
    atlas.dataset.ready = 'true';

    // Carry the current across the glass boundary to an actual projected node.
    const entry = [currentEnd[0], currentEnd[1] - r * .42];
    const inlet = projected[AtlasSphere.hero[4]];
    const arc = [entry, [entry[0] + r * .21, entry[1] + r * .25], [inlet.x - r * .22, inlet.y], [inlet.x, inlet.y]];
    if (inlet.z < 0) {
      trace(arc, 'teal', .23);
    } else {
      trace(arc, 'gold', .64, .95);
      spark(arc, (time * .56) % 1, 'gold', .9, 5.3);
    }
  }
  function drawScene(key, scene) {
    const {rect, track, cue} = scene;
    if (!rect || !visible(rect, 24) || !rect.w || !rect.h) return;
    const [x, y] = point(rect, .5, .5);
    // On very short screens let the illustration unfold during its natural
    // passage through the viewport. All copy remains in normal document flow.
    const travel = clamp((scroll + .91 * h - y) / (.47 * h));
    const p = track.pin ? max(0, track.p) : 100;
    const setup = Object.hasOwn(onboarding, key);
    const float = drift(y, min(32, rect.h * .05));
    if (setup) {
      // Canvas artwork sits beneath the transparent grid shells.
      if (cue.level > .001) {
        ctx.save();
        ctx.translate(x, y + float);
        ctx.scale(cue.level, cue.level);
        ctx.translate(-x, -y);
        drawOnboarding(rect, key);
        ctx.restore();
      }
    } else if (['tax', 'handoff', 'line'].includes(key)) {
      if (cue && cue.level < .8) return;
      const at = !track.pin && !isStill() ? travel : key === 'tax' ? clamp((p - 65) / 30) :
        key === 'line' ? clamp((p - 62) / 33) : clamp(p / 37);
      ctx.save();
      ctx.translate(rect.x, rect.y);
      drawNetwork(rect, at, key === 'line', time, key);
      ctx.restore();
    } else if (key === 'seal') {
      const settling = track.pin ? ramp(p, 32, 47) : 1;
      const phase = track.pin ? clamp(p / 65) : isStill() ? 1 : travel;
      const radius = min(rect.w * .35, rect.h * .31, 162);
      const full = min(148, rect.w * .34, h * .15);
      const stackedSeal = stacked.matches && track.pin;
      const cx = stacked.matches ? x : mix(w / 2, x, settling);
      const cy = stackedSeal ? y + (1 - settling) * scene.panel.h * .48 : y;
      drawReceipt(cx, cy, stackedSeal ? mix(full, radius, settling) : radius,
        phase, time, verdict.dataset.result);
    } else if (key === 'question') {
      const amt = ramp(p, 15, 41);
      const start = point(rect, .29, 1.10), end = point(rect, .71, 1.10);
      const arc = curve(start, end, .06);
      if (amt > .01) {
        mist(x, y, rect.w * .42, rect.h * 1.8, .4);
        trace(arc, 'gold', amt * .32);
        spark(arc, amt, 'gold', .86, 4);
        bead(...start, 3, 'ice', .85);
      }
    } else if (key === 'policy' && p > 17) {
      const {start, end} = scene.bridge;
      const arc = curve(start, end, -.09);
      const at = ramp(p, 17, 47);
      trace(arc, 'gold', at * .6);
      spark(arc, at, 'gold', .8, 5);
    }
  }

  function paint(now) {
    frame = 0;
    if (document.hidden || lost) return;
    if (needsLayout) layout();
    if (needsScroll || scroll !== scrollY) updateScroll();
    if (!isStill() && previous !== undefined) time += min(.048, (now - previous) / 1000);
    previous = isStill() ? undefined : now;
    ctx.clearRect(0, 0, w, h);
    ctx.save();
    ctx.translate(0, -scroll);
    drawCurrent();
    for (const [key, scene] of scenes) {
      ctx.save();
      drawScene(key, scene);
      ctx.restore();
    }
    drawAtlas();
    ctx.restore();
    if (!isStill()) requestPaint();
  }

  function requestPaint() {
    if (!frame && !document.hidden && !lost) frame = requestAnimationFrame(paint);
  }
  function invalidate() {
    needsLayout = true;
    requestPaint();
  }
  function updatePlayback() {
    // Switching to linear reading must preserve the visitor's chapter.
    const active = [...tracks.map(t => t.e), contact, atlas].findLast(el =>
      el.getBoundingClientRect().top <= innerHeight * .42);
    const previousTop = active?.getBoundingClientRect().top;
    const track = tracks.find(t => t.e === active);
    const position = track?.p;
    if (track?.pin) track.resumeAt = max(0, min(track.run, -previousTop));
    document.documentElement.toggleAttribute('data-still', isStill());
    pause.hidden = reduced.matches;
    pause.toggleAttribute('data-paused', paused);
    const label = paused ? 'Play motion' : 'Pause motion';
    pause.setAttribute('aria-label', label);
    pause.title = label;
    const initialized = tracks[0].rect;
    layout();
    if (active && initialized) {
      let offset = previousTop;
      let target = active;
      if (track?.pin && track.resumeAt !== undefined && previousTop <= 0) {
        offset = -min(track.run, track.resumeAt);
        delete track.resumeAt;
      } else if (track && !track.pin && track.resumeAt !== undefined) {
        offset = max(-32, previousTop);
        if (active.id === 'reality' && position >= 36) {
          target = active.querySelector(position < 61 ? '.shipment' : '.tax');
          offset = (h - target.offsetHeight) / 2;
        }
      }
      scrollBy({top: target.getBoundingClientRect().top - offset, behavior: 'instant'});
    }
    requestPaint();
  }
  pause.addEventListener('click', () => {
    paused = !paused;
    updatePlayback();
  });
  document.querySelector('.audit-float').addEventListener('click', event => {
    if (event.ctrlKey || event.metaKey || event.altKey || event.shiftKey) return;
    event.preventDefault();
    if (location.hash !== '#contact') history.pushState(null, '', '#contact');
    contact.focus({ preventScroll: true });
    contact.scrollIntoView({ behavior: isStill() ? 'instant' : 'smooth' });
  });
  skin.addEventListener('load', requestPaint, { once: true });
  reduced.addEventListener('change', updatePlayback);
  addEventListener('resize', invalidate, { passive: true });
  addEventListener('scroll', () => {
    needsScroll = true;
    requestPaint();
  }, {passive: true});
  const observer = new ResizeObserver(invalidate);
  observer.observe(document.body);
  for (const t of tracks) observer.observe(t.stage);
  new MutationObserver(() => {
    needsScroll = true;
    requestPaint();
  }).observe(verdict, {attributeFilter:['data-checked']});
  document.fonts.ready.then(invalidate);
  document.addEventListener('visibilitychange', () => {
    previous = undefined;
    requestPaint();
  });
  canvas.addEventListener('contextlost', () => {
    lost = true;
    for (const track of tracks) {
      track.pin = false;
      track.e.removeAttribute('data-pin');
      setCues(track, 100);
    }
    delete atlas.dataset.ready;
  });
  canvas.addEventListener('contextrestored', () => {
    lost = false;
    previous = undefined;
    invalidate();
  });
  updatePlayback();
})();
