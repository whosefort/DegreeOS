// Booklet: each .leaf is one sheet. Sheets left of the current page are turned
// around the spine; the next sheet stays underneath. Without JS the cover shows.
for (const book of document.querySelectorAll('[data-book]')) {
  const stage = book.querySelector('.book-stage');
  const leaves = [...book.querySelectorAll('.leaf')];
  const dots = [...book.querySelectorAll('.book-dot')];
  const prev = book.querySelector('[data-prev]');
  const next = book.querySelector('[data-next]');
  const count = book.querySelector('.book-count');
  let index = 0;

  const render = () => {
    leaves.forEach((leaf, i) => {
      const turned = i < index;
      leaf.classList.toggle('is-turned', turned);
      leaf.style.zIndex = String(turned ? i + 1 : leaves.length - i + 1);
      leaf.setAttribute('aria-hidden', String(i !== index));
      leaf.inert = i !== index;
    });
    dots.forEach((dot, i) => dot.setAttribute('aria-current', i === index ? 'step' : 'false'));
    prev.disabled = index === 0;
    next.disabled = index === leaves.length - 1;
    count.textContent = `${index + 1} ${document.documentElement.lang === 'ru' ? 'из' : 'of'} ${leaves.length}`;
  };

  const show = (to, focus) => {
    const target = Math.max(0, Math.min(leaves.length - 1, to));
    if (target === index) return;
    index = target;
    render();
    if (focus) stage.focus({preventScroll: true});
  };

  prev.addEventListener('click', () => show(index - 1, true));
  next.addEventListener('click', () => show(index + 1, true));
  dots.forEach((dot, i) => dot.addEventListener('click', () => show(i, true)));

  stage.addEventListener('keydown', event => {
    if (event.key === 'ArrowRight' || event.key === 'PageDown') {event.preventDefault(); show(index + 1);}
    if (event.key === 'ArrowLeft' || event.key === 'PageUp') {event.preventDefault(); show(index - 1);}
    if (event.key === 'Home') {event.preventDefault(); show(0);}
    if (event.key === 'End') {event.preventDefault(); show(leaves.length - 1);}
  });

  let startX = null;
  stage.addEventListener('pointerdown', event => {
    if (event.pointerType === 'mouse') return;
    startX = event.clientX;
  });
  stage.addEventListener('pointerup', event => {
    if (startX === null) return;
    const delta = event.clientX - startX;
    startX = null;
    if (Math.abs(delta) > 40) show(index + (delta < 0 ? 1 : -1));
  });

  render();
}