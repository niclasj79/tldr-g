// Adapted from the December tree-then-line illustration. Shared topology,
// independent frames. The visitor controls each act through scroll progress.
function createHandoffArt({ctx, bead, stroke, trace, filament, orbit, spark, curve, cubic, reset, mist}) {
  const { TAU, random, clamp, ease, mix } = AtlasSphere;
  const { sin, cos, min, max, hypot, floor, abs, PI } = Math;
  let w, h, time;
  const T = { tree: 0, fail: 3.8, agents: 4.3, people: 5.7, line: 0, arrive: 2.2 };
  // Dead ends, named once the viewer has seen the tree fail. Agent failures first, then people (in quotes: said aloud).
  const DEAD_ENDS = {
    agents: ['re-ran the same search', 'cited a superseded policy', 'asked another agent', 'context limit reached'],
    people: ['\u201cOut of office\u201d', '\u201cShe left in May\u201d', '\u201cAsk legal\u201d', '\u201cIt\u2019s in a deck somewhere\u201d']
  };
  let tags = [];
  function partial(points, from, to, color, power, width = 1) {
    if (to <= from || power <= .002) return;
    const path = new Path2D();
    path.moveTo(...cubic(points, from));
    for (let i = 1; i <= 16; i++) path.lineTo(...cubic(points, mix(from, to, i / 16)));
    filament(path, color, power, width);
  }
  function seal(x, y, r, lock, opacity = 1) {
    bead(x, y, r, 'teal', opacity, 4);
    const a = -.08 + .16 * sin(time * .6);
    orbit(x, y, r * 1.17, r * .34, a, 'white', .38 * opacity);
    orbit(x, y, r * 1.24, r * .38, a, 'gold', .9 * opacity, PI, PI + TAU * lock, 1.15);
    orbit(x, y, r * 1.32, r * .42, a, 'gold', .28 * opacity, PI, PI + TAU * lock, 3.5);
    const angle = PI + TAU * lock;
    bead(x + cos(angle) * r * 1.23, y + sin(angle) * r * .38, max(2, r * .115), 'gold', opacity, 1);
  }
  function deadEnd(x, y, size, strength) {
    if (strength <= .01) return;
    const cross = new Path2D();
    cross.moveTo(x - size, y - size); cross.lineTo(x + size, y + size);
    cross.moveTo(x + size, y - size); cross.lineTo(x - size, y + size);
    filament(cross, 'rose', strength, 1.1);
  }

  const rand = random(3338);
  // Preserve the illustration's seeded arrangement after its original dust pass.
  for (let i = 0; i < 160 * 4; i++) rand();
  // The net: built once, deterministic. Units are aspect-corrected (x spans 0..ASPECT, y spans 0..1).
  const ASPECT = 2.15;
  const nodes = [];
  const SPINE = 9;
  for (let i = 0; i < SPINE; i++) {
    nodes.push({ x: mix(.16, ASPECT - .16, i / (SPINE - 1)) + (rand() - .5) * .03, y: .5 + (rand() - .5) * .05, spine: i });
  }
  for (let tries = 0; nodes.length < 92 && tries < 6000; tries++) {
    const p = { x: .04 + rand() * (ASPECT - .08), y: .05 + rand() * .9 };
    const gap = hypot((p.x - ASPECT / 2) / ASPECT, p.y - .5) < .18 ? .1 : .115;
    if (nodes.every(q => hypot(q.x - p.x, q.y - p.y) > gap)) nodes.push(p);
  }
  const edgeKeys = new Set(), edges = [];
  const addEdge = (i, j) => {
    const key = i < j ? i + ':' + j : j + ':' + i;
    if (edgeKeys.has(key)) return;
    edgeKeys.add(key);
    edges.push([i, j, rand()]);
  };
  nodes.forEach((p, i) => {
    nodes.map((q, j) => [hypot(q.x - p.x, q.y - p.y), j]).filter(([, j]) => j !== i)
      .sort((a, b) => a[0] - b[0]).slice(0, 3).forEach(([d, j]) => { if (d < .32) addEdge(i, j); });
  });
  for (let i = 1; i < SPINE; i++) addEdge(i - 1, i);
  const ambient = edges.filter(([i, j]) => !(nodes[i].spine !== undefined && nodes[j].spine !== undefined && abs(nodes[i].spine - nodes[j].spine) === 1));

  // The tree: one question, searched from scratch. It sprawls, doubles back and never reaches the source.
  const twigs = [];
  const sprout = (from, angle, length, depth, start) => {
    // Searches that run into the frame edge stop short there instead of piling up along it.
    const inside = (len) => {
      const x = from.x + cos(angle) * len, y = from.y + sin(angle) * len;
      return x > .08 && x < ASPECT * .6 && y > .13 && y < .87;
    };
    let shrink = 0;
    while (!inside(length) && shrink < 6) { length *= .72; shrink++; }
    if (!inside(length)) return;
    const to = { x: from.x + cos(angle) * length, y: from.y + sin(angle) * length };
    const leaf = depth === 4 || shrink > 1 || (depth > 1 && rand() < .2);
    twigs.push({ a: from, b: to, depth, start, leaf, bend: (rand() - .5) * .5 });
    if (leaf) return;
    const count = depth < 1 ? 3 : 2 + (rand() < .25 ? 1 : 0);
    for (let k = 0; k < count; k++) {
      const spread = (k - (count - 1) / 2) * (.95 - depth * .1) + (rand() - .5) * .5;
      // Some searches turn back on themselves: the repeated checks.
      const turn = depth > 1 && rand() < .22 ? PI * (.55 + rand() * .3) * (rand() < .5 ? 1 : -1) : 0;
      sprout(to, angle + spread + turn, length * (.74 + rand() * .14), depth + 1, start + .56 + rand() * .18);
    }
  };
  sprout(nodes[0], -.05, .3, 0, 0);

  function place(p, i) {
    const pad = min(w, h) * .07;
    const drift = 2.2 * (p.spine === undefined ? 1 : .45);
    return [pad + (p.x / ASPECT) * (w - pad * 2) + sin(time * .37 + i * 1.7) * drift,
      pad + p.y * (h - pad * 2) + cos(time * .31 + i * 2.3) * drift];
  }

  function pill(x, y, text, alpha, small) {
    if (alpha <= .01) return null;
    ctx.font = `500 ${small ? 10 : 12}px "Geist Mono", ui-monospace, monospace`;
    const tw = ctx.measureText(text).width, pw = tw + 14, ph = small ? 17 : 20;
    const box = new Path2D();
    box.roundRect(x, y - ph / 2, pw, ph, ph / 2);
    ctx.globalAlpha = .9 * alpha;
    ctx.fillStyle = '#0b1417';
    ctx.fill(box);
    reset();
    stroke(box, 'rose', .55 * alpha, .8);
    ctx.globalAlpha = alpha;
    ctx.fillStyle = '#ffc2ba';
    ctx.textBaseline = 'middle';
    ctx.fillText(text, x + 7, y + .5);
    reset();
  }

  // Pick well-spread dead ends for the labels, so no two pills overlap and none leaves the soft frame.
  function layoutTags() {
    const small = w < 600, per = h < 205 ? 1 : small ? 2 : 3;
    ctx.font = `500 ${small ? 10 : 12}px "Geist Mono", ui-monospace, monospace`;
    const still = p => {
      const pad = min(w, h) * .07;
      return [pad + (p.x / ASPECT) * (w - pad * 2), pad + p.y * (h - pad * 2)];
    };
    const leaves = twigs.map((twig, i) => ({ twig, i })).filter(({ twig }) => twig.leaf);
    const order = leaves.map((leaf, k) => ({ ...leaf, key: (k * 7919) % 101 })).sort((a, b) => a.key - b.key);
    const placed = [], used = new Set();
    tags = [];
    for (const kind of ['agents', 'people']) {
      let n = 0;
      for (const { twig, i } of order) {
        if (n >= per || used.has(i)) continue;
        const text = DEAD_ENDS[kind][n];
        const [lx, ly] = still(twig.b);
        const pw = ctx.measureText(text).width + 14, ph = small ? 17 : 20;
        for (const [dx, dy] of [[10, -14], [-10 - pw, -14], [10, 14], [-10 - pw, 14]]) {
          const r = { x: lx + dx, y: ly + dy - ph / 2, w: pw, h: ph };
          const fits = r.x > w * .06 && r.x + r.w < w * .9 && r.y > h * .07 && r.y + r.h < h * .93;
          const clear = placed.every(q => r.x > q.x + q.w + 6 || r.x + r.w + 6 < q.x || r.y > q.y + q.h + 4 || r.y + r.h + 4 < q.y);
          if (!fits || !clear) continue;
          placed.push(r);
          used.add(i);
          tags.push({ kind, k: n, text, i, dx, dy, small });
          n++;
          break;
        }
      }
    }
  }

  const labels = new Map();
  function drawNetwork(rect, progress, isLine, now, frameKey) {
    w = rect.w;
    h = rect.h;
    time = now;
    const t = progress * (isLine ? 3.5 : 7.3);
    const pts = nodes.map(place);
    const netIn = isLine ? 1 : .72;
    mist(w * .5, h * .5, w * .63, h * .85, .72);
    if (netIn > 0) {
      edges.forEach(([i, j, s], k) => {
        const color = s < .14 ? 'gold' : s < .55 ? 'teal' : 'ice';
        trace(curve(pts[i], pts[j], (k % 2 ? .07 : -.07)), color, (.09 + .08 * s) * netIn, .7);
      });
      nodes.forEach((p, i) => {
        if (p.spine !== undefined) return;
        bead(...pts[i], 1.5 + (i % 4) * .55, i % 5 === 0 ? 'gold' : i % 2 ? 'ice' : 'teal', .34 * netIn, i);
      });
      for (let k = 0; k < 2; k++) {
        const [i, j] = ambient[(k * 13 + 5) % ambient.length];
        const phase = (time * (.16 + k * .015) + k * .37) % 1;
        spark(curve(pts[i], pts[j], k % 2 ? .07 : -.07), phase, k % 3 ? 'teal' : 'ice', .3 * netIn, 2);
      }
    }
    if (!isLine) {
      // The source is visible, but disconnected from the failed searches.
      bead(...pts[0], 9, 'ice', .95, 0, true);
      bead(...pts[SPINE - 1], 10, 'gold', .64, 1);
      const cached = labels.get(frameKey);
      if (cached?.w !== w || cached.h !== h) {
        layoutTags();
        labels.set(frameKey, { w, h, tags });
      } else {
        tags = cached.tags;
      }
      const failed = ease((t - T.fail) / .7);
      const toPx = p => p === nodes[0] ? pts[0] : place(p, 7);
      twigs.forEach((twig, i) => {
        const grow = ease(clamp((t - T.tree - twig.start) / .62));
        if (grow <= 0) return;
        const link = curve(toPx(twig.a), toPx(twig.b), twig.bend);
        const power = (.5 - twig.depth * .055);
        partial(link, 0, grow, 'ice', power * (1 - failed * .75), .9);
        partial(link, 0, grow, 'rose', power * failed * 1.25, .9);
        if (twig.leaf && grow >= 1) {
          const [x, y] = toPx(twig.b);
          const pop = ease(clamp((t - T.tree - twig.start - .62) / .3));
          bead(x, y, 2.6, failed > .5 ? 'rose' : 'ice', .7 * pop, i);
          deadEnd(x, y, 4.2, (.25 + .7 * failed) * pop);
        } else if (!twig.leaf && grow >= 1) {
          bead(...toPx(twig.b), 2.2, 'ice', .45 * (1 - failed * .5), i);
        }
        if (grow >= 1 && i % 5 === 0 && failed < 1) {
          spark(link, (t * .55 + i * .23) % 1, 'ice', .5 * (1 - failed), 2.2);
        }
      });
      for (const tag of tags) {
        const at = (tag.kind === 'agents' ? T.agents : T.people) + tag.k * .32;
        const show = ease(clamp((t - at) / .45));
        if (show <= .01) continue;
        const twig = twigs[tag.i];
        const [x, y] = place(twig.b, 7);
        const lead = new Path2D();
        lead.moveTo(x + Math.sign(tag.dx) * 5, y + Math.sign(tag.dy) * 4);
        lead.lineTo(x + tag.dx * .85, y + tag.dy * .7);
        stroke(lead, 'rose', .45 * show, .8);
        pill(x + tag.dx, y + tag.dy, tag.text, show, tag.small);
      }
      return;
    }
    // The line: one short path along edges that already exist.
    const spine = Array.from({ length: SPINE }, (_, i) => pts[i]);
    const links = spine.slice(1).map((b, i) => curve(spine[i], b, i % 2 ? -.05 : .05));
    const reveal = clamp((t - T.line) / 2.3);
    const reach = ease(reveal) * links.length;
    links.forEach((link, i) => {
      trace(link, 'teal', .1 * netIn, .7);
      const lit = clamp(reach - i);
      if (lit > 0) partial(link, 0, lit, i % 2 ? 'gold' : 'ice', .82, 1.35);
    });
    if (reveal > 0 && reveal < 1) {
      const lead = min(links.length - .001, reach), idx = floor(lead);
      bead(...cubic(links[idx], lead - idx), 5.5, 'gold', .95, 2);
    }
    spine.forEach(([x, y], i) => {
      if (i === SPINE - 1) return;
      if (i === 0) return bead(x, y, 9, 'ice', .95, 0, true);
      const on = clamp(reach - i + 1);
      bead(x, y, 4 + on * 1.6, i % 2 ? 'gold' : 'teal', (.4 + .55 * on) * netIn, i);
    });

    // Arrival: the source is signed, and the check keeps travelling the same short line.
    const arrive = ease(clamp((t - T.arrive) / 1.1));
    const last = spine[SPINE - 1];
    const size = clamp(min(w, h) * .055, 13, 24);
    if (arrive > 0) {
      mist(last[0], last[1], size * 4, size * 3, .5 * arrive);
      seal(last[0], last[1], size, arrive, .35 + .65 * arrive);
    } else {
      // During the tree the source is there, but out of reach.
      bead(...last, 9, 'gold', .3 + .2 * netIn, 1);
    }
    if (reveal >= 1) {
      const run = (((time - T.arrive) * .26) % 1 + 1) % 1 * links.length, idx = min(links.length - 1, floor(run));
      spark(links[idx], run - idx, 'gold', .95, 4.2);
    }
  }
  return drawNetwork;
}
