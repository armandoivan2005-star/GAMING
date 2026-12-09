const header = document.querySelector('.site-header');
const reveals = document.querySelectorAll('.reveal');
const themedSections = document.querySelectorAll('[data-theme]');
const navLinks = document.querySelectorAll('[data-section-link]');

const revealObserver = new IntersectionObserver((entries) => {
  entries.forEach((entry) => {
    if (entry.isIntersecting) {
      entry.target.classList.add('visible');
      revealObserver.unobserve(entry.target);
    }
  });
}, { threshold: 0.13 });

reveals.forEach((element) => revealObserver.observe(element));

const sectionObserver = new IntersectionObserver((entries) => {
  entries.forEach((entry) => {
    if (!entry.isIntersecting) return;
    document.body.dataset.activeTheme = entry.target.dataset.theme;
    navLinks.forEach((link) => {
      link.classList.toggle('active', link.dataset.sectionLink === entry.target.id);
    });
  });
}, { rootMargin: '-35% 0px -55% 0px' });

themedSections.forEach((section) => sectionObserver.observe(section));

window.addEventListener('scroll', () => {
  header.classList.toggle('scrolled', window.scrollY > 20);
}, { passive: true });

