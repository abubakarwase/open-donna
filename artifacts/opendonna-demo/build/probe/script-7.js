
/*! artifact-polish · doc.js v1
 * Page behavior for the document layout. No dependencies. Paste after the page content.
 *  - Contents list highlights the section being read.
 *  - A jump from any in-page link washes the target heading once (arrival cue).
 *  - Copy buttons: <button class="btn-text" data-copy="ID">Copy</button> copies #ID.
 *  - Mobile contents (<details class="toc-m">) closes after a pick.
 */
(function () {
  'use strict';
  function each(list, fn) { Array.prototype.forEach.call(list, fn); }

  // Contents: track the reading position
  var links = document.querySelectorAll('.toc a');
  if ('IntersectionObserver' in window && links.length) {
    var byId = {};
    each(links, function (a) { byId[a.getAttribute('href').slice(1)] = a; });
    var io = new IntersectionObserver(function (entries) {
      entries.forEach(function (e) {
        if (!e.isIntersecting || !byId[e.target.id]) return;
        each(links, function (a) { a.removeAttribute('aria-current'); });
        byId[e.target.id].setAttribute('aria-current', 'true');
      });
    }, { rootMargin: '-20% 0px -70% 0px' });
    each(document.querySelectorAll('#summary, main > section[id]'), function (s) { io.observe(s); });
  }
  var tm = document.querySelector('.toc-m');
  if (tm) each(tm.querySelectorAll('a'), function (a) { a.addEventListener('click', function () { tm.open = false; }); });

  // Arrival cue: one wash on the heading reached by a link, never a lasting state
  function flash(id) {
    var t = document.getElementById(id);
    if (!t) return;
    var h = /^H[23]$/.test(t.tagName) ? t : t.querySelector('h2, h3');
    if (!h) return;
    h.classList.remove('arrive');
    void h.offsetWidth;
    h.classList.add('arrive');
    h.addEventListener('animationend', function () { h.classList.remove('arrive'); }, { once: true });
  }
  each(document.querySelectorAll('a[href^="#"]'), function (a) {
    a.addEventListener('click', function () {
      var id = a.getAttribute('href').slice(1);
      if (id) setTimeout(function () { flash(id); }, 320);
    });
  });

  // Copy buttons
  each(document.querySelectorAll('[data-copy]'), function (cb) {
    var src = document.getElementById(cb.getAttribute('data-copy'));
    if (!src) return;
    cb.addEventListener('click', function () {
      var done = function (m) { cb.textContent = m; setTimeout(function () { cb.textContent = 'Copy'; }, 2000); };
      var sel = function () {
        try { var r = document.createRange(); r.selectNodeContents(src); var s = window.getSelection(); s.removeAllRanges(); s.addRange(r); done('Selected'); }
        catch (e) { done('Select to copy'); }
      };
      if (navigator.clipboard && navigator.clipboard.writeText) navigator.clipboard.writeText(src.innerText).then(function () { done('Copied'); }, sel);
      else sel();
    });
  });
})();

