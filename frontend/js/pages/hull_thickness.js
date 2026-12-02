(function () {
  "use strict";
  var PAGE = "hull_thickness.js";
  var UI = window.DrydockUI;
  function loadRows() {
    return UI.apiGet("/api/thickness").then(function (payload) {
      var items = payload.items || [];
      if (payload.alerts && payload.alerts.length) {
        console.info(PAGE, "alerts", payload.alerts.length);
      }
      return items;
    });
  }
  function render() {
    loadRows().then(function (items) {
      UI.renderTable("data-table", [
        { key: 'ship_name', label: '船名' },
        { key: 'zone_code', label: '测区' },
        { key: 'reading_mm', label: '读数mm' },
        { key: 'min_allow_mm', label: '最小允许' },
        { key: 'verdict', label: '判定' },
      ], items);
    }).catch(function (err) {
      UI.flash(err.message || "加载失败", true);
    });
  }
  // drydock-12：临界样条闸卡（样条值与伴生缺陷详情同窗），主读伴生缺陷正式集合。
  function renderGateBoard() {
    return UI.apiGet("/api/crit-gate/overview").then(function (payload) {
      var merged = Object.assign({}, payload.summary || {}, payload.reconcile || {},
        { bone_signature: payload.bone_signature });
      UI.renderGateSummary("crit-gate-summary", merged);
      UI.renderGateCards("crit-gate-cards", payload.items || []);
    }).catch(function (err) {
      var host = document.getElementById("crit-gate-cards");
      if (host) { host.innerHTML = '<div class="gate-empty">伴生闸卡片加载失败：' + (err.message || err) + "</div>"; }
    });
  }
  function buildForm() {
    var host = document.getElementById("form-fields");
    if (!host) { return; }
    host.innerHTML = "";
    (function () {
      var lbl = document.createElement("label");
      lbl.textContent = "船舶ID ";
      var input = document.createElement("input");
      input.type = "number";
      input.name = "ship_id";
      input.dataset.key = "ship_id";
      lbl.appendChild(input);
      host.appendChild(lbl);
    })();
    (function () {
      var lbl = document.createElement("label");
      lbl.textContent = "测区编码 ";
      var input = document.createElement("input");
      input.type = "text";
      input.name = "zone_code";
      input.dataset.key = "zone_code";
      lbl.appendChild(input);
      host.appendChild(lbl);
    })();
    (function () {
      var lbl = document.createElement("label");
      lbl.textContent = "舷侧 ";
      var input = document.createElement("input");
      input.type = "text";
      input.name = "plate_side";
      input.dataset.key = "plate_side";
      lbl.appendChild(input);
      host.appendChild(lbl);
    })();
    (function () {
      var lbl = document.createElement("label");
      lbl.textContent = "测厚读数 ";
      var input = document.createElement("input");
      input.type = "number";
      input.name = "reading_mm";
      input.dataset.key = "reading_mm";
      lbl.appendChild(input);
      host.appendChild(lbl);
    })();
    (function () {
      var lbl = document.createElement("label");
      lbl.textContent = "最小板厚 ";
      var input = document.createElement("input");
      input.type = "number";
      input.name = "min_allow_mm";
      input.dataset.key = "min_allow_mm";
      lbl.appendChild(input);
      host.appendChild(lbl);
    })();
  }
  function readForm() {
    var data = {};
    document.querySelectorAll("[data-key]").forEach(function (node) {
      var key = node.dataset.key;
      if (node.type === "number") {
        data[key] = Number(node.value);
      } else {
        data[key] = node.value;
      }
    });
    return data;
  }
  document.getElementById("action-form").addEventListener("submit", function (ev) {
    ev.preventDefault();
    var body = readForm();
    UI.apiPost("/api/thickness", body).then(function (resp) {
      var item = resp.item || {};
      if (item.verdict === "临界" && item.companion) {
        UI.flash("临界样条已入账，伴生缺陷行 " + (item.companion.defect_code || item.companion.id) + " 已落库（同窗卡片已刷新）", false);
      } else if (item.verdict === "临界") {
        UI.flash("临界样条已入账，但伴生缺陷建档失败，请查伴生闸", true);
      } else {
        UI.flash("已写入坞检库", false);
      }
      render();
      renderGateBoard();
    }).catch(function (err) {
      UI.flash(err.message, true);
    });
  });
  document.addEventListener('DOMContentLoaded', function () {
    buildForm();
    render();
    renderGateBoard();
  });
})();
