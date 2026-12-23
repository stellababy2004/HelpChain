(function () {
  'use strict';
  function setLang(lang) {
    if (lang !== 'bg' && lang !== 'fr') return;
    document.documentElement.lang = lang;
    document.querySelectorAll('[data-bg][data-fr]').forEach(function (el) {
      el.textContent = el.getAttribute('data-' + lang);
    });
    var offer = document.querySelector('.customer-offer');
    if (offer) offer.setAttribute('href', '/ecole/customer-request?lang=' + lang);
    var parent = document.querySelector('.card.parent .cta');
    if (parent) parent.setAttribute('href', '/parents/?lang=' + lang);
    var teacher = document.querySelector('.card.teacher .cta');
    if (teacher) teacher.setAttribute('href', '/teachers/?lang=' + lang);
    document.querySelectorAll('[data-school-lang]').forEach(function (button) {
      button.setAttribute('aria-pressed', String(button.getAttribute('data-school-lang') === lang));
    });
    try { localStorage.setItem('hc_school_lang', lang); } catch (e) {}
  }
  document.querySelectorAll('[data-school-lang]').forEach(function (button) {
    button.addEventListener('click', function () { setLang(button.getAttribute('data-school-lang')); });
  });
  var selected = new URLSearchParams(location.search).get('lang');
  var saved = 'bg';
  try { saved = localStorage.getItem('hc_school_lang') || 'bg'; } catch (e) {}
  setLang(selected === 'fr' || selected === 'bg' ? selected : saved);
}());
