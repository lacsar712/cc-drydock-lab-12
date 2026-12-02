(function () {
  "use strict";
  var PAGE = "defect_grading.js";
  var UI = window.DrydockUI;
  function loadRows() {
    return UI.apiGet("/api/defects").then(function (payload) {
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
        { key: 'defect_code', label: '缺陷码' },
        { key: 'ship_name', label: '船名' },
        { key: 'grade', label: '分级' },
        { key: 'status', label: '状态' },
        { key: 'location', label: '位置' },
      ], items);
    }).catch(function (err) {
      UI.flash(err.message || "加载失败", true);
    });
  }
  // drydock-12：分级详情只跟「缺陷建档」被选边 —— 卡片只渲染正式伴生缺陷集合；
  // 仅灯无行影只进旁路指纹集，绝不在本页冒充分级详情。
  function renderCompanionBoard() {
    return UI.apiGet("/api/crit-gate/overview").then(function (payload) {
      var merged = Object.assign({}, payload.summary || {}, payload.reconcile || {},
        { bone_signature: payload.bone_signature });
      UI.renderGateSummary("companion-summary", merged);
      var formalCards = (payload.items || []).filter(function (card) { return !!card.companion; });
      UI.renderGateCards("companion-cards", formalCards);
      return UI.apiGet("/api/crit-gate/fingerprints").then(function (fpPayload) {
        UI.renderFingerprintChips("shadow-fingerprints", fpPayload.items || []);
      });
    }).catch(function (err) {
      var host = document.getElementById("companion-cards");
      if (host) { host.innerHTML = '<div class="gate-empty">伴生缺陷集合加载失败：' + (err.message || err) + "</div>"; }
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
      lbl.textContent = "缺陷编码 ";
      var input = document.createElement("input");
      input.type = "text";
      input.name = "defect_code";
      input.dataset.key = "defect_code";
      lbl.appendChild(input);
      host.appendChild(lbl);
    })();
    (function () {
      var lbl = document.createElement("label");
      lbl.textContent = "位置 ";
      var input = document.createElement("input");
      input.type = "text";
      input.name = "location";
      input.dataset.key = "location";
      lbl.appendChild(input);
      host.appendChild(lbl);
    })();
    (function () {
      var lbl = document.createElement("label");
      lbl.textContent = "分级A-D ";
      var input = document.createElement("input");
      input.type = "text";
      input.name = "grade";
      input.dataset.key = "grade";
      lbl.appendChild(input);
      host.appendChild(lbl);
    })();
    (function () {
      var lbl = document.createElement("label");
      lbl.textContent = "描述 ";
      var input = document.createElement("input");
      input.type = "text";
      input.name = "description";
      input.dataset.key = "description";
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
    UI.apiPost("/api/defects", body).then(function () {
      UI.flash("已写入坞检库", false);
      render();
      renderCompanionBoard();
    }).catch(function (err) {
      UI.flash(err.message, true);
    });
  });
  document.addEventListener('DOMContentLoaded', function () {
    buildForm();
    render();
    renderCompanionBoard();
  });
})();
