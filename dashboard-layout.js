(() => {
  'use strict';
  function revealLinkedSection() {
    const target = document.getElementById(location.hash.slice(1));
    if (!target) return;
    let opened = false;
    for (let node = target.parentElement; node; node = node.parentElement) {
      if (node.tagName === 'DETAILS' && !node.open) {
        node.open = true;
        opened = true;
      }
    }
    if (opened) requestAnimationFrame(() => target.scrollIntoView());
  }
  window.addEventListener('hashchange', revealLinkedSection);
  revealLinkedSection();
})();
