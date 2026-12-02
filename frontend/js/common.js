(function () {
  "use strict";

  var NAV = [
    { href: "/ships", label: "船名册" },
    { href: "/dock-intake", label: "进坞申请" },
    { href: "/hull-thickness", label: "船体测厚" },
    { href: "/defect-grading", label: "缺陷分级" },
    { href: "/repair-orders", label: "修复工单" },
    { href: "/seaworth-cert", label: "适航放行证" },
    { href: "/detention-vault", label: "扣留匣" },
    { href: "/exit-survey", label: "出坞贯验" },
  ];

  function currentPath() {
    return window.location.pathname.replace(/\/$/, "") || "/ships";
  }

  function buildRail(activeHref) {
    var ul = document.createElement("ul");
    ul.className = "rail-list";
    NAV.forEach(function (item) {
      var li = document.createElement("li");
      var a = document.createElement("a");
      a.href = item.href;
      a.textContent = item.label;
      if (item.href === activeHref) {
        a.classList.add("active");
      }
      li.appendChild(a);
      ul.appendChild(li);
    });
    var aside = document.getElementById("rail-nav");
    if (aside) {
      aside.innerHTML = "";
      var brand = document.createElement("div");
      brand.className = "rail-brand";
      brand.innerHTML = "<span>坞检台</span><small>steel-blue rail</small>";
      aside.appendChild(brand);
      aside.appendChild(ul);
      var foot = document.createElement("div");
      foot.className = "rail-foot";
      foot.innerHTML = '<a href="/logout">退出登录</a>';
      aside.appendChild(foot);
    }
  }

  function apiGet(url) {
    return fetch(url, { credentials: "same-origin" }).then(function (res) {
      if (!res.ok) {
        throw new Error("请求失败 " + res.status);
      }
      return res.json();
    });
  }

  function apiPost(url, body) {
    return fetch(url, {
      method: "POST",
      credentials: "same-origin",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body || {}),
    }).then(function (res) {
      return res.json().then(function (data) {
        if (!res.ok) {
          var msg = (data && data.error) || "写入被拒绝";
          throw new Error(msg);
        }
        return data;
      });
    });
  }

  function statusPill(text) {
    var span = document.createElement("span");
    span.className = "pill";
    span.textContent = text || "";
    return span;
  }

  function renderTable(targetId, columns, rows) {
    var host = document.getElementById(targetId);
    if (!host) {
      return;
    }
    var table = document.createElement("table");
    table.className = "data-table";
    var thead = document.createElement("thead");
    var hr = document.createElement("tr");
    columns.forEach(function (col) {
      var th = document.createElement("th");
      th.textContent = col.label;
      hr.appendChild(th);
    });
    thead.appendChild(hr);
    table.appendChild(thead);
    var tbody = document.createElement("tbody");
    rows.forEach(function (row) {
      var tr = document.createElement("tr");
      columns.forEach(function (col) {
        var td = document.createElement("td");
        var val = row[col.key];
        if (col.render) {
          td.appendChild(col.render(val, row));
        } else {
          td.textContent = val == null ? "" : String(val);
        }
        tr.appendChild(td);
      });
      tbody.appendChild(tr);
    });
    table.appendChild(tbody);
    host.innerHTML = "";
    host.appendChild(table);
  }

  function flash(msg, isErr) {
    var bar = document.getElementById("flash-bar");
    if (!bar) {
      return;
    }
    bar.textContent = msg;
    bar.className = "flash-bar " + (isErr ? "flash-err" : "flash-ok");
    bar.classList.remove("hidden");
    window.setTimeout(function () {
      bar.classList.add("hidden");
    }, 4200);
  }

  // ===== drydock-12 临界测厚伴生缺陷闸：样条值与缺陷详情同窗卡片 =====
  function gateEl(tag, cls, text) {
    var node = document.createElement(tag);
    if (cls) { node.className = cls; }
    if (text != null) { node.textContent = text; }
    return node;
  }

  function renderGateSummary(targetId, summary) {
    var host = document.getElementById(targetId);
    if (!host || !summary) { return; }
    var parts = [];
    parts.push("骨签 " + (summary.bone_signature || "drydock-12-临界测厚伴生缺陷闸"));
    if (typeof summary.total === "number") {
      parts.push("闸卡 " + summary.total + " 张");
      parts.push("伴生已建档 " + summary.green + " 张");
      parts.push("仅灯无行 " + summary.breach + " 张");
    }
    if (typeof summary.checked === "number") {
      parts.push("边表↔主表对账 -12：快照 " + summary.checked +
        " / 正式配对 " + summary.paired + " / 未配对 " + summary.breach_count);
    }
    host.innerHTML = "";
    host.appendChild(gateEl("span", summary.ok ? "gate-ok-text" : "gate-bad-text",
      summary.ok ? "闸对账全绿：每张临界样条都有正式伴生缺陷行。"
                 : "闸对账有红口：存在仅灯无行/未配对影，禁止以预警条顶替分级详情。"));
    host.appendChild(document.createTextNode("　" + parts.join("　｜　")));
  }

  function renderGateCards(targetId, cards) {
    var host = document.getElementById(targetId);
    if (!host) { return; }
    host.innerHTML = "";
    if (!cards || !cards.length) {
      host.appendChild(gateEl("div", "gate-empty", "暂无临界样条闸卡（临界样条入账后将在此同窗呈现样条值与伴生缺陷详情）"));
      return;
    }
    cards.forEach(function (card) {
      var sample = card.sample || {};
      var art = gateEl("article", "dd12-gate-card " + (card.green ? "is-ok" : "is-breach"));

      var head = gateEl("div", "gate-card-head");
      var titleBox = gateEl("div");
      titleBox.appendChild(gateEl("div", "gate-card-title",
        (card.ship_name || ("船舶#" + card.ship_id)) + " · " + (sample.zone_code || card.gate_key)));
      titleBox.appendChild(gateEl("div", "gate-card-sub", "闸键 " + card.gate_key));
      head.appendChild(titleBox);
      head.appendChild(gateEl("span", "gate-badge " + (card.green ? "ok" : "breach"),
        card.green ? "伴生已建档 · 闸绿" : "仅灯无行 · 闸红"));
      art.appendChild(head);

      var grid = gateEl("div", "gate-sample-grid");
      function field(label, value, extraCls) {
        var d = gateEl("div");
        d.appendChild(gateEl("span", "k", label + "："));
        d.appendChild(gateEl("span", "v " + (extraCls || ""), value == null ? "" : String(value)));
        grid.appendChild(d);
      }
      field("测区", sample.zone_code);
      field("舷侧", sample.plate_side);
      field("样条读数", (sample.reading_mm == null ? "" : sample.reading_mm + " mm"),
        sample.verdict === "临界" ? "gate-value-crit" : "");
      field("最小允许", (sample.min_allow_mm == null ? "" : sample.min_allow_mm + " mm"));
      field("判定", sample.verdict, sample.verdict === "临界" ? "gate-value-crit" : "");
      field("取样时间", sample.taken_at);
      art.appendChild(grid);

      if (card.companion) {
        var c = card.companion;
        var box = gateEl("div", "gate-companion");
        var ch = gateEl("div", "gc-head");
        ch.appendChild(gateEl("span", "gate-grade", c.grade || "?"));
        ch.appendChild(gateEl("strong", "", c.defect_code || ("缺陷#" + c.id)));
        ch.appendChild(gateEl("span", "pill", c.status || ""));
        box.appendChild(ch);
        box.appendChild(gateEl("div", "gc-desc", c.description || ""));
        box.appendChild(gateEl("div", "gc-meta",
          "位置：" + (c.location || "") + " ｜ 关联样条 #" + c.linked_reading_id +
          " ｜ 分级时间 " + (c.graded_at || "")));
        art.appendChild(box);
      } else {
        art.appendChild(gateEl("div", "gate-no-companion",
          "⚠ 临界只亮灯、无伴生缺陷正式行：预警条/旁路指纹不得顶替分级详情，伴生行必须落库才算过。"));
      }

      var line = gateEl("div", "gate-shadow-line");
      line.appendChild(document.createTextNode("旁路指纹 " + (card.fingerprint || "-") + " ｜ "));
      if (card.shadow) {
        line.appendChild(gateEl("span", card.shadow.reconciled ? "fp-reconciled" : "fp-open",
          card.shadow.reconciled ? "已对账配对正式缺陷" : "未对账·仅灯旁影"));
      } else {
        line.appendChild(gateEl("span", "fp-open", "无账册指纹"));
      }
      art.appendChild(line);
      host.appendChild(art);
    });
  }

  function renderFingerprintChips(targetId, items) {
    var host = document.getElementById(targetId);
    if (!host) { return; }
    host.innerHTML = "";
    if (!items || !items.length) {
      host.appendChild(gateEl("span", "gate-empty", "暂无预警旁路指纹"));
      return;
    }
    items.forEach(function (fp) {
      var open = Number(fp.reconciled) !== 1;
      var chip = gateEl("span", "fp-chip " + (open ? "is-open" : ""));
      chip.appendChild(gateEl("span", "fp-code", fp.fingerprint));
      chip.appendChild(gateEl("span", "",
        (fp.ship_name || "") + " " + (fp.gate_zone || "") + " · " +
        (open ? "仅灯影·未配对" : "已伴生配对")));
      host.appendChild(chip);
    });
  }

  function loadSessionBanner() {
    fetch("/session-info", { credentials: "same-origin" })
      .then(function (res) {
        return res.text();
      })
      .then(function (text) {
        var el = document.getElementById("session-banner");
        if (el) {
          el.textContent = text;
        }
      })
      .catch(function () {});
  }

  function bindWriteGuard() {
    var banner = document.getElementById("session-banner");
    if (banner && banner.textContent.indexOf("观察只读") >= 0) {
      document.querySelectorAll("[data-write-only]").forEach(function (node) {
        node.setAttribute("disabled", "disabled");
        node.title = "观察账号只读";
      });
    }
  }

  document.addEventListener("DOMContentLoaded", function () {
    buildRail(currentPath());
    loadSessionBanner();
    window.setTimeout(bindWriteGuard, 300);
  });

  window.DrydockUI = {
    apiGet: apiGet,
    apiPost: apiPost,
    renderTable: renderTable,
    flash: flash,
    statusPill: statusPill,
    currentPath: currentPath,
    renderGateCards: renderGateCards,
    renderGateSummary: renderGateSummary,
    renderFingerprintChips: renderFingerprintChips,
  };
})();