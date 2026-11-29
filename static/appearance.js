// Apply the browser's saved theme before the first paint.
(() => {
  let preference;
  try { preference = localStorage.getItem("theme"); } catch {}
  const dark = preference === "dark" || (preference === "auto" && matchMedia("(prefers-color-scheme: dark)").matches);
  document.documentElement.dataset.theme = dark ? "dark" : "light";
  document.getElementById("theme-color")?.setAttribute("content", dark ? "#09090b" : "#f4f6f9");
})();
