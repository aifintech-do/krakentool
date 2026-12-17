/* krakentool trade page.
 * Copyright (C) 2026 aifintech-do
 * SPDX-License-Identifier: GPL-3.0-or-later
 *
 * Quotes a pair, checks an order, and sends it only after confirm is checked.
 * Cancel asks a second time on the row. The browser accepts these calls from
 * this machine only.
 */
(function () {
  const statusEl = document.getElementById("status");
  const bannerEl = document.getElementById("banner");
  const quoteEl = document.getElementById("quote");
  const previewEl = document.getElementById("preview");
  const resultEl = document.getElementById("result");
  const themeToggleEl = document.getElementById("theme-toggle");
  const pairEl = document.getElementById("pair");
  const sideEl = document.getElementById("side");
  const typeEl = document.getElementById("ordertype");
  const volumeEl = document.getElementById("volume");
  const priceEl = document.getElementById("price");
  const priceLabel = document.getElementById("price-label");
  const confirmEl = document.getElementById("confirm");
  const confirmLabel = document.getElementById("confirm-label");
  const placeEl = document.getElementById("place");
  const rowsEl = document.getElementById("order-rows");
  const emptyEl = document.getElementById("orders-empty");

  let socket = null;
  let nextId = 1;
  const pending = new Map();
  let account = "live";
  let busy = false;
  let checkGen = 0;

  function setStatus(text, kind) {
    statusEl.textContent = text;
    statusEl.className = "status" + (kind ? " " + kind : "");
  }

  function currentTheme() {
    return document.documentElement.getAttribute("data-theme") === "light" ? "light" : "dark";
  }

  function applyTheme(theme) {
    const next = theme === "light" ? "light" : "dark";
    document.documentElement.setAttribute("data-theme", next);
    localStorage.setItem("kt-theme", next);
    themeToggleEl.textContent = next === "dark" ? "Dark" : "Light";
    themeToggleEl.setAttribute("aria-pressed", next === "dark" ? "true" : "false");
  }

  function call(func, obj) {
    if (!socket || socket.readyState !== WebSocket.OPEN) {
      return Promise.reject(new Error("not connected"));
    }
    const id = nextId++;
    return new Promise(function (resolve, reject) {
      pending.set(id, { resolve: resolve, reject: reject });
      socket.send(JSON.stringify({ id: id, func: func, obj: obj }));
    });
  }

  function connect() {
    const scheme = location.protocol === "https:" ? "wss://" : "ws://";
    socket = new WebSocket(scheme + location.host + "/");
    setStatus("Connecting", "");
    socket.onopen = function () {
      setStatus("Connected", "ok");
      refreshQuote();
      refreshOrders();
    };
    socket.onclose = function () {
      setStatus("Disconnected", "bad");
      pending.forEach(function (item) { item.reject(new Error("connection closed")); });
      pending.clear();
    };
    socket.onerror = function () {
      setStatus("Connection failed", "bad");
    };
    socket.onmessage = function (event) {
      let message;
      try {
        message = JSON.parse(event.data);
      } catch (err) {
        return;
      }
      const item = pending.get(message.id);
      if (!item) return;
      pending.delete(message.id);
      if (message.ok) item.resolve(message.result);
      else item.reject(new Error(message.error || "request failed"));
    };
  }

  function formSpec() {
    return {
      pair: pairEl.value.trim(),
      side: sideEl.value,
      ordertype: typeEl.value,
      volume: volumeEl.value.trim(),
      price: typeEl.value === "market" ? "" : priceEl.value.trim()
    };
  }

  function showAccount(result) {
    if (!result || !result.accountLabel) return;
    account = result.account === "workspace" ? "workspace" : "live";
    bannerEl.textContent = result.accountLabel + ". Tick the box to enable Place.";
    bannerEl.className = "banner " + account;
    placeEl.textContent = account === "live" ? "Place live order" : "Place order";
  }

  function formatPrice(value) {
    if (value === null || value === undefined || value === "") return "—";
    const number = Number(value);
    if (!Number.isFinite(number)) return "—";
    return String(value);
  }

  function showQuote(result) {
    showAccount(result);
    quoteEl.textContent = result.pair + " last " + formatPrice(result.last)
      + "  bid " + formatPrice(result.bid)
      + "  ask " + formatPrice(result.ask);
  }

  function refreshQuote() {
    call("quote", { pair: pairEl.value.trim() }).then(showQuote).catch(function (err) {
      quoteEl.textContent = err.message || "Quote failed";
    });
  }

  function clearCheck() {
    checkGen += 1;
    busy = false;
    confirmEl.checked = false;
    previewEl.textContent = "";
    syncPlace();
  }

  function syncPlace() {
    placeEl.classList.toggle("ready", confirmEl.checked && !busy);
    placeEl.disabled = false;
    const spec = formSpec();
    const price = spec.ordertype === "limit" ? " at " + spec.price : " at market";
    confirmLabel.textContent = "Tick to place " + spec.side + " " + spec.volume + " " + spec.pair + price + ".";
    placeEl.textContent = account === "live" ? "Place live order" : "Place order";
  }

  function syncPrice() {
    const market = typeEl.value === "market";
    priceLabel.hidden = market;
    priceEl.required = !market;
    syncPlace();
  }

  function renderOrders(orders) {
    rowsEl.replaceChildren();
    const list = Array.isArray(orders) ? orders : [];
    emptyEl.hidden = list.length > 0;
    list.forEach(function (order) {
      const row = document.createElement("tr");
      const text = document.createElement("td");
      text.textContent = order.text || order.txid || "";
      const volume = document.createElement("td");
      volume.textContent = order.volume || "";
      const filled = document.createElement("td");
      filled.textContent = order.filled || "0";
      const status = document.createElement("td");
      status.textContent = order.status || "";
      const action = document.createElement("td");
      if (order.cancelable && order.txid) {
        const button = document.createElement("button");
        button.type = "button";
        button.className = "ghost";
        button.textContent = "Cancel";
        button.addEventListener("click", function () {
          if (button.dataset.armed !== "yes") {
            button.dataset.armed = "yes";
            button.className = "danger";
            button.textContent = "Confirm cancel";
            return;
          }
          cancelOrder(order.txid, button);
        });
        action.appendChild(button);
      }
      row.append(text, volume, filled, status, action);
      rowsEl.appendChild(row);
    });
  }

  function refreshOrders() {
    call("openorders", {}).then(function (result) {
      showAccount(result);
      renderOrders(result && result.orders);
    }).catch(function (err) {
      emptyEl.hidden = false;
      emptyEl.textContent = err.message || "Open orders failed";
    });
  }

  function checkOrder() {
    const spec = formSpec();
    const gen = ++checkGen;
    busy = true;
    syncPlace();
    previewEl.textContent = "Checking…";
    resultEl.textContent = "";
    call("ordercheck", spec).then(function (result) {
      if (gen !== checkGen) return;
      showAccount(result);
      if (result.quote) showQuote(Object.assign({ pair: spec.pair, account: result.account, accountLabel: result.accountLabel }, result.quote));
      const parts = [];
      if (result.summary) parts.push(result.summary);
      if (result.notional) parts.push("Notional " + result.notional);
      if (result.note) parts.push(result.note);
      previewEl.textContent = parts.join(" ");
    }).catch(function (err) {
      if (gen !== checkGen) return;
      previewEl.textContent = err.message || "Check failed";
    }).then(function () {
      if (gen !== checkGen) return;
      busy = false;
      syncPlace();
    });
  }

  function placeOrder() {
    if (!confirmEl.checked) {
      resultEl.textContent = "Tick the box, then press Place live order.";
      return;
    }
    const spec = formSpec();
    spec.confirm = true;
    busy = true;
    syncPlace();
    resultEl.textContent = "Sending " + spec.side + " " + spec.volume + " " + spec.pair + "…";
    call("orderplace", spec).then(function (result) {
      showAccount(result);
      const descr = result.venue && result.venue.descr && result.venue.descr.order;
      const bits = [result.status || "submitted", result.order_id || "", descr || ""].filter(Boolean);
      resultEl.textContent = bits.join(" — ");
      confirmEl.checked = false;
      refreshOrders();
    }).catch(function (err) {
      resultEl.textContent = err.message || "Order failed";
    }).then(function () {
      busy = false;
      syncPlace();
    });
  }

  function cancelOrder(txid, button) {
    button.disabled = true;
    call("ordercancel", { txid: txid, confirm: true }).then(function () {
      resultEl.textContent = "Canceled " + txid;
      refreshOrders();
    }).catch(function (err) {
      button.disabled = false;
      button.textContent = "Confirm cancel";
      resultEl.textContent = err.message || "Cancel failed";
    });
  }

  document.getElementById("order-form").addEventListener("submit", function (event) {
    event.preventDefault();
    checkOrder();
  });
  [pairEl, sideEl, typeEl, volumeEl, priceEl].forEach(function (el) {
    el.addEventListener("input", clearCheck);
    el.addEventListener("change", function () {
      clearCheck();
      if (el === pairEl) refreshQuote();
      if (el === typeEl) syncPrice();
    });
  });
  confirmEl.addEventListener("change", function () {
    syncPlace();
    resultEl.textContent = confirmEl.checked ? "Press Place live order to send it." : "";
  });
  placeEl.addEventListener("click", placeOrder);
  document.getElementById("refresh-orders").addEventListener("click", refreshOrders);
  themeToggleEl.addEventListener("click", function () {
    applyTheme(currentTheme() === "dark" ? "light" : "dark");
  });
  applyTheme(currentTheme());
  syncPrice();
  connect();
})();
