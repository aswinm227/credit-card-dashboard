(function () {
  var root = document.getElementById("report-root");
  if (!root) return;
  var charts = {};
  var C = ["#0b5c5a", "#b86e00", "#2b5fa8", "#6a4aa0", "#1e7a4c", "#b3261e", "#7a8b99", "#c24d86", "#3f8f9e", "#8a6d3b", "#4b6cb7", "#5d6b76"];
  function draw(id, type, labels, datasets, opts) {
    if (charts[id]) charts[id].destroy();
    charts[id] = new Chart(document.getElementById(id), {
      type: type, data: {labels: labels, datasets: datasets},
      options: Object.assign({responsive: true, maintainAspectRatio: false}, opts || {})
    });
  }
  function load() {
    var q = new URLSearchParams(new FormData(document.getElementById("report-filters"))).toString();
    fetch(root.dataset.url + "?" + q, {credentials: "same-origin"}).then(function (r) { return r.json(); }).then(function (d) {
      document.getElementById("ytd").textContent = "₹" + d.ytd.toLocaleString("en-IN", {minimumFractionDigits: 2});
      draw("c-monthly", "bar", d.months, [{label: "Billed (₹)", data: d.monthly_bills, backgroundColor: C[0]}]);
      draw("c-outstanding", "line", d.months, [{label: "Outstanding (₹)", data: d.outstanding, borderColor: C[5], tension: .2}]);
      draw("c-trend", "line", d.txn_months, [{label: "Spending (₹)", data: d.txn_month_values, borderColor: C[2], tension: .2}]);
      draw("c-fees", "bar", d.months, [{label: "Interest", data: d.interest, backgroundColor: C[5]}, {label: "Fees", data: d.fees, backgroundColor: C[1]}]);
      draw("c-bank", "bar", d.bank.labels, [{label: "Spending (₹)", data: d.bank.values, backgroundColor: C[0]}]);
      draw("c-card", "bar", d.card.labels, [{label: "Spending (₹)", data: d.card.values, backgroundColor: C[2]}], {indexAxis: "y"});
      draw("c-category", "doughnut", d.category.labels, [{data: d.category.values, backgroundColor: C}]);
      var tb = document.getElementById("pay-rows"); tb.textContent = "";
      d.payments.forEach(function (p) {
        var tr = document.createElement("tr");
        [p.date, p.card, "₹" + p.amount.toLocaleString("en-IN", {minimumFractionDigits: 2}), p.ref].forEach(function (v) {
          var td = document.createElement("td"); td.textContent = v; tr.appendChild(td);
        });
        tb.appendChild(tr);
      });
      if (!d.payments.length) { var tr = document.createElement("tr"), td = document.createElement("td"); td.colSpan = 4; td.className = "text-muted"; td.textContent = "No payments recorded for this filter."; tr.appendChild(td); tb.appendChild(tr); }
    });
  }
  document.getElementById("report-filters").addEventListener("change", load);
  document.querySelectorAll("[data-export]").forEach(function (a) {
    a.addEventListener("click", function () {
      var q = new URLSearchParams(new FormData(document.getElementById("report-filters"))).toString();
      a.href = a.dataset.export + (a.dataset.export.indexOf("?") > -1 ? "&" : "?") + q;
    });
  });
  load();
})();
