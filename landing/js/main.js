(() => {
  "use strict";

  const header   = document.getElementById("site-header");
  const navToggle = document.getElementById("nav-toggle");

  /* ── Sticky header background on scroll ────────────────────────────── */
  const onScroll = () => {
    header.classList.toggle("scrolled", window.scrollY > 24);
  };
  onScroll();
  window.addEventListener("scroll", onScroll, { passive: true });

  /* ── Mobile nav toggle ──────────────────────────────────────────────── */
  navToggle.addEventListener("click", () => {
    const open = header.classList.toggle("nav-open");
    navToggle.classList.toggle("open", open);
    navToggle.setAttribute("aria-expanded", open ? "true" : "false");
    navToggle.setAttribute("aria-label", open ? "Cerrar menú" : "Abrir menú");
  });

  /* ── Smooth scroll for in-page anchors (accounts for fixed header) ──── */
  const HEADER_OFFSET = 84;

  document.querySelectorAll("[data-scroll]").forEach(el => {
    el.addEventListener("click", e => {
      const href = el.getAttribute("href") || "";
      if (!href.startsWith("#")) return;
      const target = document.querySelector(href);
      if (!target) return;
      e.preventDefault();

      header.classList.remove("nav-open");
      navToggle.classList.remove("open");
      navToggle.setAttribute("aria-expanded", "false");

      const top = target.getBoundingClientRect().top + window.scrollY - HEADER_OFFSET;
      window.scrollTo({ top, behavior: "smooth" });
    });
  });

  /* ── Scroll-reveal ──────────────────────────────────────────────────── */
  const revealEls = document.querySelectorAll(".reveal");
  if ("IntersectionObserver" in window) {
    const io = new IntersectionObserver((entries) => {
      entries.forEach(entry => {
        if (entry.isIntersecting) {
          entry.target.classList.add("in-view");
          io.unobserve(entry.target);
        }
      });
    }, { threshold: 0.15, rootMargin: "0px 0px -60px 0px" });
    revealEls.forEach(el => io.observe(el));
  } else {
    revealEls.forEach(el => el.classList.add("in-view"));
  }

  /* ── Direct download trigger ──────────────────────────────────────────
     Every [data-download] button/link starts the installer download
     immediately — no intermediate page. Point INSTALLER_PATH at the real
     file once it's published (see README note in landing/download/). */
  const INSTALLER_PATH = "download/VelaStudio_Installer.exe";
  const INSTALLER_NAME = "VelaStudio_Installer.exe";

  document.querySelectorAll("[data-download]").forEach(el => {
    el.addEventListener("click", e => {
      e.preventDefault();
      const a = document.createElement("a");
      a.href = INSTALLER_PATH;
      a.download = INSTALLER_NAME;
      document.body.appendChild(a);
      a.click();
      a.remove();
    });
  });

  /* ── Footer year ──────────────────────────────────────────────────────*/
  const yearEl = document.getElementById("footer-year");
  if (yearEl) yearEl.textContent = new Date().getFullYear();
})();
