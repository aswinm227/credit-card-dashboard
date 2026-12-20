document.addEventListener("click", function (e) {
  var el = e.target.closest("[data-confirm]");
  if (el && !window.confirm(el.getAttribute("data-confirm"))) { e.preventDefault(); e.stopPropagation(); }
}, true);
document.addEventListener("submit", function (e) {
  var f = e.target;
  var btn = f.querySelector("[data-busy]");
  if (btn && !e.defaultPrevented) {
    btn.classList.add("busy"); btn.setAttribute("aria-busy", "true");
    var s = btn.querySelector(".spinner-inline"); if (s) s.style.display = "inline-block";
  }
});
(function pollSync() {
  var el = document.getElementById("sync-state");
  if (!el || el.dataset.running !== "1") return;
  var t = setInterval(function () {
    fetch(el.dataset.url, {credentials: "same-origin"}).then(function (r) { return r.json(); }).then(function (d) {
      if (!d.running) { clearInterval(t); window.location.reload(); }
    }).catch(function () { clearInterval(t); });
  }, 2500);
})();
document.querySelectorAll("[data-autosubmit]").forEach(function (el) {
  el.addEventListener("change", function () { el.form.submit(); });
});
