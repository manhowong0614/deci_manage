(() => {
  const interactive = matchMedia('(hover: hover) and (pointer: fine) and (prefers-reduced-motion: no-preference)');
  let hero, cursor, frame;
  function render() {
    frame = 0;
    if (!hero?.isConnected || !cursor || !interactive.matches) return;
    const bounds = hero.getBoundingClientRect();
    if (!bounds.width || !bounds.height) return;
    const offset = (delta, size) => Math.max(0, Math.min(1, delta / size));
    const x = offset(cursor.x - bounds.left, bounds.width);
    const y = offset(cursor.y - bounds.top, bounds.height);
    hero.style.setProperty('--hover-x', `${x * 100}%`);
    hero.style.setProperty('--hover-y', `${y * 100}%`);
    hero.style.setProperty('--portrait-x', `${(x - .5) * 12}px`);
    hero.style.setProperty('--letters-x', `${(x - .5) * 20}px`);
    hero.style.setProperty('--letters-y', `${(y - .5) * 12}px`);
    hero.classList.add('landing-pointer-active');
  }
  function reset() {
    if (frame) cancelAnimationFrame(frame);
    frame = 0;
    hero?.classList.remove('landing-pointer-active');
    hero = cursor = null;
  }
  document.addEventListener('pointermove', event => {
    if (event.pointerType !== 'mouse' || !interactive.matches) return;
    const current = event.target.closest?.('[data-landing-pointer]');
    if (!current) return;
    if (hero && current !== hero) reset();
    hero = current;
    cursor = {x:event.clientX, y:event.clientY};
    if (!frame) frame = requestAnimationFrame(render);
  }, {passive:true});
  document.addEventListener('pointerout', event => {
    if (hero?.contains(event.target) && (!(event.relatedTarget instanceof Node) || !hero.contains(event.relatedTarget))) reset();
  });
  interactive.addEventListener('change', reset);
  document.addEventListener('deyan:course-page', reset);
})();
