/* The dashboard. app.js calls showDashboard() each time the screen opens. */

const DAYS = 30, MONTHS = 12;
let dashboardData = { resumes: [], calls: [] };

const short = new Intl.NumberFormat(undefined, { notation: "compact", maximumFractionDigits: 1 });
function money(dollars) {
  if (dollars > 0 && dollars < 0.0001) return "under $0.0001";
  const digits = dollars === 0 || dollars >= 0.1 ? 2 : dollars >= 0.01 ? 3 : 4;
  return `$${dollars.toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: digits })}`;
}

/* Days and months are those of this browser's time zone. */
const dayKey = date => `${date.getFullYear()}-${date.getMonth()}-${date.getDate()}`;
const monthKey = date => `${date.getFullYear()}-${date.getMonth()}`;

function periods(isMonthly) {
  const now = new Date();
  const count = isMonthly ? MONTHS : DAYS;
  const format = (options, date) => new Intl.DateTimeFormat(undefined, options).format(date);
  return Array.from({ length: count }, (_, i) => {
    const back = count - 1 - i;
    const date = isMonthly ? new Date(now.getFullYear(), now.getMonth() - back, 1) : new Date(now.getFullYear(), now.getMonth(), now.getDate() - back);
    return {
      key: (isMonthly ? monthKey : dayKey)(date),
      tick: format(isMonthly ? { month: "short" } : { day: "numeric", month: "short" }, date),
      name: format(isMonthly ? { month: "long", year: "numeric" } : { weekday: "short", day: "numeric", month: "short", year: "numeric" }, date),
    };
  });
}

const average = values => values.length ? Math.round(values.reduce((sum, value) => sum + value, 0) / values.length) : null;

/** Totals for the entries that `isIn` accepts by their date. */
function sumUp(isIn) {
  const inside = entry => isIn(new Date(entry.time * 1000));
  const resumes = dashboardData.resumes.filter(inside), calls = dashboardData.calls.filter(inside);
  const add = field => calls.reduce((sum, call) => sum + (call[field] ?? 0), 0);
  const scores = field => resumes.map(resume => resume[field]).filter(score => score !== null);
  return {
    resumes: resumes.length, read: add("input_tokens"), written: add("output_tokens"), tokens: add("input_tokens") + add("output_tokens"), cost: add("cost"),
    keyword: average(scores("keyword_match")), role: average(scores("role_match")), ats: average(scores("ats")), rated: scores("role_match").length,
    estimated: calls.some(call => call.estimated), unpriced: calls.some(call => call.cost === null),
  };
}

function tile(name, today, month) {
  return el("div", { className: "card tile" }, el("h2", {}, name),
    el("div", {}, el("p", {}, el("b", {}, today), el("span", { className: "soft" }, "today")), el("p", {}, el("b", {}, month), el("span", { className: "soft" }, "this month"))));
}

function scoreRow(name, value, note) {
  const bar = el("div", { className: "meter" }, el("i"), el("i"));
  bar.setAttribute("aria-hidden", "true");
  bar.children[1].style.width = `${value ?? 0}%`;
  return el("div", {}, el("p", { className: "score-name" }, el("strong", {}, name), el("b", {}, value === null ? "–" : `${value}%`)), bar, el("p", { className: "soft small" }, note));
}

/** The first round number at or above the largest value, with a round half. */
function roundTop(largest, isWhole) {
  if (largest <= 0) return isWhole ? 2 : 0.1;
  const size = 10 ** Math.floor(Math.log10(largest));
  const top = [1, 2, 4, 6, 8, 10].map(step => step * size).find(step => step >= largest * 0.9999);
  return isWhole ? Math.max(top, 2) : top;
}

function columnChart(title, rows, field, format, describe) {
  const top = roundTop(Math.max(...rows.map(row => row[field])), field !== "cost");
  const total = rows.reduce((sum, row) => sum + row[field], 0);
  const tip = el("div", { className: "tip", hidden: true });
  const columns = rows.map(row => {
    const bar = el("i");
    bar.style.height = `${row[field] / top * 100}%`;
    return el("div", { className: row[field] ? "column" : "column none" }, bar);
  });
  const plot = el("div", { className: "plot", tabIndex: 0 }, ...[1, 0.5, 0].map(share => {
    const line = el("span", { className: "line" }, el("span", {}, format(top * share)));
    line.style.bottom = `${share * 100}%`;
    return line;
  }), ...columns, tip);
  plot.setAttribute("role", "group");
  plot.setAttribute("aria-label", `${title}. ${format(total)} in total. Use the left and right arrow keys to read each column.`);
  tip.setAttribute("aria-live", "polite");

  let current = -1;
  const show = index => {
    columns[current]?.classList.remove("on");
    current = index;
    tip.hidden = index < 0;
    if (index < 0) return;
    columns[index].classList.add("on");
    tip.replaceChildren(el("strong", {}, format(rows[index][field])), el("span", {}, rows[index].name), ...describe(rows[index]).map(text => el("span", {}, text)));
    const middle = columns[index].offsetLeft + columns[index].offsetWidth / 2, half = tip.offsetWidth / 2;
    tip.style.left = `${Math.min(Math.max(middle, half), plot.clientWidth - half)}px`;
  };
  columns.forEach((column, index) => { column.onpointerenter = () => show(index); });
  plot.onpointerleave = () => show(-1);
  plot.onfocus = () => { if (plot.matches(":focus-visible")) show(rows.length - 1); };
  plot.onblur = () => show(-1);
  plot.onkeydown = event => {
    const move = { ArrowLeft: -1, ArrowRight: 1 }[event.key];
    if (event.key === "Escape") show(-1);
    if (!move) return;
    event.preventDefault();
    show(Math.min(Math.max((current < 0 ? rows.length : current) + move, 0), rows.length - 1));
  };

  const every = rows.length > 12 ? 7 : 3;
  const ticks = el("div", { className: "ticks" }, ...rows.map((row, i) => el("span", {}, (rows.length - 1 - i) % every === 0 ? el("span", {}, row.tick) : "")));
  ticks.setAttribute("aria-hidden", "true");
  return el("section", { className: "card chart" }, el("h2", {}, title), el("p", { className: "soft" }, `${format(total)} in total`), plot, ticks);
}

function numbersTable(rows, isMonthly) {
  const used = rows.filter(row => row.resumes || row.tokens).reverse();
  const score = value => value === null ? "–" : `${value}%`;
  const head = [isMonthly ? "Month" : "Day", "Resumes", "Tokens read", "Tokens written", "Spent", "Keyword match", "Role match", "ATS score"];
  return el("details", { className: "card" }, el("summary", {}, "View the numbers as a table"),
    el("div", { className: "scroll" }, el("table", {},
      el("thead", {}, el("tr", {}, ...head.map(name => el("th", { scope: "col" }, name)))),
      el("tbody", {}, ...used.map(row => el("tr", {}, el("th", { scope: "row" }, row.name),
        ...[row.resumes.toLocaleString(), row.read.toLocaleString(), row.written.toLocaleString(), money(row.cost), score(row.keyword), score(row.role), row.ats ?? "–"].map(value => el("td", {}, String(value)))))))));
}

function drawDashboard() {
  const isMonthly = document.querySelector("input[name=period]:checked").value === "months";
  const now = new Date();
  const today = sumUp(date => dayKey(date) === dayKey(now)), month = sumUp(date => monthKey(date) === monthKey(now));
  $("tiles").replaceChildren(
    tile("Resumes tailored", today.resumes.toLocaleString(), month.resumes.toLocaleString()),
    tile("Tokens used", short.format(today.tokens), short.format(month.tokens)),
    tile("Money spent", money(today.cost), money(month.cost)));

  const keyOf = isMonthly ? monthKey : dayKey;
  const rows = periods(isMonthly).map(period => ({ ...period, ...sumUp(date => keyOf(date) === period.key) }));
  const keys = new Set(rows.map(row => row.key));
  const all = sumUp(date => keys.has(keyOf(date)));
  const from = count => count ? `From ${count} ${count === 1 ? "resume" : "resumes"}.` : "No scores yet.";
  const notes = ["Claude only. Jev, which picks the base resume, costs far less than a cent per job and is not counted."];
  if (all.estimated) notes.push("Resumes made before the dashboard existed have an estimated cost and no role match.");
  if (all.unpriced) notes.push("Some calls used a model whose price this app does not know. Their tokens count, but not their cost.");
  $("scoped").replaceChildren(
    el("section", { className: "card averages" }, el("h2", {}, "Average scores"),
      el("div", {},
        scoreRow("Keyword match", all.keyword, `The job's words that are on the resume. ${from(all.resumes)}`),
        scoreRow("Role match", all.role, `How well your past work fits the job. ${from(all.rated)}`),
        scoreRow("ATS score", all.ats, `Keywords, job title and sections together. ${from(all.resumes)}`))),
    el("div", { className: "charts" },
      columnChart("Resumes tailored", rows, "resumes", value => value.toLocaleString(), () => []),
      columnChart("Tokens used", rows, "tokens", value => short.format(value), row => [`${row.read.toLocaleString()} read`, `${row.written.toLocaleString()} written`]),
      columnChart("Money spent", rows, "cost", money, row => row.resumes ? [`${row.resumes} ${row.resumes === 1 ? "resume" : "resumes"}`] : [])),
    numbersTable(rows, isMonthly),
    el("p", { className: "soft small" }, notes.join(" ")));
}

async function showDashboard() {
  try { dashboardData = await api("/api/dashboard"); drawDashboard(); }
  catch (error) { $("scoped").replaceChildren(el("p", { className: "notice bad" }, error.message)); }
}
