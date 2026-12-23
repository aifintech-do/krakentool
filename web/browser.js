/* krakentool data browser.
 * Copyright (C) 2026 aifintech-do
 * SPDX-License-Identifier: GPL-3.0-or-later
 *
 * Asks a kdb+ process for mode, catalog, columns, rows, and subscribe. The grid is AG Grid Community.
 */
(function () {
  const statusEl = document.getElementById("status");
  const tablesEl = document.getElementById("tables");
  const summaryEl = document.getElementById("summary");
  const limitEl = document.getElementById("limit");
  const symEl = document.getElementById("sym");
  const dateEl = document.getElementById("date");
  const dateLabel = document.getElementById("date-label");
  const dateListEl = document.getElementById("history-dates");
  const quickEl = document.getElementById("quick");
  const autoEl = document.getElementById("auto");
  const gridEl = document.getElementById("grid");
  const chartEl = document.getElementById("chart");
  const chartEmptyEl = document.getElementById("chart-empty");
  const chartLegendEl = document.getElementById("chart-legend");
  const themeToggleEl = document.getElementById("theme-toggle");
  const seriesEl = document.getElementById("chart-series");
  const chartSymEl = document.getElementById("chart-sym");
  const chartSymLabel = document.getElementById("chart-sym-label");
  const readoutEl = document.getElementById("chart-readout");
  const tabLiveEl = document.getElementById("tab-live");
  const tabHistoryEl = document.getElementById("tab-history");
  const headingEl = document.getElementById("table-heading");
  const subscribeBar = document.getElementById("subscribe-bar");
  const addChannelEl = document.getElementById("add-channel");
  const bookDepthLabel = document.getElementById("book-depth-label");
  const ohlcLabel = document.getElementById("ohlc-interval-label");
  const l3Label = document.getElementById("l3-depth-label");
  const channelNoteEl = document.getElementById("channel-note");
  const liveLabel = autoEl.closest("label");

  const numeric = new Set(["f", "e", "i", "j", "h"]);
  let socket = null;
  let nextId = 1;
  const pending = new Map();
  let catalog = [];
  let selected = "";
  let timer = 0;
  let gridApi = null;
  let chartMeta = [];
  let chartFrame = 0;
  let chartSymKey = "";
  let tvChart = null;
  let tvSeries = [];
  let timeLabels = new Map();
  let chartKey = "";
  let chartSpan = 1;
  let view = "live";
  let mode = { live: false, history: false, channels: ["ticker", "trade"] };
  let activeChannels = ["ticker", "trade"];
  let gridColumns = "";
  let savedFilter = null;
  const filterColumns = new Set(["sym", "asset", "kind", "side"]);

  function setStatus(text, kind) {
    statusEl.textContent = text;
    statusEl.className = "status" + (kind ? " " + kind : "");
  }

  function rejectAll(reason) {
    pending.forEach(function (item) { item.reject(reason); });
    pending.clear();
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
    const url = scheme + location.host + "/";
    setStatus("Connecting to " + url, "");
    socket = new WebSocket(url);
    socket.onopen = function () {
      setStatus("Connected", "ok");
      call("mode", null).then(function (result) {
        applyMode(result || {});
        loadCatalog();
      }).catch(function () {
        loadCatalog();
      });
    };
    socket.onclose = function () {
      setStatus("Disconnected", "bad");
      rejectAll(new Error("connection closed"));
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
      if (message.push && message.row) {
        onPush(message);
        return;
      }
      const item = pending.get(message.id);
      if (!item) return;
      pending.delete(message.id);
      if (message.ok) item.resolve(message.result);
      else item.reject(new Error(message.error || "request failed"));
    };
  }

  function renderTables() {
    tablesEl.replaceChildren();
    catalog.forEach(function (table) {
      const item = document.createElement("li");
      const button = document.createElement("button");
      button.type = "button";
      button.dataset.name = table.name;
      if (table.name === selected) button.setAttribute("aria-current", "true");
      const name = document.createElement("span");
      name.textContent = table.name;
      const count = document.createElement("span");
      count.className = "count";
      count.textContent = String(table.rows);
      button.append(name, count);
      button.addEventListener("click", function () {
        selected = table.name;
        savedFilter = null;
        renderTables();
        loadRows();
      });
      item.append(button);
      tablesEl.append(item);
    });
  }

  function showChannelFields() {
    const channel = addChannelEl.value;
    bookDepthLabel.hidden = channel !== "book";
    ohlcLabel.hidden = channel !== "ohlc";
    l3Label.hidden = channel !== "level3";
  }

  function renderChannels() {
    channelNoteEl.textContent = activeChannels.length
      ? "Publishing " + activeChannels.join(", ") + "."
      : "No live channels yet.";
  }

  function applyMode(next) {
    mode = next || mode;
    activeChannels = Array.isArray(mode.channels) && mode.channels.length
      ? mode.channels.slice()
      : activeChannels;
    renderChannels();
    tabLiveEl.disabled = !mode.live;
    tabHistoryEl.disabled = !mode.history;
    if (view === "live" && !mode.live && mode.history) view = "history";
    if (view === "history" && !mode.history && mode.live) view = "live";
    showView();
  }

  function showView() {
    const live = view === "live";
    tabLiveEl.setAttribute("aria-selected", live ? "true" : "false");
    tabHistoryEl.setAttribute("aria-selected", live ? "false" : "true");
    headingEl.textContent = live ? "Live" : "History";
    subscribeBar.hidden = !live;
    liveLabel.hidden = !live;
    dateLabel.hidden = live;
    if (live && mode.live) {
      autoEl.checked = true;
      setStatus("Live " + (mode.source || ""), "ok");
      schedule();
    } else {
      autoEl.checked = false;
      schedule();
      if (!live) setStatus(mode.history ? "History" : "Connected", "ok");
    }
  }

  function historyDate() {
    return view === "history" ? dateEl.value : "";
  }

  function fillDates(days) {
    const list = Array.isArray(days) ? days : [];
    dateListEl.replaceChildren();
    list.forEach(function (day) {
      const option = document.createElement("option");
      option.value = day;
      dateListEl.appendChild(option);
    });
    if (list.length) {
      dateEl.min = list[0];
      dateEl.max = list[list.length - 1];
      if (dateEl.value && (dateEl.value < dateEl.min || dateEl.value > dateEl.max)) dateEl.value = "";
    } else {
      dateEl.removeAttribute("min");
      dateEl.removeAttribute("max");
    }
  }

  function loadCatalog() {
    const spec = view === "history" ? { view: view, date: historyDate() } : view;
    const datesReady = view === "history" ? call("dates", null) : Promise.resolve([]);
    Promise.all([call("catalog", spec), datesReady]).then(function (pair) {
      const rows = pair[0];
      if (view === "history") fillDates(pair[1]);
      catalog = Array.isArray(rows) ? rows : [];
      if (!selected && catalog.length) {
        const preferredName = view === "history" ? "trades" : "trade";
        const preferred = catalog.find(function (table) { return table.name === preferredName && table.rows; });
        selected = preferred ? preferred.name : catalog[0].name;
      }
      if (selected && !catalog.some(function (table) { return table.name === selected; })) {
        selected = catalog.length ? catalog[0].name : "";
      }
      renderTables();
      if (selected) loadRows();
      else summaryEl.textContent = "This process has no tables.";
    }).catch(function (err) {
      summaryEl.textContent = err.message;
    });
  }

  function numericNames(meta) {
    return (meta || []).filter(function (column) {
      return numeric.has(String(column.t || ""));
    }).map(function (column) { return column.c; });
  }

  function seriesChoices(meta) {
    const names = new Set(numericNames(meta));
    const choices = [];
    if (["open", "high", "low", "close"].every(function (name) { return names.has(name); })) {
      choices.push({ id: "ohlc", label: "OHLC" });
    }
    if (names.has("bid") && names.has("ask")) {
      choices.push({ id: "quote", label: "Bid / ask / last" });
    }
    names.forEach(function (name) { choices.push({ id: name, label: name }); });
    return choices;
  }

  function preferredSeries(choices) {
    const ids = choices.map(function (choice) { return choice.id; });
    const preferred = ["ohlc", "quote", "price", "lastPx", "close", "bid"];
    for (let i = 0; i < preferred.length; i += 1) {
      if (ids.indexOf(preferred[i]) !== -1) return preferred[i];
    }
    return ids.length ? ids[0] : "";
  }

  function syncSeries(meta) {
    const choices = seriesChoices(meta);
    const current = seriesEl.value;
    seriesEl.replaceChildren();
    choices.forEach(function (choice) {
      const option = document.createElement("option");
      option.value = choice.id;
      option.textContent = choice.label;
      seriesEl.append(option);
    });
    const keep = choices.some(function (choice) { return choice.id === current; });
    seriesEl.value = keep ? current : preferredSeries(choices);
    seriesEl.disabled = !choices.length;
  }

  function visibleRows() {
    if (!gridApi) return [];
    const rows = [];
    gridApi.forEachNodeAfterFilter(function (node) {
      if (node.data) rows.push(node.data);
    });
    return rows;
  }

  function syncChartSymbols(rows) {
    const counts = new Map();
    rows.forEach(function (row) {
      const sym = row.sym ? String(row.sym) : "";
      if (!sym) return;
      counts.set(sym, (counts.get(sym) || 0) + 1);
    });
    const symbols = Array.from(counts.keys()).sort(function (a, b) {
      return counts.get(b) - counts.get(a);
    });
    const key = symbols.join("|");
    if (key === chartSymKey) return;
    chartSymKey = key;
    const current = chartSymEl.value;
    chartSymEl.replaceChildren();
    symbols.forEach(function (sym) {
      const option = document.createElement("option");
      option.value = sym;
      option.textContent = sym;
      chartSymEl.append(option);
    });
    chartSymLabel.hidden = symbols.length < 2;
    if (symbols.indexOf(current) !== -1) chartSymEl.value = current;
    else if (symbols.length) chartSymEl.value = symbols[0];
  }

  function finite(value) {
    const number = Number(value);
    return Number.isFinite(number) ? number : null;
  }

  function formatNum(value, span) {
    const scale = span > 0 ? span : Math.abs(value);
    let digits = 2;
    if (scale < 10) digits = 4;
    if (scale < 0.1) digits = 5;
    if (scale < 0.01) digits = 6;
    return value.toFixed(digits);
  }

  function priceFormat(span) {
    const scale = span > 0 ? span : 1;
    let precision = 2;
    if (scale < 10) precision = 4;
    if (scale < 0.1) precision = 5;
    if (scale < 0.01) precision = 6;
    return { type: "price", precision: precision, minMove: Math.pow(10, -precision) };
  }

  function shortTime(value) {
    const text = String(value || "");
    return text.length >= 19 ? text.slice(11, 19) : text;
  }

  function currentTheme() {
    return document.documentElement.getAttribute("data-theme") === "light" ? "light" : "dark";
  }

  function chartColors() {
    const dark = currentTheme() === "dark";
    return {
      background: dark ? "#131722" : "#ffffff",
      text: dark ? "#d1d4dc" : "#1b2430",
      grid: dark ? "rgba(42, 46, 57, 0.8)" : "#e6ebf0",
      border: dark ? "#2a2e39" : "#d5dde6",
      last: dark ? "#d1d4dc" : "#131722",
    };
  }

  function applyTheme(theme) {
    const next = theme === "light" ? "light" : "dark";
    const on = next === "dark" ? "ag-theme-quartz-dark" : "ag-theme-quartz";
    const off = next === "dark" ? "ag-theme-quartz" : "ag-theme-quartz-dark";
    document.documentElement.setAttribute("data-theme", next);
    document.documentElement.classList.remove(off);
    document.documentElement.classList.add(on);
    gridEl.classList.remove(off);
    gridEl.classList.add(on);
    localStorage.setItem("kt-theme", next);
    themeToggleEl.textContent = next === "dark" ? "Dark" : "Light";
    themeToggleEl.setAttribute("aria-pressed", next === "dark" ? "true" : "false");
    if (tvChart) {
      const colors = chartColors();
      tvChart.applyOptions({
        layout: { background: { color: colors.background }, textColor: colors.text },
        grid: { vertLines: { color: colors.grid }, horzLines: { color: colors.grid } },
        rightPriceScale: { borderColor: colors.border },
        timeScale: { borderColor: colors.border },
      });
    }
    chartKey = "";
    scheduleDraw();
  }

  function scheduleDraw() {
    if (chartFrame) return;
    chartFrame = window.requestAnimationFrame(function () {
      chartFrame = 0;
      drawChart();
    });
  }

  function ensureChart() {
    if (tvChart || !window.LightweightCharts) return;
    const colors = chartColors();
    tvChart = LightweightCharts.createChart(chartEl, {
      autoSize: true,
      layout: {
        background: { color: colors.background },
        textColor: colors.text,
        fontFamily: '"Segoe UI", Helvetica, Arial, sans-serif',
      },
      grid: {
        vertLines: { color: colors.grid },
        horzLines: { color: colors.grid },
      },
      rightPriceScale: { borderColor: colors.border },
      timeScale: { borderColor: colors.border, timeVisible: true, secondsVisible: true },
      crosshair: { mode: LightweightCharts.CrosshairMode.Normal },
      localization: {
        timeFormatter: function (time) {
          return timeLabels.get(time) || "";
        },
      },
    });
    tvChart.subscribeCrosshairMove(function (param) {
      if (!param || param.time == null || !param.seriesData) {
        readoutEl.textContent = "The loaded rows, oldest at the left.";
        return;
      }
      const parts = [timeLabels.get(param.time) || ""];
      tvSeries.forEach(function (entry) {
        const bar = param.seriesData.get(entry.series);
        if (!bar) return;
        if (bar.close != null) {
          parts.push("O " + formatNum(bar.open, chartSpan) + "  H " + formatNum(bar.high, chartSpan) + "  L " + formatNum(bar.low, chartSpan) + "  C " + formatNum(bar.close, chartSpan));
        } else if (bar.value != null) {
          parts.push(entry.name + " " + formatNum(bar.value, chartSpan));
        }
      });
      readoutEl.textContent = parts.filter(Boolean).join("  ");
    });
  }

  function clearSeries() {
    if (!tvChart) return;
    tvSeries.forEach(function (entry) {
      tvChart.removeSeries(entry.series);
    });
    tvSeries = [];
  }

  function showChartMessage(text) {
    chartEmptyEl.hidden = false;
    chartEmptyEl.textContent = text;
    renderLegend([]);
    clearSeries();
    chartKey = "";
    readoutEl.textContent = "The loaded rows, oldest at the left.";
  }

  function seriesLabel(name) {
    if (name === "bid") return "Bid";
    if (name === "ask") return "Ask";
    if (name === "lastPx") return "Last";
    return name;
  }

  function renderLegend(items) {
    chartLegendEl.replaceChildren();
    items.forEach(function (item) {
      const entry = document.createElement("li");
      const swatch = document.createElement("span");
      swatch.className = "swatch";
      swatch.style.background = item.color;
      const label = document.createElement("span");
      label.textContent = item.label;
      entry.append(swatch, label);
      chartLegendEl.appendChild(entry);
    });
    chartLegendEl.hidden = !items.length;
  }

  function drawChart() {
    const series = seriesEl.value;
    let source = visibleRows();
    syncChartSymbols(source);
    if (chartSymEl.value) {
      source = source.filter(function (row) { return String(row.sym || "") === chartSymEl.value; });
    }
    const rows = source.slice().reverse();
    const kind = series === "ohlc" ? "ohlc" : series === "quote" ? "quote" : "line";
    const fields = kind === "quote" ? ["bid", "ask", "lastPx"] : kind === "line" ? [series] : [];
    const plot = [];
    rows.forEach(function (row) {
      if (kind === "ohlc") {
        const open = finite(row.open);
        const high = finite(row.high);
        const low = finite(row.low);
        const close = finite(row.close);
        if (open === null || high === null || low === null || close === null) return;
        plot.push({ row: row, open: open, high: high, low: low, close: close, values: [open, high, low, close] });
        return;
      }
      const values = [];
      fields.forEach(function (name) {
        const number = finite(row[name]);
        if (number !== null) values.push(number);
      });
      if (!values.length) return;
      plot.push({ row: row, values: values });
    });

    if (!window.LightweightCharts) {
      showChartMessage("The chart library did not load.");
      return;
    }
    ensureChart();
    if (!series || !plot.length) {
      showChartMessage(series ? "No numeric values in the loaded rows." : "This table has no numeric column to chart.");
      return;
    }

    let min = Infinity;
    let max = -Infinity;
    plot.forEach(function (point) {
      point.values.forEach(function (value) {
        if (value < min) min = value;
        if (value > max) max = value;
      });
    });
    chartSpan = max === min ? Math.abs(max) || 1 : max - min;
    const format = priceFormat(chartSpan);
    const colors = chartColors();
    const lineColors = { bid: "#26a69a", ask: "#ef5350", lastPx: colors.last };
    if (kind === "ohlc") {
      renderLegend([
        { label: "Up", color: "#26a69a" },
        { label: "Down", color: "#ef5350" },
      ]);
    } else {
      renderLegend(fields.map(function (field, index) {
        return {
          label: seriesLabel(field),
          color: lineColors[field] || ["#26a69a", "#2962ff", "#ef5350"][index % 3],
        };
      }));
    }
    const key = [currentTheme(), kind, series, chartSymEl.value, selected].join("|");
    const rebuilt = key !== chartKey;
    if (rebuilt) {
      clearSeries();
      chartKey = key;
      if (kind === "ohlc") {
        tvSeries.push({
          name: "OHLC",
          series: tvChart.addSeries(LightweightCharts.CandlestickSeries, {
            upColor: "#26a69a",
            downColor: "#ef5350",
            borderUpColor: "#26a69a",
            borderDownColor: "#ef5350",
            wickUpColor: "#26a69a",
            wickDownColor: "#ef5350",
            priceFormat: format,
          }),
        });
      } else {
        fields.forEach(function (field, index) {
          tvSeries.push({
            name: field,
            series: tvChart.addSeries(LightweightCharts.LineSeries, {
              color: lineColors[field] || ["#26a69a", "#2962ff", "#ef5350"][index % 3],
              lineWidth: 2,
              priceLineVisible: fields.length === 1,
              lastValueVisible: true,
              priceFormat: format,
            }),
          });
        });
      }
    } else {
      tvSeries.forEach(function (entry) {
        entry.series.applyOptions({ priceFormat: format });
      });
    }

    timeLabels = new Map();
    let lastTime = 0;
    const stamps = plot.map(function (point) {
      const parsed = Date.parse(point.row.time || point.row.date || "");
      let stamp = Number.isFinite(parsed) ? Math.floor(parsed / 1000) : lastTime + 1;
      if (stamp <= lastTime) stamp = lastTime + 1;
      lastTime = stamp;
      timeLabels.set(stamp, shortTime(point.row.time || point.row.date));
      return stamp;
    });
    if (kind === "ohlc") {
      tvSeries[0].series.setData(plot.map(function (point, index) {
        return { time: stamps[index], open: point.open, high: point.high, low: point.low, close: point.close };
      }));
    } else {
      fields.forEach(function (field, fieldIndex) {
        const data = [];
        plot.forEach(function (point, index) {
          const value = finite(point.row[field]);
          if (value === null) return;
          data.push({ time: stamps[index], value: value });
        });
        tvSeries[fieldIndex].series.setData(data);
      });
    }
    chartEmptyEl.hidden = true;
    if (rebuilt || plot.length < 3) tvChart.timeScale().fitContent();
    else {
      const range = tvChart.timeScale().getVisibleLogicalRange();
      if (!range || range.to >= plot.length - 2) tvChart.timeScale().scrollToRealTime();
    }
  }

  function canFilter(name) {
    return filterColumns.has(String(name || "").toLowerCase());
  }

  function columnDefs(meta) {
    return (meta || []).map(function (column) {
      const name = String(column.c || "");
      const filtered = canFilter(name);
      return {
        field: column.c,
        sortable: true,
        filter: filtered ? "agTextColumnFilter" : false,
        resizable: true,
        getQuickFilterText: filtered ? undefined : function () { return ""; },
      };
    });
  }

  function columnKey(meta) {
    return (meta || []).map(function (column) { return column.c; }).join(",");
  }

  function captureFilter() {
    if (!gridApi) return;
    savedFilter = gridApi.getFilterModel();
  }

  function restoreFilter() {
    if (!gridApi) return;
    if (savedFilter) gridApi.setFilterModel(savedFilter);
    gridApi.setGridOption("quickFilterText", quickEl.value);
  }

  function loadRows() {
    if (!selected) return;
    const spec = { table: selected, limit: Number(limitEl.value) };
    const sym = symEl.value.trim();
    const day = historyDate();
    if (sym) spec.sym = sym;
    if (day) spec.date = day;
    Promise.all([call("columns", selected), call("rows", spec)]).then(function (pair) {
      const meta = pair[0];
      const rows = pair[1];
      const loaded = Array.isArray(rows) ? rows.length : 0;
      const known = catalog.find(function (table) { return table.name === selected; });
      const total = known ? known.rows : loaded;
      const scope = day ? " on " + day : "";
      summaryEl.textContent = sym
        ? selected + ": " + loaded + " latest rows for " + sym + scope
        : selected + ": showing " + loaded + " of " + total + scope;
      if (!gridApi) {
        gridApi = agGrid.createGrid(gridEl, {
          columnDefs: columnDefs(meta),
          rowData: rows,
          defaultColDef: { minWidth: 110 },
          animateRows: false,
          pagination: true,
          paginationPageSize: 100,
          paginationPageSizeSelector: [50, 100, 200],
        });
        gridColumns = columnKey(meta);
        restoreFilter();
      } else {
        captureFilter();
        const nextColumns = columnKey(meta);
        if (nextColumns !== gridColumns) {
          gridApi.setGridOption("columnDefs", columnDefs(meta));
          gridColumns = nextColumns;
          savedFilter = null;
        }
        gridApi.setGridOption("rowData", rows);
        restoreFilter();
      }
      chartMeta = meta || [];
      syncSeries(chartMeta);
      scheduleDraw();
    }).catch(function (err) {
      summaryEl.textContent = err.message;
    });
  }

  function bumpCount(name) {
    let known = catalog.find(function (table) { return table.name === name; });
    if (!known) {
      known = { name: name, rows: 0, columns: [] };
      catalog.push(known);
      renderTables();
    }
    known.rows += 1;
    const count = tablesEl.querySelector('button[data-name="' + name + '"] .count');
    if (count) count.textContent = String(known.rows);
    return known.rows;
  }

  function onPush(message) {
    const name = message.table;
    const row = message.row;
    if (view !== "live" || !name || !row) return;
    const total = bumpCount(name);
    if (!autoEl.checked || name !== selected || !gridApi) return;
    const sym = symEl.value.trim();
    if (sym && row.sym !== sym) return;
    gridApi.applyTransaction({ add: [row], addIndex: 0 });
    const limit = Number(limitEl.value) || 200;
    const stale = [];
    const shown = gridApi.getDisplayedRowCount();
    for (let i = limit; i < shown; i += 1) {
      const node = gridApi.getDisplayedRowAtIndex(i);
      if (node) stale.push(node.data);
    }
    if (stale.length) gridApi.applyTransaction({ remove: stale });
    const loaded = Math.min(limit, gridApi.getDisplayedRowCount());
    summaryEl.textContent = sym
      ? selected + ": " + loaded + " latest rows for " + sym
      : selected + ": showing " + loaded + " of " + total;
    scheduleDraw();
  }

  function schedule() {
    window.clearInterval(timer);
    timer = 0;
    if (!autoEl.checked) return;
    timer = window.setInterval(function () {
      loadCatalog();
    }, 2000);
  }

  function selectView(next) {
    if (next === view) return;
    if (next === "live" && !mode.live) return;
    if (next === "history" && !mode.history) return;
    view = next;
    selected = "";
    savedFilter = null;
    chartSymKey = "";
    showView();
    loadCatalog();
  }

  function subscribeChannel() {
    const extra = addChannelEl.value;
    const channels = activeChannels.slice();
    if (channels.indexOf(extra) === -1) channels.push(extra);
    const symbols = ["BTC/USD", "EUR/USD"];
    const typed = symEl.value.trim().toUpperCase();
    if (typed && symbols.indexOf(typed) === -1) symbols.push(typed);
    const button = document.getElementById("subscribe");
    button.disabled = true;
    setStatus("Subscribing " + extra, "");
    call("subscribe", {
      channels: channels,
      symbols: symbols,
      bookDepth: Number(document.getElementById("book-depth").value),
      ohlcInterval: Number(document.getElementById("ohlc-interval").value),
      l3Depth: Number(document.getElementById("l3-depth").value)
    }).then(function (result) {
      activeChannels = result && result.channels ? result.channels : channels;
      renderChannels();
      setStatus("Live " + (mode.source || ""), "ok");
      if (result && result.note) summaryEl.textContent = result.note;
      view = "live";
      selected = extra;
      showView();
      loadCatalog();
    }).catch(function (err) {
      setStatus("Subscribe failed", "bad");
      summaryEl.textContent = err.message;
    }).then(function () {
      button.disabled = false;
    });
  }

  tabLiveEl.addEventListener("click", function () { selectView("live"); });
  tabHistoryEl.addEventListener("click", function () { selectView("history"); });
  addChannelEl.addEventListener("change", showChannelFields);
  document.getElementById("subscribe").addEventListener("click", subscribeChannel);
  showChannelFields();

  document.getElementById("toolbar").addEventListener("submit", function (event) {
    event.preventDefault();
    if (view === "history") loadCatalog();
    else loadRows();
  });
  dateEl.addEventListener("change", function () {
    if (view === "history") loadCatalog();
  });
  document.getElementById("refresh-catalog").addEventListener("click", loadCatalog);
  quickEl.addEventListener("input", function () {
    if (gridApi) gridApi.setGridOption("quickFilterText", quickEl.value);
    scheduleDraw();
  });
  seriesEl.addEventListener("change", function () {
    chartKey = "";
    scheduleDraw();
  });
  chartSymEl.addEventListener("change", function () {
    chartKey = "";
    scheduleDraw();
  });
  themeToggleEl.addEventListener("click", function () {
    applyTheme(currentTheme() === "dark" ? "light" : "dark");
  });
  applyTheme(currentTheme());
  autoEl.addEventListener("change", schedule);
  limitEl.addEventListener("change", loadRows);
  connect();
})();
