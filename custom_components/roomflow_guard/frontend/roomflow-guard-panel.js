/* RoomFlow Guard panel: overview, rooms, rules, alarm chains, people, doors, settings and simulation. */

const query = new URL(import.meta.url).search;
const [dom, i18n, styles] = await Promise.all(
  ["dom.js", "i18n.js", "styles.js"].map((name) => import(`./${name}${query}`)),
);

const { h } = dom;
const TABS = ["overview", "rooms", "rules", "chains", "people", "doors", "settings", "simulate"];
const REACTIONS = ["off", "light", "notice", "delayed", "instant"];
const DISARMED_REACTIONS = REACTIONS.slice(0, 3);
const ROLES = ["", "shell", "interior", "person", "smoke", "gas", "water", "tamper", "panic"];
const CHAINS = ["prealarm", "intrusion", "fire", "water", "sabotage", "panic", "duress", "notice", "technical"];
const ONE_SHOT = ["prealarm", "duress", "notice", "technical"];
const STEPS = ["notify", "light_on", "light_blink", "siren_on", "siren_off", "speak", "run", "event", "open_door"];
const SCOPED = ["light_on", "light_blink", "siren_on", "speak"];
const PERSON_KINDS = ["resident", "contact", "neighbour", "guest", "delivery"];
const RECIPIENT_KINDS = ["resident", "contact", "neighbour", "guest"];
const HA_STATES = ["disarmed", "armed_home", "armed_away", "armed_night", "armed_vacation", "armed_custom_bypass"];
const SENSOR_FLAGS = ["exit_ok", "allow_open", "auto_bypass", "arm_on_close", "instant", "tamper_on_unavailable"];
const CLASSES = ["shell", "interior"];

// Unsaved edits survive a navigation inside Home Assistant (the element is destroyed then).
let pendingDraft = null;

const clone = (value) => JSON.parse(JSON.stringify(value));

function uniqueId(prefix, items) {
  const taken = items.map((item) => item.id);
  let i = 1;
  while (taken.includes(`${prefix}_${i}`)) i += 1;
  return `${prefix}_${i}`;
}

function duration(seconds) {
  if (seconds < 60) return `${seconds} s`;
  const rest = seconds % 60;
  return rest ? `${Math.floor(seconds / 60)} min ${rest} s` : `${seconds / 60} min`;
}

class RoomFlowGuardPanel extends HTMLElement {
  constructor() {
    super();
    this._root = this.attachShadow({ mode: "open" });
    this._hass = null;
    this._cfg = null;
    this._baseline = "";
    this._disc = null;
    this._status = null;
    this._tab = "overview";
    this._open = new Set();
    this._sim = { entity: "", mode: "", result: null };
    this._unsub = null;
    this._t = i18n.translator("en");
    this._toastTimer = null;
  }

  set hass(value) {
    const first = !this._hass;
    this._hass = value;
    if (this._menu) this._menu.hass = value;
    if (first) {
      this._t = i18n.translator(value.language);
      this._load();
    }
  }

  set narrow(value) {
    this.toggleAttribute("narrow", Boolean(value));
    this._narrow = Boolean(value);
    if (this._menu) this._menu.narrow = this._narrow;
  }

  connectedCallback() {
    if (this._hass) this._subscribe();
  }

  disconnectedCallback() {
    if (this._cfg && this._dirty()) pendingDraft = clone(this._cfg);
    if (this._unsub) this._unsub.then((unsub) => unsub()).catch(() => {});
    this._unsub = null;
  }

  async _load() {
    try {
      const data = await this._hass.callWS({ type: "roomflow_guard/get_config" });
      this._disc = data.discovery;
      this._baseline = JSON.stringify(data.config);
      this._cfg = pendingDraft || clone(data.config);
      pendingDraft = null;
      this._subscribe();
    } catch (err) {
      this._root.replaceChildren(h("style", {}, styles.STYLES), h("p", { class: "empty" }, `${this._t("loadFailed")}: ${err.message || err}`));
      return;
    }
    this._render();
  }

  _subscribe() {
    if (this._unsub || !this._cfg) return;
    this._unsub = this._hass.connection.subscribeMessage(
      (status) => {
        this._status = status;
        if (this._tab === "overview") this._renderContent();
      },
      { type: "roomflow_guard/subscribe" },
    );
    this._unsub.catch(() => { this._unsub = null; });
  }

  _dirty() {
    return JSON.stringify(this._cfg) !== this._baseline;
  }

  /** Note an edit; pass true when other fields depend on it. */
  _changed(rerender = false) {
    this._updateBar();
    if (rerender) this._renderContent();
  }

  async _save(silent = false) {
    try {
      const result = await this._hass.callWS({ type: "roomflow_guard/save_config", config: this._cfg });
      this._cfg = clone(result.config);
      this._baseline = JSON.stringify(result.config);
      if (!silent) this._toast(this._t("saved"));
      this._render();
      return true;
    } catch (err) {
      this._toast(err.message || String(err), true);
      return false;
    }
  }

  async _call(message, done) {
    try {
      const result = await this._hass.callWS(message);
      if (done) this._toast(done);
      return result;
    } catch (err) {
      this._toast(err.message || String(err), true);
      return null;
    }
  }

  _toast(text, error = false) {
    if (!this._toastEl) return;
    this._toastEl.textContent = text;
    this._toastEl.className = `toast${error ? " error" : ""}`;
    this._toastEl.hidden = false;
    clearTimeout(this._toastTimer);
    this._toastTimer = setTimeout(() => { this._toastEl.hidden = true; }, error ? 6000 : 2500);
  }

  // ----- frame -----

  _render() {
    const t = this._t;
    this._menu = document.createElement("ha-menu-button");
    this._menu.hass = this._hass;
    this._menu.narrow = this._narrow;
    this._saveButton = h("button", { class: "primary", onclick: () => this._save() }, t("save"));
    this._discardButton = h("button", { onclick: () => { this._cfg = JSON.parse(this._baseline); this._render(); } }, t("discard"));
    this._content = h("div", { class: "content" });
    this._toastEl = h("div", { class: "toast", role: "status" });
    this._toastEl.hidden = true;
    const tabs = h("div", { class: "tabs", role: "tablist" }, TABS.map((tab) => h("button", {
      role: "tab",
      class: tab === this._tab ? "sel" : "",
      "aria-selected": String(tab === this._tab),
      onclick: () => { this._tab = tab; this._render(); this.scrollTop = 0; },
    }, t(`tab.${tab}`))));
    this._root.replaceChildren(
      h("style", {}, styles.STYLES),
      h("div", { class: "app" },
        h("div", { class: "bar" }, this._menu, h("h1", {}, "RoomFlow Guard"), this._discardButton, this._saveButton),
        tabs,
        this._content),
      this._toastEl,
    );
    this._updateBar();
    this._renderContent();
  }

  _updateBar() {
    const dirty = this._dirty();
    this._saveButton.disabled = !dirty;
    this._discardButton.hidden = !dirty;
  }

  _renderContent() {
    const view = this[`_${this._tab}`].call(this);
    this._content.replaceChildren(...[view].flat(Infinity).filter(Boolean));
  }

  // ----- form helpers -----

  _field(label, control, hint) {
    return h("label", { class: "field" }, h("span", { class: "lbl" }, label), control, hint ? h("span", { class: "hint" }, hint) : null);
  }

  _input(obj, key, label, { type = "text", hint, rerender = false, attrs = {} } = {}) {
    const input = h("input", {
      type, value: obj[key] ?? "", ...attrs,
      onchange: (ev) => {
        obj[key] = type === "number" ? Number(ev.target.value || 0) : ev.target.value;
        this._changed(rerender);
      },
    });
    return this._field(label, input, hint);
  }

  _number(obj, key, label, min = 0, max = 86400) {
    return this._input(obj, key, label, { type: "number", attrs: { min, max } });
  }

  _check(obj, key, label, rerender = false) {
    return h("label", { class: "check" },
      h("input", { type: "checkbox", checked: Boolean(obj[key]), onchange: (ev) => { obj[key] = ev.target.checked; this._changed(rerender); } }),
      h("span", {}, label));
  }

  /** A select built from [value, label] pairs. */
  _options(value, options, onchange, cls = "") {
    return h("select", { class: cls, onchange: (ev) => onchange(ev.target.value) },
      options.map(([id, label]) => {
        const option = h("option", { value: id }, label);
        option.selected = id === value;
        return option;
      }));
  }

  _select(obj, key, label, options, rerender = false) {
    return this._field(label, this._options(obj[key], options, (value) => { obj[key] = value; this._changed(rerender); }));
  }

  /** Toggle buttons that edit a list of ids. */
  _chips(obj, key, options, label) {
    const box = h("div", { class: "chips" }, options.length ? options.map(([id, text]) => {
      const button = h("button", {
        type: "button",
        class: obj[key].includes(id) ? "sel" : "",
        "aria-pressed": String(obj[key].includes(id)),
        onclick: () => {
          const on = !obj[key].includes(id);
          obj[key] = on ? [...obj[key], id] : obj[key].filter((item) => item !== id);
          button.classList.toggle("sel", on);
          button.setAttribute("aria-pressed", String(on));
          this._changed();
        },
      }, text);
      return button;
    }) : h("span", { class: "hint" }, this._t("none")));
    return h("div", { class: "field" }, h("span", { class: "lbl" }, label), box);
  }

  /** Entity list with a select for adding more. */
  _entityList(obj, key, label, candidates) {
    const rest = candidates.filter((id) => !obj[key].includes(id));
    return h("div", { class: "field" },
      h("span", { class: "lbl" }, label),
      h("div", { class: "chips" }, obj[key].map((id) => h("button", {
        type: "button", class: "sel", title: `${this._t("remove")}: ${id}`,
        onclick: () => { obj[key] = obj[key].filter((item) => item !== id); this._changed(true); },
      }, `${this._name(id)} ✕`))),
      this._options("", [["", `+ ${this._t("add")}`], ...rest.map((id) => [id, this._name(id)])], (id) => {
        if (id) { obj[key] = [...obj[key], id]; this._changed(true); }
      }));
  }

  _details(key, summary, body, cls = "") {
    const details = h("details", { class: cls }, h("summary", {}, summary));
    details.open = this._open.has(key);
    const fill = () => { if (details.children.length === 1) details.append(h("div", { class: "body" }, body())); };
    if (details.open) fill();
    details.addEventListener("toggle", () => {
      if (details.open) { this._open.add(key); fill(); } else this._open.delete(key);
    });
    return details;
  }

  _removeButton(onclick) {
    return h("button", { type: "button", class: "danger small", onclick }, this._t("remove"));
  }

  _name(id) {
    return this._disc.names[id] || id;
  }

  _areaName(id) {
    return this._disc.areas[id]?.name || id;
  }

  _pairs(items) {
    return items.map((item) => [item.id, item.name]);
  }

  // ----- overview -----

  _overview() {
    const t = this._t;
    const s = this._status;
    if (!s) return h("p", { class: "empty" }, "…");
    const trial = s.trial ? h("div", { class: "warn" },
      h("b", {}, t("trialTitle")), h("p", { class: "hint" }, t("trialText")),
      h("button", { class: "small", onclick: () => this._endTrial() }, t("trialEnd"))) : null;
    const checks = (s.checks || []).length ? h("div", { class: "card" },
      h("b", {}, t("toCheck")), h("ul", {}, s.checks.map((id) => h("li", {}, t(`check.${id}`))))) : null;
    const mode = s.modes.find((m) => m.id === s.mode);
    const line = (label, items, cls) => (items.length
      ? h("p", {}, h("span", { class: `pill ${cls}` }, label), ` ${items.join(", ")}`) : null);
    return [
      trial,
      checks,
      s.incidents.map((i) => h("div", { class: "card problem" }, h("b", {}, i.title), h("div", {}, `${i.sensor} · ${i.room}`))),
      h("div", { class: "card" },
        h("div", { class: "head" }, h("b", { class: "grow" }, `${t("currentMode")}: ${mode ? mode.name : s.mode}`),
          s.partial ? h("span", { class: "pill warnp" }, t("partial")) : null),
        s.open.length ? null : h("p", { class: "hint" }, t("allClosed")),
        line(t("open"), s.open, "warnp"), line(t("missing"), s.missing, "bad"), line(t("bypassed"), s.bypassed, "")),
      h("h2", {}, t("history")),
      h("div", { class: "card" }, (s.log || []).length
        ? h("ul", { class: "log", style: "max-height:420px" }, s.log.map((entry) => h("li", {},
          h("time", {}, new Date(entry.at * 1000).toLocaleString(this._hass.language, { day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit", second: "2-digit" })),
          h("span", {}, entry.text))))
        : h("p", { class: "hint" }, t("noHistory"))),
    ];
  }

  async _endTrial() {
    if (this._dirty()) { this._toast(this._t("saveFirst"), true); return; }
    if (!window.confirm(this._t("trialEndAsk"))) return;
    this._cfg.settings.trial = false;
    if (!(await this._save())) { this._cfg.settings.trial = true; this._changed(true); }
  }

  // ----- rooms -----

  _rooms() {
    const t = this._t;
    const floors = [...this._disc.floors, { id: null, name: t("noFloor") }];
    return [
      h("p", { class: "hint" }, t("roomsHint")),
      floors.map((floor) => {
        const areas = Object.entries(this._disc.areas)
          .filter(([, area]) => (area.floor_id || null) === floor.id)
          .sort((a, b) => a[1].name.localeCompare(b[1].name));
        if (!areas.length) return null;
        return [h("h2", {}, floor.name), areas.map(([id, area]) => {
          const count = Object.keys(this._cfg.rooms[id]?.sensors || {}).length;
          return this._details(`room:${id}`, [
            h("b", { class: "grow" }, area.name),
            h("span", { class: `pill ${count ? "ok" : ""}` }, t("sensorCount", { n: count })),
          ], () => this._roomBody(id, area), count ? "" : "off");
        })];
      }),
    ];
  }

  _roomBody(id, area) {
    const t = this._t;
    // A room is only added to the configuration once something in it is edited.
    const room = this._cfg.rooms[id] || clone({
      enabled: true, outdoor: false, siren_allowed: true, sensors: {}, cameras: [], speakers: [], lights: [], sirens: [], rules: {},
    });
    const attach = () => { this._cfg.rooms[id] = room; };
    const known = new Map(area.sensors.map((s) => [s.entity_id, s]));
    for (const entity of Object.keys(room.sensors)) if (!known.has(entity)) known.set(entity, { entity_id: entity, reachable: false });
    const body = [
      this._check(room, "enabled", t("roomUse")),
      this._check(room, "siren_allowed", t("sirenAllowed")),
      this._check(room, "outdoor", t("outdoor")),
      h("h3", {}, t("sensors")),
      known.size ? [...known.values()].map((sensor) => this._sensor(room, sensor, attach)) : h("p", { class: "hint" }, t("noSensors")),
      ["cameras", "lights", "sirens"].map((key) => (area[key].length || room[key].length
        ? this._entityList(room, key, t(key), area[key]) : null)),
      this._entityList(room, "speakers", t("speakers"), this._disc.speakers),
      this._details(`rules:${id}`, t("roomRules"), () => this._cfg.modes.map((mode) => h("div", { class: "grid3" },
        h("b", {}, mode.name),
        CLASSES.map((cls) => this._field(t(cls), this._ruleSelect(room.rules, mode, cls, this._groupValue(id, mode, cls))))))),
    ];
    const box = h("div", {}, body);
    // Capture runs before the field handlers, so their edits already belong to the configuration.
    for (const type of ["change", "click"]) {
      box.addEventListener(type, (ev) => { if (type === "change" || ev.target.closest(".chips")) attach(); }, true);
    }
    return box;
  }

  _sensor(room, sensor, attach) {
    const t = this._t;
    const id = sensor.entity_id;
    const cfg = room.sensors[id];
    const role = this._options(cfg ? cfg.role : "", ROLES.map((r) => [r, t(`role.${r}`)]), (value) => {
      attach();
      if (value) room.sensors[id] = { ...(room.sensors[id] || this._sensorDefaults()), role: value };
      else delete room.sensors[id];
      this._changed(true);
    });
    role.setAttribute("aria-label", this._name(id));
    return h("div", { class: "sensor" },
      h("div", { class: "top" },
        h("div", {}, h("div", {}, this._name(id), sensor.reachable ? null : h("span", { class: "pill bad", style: "margin-left:6px" }, t("unreachable"))),
          h("div", { class: "id" }, id)),
        role),
      cfg ? this._details(`sensor:${id}`, t("more"), () => [
        this._number(cfg, "min_seconds", t("opt.min_seconds"), 0, 3600),
        ["shell", "interior", "person"].includes(cfg.role) ? [
          SENSOR_FLAGS.map((flag) => this._check(cfg, flag, t(`opt.${flag}`))),
          this._chips(cfg, "ignore_modes", this._pairs(this._cfg.modes), t("ignoreModes")),
          h("div", { class: "row" },
            this._input(cfg, "ignore_from", t("ignoreTime"), { type: "time" }),
            this._input(cfg, "ignore_to", "–", { type: "time" })),
        ] : this._check(cfg, "tamper_on_unavailable", t("opt.tamper_on_unavailable")),
      ]) : null);
  }

  _sensorDefaults() {
    return {
      role: "shell", min_seconds: 0, exit_ok: true, allow_open: false, auto_bypass: false, arm_on_close: false,
      instant: false, tamper_on_unavailable: false, ignore_modes: [], ignore_from: "", ignore_to: "",
    };
  }

  // ----- groups and rules -----

  /** Value a room inherits from its groups; the strictest one wins. */
  _groupValue(roomId, mode, cls) {
    const values = this._cfg.groups.filter((g) => g.rooms.includes(roomId)).map((g) => g.rules[mode.id]?.[cls] || mode.defaults[cls]);
    if (!values.length) return mode.defaults[cls];
    return values.reduce((a, b) => (REACTIONS.indexOf(b) > REACTIONS.indexOf(a) ? b : a));
  }

  _ruleSelect(rules, mode, cls, inherited) {
    const t = this._t;
    const value = rules[mode.id]?.[cls] || "";
    const allowed = mode.ha_state === "disarmed" ? DISARMED_REACTIONS : REACTIONS;
    const select = this._options(value,
      [["", t("inherited", { value: t(`reaction.${inherited}`) })], ...allowed.map((r) => [r, t(`reaction.${r}`)])],
      (next) => {
        const rule = { ...(rules[mode.id] || {}) };
        if (next) rule[cls] = next; else delete rule[cls];
        if (Object.keys(rule).length) rules[mode.id] = rule; else delete rules[mode.id];
        select.classList.toggle("inherited", !next);
        this._changed();
      }, value ? "" : "inherited");
    return select;
  }

  _rules() {
    const t = this._t;
    const { groups, modes } = this._cfg;
    const cell = (control) => CLASSES.map((cls) => h("label", {}, t(cls), control(cls)));
    return [
      h("p", { class: "hint" }, t("rulesHint")),
      h("div", { class: "matrix" }, h("table", {},
        h("thead", {}, h("tr", {}, h("th", {}, t("group")), modes.map((m) => h("th", {}, m.name)))),
        h("tbody", {},
          h("tr", {}, h("td", {}, t("modeDefault")), modes.map((m) => h("td", {}, cell((cls) => this._options(
            m.defaults[cls],
            (m.ha_state === "disarmed" ? DISARMED_REACTIONS : REACTIONS).map((r) => [r, t(`reaction.${r}`)]),
            (value) => { m.defaults[cls] = value; this._changed(true); },
          ))))),
          groups.map((g) => h("tr", {}, h("td", {}, g.name),
            modes.map((m) => h("td", {}, cell((cls) => this._ruleSelect(g.rules, m, cls, m.defaults[cls]))))))))),
      h("h2", {}, t("groups")),
      groups.map((group) => h("div", { class: "card" },
        h("div", { class: "row" }, h("div", { class: "grow" }, this._input(group, "name", t("name"), { rerender: true })),
          this._removeButton(() => { this._cfg.groups = groups.filter((g) => g !== group); this._changed(true); })),
        this._chips(group, "rooms", Object.keys(this._cfg.rooms).map((id) => [id, this._areaName(id)]), t("tab.rooms")))),
      h("button", {
        onclick: () => { groups.push({ id: uniqueId("group", groups), name: `${t("group")} ${groups.length + 1}`, rooms: [], rules: {} }); this._changed(true); },
      }, `+ ${t("group")}`),
    ];
  }

  // ----- chains -----

  _chains() {
    const t = this._t;
    return [
      h("p", { class: "hint" }, t("chainsHint")),
      CHAINS.map((kind) => {
        const steps = this._cfg.chains[kind];
        return this._details(`chain:${kind}`, [h("b", { class: "grow" }, t(`chain.${kind}`)), h("span", { class: "pill" }, String(steps.length))], () => [
          steps.length ? null : h("p", { class: "hint" }, t("noSteps")),
          [...steps].sort((a, b) => a.delay - b.delay).map((step) => this._step(kind, step)),
          this._options("", [["", `+ ${t("addStep")}`], ...STEPS.map((type) => [type, t(`step.${type}`)])], (type) => {
            if (!type) return;
            const step = {
              id: uniqueId("step", steps), type, delay: 0, only_unacknowledged: false, only_confirmed: false, modes: [], scope: "group",
              targets: type === "notify" ? ["kind:resident"] : [], critical: false, image: true, attach_file: false, message: "", volume: 60,
              entities: [], event_name: "", doors: [],
            };
            steps.push(step);
            this._open.add(`step:${kind}:${step.id}`);
            this._changed(true);
          }),
        ]);
      }),
    ];
  }

  _step(kind, step) {
    const t = this._t;
    const when = ONE_SHOT.includes(kind) || !step.delay ? t("atOnce") : t("after", { t: duration(step.delay) });
    return this._details(`step:${kind}:${step.id}`, [h("span", { class: "grow" }, t(`step.${step.type}`)), h("span", { class: "pill" }, when)], () => [
      ONE_SHOT.includes(kind) ? null : this._number(step, "delay", t("delay")),
      SCOPED.includes(step.type)
        ? this._select(step, "scope", t("scope"), ["room", "group", "house"].map((s) => [s, t(`scope.${s}`)])) : null,
      step.type === "notify" ? this._notifyFields(step) : null,
      step.type === "speak" ? this._number(step, "volume", t("volume"), 0, 100) : null,
      ["notify", "speak"].includes(step.type)
        ? this._input(step, "message", t("message"), { hint: t("placeholders") }) : null,
      step.type === "run" ? this._entityList(step, "entities", t("runEntities"), this._disc.runnable) : null,
      step.type === "event" ? this._input(step, "event_name", t("eventName"), { hint: t("eventHint") }) : null,
      step.type === "open_door" ? this._chips(step, "doors", this._pairs(this._cfg.doors), t("tab.doors")) : null,
      ONE_SHOT.includes(kind) ? null : [
        this._check(step, "only_unacknowledged", t("onlyUnack")),
        kind === "intrusion" ? this._check(step, "only_confirmed", t("onlyConfirmed")) : null,
      ],
      this._chips(step, "modes", this._pairs(this._cfg.modes), t("onlyModes")),
      h("div", { class: "actions" },
        h("button", { class: "small", onclick: () => this._testStep(kind, step) }, t("test")),
        this._removeButton(() => { this._cfg.chains[kind] = this._cfg.chains[kind].filter((s) => s !== step); this._changed(true); })),
    ], "step");
  }

  _notifyFields(step) {
    const t = this._t;
    const people = this._cfg.people.filter((p) => p.kind !== "delivery").map((p) => [`person:${p.id}`, p.name]);
    const direct = { list: step.targets.filter((x) => x.startsWith("notify:")).map((x) => x.slice(7)) };
    const sync = { get list() { return direct.list; }, set list(value) {
      direct.list = value;
      step.targets = [...step.targets.filter((x) => !x.startsWith("notify:")), ...value.map((x) => `notify:${x}`)];
    } };
    return [
      this._chips(step, "targets", [...RECIPIENT_KINDS.map((k) => [`kind:${k}`, t(`kind.${k}`)]), ...people], t("recipients")),
      this._entityList(sync, "list", t("directTargets"), this._disc.notify),
      this._check(step, "critical", t("critical")),
      this._check(step, "image", t("image")),
      this._check(step, "attach_file", t("attachFile")),
    ];
  }

  async _testStep(kind, step) {
    if (this._dirty()) { this._toast(this._t("saveFirst"), true); return; }
    if (!window.confirm(this._t("testAsk"))) return;
    await this._call({ type: "roomflow_guard/test_step", kind, step: step.id }, this._t("testDone"));
  }

  // ----- people -----

  _people() {
    const t = this._t;
    const { people } = this._cfg;
    return [
      h("p", { class: "hint" }, t("peopleHint")),
      people.map((person) => {
        const has = this._status?.has_code?.[person.id] || {};
        return this._details(`person:${person.id}`, [
          h("b", { class: "grow" }, person.name),
          h("span", { class: `pill ${has.code ? "ok" : ""}` }, has.code ? t("codeSet") : t("codeMissing")),
        ], () => this._person(person, has), person.enabled ? "" : "off");
      }),
      h("button", {
        onclick: () => {
          const person = {
            id: uniqueId("person", people), name: `${t("name")} ${people.length + 1}`, kind: "resident", enabled: true, notify: [],
            can_arm: true, can_disarm: true, can_acknowledge: true, can_create_delivery: true, all_groups: true, groups: [], doors: [],
            doors_only_on_alarm: false, valid_from: "", valid_until: "", weekdays: [], time_from: "", time_to: "", max_uses: 0,
          };
          people.push(person);
          this._open.add(`person:${person.id}`);
          this._changed(true);
        },
      }, `+ ${t("addPerson")}`),
    ];
  }

  _person(person, has) {
    const t = this._t;
    const weekdays = { get list() { return person.weekdays.map(String); }, set list(value) { person.weekdays = value.map(Number).sort(); } };
    return [
      this._check(person, "enabled", t("active"), true),
      h("div", { class: "grid2" },
        this._input(person, "name", t("name"), { rerender: true }),
        this._field(t("personKind"), this._options(person.kind, PERSON_KINDS.map((k) => [k, t(`kind.${k}`)]), (kind) => {
          const resident = kind === "resident";
          Object.assign(person, { kind, can_arm: resident, can_disarm: resident, can_acknowledge: resident || kind === "neighbour", can_create_delivery: resident, all_groups: resident });
          if (kind === "neighbour") person.doors_only_on_alarm = true;
          this._changed(true);
        }))),
      this._entityList(person, "notify", t("notify"), this._disc.notify),
      h("h3", {}, t("rights")),
      ["can_arm", "can_disarm", "can_acknowledge", "can_create_delivery"].map((key) => this._check(person, key, t(key))),
      this._check(person, "all_groups", t("all_groups"), true),
      person.all_groups ? null : this._chips(person, "groups", this._pairs(this._cfg.groups), t("onlyGroups")),
      this._cfg.doors.length ? [
        this._chips(person, "doors", this._pairs(this._cfg.doors), t("opensDoors")),
        this._check(person, "doors_only_on_alarm", t("doors_only_on_alarm")),
      ] : null,
      this._details(`valid:${person.id}`, t("validity"), () => [
        h("div", { class: "grid2" },
          this._input(person, "valid_from", t("valid_from"), { type: "datetime-local" }),
          this._input(person, "valid_until", t("valid_until"), { type: "datetime-local" }),
          this._input(person, "time_from", t("dailyFrom"), { type: "time" }),
          this._input(person, "time_to", t("dailyTo"), { type: "time" })),
        this._chips(weekdays, "list", t("days").split(" ").map((day, i) => [String(i), day]), t("weekdays")),
        this._number(person, "max_uses", t("max_uses"), 0, 1000),
      ]),
      h("h3", {}, t("code")),
      this._codeRow(person, false, has.code),
      h("h3", {}, t("duress")),
      h("p", { class: "hint" }, t("duressHint")),
      this._codeRow(person, true, has.duress),
      h("div", { class: "actions" }, this._removeButton(() => { this._cfg.people = this._cfg.people.filter((p) => p !== person); this._changed(true); })),
    ];
  }

  _codeRow(person, duress, exists) {
    const t = this._t;
    const input = h("input", {
      type: "password", inputMode: "numeric", autocomplete: "new-password", maxLength: 10, style: "max-width:180px",
      "aria-label": duress ? t("duress") : t("code"), placeholder: exists ? "••••" : "",
    });
    const send = async (code) => {
      if (this._dirty()) { this._toast(t("saveFirst"), true); return; }
      const result = await this._call({ type: "roomflow_guard/set_code", person: person.id, code, duress }, t("saved"));
      if (result) this._renderContent();
    };
    return h("div", { class: "row" }, input,
      h("button", { class: "small", onclick: () => send(input.value) }, t("setCode")),
      exists ? h("button", { class: "small danger", onclick: () => send(null) }, t("clearCode")) : null);
  }

  // ----- doors -----

  _doors() {
    const t = this._t;
    const { doors } = this._cfg;
    const withEmpty = (list) => [["", "–"], ...list.map((id) => [id, this._name(id)])];
    return [
      h("p", { class: "hint" }, t("doorsHint")),
      doors.length ? null : h("p", { class: "empty" }, t("noDoors")),
      doors.map((door) => h("div", { class: "card" },
        h("div", { class: "grid2" },
          this._input(door, "name", t("name")),
          this._select(door, "entity_id", t("doorEntity"), withEmpty(this._disc.doors)),
          this._select(door, "contact", t("doorContact"), withEmpty(this._disc.contacts)),
          this._number(door, "seconds", t("doorSeconds"), 5, 3600)),
        this._check(door, "relock", t("relock")),
        this._chips(door, "groups", this._pairs(this._cfg.groups), t("restingGroups")),
        this._entityList(door, "speakers", t("speakers"), this._disc.speakers),
        this._input(door, "message", t("doorMessage")),
        h("div", { class: "actions" }, h("small", { class: "grow" }, t("doorId", { id: door.id })),
          this._removeButton(() => { this._cfg.doors = doors.filter((d) => d !== door); this._changed(true); })))),
      h("button", {
        onclick: () => {
          doors.push({ id: uniqueId("door", doors), name: "", entity_id: "", contact: "", groups: [], seconds: 120, relock: true, speakers: [], message: "", volume: 60 });
          this._changed(true);
        },
      }, `+ ${t("addDoor")}`),
    ];
  }

  // ----- settings -----

  _settings() {
    const t = this._t;
    const { settings, modes, pairs } = this._cfg;
    const sensors = Object.values(this._cfg.rooms).flatMap((room) => Object.keys(room.sensors));
    return [
      h("h2", {}, t("security")),
      h("div", { class: "card" },
        this._check(settings, "trial", t("trial")),
        this._check(settings, "arm_code_required", t("armCode")),
        this._check(settings, "trust_automations", t("trust")),
        h("p", { class: "hint" }, t("trustHint")),
        h("div", { class: "grid2" },
          this._number(settings, "max_failures", t("maxFailures"), 3, 20),
          this._number(settings, "lock_seconds", t("lockSeconds"), 10, 3600))),
      h("h2", {}, t("output")),
      h("div", { class: "card grid2" },
        this._select(settings, "tts_entity", t("tts"), [["", "–"], ...this._disc.tts.map((id) => [id, this._name(id)])]),
        this._input(settings, "dashboard_path", t("dashboard")),
        this._input(settings, "address", t("address")),
        this._input(settings, "phone", t("phone")),
        this._number(settings, "image_hours", t("imageHours"), 1, 720)),
      h("h2", {}, t("modes")),
      modes.map((mode) => this._details(`mode:${mode.id}`, h("b", { class: "grow" }, mode.name), () => [
        h("div", { class: "grid2" },
          this._input(mode, "name", t("name"), { rerender: true }),
          this._input(mode, "icon", t("icon")),
          this._select(mode, "ha_state", t("haState"), HA_STATES.map((s) => [s, t(`ha.${s}`)]), true)),
        mode.ha_state === "disarmed" ? this._check(mode, "blocks_auto_arm", t("blocksAuto")) : h("div", { class: "grid2" },
          this._number(mode, "exit_delay", t("exitDelay"), 0, 600),
          this._number(mode, "entry_delay", t("entryDelay"), 0, 600)),
        h("div", { class: "actions" }, this._removeButton(() => { this._cfg.modes = modes.filter((m) => m !== mode); this._changed(true); })),
      ])),
      h("button", {
        onclick: () => {
          const mode = {
            id: uniqueId("mode", modes), name: `${t("mode")} ${modes.length + 1}`, icon: "mdi:shield-outline", ha_state: "armed_home",
            exit_delay: 60, entry_delay: 45, defaults: { shell: "delayed", interior: "off" }, blocks_auto_arm: false,
          };
          modes.push(mode);
          this._open.add(`mode:${mode.id}`);
          this._changed(true);
        },
      }, `+ ${t("addMode")}`),
      h("h2", {}, t("pairs")),
      h("p", { class: "hint" }, t("pairsHint")),
      pairs.map((pair) => h("div", { class: "card" },
        h("div", { class: "grid2" }, this._input(pair, "name", t("name")), this._number(pair, "seconds", t("seconds"), 5, 3600)),
        this._entityList(pair, "sensors", t("sensors"), sensors),
        h("div", { class: "actions" }, this._removeButton(() => { this._cfg.pairs = pairs.filter((p) => p !== pair); this._changed(true); })))),
      h("button", {
        onclick: () => { pairs.push({ id: uniqueId("pair", pairs), name: "", sensors: [], seconds: 60 }); this._changed(true); },
      }, `+ ${t("addPair")}`),
    ];
  }

  // ----- simulation -----

  _simulate() {
    const t = this._t;
    const sim = this._sim;
    const saved = JSON.parse(this._baseline);
    const sensors = Object.entries(saved.rooms).flatMap(([id, room]) => Object.keys(room.sensors).map((s) => [s, `${this._areaName(id)}: ${this._name(s)}`]));
    if (!sim.entity && sensors.length) [[sim.entity]] = sensors;
    if (!sim.mode) sim.mode = saved.modes.find((m) => m.ha_state !== "disarmed").id;
    const select = (key, options) => this._options(sim[key], options, (value) => { sim[key] = value; sim.result = null; this._renderContent(); });
    return [
      h("p", { class: "hint" }, t("simulateHint")),
      h("div", { class: "card" },
        h("div", { class: "grid2" }, this._field(t("sensor"), select("entity", sensors)), this._field(t("mode"), select("mode", this._pairs(saved.modes)))),
        h("button", {
          class: "primary", disabled: !sim.entity,
          onclick: async () => {
            sim.result = await this._call({ type: "roomflow_guard/simulate", entity_id: sim.entity, mode: sim.mode });
            this._renderContent();
          },
        }, t("simulateRun"))),
      sim.result ? this._simResult(sim.result) : null,
    ];
  }

  _simResult(result) {
    const t = this._t;
    if (result.reaction === "off") return h("div", { class: "card" }, t("resultNothing"));
    return h("div", { class: "card" },
      h("b", {}, `${t("result")}: ${t(`reaction.${result.reaction}`)}${result.kind ? ` · ${t(`chain.${result.kind}`)}` : ""}`),
      result.min_seconds ? h("p", {}, t("minFirst", { n: result.min_seconds })) : null,
      result.pair ? h("p", {}, t("pairFirst", { name: result.pair })) : null,
      result.entry_delay ? h("p", {}, t("entryFirst", { n: result.entry_delay })) : null,
      h("ul", { class: "log" }, result.steps.map((step) => h("li", {},
        h("time", {}, duration(step.delay)),
        h("span", {}, t(`step.${step.type}`),
          step.only_confirmed ? h("small", {}, ` · ${t("onlyConfirmed")}`) : null,
          step.only_unacknowledged ? h("small", {}, ` · ${t("onlyUnack")}`) : null)))));
  }
}

if (!customElements.get("roomflow-guard-panel")) customElements.define("roomflow-guard-panel", RoomFlowGuardPanel);
