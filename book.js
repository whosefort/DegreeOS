// Progressive enhancement: without this script the first page of the passport stays visible.
for (const book of document.querySelectorAll('[data-book]')) {
  const stage = book.querySelector('.pp-stage');
  const leaves = [...book.querySelectorAll('.pp-leaf')];
  const dots = [...book.querySelectorAll('.pp-dot')];
  const prev = book.querySelector('[data-prev]');
  const next = book.querySelector('[data-next]');
  const count = book.querySelector('.pp-count');
  const reduce = matchMedia('(prefers-reduced-motion: reduce)');
  let index = -1;

  const show = (to, focus) => {
    const target = Math.max(0, Math.min(leaves.length - 1, to));
    const from = index;
    if (target === from) return;
    index = target;
    leaves.forEach((leaf, i) => {
      const active = i === index;
      leaf.classList.toggle('is-active', active);
      leaf.classList.toggle('is-before', i < index);
      leaf.setAttribute('aria-hidden', String(!active));
      leaf.inert = !active;
    });
    dots.forEach((dot, i) => {
      dot.setAttribute('aria-current', i === index ? 'step' : 'false');
    });
    prev.disabled = index === 0;
    next.disabled = index === leaves.length - 1;
    count.textContent = `${index + 1} ${document.documentElement.lang === 'ru' ? 'из' : 'of'} ${leaves.length}`;
    if (focus) stage.focus({preventScroll: true});
    if (!reduce.matches && from !== -1) {
      book.classList.toggle('turning-back', index < from);
      book.classList.remove('turning');
      void book.offsetWidth;
      book.classList.add('turning');
    }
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

  show(0);
}
