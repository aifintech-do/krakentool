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
  const rangeEl = document.getElementById("range");
  const previewEl = document.getElementById("preview");
  const resultEl = document.getElementById("result");
  const themeToggleEl = document.getElementById("theme-toggle");
  const pairEl = document.getElementById("pair");
  const sideEl = document.getElementById("side");
  const typeEl = document.getElementById("ordertype");
  const volumeEl = document.getElementById("volume");
  const priceEl = document.getElementById("price");
  const priceLabel = document.getElementById("price-label");
  const priceCaption = document.getElementById("price-caption");
  const price2El = document.getElementById("price2");
  const price2Label = document.getElementById("price2-label");
  const price2Caption = document.getElementById("price2-caption");
  const displayEl = document.getElementById("displayvol");
  const displayLabel = document.getElementById("display-label");
  const triggerEl = document.getElementById("trigger");
  const triggerLabel = document.getElementById("trigger-label");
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
  let ordersGen = 0;
  let tradeLoaded = false;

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

  function socketOpen() {
    return socket && socket.readyState === WebSocket.OPEN;
  }

  function stillOnTrade() {
    return document.visibilityState === "visible" && socketOpen();
  }

  function loadTrade() {
    tradeLoaded = true;
    refreshOrders().then(function () {
      if (!stillOnTrade()) return;
      return refreshQuote();
    }).then(function () {
      if (!stillOnTrade()) return;
      refreshRange();
    });
  }

  function connect() {
    const scheme = location.protocol === "https:" ? "wss://" : "ws://";
    if (socket) {
      socket.onopen = null;
      socket.onclose = null;
      socket.onerror = null;
      socket.onmessage = null;
      try { socket.close(); } catch (err) {}
    }
    const next = new WebSocket(scheme + location.host + "/");
    socket = next;
    setStatus("Connecting", "");
    next.onopen = function () {
      if (socket !== next) return;
      setStatus("Connected", "ok");
      tradeLoaded = false;
      loadTrade();
    };
    next.onclose = function () {
      if (socket !== next) return;
      setStatus("Disconnected", "bad");
      pending.forEach(function (item) { item.reject(new Error("connection closed")); });
      pending.clear();
    };
    next.onerror = function () {
      if (socket !== next) return;
      setStatus("Connection failed", "bad");
    };
    next.onmessage = function (event) {
      if (socket !== next) return;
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

  function showTrade() {
    if (socketOpen()) {
      if (tradeLoaded) refreshOrders();
      return;
    }
    if (socket && socket.readyState === WebSocket.CONNECTING) return;
    connect();
  }

  function formSpec() {
    const kind = typeEl.value;
    return {
      pair: pairEl.value.trim(),
      side: sideEl.value,
      ordertype: kind,
      volume: volumeEl.value.trim(),
      price: kind === "market" ? "" : priceEl.value.trim(),
      price2: needsPrice2(kind) ? price2El.value.trim() : "",
      displayvol: kind === "iceberg" ? displayEl.value.trim() : "",
      trigger: needsTrigger(kind) ? triggerEl.value : ""
    };
  }

  function needsPrice2(kind) {
    return kind === "stop-loss-limit" || kind === "take-profit-limit" || kind === "trailing-stop-limit";
  }

  function needsTrigger(kind) {
    return kind === "stop-loss" || kind === "take-profit" || kind === "stop-loss-limit"
      || kind === "take-profit-limit" || kind === "trailing-stop" || kind === "trailing-stop-limit";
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

  function formatOrderTime(value) {
    if (!value) return "—";
    const date = new Date(value);
    if (Number.isNaN(date.getTime())) return String(value);
    const pad = function (part) { return String(part).padStart(2, "0"); };
    return date.getFullYear() + "-" + pad(date.getMonth() + 1) + "-" + pad(date.getDate())
      + " " + pad(date.getHours()) + ":" + pad(date.getMinutes()) + ":" + pad(date.getSeconds());
  }

  function showQuote(result) {
    showAccount(result);
    quoteEl.textContent = result.pair + " last " + formatPrice(result.last)
      + "  bid " + formatPrice(result.bid)
      + "  ask " + formatPrice(result.ask);
  }

  function refreshQuote() {
    return call("quote", { pair: pairEl.value.trim() }).then(showQuote).catch(function (err) {
      quoteEl.textContent = err.message || "Quote failed";
    });
  }

  function refreshRange() {
    const pair = pairEl.value.trim();
    rangeEl.textContent = "52-week range loads with the pair.";
    return call("range", { pair: pair }).then(function (result) {
      if (pairEl.value.trim() !== pair) return;
      rangeEl.textContent = result.pair + " 52-week low " + formatPrice(result.low)
        + "  high " + formatPrice(result.high);
    }).catch(function (err) {
      if (pairEl.value.trim() !== pair) return;
      rangeEl.textContent = err.message || "52-week range failed";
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
    let price = " at market";
    if (spec.ordertype === "limit" || spec.ordertype === "iceberg") price = " at " + spec.price;
    else if (spec.ordertype !== "market") price = " trigger " + spec.price + (spec.price2 ? " limit " + spec.price2 : "");
    confirmLabel.textContent = "Tick to place " + spec.side + " " + spec.volume + " " + spec.pair + " " + spec.ordertype + price + ".";
    placeEl.textContent = account === "live" ? "Place live order" : "Place order";
  }

  function syncPrice() {
    const kind = typeEl.value;
    const market = kind === "market";
    const trailing = kind === "trailing-stop" || kind === "trailing-stop-limit";
    priceLabel.hidden = market;
    priceEl.required = !market;
    if (kind === "limit" || kind === "iceberg") priceCaption.textContent = "Price";
    else if (trailing) priceCaption.textContent = "Trail offset";
    else priceCaption.textContent = "Trigger price";
    price2Label.hidden = !needsPrice2(kind);
    price2El.required = needsPrice2(kind);
    price2Caption.textContent = kind === "trailing-stop-limit" ? "Limit offset" : "Limit price";
    displayLabel.hidden = kind !== "iceberg";
    displayEl.required = kind === "iceberg";
    triggerLabel.hidden = !needsTrigger(kind);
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
      const when = document.createElement("td");
      when.textContent = formatOrderTime(order.time);
      const volume = document.createElement("td");
      volume.textContent = order.volume || "";
      const filled = document.createElement("td");
      filled.textContent = order.filled || "0";
      const status = document.createElement("td");
      status.textContent = order.status || "";
      const distance = document.createElement("td");
      distance.textContent = order.distance ? order.distance + "%" : "—";
      const cost = document.createElement("td");
      cost.textContent = order.fee ? order.cost + ", fee " + order.fee : (order.cost || "—");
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
      row.append(text, when, volume, filled, status, distance, cost, action);
      rowsEl.appendChild(row);
    });
  }

  function refreshOrders() {
    const gen = ++ordersGen;
    if (!rowsEl.children.length) {
      emptyEl.hidden = false;
      emptyEl.textContent = "Loading open orders…";
    }
    return call("openorders", {}).then(function (result) {
      if (gen !== ordersGen) return;
      showAccount(result);
      emptyEl.textContent = "No open orders.";
      renderOrders(result && result.orders);
    }).catch(function (err) {
      if (gen !== ordersGen) return;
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
      if (result.cost) parts.push("Cost " + result.cost + (result.fee ? ", fee " + result.fee : ""));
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
  [pairEl, sideEl, typeEl, volumeEl, priceEl, price2El, displayEl, triggerEl].forEach(function (el) {
    el.addEventListener("input", clearCheck);
    el.addEventListener("change", function () {
      clearCheck();
      if (el === pairEl) {
        refreshQuote();
        refreshRange();
      }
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
  window.addEventListener("pageshow", showTrade);
  window.addEventListener("pagehide", function () {
    if (!socket) return;
    socket.onopen = null;
    socket.onclose = null;
    socket.onerror = null;
    socket.onmessage = null;
    try { socket.close(); } catch (err) {}
  });
  document.addEventListener("visibilitychange", function () {
    if (document.visibilityState === "visible") showTrade();
  });
  connect();
})();
