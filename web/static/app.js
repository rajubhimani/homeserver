"use strict";

// ── Helpers ──

const $ = (id) => document.getElementById(id);
const main = $("main"), dialog = $("dialog"), jobBar = $("job");

/** h("button", {class: "main", onclick: f}, "Save"): text is always set as text, never as HTML. */
function h(tag, props = {}, ...children) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(props)) {
    if (v === null || v === undefined || v === false) continue;
    if (k.startsWith("on")) el.addEventListener(k.slice(2), v);
    else if (["value", "checked", "disabled"].includes(k)) el[k] = v;
    else el.setAttribute(k, v === true ? "" : v);
  }
  el.append(...children.flat(Infinity).filter((c) => c !== null && c !== undefined && c !== false));
  return el;
}

/** replaceChildren that leaves out what a condition turned off. */
const fill = (el, ...children) => el.replaceChildren(...children.flat(Infinity).filter(Boolean));

const button = (label, onclick, cls) => h("button", { type: "button", class: cls, onclick }, label);
const note = (...text) => h("p", { class: "note" }, ...text);
const gb = (mb) => (mb >= 1024 ? `${(mb / 1024).toFixed(1)} GB` : `${mb} MB`);

let key = "";

async function api(path, body) {
  let reply;
  try {
    reply = await fetch(`/api/${path}`, {
      method: body ? "POST" : "GET",
      headers: { "X-Key": key, ...(body && { "Content-Type": "application/json" }) },
      body: body && JSON.stringify(body),
    });
  } catch {
    throw new Error("The page lost its connection. Is “make web” still running in the terminal?");
  }
  const data = await reply.json().catch(() => ({}));
  if (!reply.ok) throw new Error(typeof data.detail === "string" ? data.detail : `Something went wrong (${reply.status}).`);
  return data;
}

/** Run an action from a button: it can't be pressed twice, and a problem is shown in `where`. */
function guarded(where, action) {
  return async (event) => {
    const btn = event.currentTarget;
    btn.disabled = true;
    where.textContent = "";
    try { await action(); } catch (e) { where.textContent = e.message; } finally { btn.disabled = false; }
  };
}

const problemLine = () => h("p", { class: "bad", role: "alert" });

/** A question before something happens. `action` runs on the main button; the dialog stays open if it fails. */
function ask({ title, body = [], label, danger, action }) {
  const problem = problemLine();
  fill(dialog,
    h("h2", {}, title), ...[body].flat(), problem,
    h("div", { class: "row" }, button("Cancel", () => dialog.close()),
      button(label, guarded(problem, async () => { await action(); dialog.close(); }), danger ? "danger" : "main")));
  if (!dialog.open) dialog.showModal();
}

function tell(title, text) {
  dialog.replaceChildren(h("h2", {}, title), h("p", {}, text), h("div", { class: "row" }, button("Close", () => dialog.close(), "main")));
  if (!dialog.open) dialog.showModal();
}

/** Inputs for the values only the user has. Returns [elements, () => answers]. */
function askFields(asks) {
  const fields = asks.map((a) => ({ a, input: h("input", { type: a.secret ? "password" : "text", autocomplete: "off" }) }));
  const els = fields.map(({ a, input }) => h("label", { class: "field" }, h("span", {}, `${a.name}: ${a.key}`), input,
    h("span", { class: "muted small" }, a.text)));
  return [els, () => fields.filter((f) => f.input.value.trim())
    .map(({ a, input }) => ({ service: a.service, key: a.key, value: input.value.trim() }))];
}

// ── Jobs ──

let job = null; // the newest job, while it runs or until its result is dismissed
let watched = 0; // a newer job takes the status bar over from an older one

async function run(action, extra = {}) {
  job = await api("jobs", { action, ...extra });
  watch();
}

function showJob(last) {
  const running = job.status === "running";
  const word = { running: "", done: "Done", failed: "Failed", stopped: "Interrupted" }[job.status];
  jobBar.hidden = false;
  fill(jobBar,
    running && h("span", { class: "spin" }), h("strong", { class: running ? "" : job.status === "done" ? "good" : "bad" }, word || job.title),
    h("span", { class: "last muted small" }, running ? last : job.title),
    h("a", { class: "button", href: `#activity/${job.id}` }, "See output"),
    !running && button("Dismiss", () => { jobBar.hidden = true; }));
}

async function watch() {
  const turn = ++watched;
  let after = 0, last = "", misses = 0;
  const id = job.id;
  showJob("Starting…");
  while (true) {
    try {
      const part = await api(`jobs/${id}/log?after=${after}`);
      if (turn !== watched) return;
      misses = 0;
      after = part.next;
      last = part.text.trim().split("\n").pop() || last;
      job = part;
      showJob(last);
      if (part.status !== "running" && !part.more) break;
      if (part.more && part.status !== "running") continue;
    } catch (e) {
      if (turn !== watched) return;
      if (++misses === 5) { jobBar.replaceChildren(h("span", { class: "bad" }, e.message)); break; }
    }
    await new Promise((r) => setTimeout(r, 1000));
  }
  if (["apps", "backups"].includes(route()[0]) && !dialog.open) render();
}

// ── Apps ──

let filter = "", search = "";

async function appsPage(show) {
  const s = await api("ask/state");
  if (s.missing_folders.length || (!s.has_stack && !s.apps.some((a) => a.running))) {
    return show(welcome(s));
  }
  const running = s.apps.filter((a) => a.running).length;
  filter ||= s.has_stack ? "mine" : "all";
  const list = h("div");
  const draw = () => {
    const words = search.toLowerCase();
    const shown = s.apps.filter((a) => (filter === "all" || (filter === "running" ? a.running : a.why || a.base))
      && `${a.name} ${a.slug} ${a.desc} ${a.replaces}`.toLowerCase().includes(words));
    list.replaceChildren(...Object.entries(s.categories).map(([id, label]) => {
      const cards = shown.filter((a) => a.category === id).sort((a, b) => a.name.localeCompare(b.name));
      return cards.length ? h("section", {}, h("h2", {}, label), h("div", { class: "grid" }, cards.map((a) => appCard(a, s)))) : "";
    }));
    if (!shown.length) list.replaceChildren(h("p", { class: "muted" }, "No apps match."));
  };
  const chips = [...(s.has_stack ? [["mine", "My apps"]] : []), ["running", "Running"], ["all", "All apps"]].map(([id, label]) =>
    h("button", { type: "button", class: "chip", "aria-pressed": String(filter === id), onclick: (e) => {
      filter = id;
      for (const c of chips) c.setAttribute("aria-pressed", String(c === e.currentTarget));
      draw();
    } }, label));
  draw();
  show([
    h("div", { class: "row spread head" },
      h("div", {}, h("h1", {}, "Apps"), h("p", { class: "muted" }, `${running} of ${s.apps.length} running on ${s.runtime}`)),
      s.has_stack && h("div", { class: "row" },
        button("Start my apps", () => ask({ title: "Start all your apps?", body: h("p", {}, "Apps that are running already are left alone."), label: "Start", action: () => run("start-all") })),
        button("Stop my apps", () => ask({ title: "Stop all your apps?", body: h("p", {}, "Each app is saved in a snapshot first. The landing page and proxy keep running."), label: "Stop", danger: true, action: () => run("stop-all") })))),
    s.runtime_problem && note(s.runtime_problem),
    h("div", { class: "row tools" },
      h("input", { type: "search", placeholder: "Find an app, or what it replaces", "aria-label": "Find an app", value: search, oninput: (e) => { search = e.target.value; draw(); } }),
      chips),
    list,
  ]);
}

function appCard(a, s) {
  const icon = h("div", { class: `icon ${a.color}`, "aria-hidden": "true" });
  icon.innerHTML = `<svg viewBox="0 0 18 18" fill="none">${a.svg}</svg>`; // from services.json, this project's own file
  const act = (action) => () => run(action, { app: a.slug }).catch((e) => tell(a.name, e.message));
  const off = !!s.runtime_problem;
  const actions = a.running
    ? [a.url && h("a", { class: "button main", href: a.url, target: "_blank", rel: "noopener noreferrer" }, "Open"),
       button("Restart", act("restart")),
       !a.base && button("Stop", () => ask({ title: `Stop ${a.name}?`, body: h("p", {}, "A snapshot is made first. Its data is kept."), label: "Stop", danger: true, action: () => run("stop", { app: a.slug }) }))]
    : [h("button", { type: "button", class: "main", disabled: off, onclick: () => startDialog(a) }, "Start")];
  if (a.why === "chosen") {
    actions.push(button("Remove", () => ask({ title: `Remove ${a.name} from your apps?`, label: "Remove", danger: true,
      body: h("p", {}, "It is stopped and no longer starts with the others. Its data is kept, and Start brings it back."),
      action: () => run("remove", { app: a.slug }) })));
  }
  const why = a.base ? "part of the base" : a.why === "chosen" ? "in your apps" : a.why;
  return h("article", { class: "card app" },
    h("div", { class: "row" }, icon, h("div", { class: "title" }, h("h3", {}, a.name),
      h("span", { class: `status ${a.running ? "on" : ""}` }, a.running ? "Running" : "Stopped"), why && h("span", { class: "muted small" }, ` · ${why}`))),
    h("p", { class: "desc small" }, a.desc || "Runs in the background for other apps."),
    a.replaces && h("p", { class: "muted small" }, `Instead of ${a.replaces}`),
    a.held && h("p", { class: "small bad" }, "Create its admin account, then press Restart. Until then only this computer can reach it."),
    h("div", { class: "row" }, actions));
}

async function startDialog(a) {
  let p;
  try { p = await api("ask/start_preview", { app: a.slug }); } catch (e) { return tell(a.name, e.message); }
  const also = [...p.apps.filter((x) => x.slug !== a.slug).map((x) => `${x.name} (${x.why})`), ...p.others];
  const [fields, answers] = askFields(p.asks);
  ask({
    title: `Start ${a.name}?`, label: "Start",
    body: [also.length && h("p", {}, `This also starts ${also.join(", ")}.`), memoryLine(p),
      p.joins_stack && h("p", { class: "muted" }, "It joins your apps, so it starts with them from now on."),
      fields.length > 0 && h("p", {}, "It needs a few values only you have:"), ...fields].filter(Boolean),
    action: () => run("start", { app: a.slug, answers: answers() }),
  });
}

function memoryLine(p) {
  const more = p.unmeasured.length ? `, plus ${p.unmeasured.join(", ")} (not measured)` : "";
  const tight = p.ram_mb && p.idle_mb > p.ram_mb * 0.8;
  return h("p", { class: tight ? "bad" : "muted" },
    `Memory when idle: about ${gb(p.idle_mb)}${more}.` + (p.ram_mb ? ` This computer has ${gb(p.ram_mb)}.` : "") + (tight ? " That is too tight: pick fewer apps." : ""));
}

function welcome(s) {
  return h("div", { class: "panel" }, h("h1", {}, "Welcome"),
    s.runtime_problem && note(s.runtime_problem),
    h("p", {}, "Your server isn't set up yet. Pick how you want to begin."),
    h("div", { class: "card" }, h("h3", {}, "Start fresh"), h("p", {}, "Answer a few questions. You get a list of apps to check before anything starts."),
      h("a", { class: "button main", href: "#setup" }, "Set up my server")),
    h("div", { class: "card" }, h("h3", {}, "I have a backup drive"), h("p", {}, "Bring back every app and setting from your old computer."),
      h("a", { class: "button", href: "#bring-back" }, "Bring everything back")));
}

// ── Setup ──

const RUNTIME_HINTS = { docker: "The usual choice.", podman: "Runs under your own account, without a root service." };

/** Docker or Podman, kept in a.runtime. `moving`: there are apps already, which stay with the one they ran on. */
function runtimeOptions(o, a, moving) {
  const warning = note(`${o.move}.`);
  const podman = h("p", { class: "muted small" }, "Podman is set to keep your apps running after you log out, and to start them again after a reboot.");
  const sync = () => { warning.hidden = !moving || a.runtime === o.runtime_now; podman.hidden = a.runtime !== "podman"; };
  const options = h("fieldset", {}, h("legend", { class: "muted small" }, "Podman is newer here: only a few apps have been checked with it so far."), o.runtimes.map((r) => h("label", { class: "option" },
    h("input", { type: "radio", name: "runtime", value: r.id, checked: a.runtime === r.id, onchange: () => { a.runtime = r.id; sync(); } }),
    h("span", {}, r.label, h("span", { class: "muted small" }, ` ${RUNTIME_HINTS[r.id]}`), r.problem && h("span", { class: "bad small" }, ` ${r.problem}.`)))));
  sync();
  return [[options, podman, warning], () => {
    const problem = o.runtimes.find((r) => r.id === a.runtime).problem;
    if (problem) throw new Error(`${problem}. Fix that and reload, or pick the other one.`);
  }];
}

async function setupPage(show) {
  const o = await api("ask/setup_options");
  const first = o.profiles[0];
  const a = o.current ? structuredClone(o.current)
    : { users: first.users, reach: ["home"], goals: [...first.goals], choices: structuredClone(first.choices), email: "catch" };
  Object.assign(a, { runtime: o.runtime, folder: o.default_folder, domain: o.domain });
  const hasFolders = Object.values(o.folders).every(Boolean);
  const steps = [runtime, who, reach, where, goals, email, review];
  let at = 0;

  const radio = (name, value, label, checked, onchange, hint) => h("label", { class: "option" },
    h("input", { type: "radio", name, value, checked, onchange }), h("span", {}, label, hint && h("span", { class: "muted small" }, ` ${hint}`)));
  const check = (label, checked, onchange, hint) => h("label", { class: "option" },
    h("input", { type: "checkbox", checked, onchange }), h("span", {}, label, hint && h("span", { class: "muted small" }, ` ${hint}`)));
  const toggle = (list, id, on) => { const i = list.indexOf(id); if (on && i < 0) list.push(id); if (!on && i >= 0) list.splice(i, 1); };

  async function draw() {
    const problem = problemLine();
    const { title, body, next = "Next", go } = await steps[at]();
    const back = at > 0 && button("Back", () => { at--; draw(); });
    show(h("div", { class: "panel" }, h("p", { class: "muted small" }, `Step ${at + 1} of ${steps.length}`), h("h1", {}, title), ...[body].flat().filter(Boolean), problem,
      h("div", { class: "row" }, back, button(next, guarded(problem, async () => {
        if (go) await go();
        if (at < steps.length - 1) { at++; await draw().catch((e) => { at--; throw e; }); main.focus(); }
      }), "main"))));
  }

  function runtime() {
    const [options, go] = runtimeOptions(o, a, !!o.current);
    return { title: "What should run your apps?", body: options, go };
  }

  function who() {
    const users = h("input", { type: "number", min: 1, value: a.users });
    const pick = (p) => () => { a.users = users.value = p.users; a.goals = [...p.goals]; a.choices = structuredClone(p.choices); };
    return { title: "Who will use it?",
      body: [h("p", { class: "muted" }, "A quick start ticks apps for you. You can change them later on."),
        h("fieldset", {}, h("legend", {}, "Quick start"),
          o.current && radio("profile", "keep", "Keep my answers", true, () => { a.goals = [...o.current.goals]; a.choices = structuredClone(o.current.choices); a.users = users.value = o.current.users; }),
          o.profiles.map((p, i) => radio("profile", p.id, p.label, !o.current && i === 0 && a.goals.length > 0, pick(p))),
          radio("profile", "empty", "Start empty", false, pick({ users: 1, goals: [], choices: {} }))),
        h("label", { class: "field" }, h("span", {}, "How many people?"), users)],
      go() { a.users = Number(users.value); if (!Number.isInteger(a.users) || a.users < 1) throw new Error("Enter a whole number, 1 or more."); } };
  }

  function reach() {
    const on = { lan: a.reach.includes("lan"), private: a.reach.some((r) => ["vpn", "tailscale"].includes(r)), domain: a.reach.includes("domain") };
    let vpn = a.reach.includes("tailscale") || (!on.private && a.runtime === "podman") ? "tailscale" : "vpn"; // WireGuard here needs root
    const domain = h("input", { type: "text", value: a.domain, placeholder: "home.mydomain.net", autocapitalize: "off", spellcheck: "false" });
    const hint = h("span", { class: "muted small" });
    const field = h("label", { class: "field" }, h("span", {}, "Your domain"), domain, hint);
    const kinds = h("fieldset", { class: "indent" }, h("legend", { class: "muted small" }, "Which VPN?"),
      radio("vpn", "vpn", "WireGuard", vpn === "vpn", () => { vpn = "vpn"; }, a.runtime === "podman" ? "Probably won't start with Podman under your own user." : "Runs on this server."),
      radio("vpn", "tailscale", "Tailscale", vpn === "tailscale", () => { vpn = "tailscale"; }, "You install it on this computer and your devices."));
    const sync = () => {
      kinds.hidden = !on.private;
      field.hidden = !on.lan && !on.private && !on.domain;
      hint.textContent = on.private || on.domain ? "A domain you own, managed at Cloudflare."
        : "Optional. With a domain at Cloudflare your apps get https. Without one they are at addresses like immich.local, without https.";
    };
    const option = (id, label, text) => check(label, on[id], (e) => { on[id] = e.target.checked; sync(); }, text);
    sync();
    return { title: "Who can open your apps?",
      body: [h("p", {}, "This computer always can. Tick who else may, or nothing to keep it to this computer."),
        h("fieldset", {}, option("lan", "My home network", "Phones and laptops on your Wi-Fi."),
          option("private", "My private network (VPN)", "Only devices you add, from anywhere."), kinds,
          option("domain", "The internet", "Anyone with the address, so each app's login matters. Uses a Cloudflare Tunnel.")), field],
      go() {
        if (on.lan && o.home_problem) throw new Error(`Home network: ${o.home_problem}.`);
        a.reach = [on.lan && "lan", on.private && vpn, on.domain && "domain"].filter(Boolean);
        a.domain = a.reach.length ? domain.value.trim() : "";
        if ((on.private || on.domain) && !a.domain) throw new Error("Enter your domain. The VPN and the internet need one.");
        if (!a.reach.length) a.reach = ["home"];
      } };
  }

  function where() {
    if (hasFolders) {
      return { title: "Where your data lives", body: [h("p", {}, "Already chosen. To move data, see the maintenance guide."),
        h("ul", {}, Object.values(o.folders).map((f) => h("li", {}, f)))] };
    }
    const folder = h("input", { type: "text", value: a.folder });
    return { title: "Where should your data live?",
      body: [h("label", { class: "field" }, h("span", {}, "Folder"), folder), h("p", { class: "muted" }, "Photos, app data and snapshots go inside. It is created for you.")],
      go() { a.folder = folder.value.trim(); if (!/^[~/]/.test(a.folder)) throw new Error("Use a full path, starting with / or ~."); } };
  }

  function goals() {
    const row = (g) => {
      const many = g.choices.length > 1;
      const picks = () => (a.choices[g.id]?.length ? a.choices[g.id] : (a.choices[g.id] = [g.choices[0].id]));
      const sub = many && h("fieldset", { hidden: !a.goals.includes(g.id) }, h("legend", { class: "muted small" }, g.question),
        g.choices.map((c) => check(c.label, a.goals.includes(g.id) && picks().includes(c.id), (e) => toggle(a.choices[g.id], c.id, e.target.checked), c.replaces && `Instead of ${c.replaces}`)));
      const hint = many ? null : [g.choices[0].apps.join(", "), g.choices[0].replaces && `instead of ${g.choices[0].replaces}`].filter(Boolean).join(", ");
      const box = check(g.label, a.goals.includes(g.id), (e) => {
        toggle(a.goals, g.id, e.target.checked);
        if (sub) { sub.hidden = !e.target.checked; if (e.target.checked) { const p = picks(); sub.querySelectorAll("input").forEach((el, i) => { el.checked = p.includes(g.choices[i].id); }); } }
      }, hint);
      return h("div", { class: "goal" }, sub ? [box, sub] : box);
    };
    return { title: "What do you want it to do?", body: h("div", { class: "card goals" }, o.goals.map(row)),
      go() {
        const empty = o.goals.find((g) => a.goals.includes(g.id) && g.choices.length > 1 && !a.choices[g.id]?.length);
        if (empty) throw new Error(`Pick at least one app for “${empty.label}”.`);
      } };
  }

  function email() {
    return { title: "Should apps send real email?", next: "Review",
      body: h("fieldset", {}, radio("email", "catch", "No, keep messages on the server", a.email === "catch", () => { a.email = "catch"; }, "You can read password resets and invites in Mailpit."),
        radio("email", "smtp", "Yes, I have a mail server", a.email === "smtp", () => { a.email = "smtp"; }, "You fill in its details in each app's .env file yourself. Until then no email is sent.")) };
  }

  async function review() {
    const p = await api("ask/setup_preview", a);
    const [fields, answers] = askFields(p.asks);
    return { title: "Check before it starts", next: "Save and start",
      body: [h("div", { class: "card" }, h("h3", {}, `${p.apps.length} apps`),
        h("ul", {}, p.apps.map((x) => h("li", {}, x.name, x.why !== "chosen" && h("span", { class: "muted" }, ` (${x.why})`)))),
        p.others.length > 0 && h("p", { class: "muted small" }, `Also runs: ${p.others.join(", ")}`), memoryLine(p)),
        p.notes.length > 0 && h("div", { class: "card" }, h("h3", {}, "For your other devices"), h("ul", {}, p.notes.map((n) => h("li", {}, n)))),
        h("p", {}, "Passwords are made for you. The first start downloads every app, which can take a while."),
        fields.length > 0 && h("h3", {}, "Values only you have"), ...fields],
      async go() {
        await api("ask/setup_save", { ...a, answers: answers() });
        await run("setup");
        location.hash = `#activity/${job.id}`;
      } };
  }

  await draw();
}

// ── Backups ──

async function backupsPage(show) {
  const b = await api("ask/backups");
  const head = (...extra) => h("div", { class: "row spread head" }, h("div", {}, h("h1", {}, "Backups"), b.folder && h("p", { class: "muted" }, b.folder + (b.free ? ` · ${b.free} free` : ""))), ...extra);
  if (!b.configured && !b.problem) return show([head(), storeForm(b, false)]);
  if (b.problem) return show([head(), note(b.problem), b.configured && button("Look again", render)]);
  const unsafe = b.apps.filter((a) => a.here && !a.fresh);
  show([
    head(h("div", { class: "row" }, button("Check for damage", () => run("check-backups").catch((e) => tell("Backups", e.message))),
      button("Back up everything", () => ask({ title: "Back up every app?", label: "Back up", body: h("p", {}, "Each running app stops for a moment so its copy is complete, then starts again."), action: () => run("backup-all") }), "main"))),
    b.apps.length === 0 ? h("p", { class: "muted" }, "No app has data yet.")
      : unsafe.length ? note(`Not backed up in the last 24 hours: ${unsafe.map((a) => a.name).join(", ")}.`)
      : h("p", { class: "good" }, "Every app was backed up in the last 24 hours."),
    b.apps.length > 0 && h("div", { class: "card table" }, h("table", {},
      h("thead", {}, h("tr", {}, ["App", "Last backup", "Size", "Copies"].map((t) => h("th", {}, t)), h("th", {}))),
      h("tbody", {}, b.apps.map((a) => h("tr", {}, h("td", {}, a.name, !a.here && h("span", { class: "muted small" }, " (not on this computer)")),
        h("td", { class: a.last ? "" : "bad" }, a.last || "never"), h("td", {}, a.size || "–"), h("td", {}, a.copies.length),
        h("td", { class: "act" }, a.here && button("Back up", () => run("backup", { app: a.slug }).catch((e) => tell(a.name, e.message))),
          a.copies.length > 0 && button("Restore…", () => restoreDialog(a)))))))),
    b.left_out.length > 0 && h("p", { class: "muted small" }, `Not in the backup: ${b.left_out.join("; ")}`),
    h("p", { class: "muted small" }, "Your own files, like Documents and Downloads, are not part of this."),
  ]);
}

function restoreDialog(a) {
  const when = (c) => `${new Date(c.time).toLocaleString([], { dateStyle: "medium", timeStyle: "short" })} · ${c.size}${c.replaced ? " · what a restore replaced" : ""}`;
  const pick = h("select", {}, a.copies.map((c) => h("option", { value: c.id }, when(c))));
  pick.value = (a.copies.find((c) => !c.replaced) || a.copies[0]).id;
  ask({ title: `Restore ${a.name}?`, label: "Restore", danger: true,
    body: [h("label", { class: "field" }, h("span", {}, "Go back to"), pick),
      h("p", {}, `${a.name} goes back to how it was then. What it holds now is saved to the backup drive first.`)],
    action: () => run("restore", { app: a.slug, copy: pick.value }) });
}

/** Choose the drive, then the password. `newComputer` also asks for a data folder and restores everything after. */
function storeForm(b, newComputer, defaultFolder, o) {
  const a = { runtime: o?.runtime };
  const [runtimes, checkRuntime] = newComputer ? runtimeOptions(o, a, false) : [[], () => {}];
  const box = h("div", { class: "panel" });
  const folder = h("input", { type: "text", list: "drives", value: b.drives[0]?.folder || "", placeholder: "/run/media/you/drive/homeserver-backups" });
  const data = newComputer && h("input", { type: "text", value: defaultFolder });
  const chooseStep = () => {
    const problem = problemLine();
    fill(box,
      h("p", {}, newComputer ? "Plug in the drive and open it once in your file manager." : "Keep an encrypted copy of every app on another disk. Only changes are added each time."),
      runtimes,
      data && h("label", { class: "field" }, h("span", {}, "Where should your data live on this computer?"), data),
      h("label", { class: "field" }, h("span", {}, "Backup folder"), folder,
        h("datalist", { id: "drives" }, b.drives.map((d) => h("option", { value: d.folder }, `${d.free} free`)))),
      h("p", { class: "muted small" }, b.drives.length ? `Drives found: ${b.drives.map((d) => `${d.folder} (${d.free} free)`).join(", ")}` : "No other drive found. Plug one in and reload, or type a folder."),
      problem,
      button("Next", guarded(problem, async () => {
        checkRuntime();
        const found = await api("ask/store_check", { folder: folder.value });
        if (newComputer && !found.exists) throw new Error("There are no backups in that folder.");
        passwordStep(found);
      }), "main"));
  };
  const passwordStep = (found) => {
    const problem = problemLine();
    const input = h("input", { type: found.exists ? "password" : "text", autocomplete: "off" });
    fill(box,
      found.same_disk && note("This is the same disk as your data. If it breaks, the backups go with it."),
      ...(found.exists
        ? [h("p", {}, "There are backups in this folder."), h("label", { class: "field" }, h("span", {}, "Backup password"), input)]
        : [h("h2", {}, "Write this password on paper"), h("p", { class: "password" }, found.password),
           h("p", {}, "Nobody can open the backups without it, you included. Don't keep it only on this computer."),
           h("label", { class: "field" }, h("span", {}, "To check your note, type the last four characters"), input)]),
      problem,
      h("div", { class: "row" }, button("Back", chooseStep), button(newComputer ? "Bring everything back" : "Connect", guarded(problem, async () => {
        await api("ask/store_setup", { folder: folder.value, password: found.exists ? input.value : found.password, confirm: found.exists ? "" : input.value.trim(), data_folder: data ? data.value : "", ...(newComputer && { runtime: a.runtime }) });
        if (newComputer) { await run("restore-everything"); location.hash = `#activity/${job.id}`; } else await render();
      }), "main")));
  };
  chooseStep();
  return box;
}

async function bringBackPage(show) {
  const [o, b] = await Promise.all([api("ask/setup_options"), api("ask/backups")]);
  const chosen = Object.values(o.folders).every(Boolean);
  show([h("div", { class: "head" }, h("h1", {}, "Bring everything back")), storeForm(b, true, chosen ? o.folders.DATA_DIR : o.default_folder, o)]);
}

// ── Activity ──

async function activityPage(show, id, current) {
  const jobs = await api("jobs");
  if (!jobs.length) return show([h("h1", {}, "Activity"), h("p", { class: "muted" }, "Nothing yet. What you start here, and its output, shows up on this page.")]);
  const words = { running: "Running", done: "Done", failed: "Failed", stopped: "Interrupted" };
  const open = jobs.find((j) => j.id === id) || jobs[0];
  const log = h("pre", { class: "log", tabindex: "0", "aria-label": "Output" });
  const status = h("span", { class: "muted" }, words[open.status]);
  show([h("h1", {}, "Activity"), h("section", {}, h("h2", {}, open.title), status, log),
    jobs.length > 1 && h("section", {}, h("h2", {}, "Earlier and other"), h("ul", { class: "jobs" }, jobs.filter((j) => j !== open).map((j) => h("li", {},
      button(`${new Date(j.started * 1000).toLocaleString([], { dateStyle: "medium", timeStyle: "short" })} · ${j.title} · ${words[j.status]}`, () => { location.hash = `#activity/${j.id}`; })))))]);
  let after = 0;
  while (current()) {
    let part;
    try { part = await api(`jobs/${open.id}/log?after=${after}`); } catch (e) { status.textContent = e.message; return; }
    const atEnd = log.scrollHeight - log.scrollTop - log.clientHeight < 40;
    log.append(part.text);
    if (atEnd) log.scrollTop = log.scrollHeight;
    after = part.next;
    status.textContent = words[part.status];
    status.className = part.status === "done" ? "good" : part.status === "running" ? "muted" : "bad";
    if (part.status !== "running" && !part.more) return;
    if (!part.more) await new Promise((r) => setTimeout(r, 1000));
  }
}

// ── Pages ──

const pages = { apps: appsPage, backups: backupsPage, activity: activityPage, setup: setupPage, "bring-back": bringBackPage };
const route = () => { const [page, id] = location.hash.slice(1).split("/"); return [pages[page] ? page : "apps", id]; };
let drawing = 0;

async function render() {
  const turn = ++drawing; // a slow answer for a page the user has left is dropped
  const current = () => turn === drawing;
  const [page, id] = route();
  for (const a of document.querySelectorAll("nav a")) a.toggleAttribute("aria-current", a.hash === `#${page}`);
  const show = (els) => { if (current()) main.replaceChildren(...[els].flat().filter(Boolean)); };
  try { await pages[page](show, id, current); } catch (e) { show([note(e.message), button("Try again", render)]); }
}

window.addEventListener("hashchange", () => { main.replaceChildren(h("p", { class: "muted" }, "Loading…")); render(); });

// The link's key: kept for this browser until the next start makes a new one, and taken out of the address bar.
const given = location.hash.slice(1);
try { key = localStorage.getItem("key") || ""; } catch { /* private window: the key lives as long as the tab */ }
if (given.length > 30) {
  const [k, page] = given.split("&");
  key = k;
  try { localStorage.setItem("key", key); } catch { /* as above */ }
  history.replaceState(null, "", `/#${page || "apps"}`);
}
render();
api("jobs").then(([newest]) => { if (newest?.status === "running") { job = newest; watch(); } }).catch(() => {});
