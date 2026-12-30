"use strict";

// Headquarters dashboard. Reads the API and draws the page; it changes nothing.
// Names come from the database, so they are only ever added as text, never as HTML.

const REFRESH_MS = 30000;
const $ = (id) => document.getElementById(id);

let stores = [];
let stock = [];
let sales = null; // { product, stores, days, rows }
let lastUpdate = null;
let salesRequest = 0;

// --- Small helpers ---

function el(tag, options = {}, ...children) {
  const node = document.createElement(tag);
  Object.assign(node, options);
  node.append(...children);
  return node;
}

function svg(tag, attributes = {}, text = "") {
  const node = document.createElementNS("http://www.w3.org/2000/svg", tag);
  for (const [name, value] of Object.entries(attributes)) node.setAttribute(name, value);
  node.textContent = text;
  return node;
}

async function getJson(url) {
  const response = await fetch(url, { signal: AbortSignal.timeout(10000) });
  if (!response.ok) throw new Error(`${url} returned ${response.status}`);
  return response.json();
}

// Exact decimals arrive as text ("24.000"). Numbers are fine for display.
const show = (value) => Number(value).toLocaleString("en-US", { maximumFractionDigits: 3 });
const unitName = (unit) => (unit === "each" ? "units" : unit);

function showDay(day) {
  const [y, m, d] = day.split("-").map(Number);
  return new Date(y, m - 1, d).toLocaleDateString("en-US", { month: "short", day: "numeric" });
}

function ago(time) {
  const minutes = Math.round((Date.now() - new Date(time)) / 60000);
  if (minutes < 1) return "just now";
  const format = new Intl.RelativeTimeFormat("en-US", { numeric: "auto" });
  if (minutes < 60) return format.format(-minutes, "minute");
  if (minutes < 48 * 60) return format.format(-Math.round(minutes / 60), "hour");
  return format.format(-Math.round(minutes / 1440), "day");
}

function productName(line) {
  return el("td", {}, line.name_en, el("span", { className: "zh", lang: "zh", textContent: line.name_zh }));
}

// --- Stock status ---

function statusOf(line) {
  const quantity = Number(line.quantity);
  // More was sold than was ever recorded as received.
  if (quantity < 0) return { label: "Below zero", rank: 0, color: "var(--critical)" };
  if (quantity === 0) return { label: "Out", rank: 1, color: "var(--critical)" };
  if (line.reorder_level !== null && quantity <= Number(line.reorder_level)) {
    return { label: "Low", rank: 2, color: "var(--warning)" };
  }
  return null;
}

function daysLeft(line) {
  if (Number(line.quantity) <= 0) return 0;
  const perDay = Number(line.sold_last_7_days) / 7;
  return perDay > 0 ? Number(line.quantity) / perDay : Infinity;
}

// Triangle for low, octagon for out: the shape differs as well as the color.
function statusIcon(status) {
  const icon = svg("svg", { viewBox: "0 0 14 14", "aria-hidden": "true" });
  const points = status.rank === 2 ? "7,1 13.5,13 0.5,13" : "4,0 10,0 14,4 14,10 10,14 4,14 0,10 0,4";
  icon.append(svg("polygon", { points, fill: status.color }));
  return icon;
}

// --- Sections ---

function drawStores() {
  $("stores").replaceChildren(...stores.map((store) => {
    const count = stock.filter((line) => line.store_id === store.id && statusOf(line)).length;
    return el("div", { className: "tile" },
      el("div", { className: "name", textContent: store.name }),
      el("div", { className: "value", textContent: count }),
      el("div", { textContent: count === 1 ? "product to reorder" : "products to reorder" }),
      el("div", {
        className: "detail",
        textContent: store.last_recorded_at
          ? `Last update received ${ago(store.last_recorded_at)}` : "No updates received yet",
      }));
  }));
}

function drawReorder() {
  const names = new Map(stores.map((store) => [store.id, store.name]));
  const lines = stock
    .map((line) => ({ ...line, status: statusOf(line), days: daysLeft(line) }))
    .filter((line) => line.status)
    .sort((a, b) => a.status.rank - b.status.rank
      || (a.days === b.days ? 0 : a.days - b.days)
      || a.name_en.localeCompare(b.name_en));

  if (lines.length === 0) {
    $("reorder").replaceChildren(el("tr", {},
      el("td", { colSpan: 6, textContent: "Every store is above its reorder levels." })));
    return;
  }
  $("reorder").replaceChildren(...lines.map((line) => el("tr", {},
    el("td", { className: "status" }, statusIcon(line.status), line.status.label),
    productName(line),
    el("td", { textContent: names.get(line.store_id) }),
    el("td", { className: "number", textContent: `${show(line.quantity)} ${unitName(line.unit_type)}` }),
    el("td", { className: "number", textContent: line.reorder_level === null ? "Not set" : show(line.reorder_level) }),
    el("td", {
      className: "number",
      textContent: line.days === Infinity ? "No recent sales" : line.days > 0 && line.days < 1 ? "Under 1" : Math.floor(line.days),
    }))));
}

function drawStock() {
  const products = new Map();
  for (const line of stock) {
    if (!products.has(line.product_id)) products.set(line.product_id, { line, cells: new Map() });
    products.get(line.product_id).cells.set(line.store_id, line);
  }
  const head = el("tr", {}, el("th", { textContent: "Product" }), el("th", { textContent: "Unit" }),
    ...stores.map((store) => el("th", { className: "number", textContent: store.name })));
  const rows = [...products.values()].map(({ line, cells }) => el("tr", {},
    productName(line),
    el("td", { textContent: line.unit_type }),
    ...stores.map((store) => {
      const cell = cells.get(store.id);
      if (!cell) return el("td", { className: "number", textContent: "-" });
      const status = statusOf(cell);
      return el("td", { className: status ? "number status" : "number" },
        ...(status ? [statusIcon(status), `${status.label} `] : []), show(cell.quantity));
    })));
  $("stock-table").replaceChildren(el("thead", {}, head), el("tbody", {}, ...rows));
}

function fillProducts() {
  const chosen = $("product").value;
  const seen = new Map(stock.map((line) => [line.product_id, line]));
  $("product").replaceChildren(...[...seen.values()].map((line) =>
    el("option", { value: line.product_id, textContent: `${line.name_en} ${line.name_zh}` })));
  if (seen.has(Number(chosen))) $("product").value = chosen;
}

// --- Sales chart ---

// Three colors are validated for color blindness. More stores would need small
// separate charts rather than more colors.
const seriesColor = (index) => `var(--series-${index + 1})`;

function niceStep(max) {
  const rough = Math.max(max, 1) / 4;
  const power = 10 ** Math.floor(Math.log10(rough));
  return [1, 2, 5, 10].map((n) => n * power).find((n) => n >= rough);
}

function drawSales() {
  if (!sales) return;
  const { product, days, rows } = sales;
  const series = stores.slice(0, 3).map((store, index) => {
    const byDay = new Map(rows.filter((r) => r.store_id === store.id).map((r) => [r.day, r.quantity]));
    return { name: store.name, color: seriesColor(index), values: days.map((d) => Number(byDay.get(d) ?? 0)) };
  });
  const unit = unitName(product.unit_type);
  $("chart-note").textContent =
    `${product.name_en}, ${unit} sold per store. Full days only, US Central time.`;

  $("legend").replaceChildren(...series.map((s) => {
    const key = el("span", { className: "key" });
    key.style.borderColor = s.color;
    return el("span", {}, key, s.name);
  }));

  $("sales-table").replaceChildren(
    el("thead", {}, el("tr", {}, el("th", { textContent: "Day" }),
      ...series.map((s) => el("th", { className: "number", textContent: s.name })))),
    el("tbody", {}, ...days.map((day, i) => el("tr", {}, el("td", { textContent: showDay(day) }),
      ...series.map((s) => el("td", { className: "number", textContent: show(s.values[i]) }))))));

  drawChart(series, days, unit);
}

function drawChart(series, days, unit) {
  const box = $("chart");
  const width = Math.max(280, box.clientWidth);
  const height = 260;
  const edge = { top: 12, right: 16, bottom: 28, left: 44 };
  const step = niceStep(Math.max(...series.flatMap((s) => s.values)));
  const top = step * Math.max(1, Math.ceil(Math.max(...series.flatMap((s) => s.values)) / step));
  const x = (i) => edge.left + (i * (width - edge.left - edge.right)) / Math.max(1, days.length - 1);
  const y = (v) => height - edge.bottom - (v / top) * (height - edge.top - edge.bottom);

  const chart = svg("svg", {
    viewBox: `0 0 ${width} ${height}`, height, tabindex: "0", role: "img",
    "aria-label": `Line chart of ${unit} sold per day for ${series.map((s) => s.name).join(", ")}. `
      + "Use the left and right arrow keys to read each day.",
  });
  for (let value = 0; value <= top + step / 2; value += step) {
    chart.append(
      svg("line", {
        x1: edge.left, x2: width - edge.right, y1: y(value), y2: y(value),
        stroke: value === 0 ? "var(--axis)" : "var(--grid)",
      }),
      svg("text", { x: edge.left - 8, y: y(value) + 4, "text-anchor": "end" }, show(value)));
  }
  // As many date labels as fit, counted back so the latest day always has one.
  const every = Math.ceil(days.length / Math.max(2, Math.floor((width - edge.left) / 70)));
  days.forEach((day, i) => {
    if ((days.length - 1 - i) % every === 0) {
      const anchor = i === days.length - 1 ? "end" : "middle";
      const at = i === days.length - 1 ? x(i) + edge.right : x(i);
      chart.append(svg("text", { x: at, y: height - 8, "text-anchor": anchor }, showDay(day)));
    }
  });

  const crosshair = svg("line", {
    y1: edge.top, y2: height - edge.bottom, stroke: "var(--axis)", visibility: "hidden",
  });
  chart.append(crosshair);
  const dots = series.map((s) => {
    chart.append(svg("polyline", {
      points: s.values.map((v, i) => `${x(i)},${y(v)}`).join(" "),
      fill: "none", stroke: s.color, "stroke-width": 2, "stroke-linejoin": "round", "stroke-linecap": "round",
    }));
    return svg("circle", { r: 5, fill: s.color, stroke: "var(--surface)", "stroke-width": 2, visibility: "hidden" });
  });
  chart.append(...dots);

  const tooltip = el("div", { className: "tooltip", hidden: true });
  let current = days.length - 1;

  function point(index) {
    current = Math.min(days.length - 1, Math.max(0, index));
    crosshair.setAttribute("x1", x(current));
    crosshair.setAttribute("x2", x(current));
    crosshair.setAttribute("visibility", "visible");
    dots.forEach((dot, i) => {
      dot.setAttribute("cx", x(current));
      dot.setAttribute("cy", y(series[i].values[current]));
      dot.setAttribute("visibility", "visible");
    });
    tooltip.replaceChildren(el("div", { className: "day", textContent: showDay(days[current]) }),
      ...series.map((s) => {
        const key = el("span", { className: "key" });
        key.style.borderColor = s.color;
        return el("div", {}, key,
          el("strong", { textContent: `${show(s.values[current])} ${unit}` }), el("span", { textContent: s.name }));
      }));
    tooltip.hidden = false;
    const right = x(current) + 12 + tooltip.offsetWidth <= width;
    tooltip.style.left = `${Math.max(0, right ? x(current) + 12 : x(current) - 12 - tooltip.offsetWidth)}px`;
  }

  function leave() {
    tooltip.hidden = true;
    for (const mark of [crosshair, ...dots]) mark.setAttribute("visibility", "hidden");
  }

  chart.addEventListener("pointermove", (event) => {
    const at = event.clientX - chart.getBoundingClientRect().left;
    point(Math.round(((at - edge.left) / (width - edge.left - edge.right)) * (days.length - 1)));
  });
  chart.addEventListener("pointerleave", leave);
  chart.addEventListener("focus", () => point(current));
  chart.addEventListener("blur", leave);
  chart.addEventListener("keydown", (event) => {
    if (event.key !== "ArrowLeft" && event.key !== "ArrowRight") return;
    event.preventDefault();
    point(current + (event.key === "ArrowLeft" ? -1 : 1));
  });
  const hadFocus = box.contains(document.activeElement);
  box.replaceChildren(chart, tooltip);
  if (hadFocus) chart.focus();
}

// --- Loading ---

function showProblem() {
  $("updated").className = "problem";
  $("updated").textContent = lastUpdate
    ? `Cannot reach the server. Showing data from ${lastUpdate.toLocaleTimeString()}.`
    : "Cannot reach the server. Trying again shortly.";
}

async function loadSales() {
  const product = stock.find((line) => line.product_id === Number($("product").value));
  if (!product) return;
  const request = ++salesRequest;
  $("chart").classList.add("loading");
  try {
    const rows = await getJson(`/reports/daily-sales?product_id=${product.product_id}&days=${$("days").value}`);
    // A newer choice was made while this one was loading.
    if (request !== salesRequest) return;
    sales = { product, rows, days: [...new Set(rows.map((row) => row.day))] };
    drawSales();
  } finally {
    if (request === salesRequest) $("chart").classList.remove("loading");
  }
}

async function refresh() {
  try {
    [stores, stock] = await Promise.all([getJson("/stores"), getJson("/reports/stock")]);
    drawStores();
    drawReorder();
    drawStock();
    fillProducts();
    await loadSales();
    lastUpdate = new Date();
    $("updated").className = "";
    $("updated").textContent = `Updated ${lastUpdate.toLocaleTimeString()}`;
  } catch (error) {
    console.error(error);
    showProblem();
  }
}

async function keepRefreshing() {
  await refresh();
  setTimeout(keepRefreshing, REFRESH_MS);
}

for (const id of ["days", "product"]) {
  $(id).addEventListener("change", () => loadSales().catch((error) => {
    console.error(error);
    showProblem();
  }));
}
let drawnWidth = 0;
new ResizeObserver(([entry]) => {
  if (Math.abs(entry.contentRect.width - drawnWidth) < 1) return;
  drawnWidth = entry.contentRect.width;
  drawSales();
}).observe($("chart"));
keepRefreshing();
