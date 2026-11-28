// Light or dark interface. The choice is kept in this browser; "auto" follows the computer's own setting.
// Loaded in <head> so the page never flashes the wrong colours. Diagrams are not affected: they stay on white paper.
(function () {
  const KEY = "site-analysis-theme";
  const media = window.matchMedia("(prefers-color-scheme: dark)");
  const choice = () => {
    try { return localStorage.getItem(KEY) || "auto"; } catch (e) { return "auto"; }
  };
  function apply() {
    const c = choice();
    const dark = c === "dark" || (c === "auto" && media.matches);
    document.documentElement.dataset.theme = dark ? "dark" : "light";
    document.dispatchEvent(new CustomEvent("themechange", { detail: { dark, choice: c } }));
  }
  window.siteTheme = {
    choice,
    dark: () => document.documentElement.dataset.theme === "dark",
    set(c) {
      try { localStorage.setItem(KEY, c); } catch (e) { /* private browsing: applies to this page only */ }
      apply();
    },
  };
  media.addEventListener("change", apply);
  apply();
})();
