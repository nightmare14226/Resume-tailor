const $ = id => document.getElementById(id);
/** el("p", { className: "soft" }, "text", otherElement) */
const el = (tag, props = {}, ...children) => {
  const node = Object.assign(document.createElement(tag), props);
  node.append(...children.filter(child => child !== null && child !== undefined && child !== false));
  return node;
};
const percent = share => `${Math.round(share * 100)}%`;
const list = (items, className = "points") => el("ul", { className }, ...items.map(item => el("li", {}, item)));
const part = (title, ...children) => el("section", {}, el("h2", {}, title), ...children);
let bases = [];
const baseName = id => bases.find(base => base.id === id)?.label ?? id;

async function api(path, options) {
  let response;
  try { response = await fetch(path, options); }
  catch { throw new Error("Could not reach the app. Check that it is running, then try again."); }
  if (response.status === 401) { location.href = "/login"; return new Promise(() => {}); }
  if (response.ok) return response.status === 204 ? null : response.json();
  const body = await response.json().catch(() => ({}));
  throw new Error(typeof body.detail === "string" ? body.detail : "Check the form: a field is missing, too short or too long.");
}
const send = (path, body) => api(path, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });

/* Base resumes */

async function loadBases() {
  bases = await api("/api/base-resumes");
  const chosen = $("base").value;
  $("base").replaceChildren(new Option(bases.length > 1 ? "Choose the best match for me" : "Use my base resume", ""), ...bases.map(b => new Option(b.label, b.id)));
  $("base").value = bases.some(b => b.id === chosen) ? chosen : "";
  $("noBases").hidden = bases.length > 0;
  $("bases").replaceChildren(...bases.map(base => {
    const remove = el("button", { className: "link", type: "button", onclick: () => deleteBase(base) }, "Delete");
    remove.setAttribute("aria-label", `Delete ${base.label}`);
    return el("li", { className: "resume" }, el("div", {}, el("strong", {}, base.label), el("p", { className: "soft" }, base.description), jobSkillsSwitch(base)), remove);
  }));
}

function jobSkillsSwitch(base) {
  const box = el("input", { type: "checkbox", checked: base.adds_job_skills });
  box.setAttribute("aria-label", `Include the skills and experience each job asks for: ${base.label}`);
  box.onchange = async () => {
    box.disabled = true;
    try {
      await api(`/api/base-resumes/${base.id}/job-skills`, { method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ on: box.checked }) });
      base.adds_job_skills = box.checked;
    } catch (error) { box.checked = base.adds_job_skills; report("addStatus", error.message); }
    finally { box.disabled = false; }
  };
  return el("label", { className: "check" }, box, "Include the skills and experience each job asks for");
}

function deleteBase(base) {
  const dialog = $("confirm");
  $("confirmTitle").textContent = `Delete the base resume "${base.label}"?`;
  $("confirmText").textContent = "This cannot be undone. Resumes you already tailored from it stay.";
  dialog.returnValue = "no";
  dialog.onclose = async () => {
    if (dialog.returnValue !== "yes") return;
    try { await api(`/api/base-resumes/${base.id}`, { method: "DELETE" }); await loadBases(); }
    catch (error) { report("addStatus", error.message); }
  };
  dialog.showModal();
}

const isJson = () => /\.json$/i.test($("file").files[0]?.name ?? "");
function fitAddForm() {
  // A JSON file already has its name and description.
  document.querySelectorAll(".forPdf").forEach(field => {
    field.hidden = isJson();
    field.querySelector("input").disabled = isJson();
  });
}
$("file").onchange = fitAddForm;

/* Forms */

const report = (id, text) => $(id).replaceChildren(el("p", { className: "notice bad" }, text));

function onSubmit(form, status, waiting, run) {
  form.onsubmit = async event => {
    event.preventDefault();
    const button = form.querySelector(".button");
    button.disabled = true;
    $(status).replaceChildren(el("p", { className: "soft" }, waiting()), el("div", { className: "busy" }));
    try { const done = await run(); $(status).replaceChildren(done ? el("p", { className: "soft" }, done) : ""); }
    catch (error) { report(status, error.message); }
    finally { button.disabled = false; }
  };
}

onSubmit($("tailorForm"), "tailorStatus", () => "Reading the job and writing your resume. This usually takes about 20 seconds.", async () => {
  const result = await send("/api/tailor", { job_description: $("jd").value, base_resume_id: $("base").value || null });
  loadRecent();
  location.hash = `result/${result.id}`;
});

onSubmit($("addForm"), "addStatus", () => isJson() ? "Adding the resume." : "Reading the PDF. This can take a minute.", async () => {
  const added = await api(isJson() ? "/api/base-resumes/json" : "/api/base-resumes", { method: "POST", body: new FormData($("addForm")) });
  $("addForm").reset();
  fitAddForm();
  await loadBases();
  return `Added "${added.label}".`;
});

/* Recent */

async function loadRecent() {
  let recent;
  try { recent = (await api("/api/history?limit=20")).entries.filter(item => item.is_here).slice(0, 8); }
  catch (error) { $("noRecent").textContent = error.message; $("noRecent").hidden = false; return; }
  $("noRecent").hidden = recent.length > 0;
  const day = new Intl.DateTimeFormat(undefined, { day: "numeric", month: "short", hour: "numeric", minute: "2-digit" });
  $("recent").replaceChildren(...recent.map(item => el("li", {}, el("a", { href: `#result/${item.id}` },
    el("strong", {}, item.role),
    el("span", { className: "score" }, String(item.ats)),
    el("span", { className: "soft small" }, [item.company, baseName(item.base_resume_id), day.format(item.created * 1000)].filter(Boolean).join(", "))))));
}

/* History */

let shownHistory = [], historySearch = 0;

function historyRow(item) {
  const day = new Intl.DateTimeFormat(undefined, { dateStyle: "medium", timeStyle: "short" }).format(item.created * 1000);
  const cells = [["Date", day], ["Base resume", baseName(item.base_resume_id)], ["ATS", item.ats], ["Keywords", `${item.keyword_match}%`],
    ["Role match", item.role_match === null ? "–" : `${item.role_match}%`], ["Tokens", item.tokens.toLocaleString()],
    ["Cost", item.cost === null ? "Not known" : `${item.estimated ? "About " : ""}${money(item.cost)}`], ["Saved", item.saved === null ? "–" : signedMoney(item.saved)]];
  return el("tr", {},
    el("th", { scope: "row" }, item.is_here ? el("a", { href: `#result/${item.id}` }, item.role) : el("strong", {}, item.role),
      el("span", { className: "soft small" }, `${item.company || "Company not named"}${item.is_here ? "" : ". Made on another copy of this app"}`)),
    ...cells.map(([name, value]) => { const cell = el("td", {}, String(value)); cell.dataset.name = name; return cell; }));
}
const signedMoney = dollars => dollars < 0 ? `−${money(-dollars)}` : money(dollars);

async function showHistory(more = false) {
  const current = ++historySearch, search = $("historySearch").value.trim();
  if (!shownHistory.length) $("historySums").textContent = "Opening the history.";
  try {
    const found = await api(`/api/history?${new URLSearchParams({ search, offset: more ? shownHistory.length : 0 })}`);
    if (current !== historySearch) return; // A newer search has started.
    shownHistory = more ? [...shownHistory, ...found.entries] : found.entries;
    const head = ["Role and company", "Date", "Base resume", "ATS", "Keywords", "Role match", "Tokens", "Cost", "Saved"];
    $("historySums").textContent = found.count
      ? `${found.count.toLocaleString()} ${found.count === 1 ? "resume" : "resumes"}. ${found.tokens.toLocaleString()} tokens, of which ${found.cached_tokens.toLocaleString()} were reused. Cost ${money(found.cost)}, saved ${signedMoney(found.saved)}.`
      : search ? "No role or company matches this search." : "Your tailored resumes will be listed here.";
    $("historyRows").replaceChildren(shownHistory.length ? el("table", { className: "history" },
      el("thead", {}, el("tr", {}, ...head.map(name => el("th", { scope: "col" }, name)))), el("tbody", {}, ...shownHistory.map(historyRow))) : "");
    $("historyMore").hidden = shownHistory.length >= found.count;
  } catch (error) { $("historySums").textContent = ""; report("historyRows", error.message); }
}
let typing;
$("historySearch").oninput = () => { clearTimeout(typing); typing = setTimeout(showHistory, 250); };
$("historyMore").onclick = () => showHistory(true);

/* Result */

function meter(before, after) {
  const bar = el("div", { className: "meter" }, el("i"), el("i"));
  bar.setAttribute("aria-hidden", "true");
  bar.children[0].style.width = `${after}%`;
  bar.children[1].style.width = `${Math.min(before, after)}%`;
  return bar;
}

function facts(rows) {
  return el("dl", { className: "facts" }, ...rows.flatMap(([name, value]) => [el("dt", {}, name), el("dd", {}, value)]));
}

function addedSkills(result) {
  const problem = el("div", { role: "status" });
  const chips = el("ul", { className: "chips" }, ...result.on_your_word.map(skill => {
    const remove = el("button", { type: "button", title: "Not mine: remove it" }, "×");
    remove.setAttribute("aria-label", `Not mine: remove ${skill}`);
    remove.onclick = async () => {
      chips.querySelectorAll("button").forEach(button => { button.disabled = true; });
      try { showResult(await send(`/api/results/${result.id}/not-mine`, { skill })); loadRecent(); }
      catch (error) {
        problem.replaceChildren(el("p", { className: "notice bad" }, error.message));
        chips.querySelectorAll("button").forEach(button => { button.disabled = false; });
      }
    };
    return el("li", {}, skill, remove);
  }));
  return part(`Added on your word (${result.on_your_word.length})`,
    el("p", { className: "soft" }, "The job asks for these, but your base resume does not list them. Remove any you could not explain in an interview. That also removes the bullets that name it, and the app will not add it again."), chips, problem);
}

const withResult = ({ text, result }) => result ? `${text.replace(/\.$/, "")}, ${result}.` : text;

/** Lets the candidate change a bullet and its suggested result before it is saved. */
function resultForm(result, bullet, job) {
  const box = el("textarea", { required: true, minLength: 20, maxLength: 500, rows: 5, value: withResult(bullet) });
  const problem = el("div", { role: "status" }), save = el("button", { className: "button" }, "Save");
  const form = el("form", { className: "complete" },
    el("label", {}, bullet.result ? "Correct the numbers or the text" : "Add your result, or change the text", box),
    el("p", { className: "soft small" }, `Saved in this resume and in your base resume under ${job.company}, so you do this once.`), problem, save);
  form.onsubmit = async event => {
    event.preventDefault();
    save.disabled = true;
    try { showResult(await send(`/api/results/${result.id}/complete`, { bullet, text: box.value })); loadRecent(); }
    catch (error) { problem.replaceChildren(el("p", { className: "notice bad" }, error.message)); save.disabled = false; box.focus(); }
  };
  form.open = () => box.focus();
  return form;
}

function bulletRows(result, bullets) {
  const problem = el("div", { role: "status" });
  const act = async (path, body) => {
    rows.querySelectorAll("button").forEach(button => { button.disabled = true; });
    try { showResult(await send(`/api/results/${result.id}/${path}`, body)); loadRecent(); }
    catch (error) {
      problem.replaceChildren(el("p", { className: "notice bad" }, error.message));
      rows.querySelectorAll("button").forEach(button => { button.disabled = false; });
    }
  };
  const link = (name, bullet, onclick) => {
    const button = el("button", { className: "link", type: "button", onclick }, name);
    button.setAttribute("aria-label", `${name}: ${bullet.text}`);
    return button;
  };
  const rows = el("ul", { className: "drafts" }, ...bullets.map(bullet => {
    const job = result.resume.jobs[bullet.job - 1];
    const remove = link(bullet.saved && bullet.own ? "Undo" : bullet.own ? "Not true" : "Remove", bullet, () => act("not-true", bullet));
    if (bullet.saved) return el("li", {}, el("p", {}, bullet.text), el("div", {}, el("span", { className: "soft small" }, `At ${job.company}. Approved, and saved to your base resume.`), remove));
    const form = resultForm(result, bullet, job);
    form.hidden = true;
    const edit = link(bullet.result ? "Edit" : "Add your result", bullet, () => {
      form.hidden = !form.hidden;
      edit.setAttribute("aria-expanded", String(!form.hidden));
      if (!form.hidden) form.open();
    });
    edit.setAttribute("aria-expanded", "false");
    const approve = bullet.result && link("Approve", bullet, () => act("complete", { bullet, text: withResult(bullet) }));
    return el("li", {}, el("p", {}, bullet.text),
      bullet.result && el("p", { className: "suggested" }, el("span", { className: "small" }, "Estimated result, not on your resume"), bullet.result),
      el("div", {}, el("span", { className: "soft small" }, `At ${job.company}`), el("span", {}, approve, edit, remove)), form);
  }));
  return [rows, problem];
}

function addedBullets(result) {
  const drafted = result.added_bullets.filter(bullet => !bullet.own);
  return drafted.length > 0 && part(`Bullets to check (${drafted.length})`,
    el("p", { className: "notice" }, "Claude drafted these because the job asks for this work and you said you have done it. Remove any that is not true for the company shown. The numbers are Claude's estimates, not your records: approve one only if it is what happened, or edit it first."), ...bulletRows(result, drafted));
}

function ownResults(result) {
  const own = result.added_bullets.filter(bullet => bullet.own);
  return own.length > 0 && part(`Results for your own bullets (${own.length})`,
    el("p", { className: "soft" }, "These bullets of yours state no result. Approve an estimate only if it is what happened, or edit it first."), ...bulletRows(result, own));
}

function details(result) {
  const { selection, coverage } = result;
  const names = where => coverage.filter(c => c.shown_in === where).map(c => c.asked).join(", ");
  const chances = Object.entries(selection.probabilities).sort((a, b) => b[1] - a[1]).map(([id, share]) => [`Match with ${baseName(id)}`, percent(share)]);
  const places = [["Shown in your work", "experience"], ["Only in your skills list", "skills"], ["Not on this resume", "missing"]].filter(([, where]) => names(where));
  return el("details", {}, el("summary", {}, "Technologies and details"),
    ...places.map(([title, where]) => el("div", {}, el("h3", {}, title), el("p", { className: "soft" }, names(where)))),
    facts([...chances, ["Skills kept", percent(result.skills_kept)]]),
    el("p", {}, el("a", { href: `/api/results/${result.id}/resume.json`, target: "_blank" }, "View the JSON")));
}

function roleMatch({ role }) {
  if (!role) return part("Role match", el("p", { className: "soft" }, "This resume has no role match score."));
  return part("Role match",
    el("p", { className: "total" }, el("b", {}, String(role.total)), el("span", { className: "soft" }, "of 100")),
    meter(role.total, role.total), el("p", {}, role.reason),
    facts([["Same kind of work", `${role.work}%`], ["Seniority", `${role.level}%`], ["Main requirements shown", `${role.requirements}%`]]),
    el("p", { className: "soft small" }, "Claude's rating of your summary and past jobs. It does not count your skills list or anything added on your word."));
}

function spending({ usage, scoring }) {
  const calls = [["Tailoring", usage], ["Role match", scoring]].filter(([, call]) => call);
  const modelName = id => id.replace(/^claude-(\w)(\w*)-(\d+)-(\d+).*$/, (_, first, rest, major, minor) => `${first.toUpperCase()}${rest} ${major}.${minor}`);
  const total = field => calls.reduce((sum, [, call]) => sum + (call[field] ?? 0), 0);
  const row = (name, model, read, written, cost) => el("tr", {}, el("th", { scope: "row" }, name, model && el("span", { className: "soft small" }, model)), ...[read.toLocaleString(), written.toLocaleString(), cost].map(value => el("td", {}, value)));
  return part("Tokens and cost",
    el("p", { className: "total" }, el("b", {}, `${usage.estimated ? "About " : ""}${money(total("cost"))}`), el("span", { className: "soft" }, `${(total("input_tokens") + total("output_tokens")).toLocaleString()} tokens`)),
    el("table", {}, el("thead", {}, el("tr", {}, ...["Step", "Read", "Written", "Cost"].map(name => el("th", { scope: "col" }, name)))),
      el("tbody", {}, ...calls.map(([name, call]) => row(name, modelName(call.model), call.input_tokens, call.output_tokens, call.cost === null ? "Not known" : money(call.cost))))),
    usage.cached_tokens > 0 && el("p", { className: "soft small" }, `${usage.cached_tokens.toLocaleString()} of the tokens read were reused from your last resume, at a much lower price.`));
}

function missingHelp(baseId) {
  const isOff = bases.some(base => base.id === baseId && !base.adds_job_skills);
  if (!isOff) return el("p", { className: "soft" }, "Add one to your base resume if it is true.");
  return el("p", { className: "notice" }, "This base resume does not add skills that it does not list. If you have the skills your jobs ask for, turn on “Include the skills and experience each job asks for” in ",
    el("a", { href: "#resumes" }, "Base resumes"), ", then tailor again.");
}

function showResult(result) {
  const { ats, ats_before: before, selection, coverage } = result, url = `/api/results/${result.id}/resume.pdf`;
  const how = { jev: `chosen by Jev with ${percent(selection.confidence)} confidence`, manual: "chosen by you", only_one: "your only base resume" }[selection.method];
  const shown = coverage.filter(c => c.shown_in !== "missing").length;
  const title = el("h1", { tabIndex: -1 }, result.job_title || "Tailored resume");
  const frame = el("iframe", { title: "Tailored resume", src: `${url}?v=${result.on_your_word.length}-${result.added_bullets.length}-${result.added_bullets.filter(b => b.saved).length}#navpanes=0&view=FitH` });
  const review = el("div", { className: "card review" },
    part("ATS score",
      el("p", { className: "total" }, el("b", {}, String(ats.total)), el("span", { className: "soft" }, `of 100, was ${before.total}`)),
      meter(before.total, ats.total),
      el("p", { className: "soft small" }, "An estimate of how many of the job's words are on the resume. It does not say how well the job fits you."),
      result.ad_language && el("p", { className: "notice" }, `This job ad is in ${result.ad_language} and your resume is not, so the score compares translated words. An employer who searches in ${result.ad_language} finds fewer of them.`),
      facts([["Keywords found", `${ats.keyword_match}%`], ["Technologies covered", `${shown} of ${coverage.length}`], ["Job title in the headline", ats.title_match ? "Yes" : "No"]])),
    addedBullets(result),
    ownResults(result),
    roleMatch(result),
    spending(result),
    selection.uncertain && el("p", { className: "notice" }, "The match was not clear. Check that this is the right base resume, or choose one yourself and tailor again."),
    result.on_your_word.length > 0 && addedSkills(result),
    ats.missing.length > 0 && part("Keywords still missing", missingHelp(selection.base_resume_id), list(ats.missing, "chips missing")),
    result.gaps.length > 0 && part("Prepare an example", el("p", { className: "soft" }, "The job asks for these, and your base resume does not show them in a job."), list(result.gaps)),
    result.corrections.length > 0 && part("Removed by the truth check", list(result.corrections.map(c => `${c.where}: ${c.reason}`))),
    details(result));
  $("result").replaceChildren(
    el("div", { className: "head" },
      el("div", {}, title, el("p", { className: "soft" }, `From ${baseName(selection.base_resume_id)}, ${how}. ${result.pages} ${result.pages === 1 ? "page" : "pages"}.`)),
      el("div", { className: "actions" }, el("a", { className: "button second", href: "#tailor" }, "Tailor another"), el("a", { className: "button", href: url, download: result.file_name }, "Download PDF"))),
    el("div", { className: "result" }, frame, review));
}

async function openResult(id) {
  $("result").replaceChildren(el("p", { className: "soft" }, "Opening the resume."));
  try { showResult(await api(`/api/results/${encodeURIComponent(id)}`)); }
  catch (error) { $("result").replaceChildren(el("p", { className: "notice bad" }, error.message)); }
}

/* Moving between screens */

async function go(isFirst) {
  const [name, id] = location.hash.slice(1).split("/");
  const screen = ["resumes", "history", "dashboard"].includes(name) || (name === "result" && id) ? name : "tailor";
  for (const section of ["tailor", "result", "resumes", "history", "dashboard"]) $(section).hidden = section !== screen;
  document.querySelectorAll("nav a").forEach(link => {
    if (link.hash === (screen === "result" ? "#tailor" : `#${screen}`)) link.setAttribute("aria-current", "page");
    else link.removeAttribute("aria-current");
  });
  if (screen === "result") await openResult(id);
  if (screen === "history") await showHistory();
  if (screen === "dashboard") await showDashboard();
  if (isFirst === true) return;
  scrollTo(0, 0);
  $(screen).querySelector("h1")?.focus({ preventScroll: true });
}
addEventListener("hashchange", go);
document.querySelectorAll("input[name=period]").forEach(choice => { choice.onchange = drawDashboard; });

$("signOut").onclick = async () => {
  try { await api("/logout", { method: "POST" }); location.href = "/login"; }
  catch (error) { warn(error.message); }
};
const warn = text => { $("problem").textContent = text; $("problem").hidden = false; };

(async () => {
  try {
    const status = await api("/api/status");
    $("signOut").hidden = !status.sign_out;
    await loadBases();
    const missing = [!status.claude && "ANTHROPIC_API_KEY", !status.jev && bases.length > 1 && "TYPESAFE_API_KEY"].filter(Boolean);
    if (missing.length) warn(`Add ${missing.join(" and ")} to the .env file or your host's settings, then restart.`);
    await Promise.all([go(true), loadRecent()]);
  } catch (error) { warn(error.message); go(true); }
})();
