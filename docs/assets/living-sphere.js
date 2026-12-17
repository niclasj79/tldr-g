(() => {
  const scene = document.querySelector('.living-sphere');
  const canvas = scene.querySelector('canvas');
  const ctx = canvas.getContext('2d', { alpha: true });
  if (!ctx) return;

  const pause = scene.querySelector('.sphere-motion');
  const reduced = matchMedia('(prefers-reduced-motion: reduce)');
  const source = new URL('atlas-sphere.js', document.currentScript.src);
  let visible = false;
  let paused = false;
  let lost = false;
  let loading = false;
  let renderer, view, pitch, xAxis, yAxis;
  let time = 0;
  let frame = 0;
  let previous;

  function draw() {
    view.angle.setFromAxisAngle(yAxis, .11 * time);
    view.angle.premultiply(pitch.setFromAxisAngle(xAxis, .12 * Math.sin(.24 * time)));
    view.r = Math.min(.40 * view.w, .385 * view.h) * (1 + .014 * Math.sin(1.25 * time));
    renderer.drawOverview(view, time);
  }

  function resize() {
    if (!renderer?.skin.naturalWidth || lost || !visible) return;
    const { width, height } = canvas.getBoundingClientRect();
    if (!width || !height) return;
    const dpr = Math.min(devicePixelRatio, 1.5);
    const pixelsWide = Math.round(width * dpr);
    const pixelsHigh = Math.round(height * dpr);
    if (canvas.width === pixelsWide && canvas.height === pixelsHigh && scene.dataset.ready) return;
    canvas.width = pixelsWide;
    canvas.height = pixelsHigh;
    ctx.setTransform(pixelsWide / width, 0, 0, pixelsHigh / height, 0, 0);
    Object.assign(view, { w: width, h: height, x: width / 2, y: height / 2, small: width < 440 });
    draw();
    scene.dataset.ready = 'true';
  }

  function tick(now) {
    if (previous !== undefined) time += Math.min(.05, (now - previous) / 1000);
    previous = now;
    draw();
    frame = requestAnimationFrame(tick);
  }

  function updatePlayback() {
    const inView = visible && !document.hidden && !lost;
    if (inView && !reduced.matches && !loading) loadRenderer();
    resize();
    pause.hidden = reduced.matches || !scene.dataset.ready;
    if (inView && !reduced.matches && !paused && scene.dataset.ready) {
      if (!frame) frame = requestAnimationFrame(tick);
    } else {
      cancelAnimationFrame(frame);
      frame = 0;
      previous = undefined;
    }
  }

  function loadRenderer() {
    loading = true;
    const script = document.createElement('script');
    script.src = source;
    script.addEventListener('load', () => {
      const { V, Q, buildAtlas, layout, createRenderer } = AtlasSphere;
      renderer = createRenderer(ctx, layout(buildAtlas()));
      view = { angle: new Q() };
      pitch = new Q();
      xAxis = new V(1, 0, 0);
      yAxis = new V(0, 1, 0);
      renderer.skin.addEventListener('load', updatePlayback, { once: true });
      updatePlayback();
    }, { once: true });
    document.head.append(script);
  }

  new ResizeObserver(updatePlayback).observe(canvas);
  new IntersectionObserver(([entry]) => {
    visible = entry.isIntersecting;
    updatePlayback();
  }).observe(canvas);
  pause.addEventListener('click', () => {
    paused = !paused;
    pause.textContent = paused ? 'Play motion' : 'Pause motion';
    updatePlayback();
  });
  reduced.addEventListener('change', updatePlayback);
  document.addEventListener('visibilitychange', updatePlayback);
  canvas.addEventListener('contextlost', () => {
    lost = true;
    delete scene.dataset.ready;
    updatePlayback();
  });
  canvas.addEventListener('contextrestored', () => {
    lost = false;
    updatePlayback();
  });
})();
