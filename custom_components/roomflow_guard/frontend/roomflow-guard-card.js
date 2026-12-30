/* RoomFlow Guard dashboard card: state, modes, groups, code pad, alarm view, deliveries and doors.
 *
 * type: custom:roomflow-guard-card
 * title: Alarmanlage          (optional)
 * scope: house                (optional: house, group:<id> or room:<area id>)
 * keypad: auto                (optional: auto = only when a code is needed, always)
 * show_groups: true           (optional, only for scope house)
 * show_doors: true            (optional, doors and deliveries)
 * show_panic: false           (optional, panic button)
 */

const CARD_TEXTS = {
  de: {
    title: "Alarmanlage", trial: "Probelauf", notLoaded: "RoomFlow Guard ist nicht geladen.", unknownScope: "Bereich nicht gefunden: {scope}",
    state: { disarmed: "Entschärft", arming: "Wird scharf", pending: "Code eingeben", triggered: "Alarm", armed: "Scharf", partial: "Teilweise scharf" },
    open: "Offen", missing: "Nicht erreichbar", locked: "Eingabe gesperrt: {n} s", enter: "Code", ok: "OK", clear: "Löschen", cancel: "Abbrechen",
    ack: "Ich kümmere mich", acked: "{name} kümmert sich", disarm: "Entschärfen", arm: "Scharf", skip: "Sofort scharf", silence: "Stumm schalten",
    force: "Trotzdem schärfen", stillOpen: "Noch offen: {names}", groups: "Bereiche", doors: "Zugänge", openDoor: "Öffnen", isOpen: "offen",
    delivery: "Lieferung anmelden", who: "Name, z.B. Post", hours: "Gültig (Stunden)", create: "Code erstellen", newCode: "Einmalcode, wird nur jetzt angezeigt:",
    until: "gültig bis {t}", close: "Schliessen", panic: "Notruf", panicAsk: "Notruf wirklich auslösen?", hello: "Code von {name} angenommen", nothing: "Gerade gibt es nichts zu tun.",
    scopeLabel: "Bereich (house, group:ID, room:ID)", titleLabel: "Titel", keypadLabel: "Codefeld", showGroups: "Bereiche anzeigen", showDoors: "Zugänge anzeigen", showPanic: "Notruftaste anzeigen",
  },
  en: {
    title: "Alarm", trial: "Trial run", notLoaded: "RoomFlow Guard is not loaded.", unknownScope: "Scope not found: {scope}",
    state: { disarmed: "Disarmed", arming: "Arming", pending: "Enter code", triggered: "Alarm", armed: "Armed", partial: "Partly armed" },
    open: "Open", missing: "Unreachable", locked: "Entry locked: {n} s", enter: "Code", ok: "OK", clear: "Clear", cancel: "Cancel",
    ack: "I'm on it", acked: "{name} is on it", disarm: "Disarm", arm: "Arm", skip: "Arm now", silence: "Silence",
    force: "Arm anyway", stillOpen: "Still open: {names}", groups: "Areas", doors: "Doors", openDoor: "Open", isOpen: "open",
    delivery: "Announce delivery", who: "Name, e.g. parcel", hours: "Valid (hours)", create: "Create code", newCode: "One-time code, shown only now:",
    until: "valid until {t}", close: "Close", panic: "Panic", panicAsk: "Really raise the panic alarm?", hello: "Code of {name} accepted", nothing: "There is nothing to do right now.",
    scopeLabel: "Scope (house, group:ID, room:ID)", titleLabel: "Title", keypadLabel: "Code pad", showGroups: "Show areas", showDoors: "Show doors", showPanic: "Show panic button",
  },
};

const CARD_STYLES = `
  ha-card { padding: 14px 16px; color: var(--primary-text-color); --bad: var(--error-color, #db4437); --warn: var(--warning-color, #ff9800); --ok: var(--success-color, #43a047); }
  .head { display: flex; align-items: center; gap: 12px; }
  .shield { width: 46px; height: 46px; border-radius: 50%; display: grid; place-items: center; flex: none; color: #fff; background: var(--ok); }
  .s-armed .shield, .s-partial .shield { background: var(--primary-color); }
  .s-arming .shield, .s-pending .shield { background: var(--warn); }
  .s-triggered .shield { background: var(--bad); }
  .main { flex: 1; min-width: 0; }
  .title { font-size: 13px; color: var(--secondary-text-color); }
  .state { font-size: 20px; font-weight: 500; line-height: 1.25; overflow-wrap: anywhere; }
  .badge { font-size: 12px; padding: 2px 10px; border-radius: 12px; background: color-mix(in srgb, var(--warn) 28%, transparent); white-space: nowrap; }
  .modes { display: grid; grid-template-columns: repeat(auto-fit, minmax(92px, 1fr)); gap: 8px; margin-top: 14px; }
  button { font: inherit; color: var(--primary-text-color); background: var(--secondary-background-color); border: 1px solid transparent; border-radius: 12px; padding: 10px; min-height: 44px; cursor: pointer; }
  button:focus-visible { outline: 2px solid var(--primary-color); outline-offset: 1px; }
  button:disabled { opacity: .5; cursor: default; }
  .modes button { display: flex; flex-direction: column; align-items: center; gap: 4px; font-size: 13px; }
  .modes button.sel { border-color: var(--primary-color); background: color-mix(in srgb, var(--primary-color) 18%, transparent); font-weight: 600; }
  .primary { background: var(--primary-color); color: var(--text-primary-color, #fff); }
  .danger { background: var(--bad); color: #fff; }
  .info { font-size: 13.5px; margin: 10px 0 0; overflow-wrap: anywhere; }
  .info b { font-weight: 600; }
  .alarm { border: 2px solid var(--bad); border-radius: 14px; padding: 12px; margin-top: 12px; background: color-mix(in srgb, var(--bad) 10%, transparent); }
  .alarm.pre { border-color: var(--warn); background: color-mix(in srgb, var(--warn) 12%, transparent); }
  .alarm h3 { margin: 0 0 4px; font-size: 18px; }
  .alarm img { width: 100%; border-radius: 10px; margin-top: 10px; display: block; }
  .count { font-size: 30px; font-weight: 600; font-variant-numeric: tabular-nums; }
  .actions { display: flex; gap: 8px; flex-wrap: wrap; margin-top: 10px; }
  .actions button { flex: 1; }
  .pad { margin: 14px auto 0; max-width: 300px; }
  .pad .dots { text-align: center; font-size: 26px; letter-spacing: 8px; min-height: 36px; }
  .pad .label { text-align: center; font-size: 13.5px; color: var(--secondary-text-color); }
  .keys { display: grid; grid-template-columns: repeat(3, 1fr); gap: 8px; }
  .keys button { font-size: 20px; min-height: 54px; }
  .keys button.small { font-size: 14px; }
  .msg { margin-top: 10px; padding: 8px 12px; border-radius: 10px; font-size: 13.5px; background: color-mix(in srgb, var(--ok) 18%, transparent); }
  .msg.error { background: color-mix(in srgb, var(--bad) 18%, transparent); }
  h4 { margin: 16px 0 4px; font-size: 13px; font-weight: 600; color: var(--secondary-text-color); }
  .row { display: flex; align-items: center; gap: 10px; padding: 8px 0; border-bottom: 1px solid var(--divider-color); }
  .row:last-child { border-bottom: 0; }
  .row .grow { flex: 1; min-width: 0; }
  .row small { display: block; color: var(--secondary-text-color); }
  .row button { min-height: 38px; padding: 6px 14px; font-size: 13px; }
  .form { display: grid; gap: 8px; margin-top: 8px; }
  .form label { display: grid; gap: 4px; font-size: 12.5px; color: var(--secondary-text-color); }
  input, select { font: inherit; font-size: 16px; color: var(--primary-text-color); background: var(--card-background-color); border: 1px solid var(--divider-color); border-radius: 10px; padding: 9px 10px; min-height: 44px; width: 100%; box-sizing: border-box; }
  .code { font-size: 32px; font-weight: 600; letter-spacing: 4px; text-align: center; margin: 6px 0; user-select: all; }
`;

const CAMERA_REFRESH_MS = 3000;
const MESSAGE_MS = 6000;
const CODE_VISIBLE_MS = 90000;

function el(tag, props = {}, ...children) {
  const node = document.createElement(tag);
  for (const [key, value] of Object.entries(props)) {
    if (value === undefined || value === null || value === false) continue;
    if (key.startsWith("on") && typeof value === "function") node.addEventListener(key.slice(2), value);
    else if (key === "class") node.className = value;
    else node.setAttribute(key, value === true ? "" : value);
  }
  for (const child of children.flat(Infinity)) {
    if (child === null || child === undefined || child === false) continue;
    node.append(child.nodeType ? child : document.createTextNode(String(child)));
  }
  return node;
}

class RoomFlowGuardCard extends HTMLElement {
  constructor() {
    super();
    this._root = this.attachShadow({ mode: "open" });
    this._config = {};
    this._hass = null;
    this._status = null;
    this._offset = 0;
    this._error = "";
    this._digits = "";
    this._pending = null; // action that waits for a code
    this._force = null; // arming that failed because of open doors or windows
    this._message = null;
    this._delivery = null; // form, or the created code
    this._unsub = null;
    this._timer = null;
    this._cameraAt = 0;
  }

  static getStubConfig() {
    return { scope: "house" };
  }

  static getConfigForm() {
    const german = (document.querySelector("home-assistant")?.hass?.language || navigator.language || "en").startsWith("de");
    const texts = german ? CARD_TEXTS.de : CARD_TEXTS.en;
    const labels = { title: texts.titleLabel, scope: texts.scopeLabel, keypad: texts.keypadLabel, show_groups: texts.showGroups, show_doors: texts.showDoors, show_panic: texts.showPanic };
    return {
      schema: [
        { name: "title", selector: { text: {} } },
        { name: "scope", selector: { text: {} } },
        { name: "keypad", selector: { select: { mode: "dropdown", options: ["auto", "always"] } } },
        { name: "show_groups", default: true, selector: { boolean: {} } },
        { name: "show_doors", default: true, selector: { boolean: {} } },
        { name: "show_panic", default: false, selector: { boolean: {} } },
      ],
      computeLabel: (schema) => labels[schema.name] || schema.name,
    };
  }

  setConfig(config) {
    this._config = { scope: "house", keypad: "auto", ...(config || {}) };
    this._render();
  }

  set hass(value) {
    const first = !this._hass;
    this._hass = value;
    if (first && this.isConnected) this._subscribe();
  }

  connectedCallback() {
    if (this._hass) this._subscribe();
    this._timer = setInterval(() => this._tick(), 500);
  }

  disconnectedCallback() {
    clearInterval(this._timer);
    if (this._unsub) this._unsub.then((unsub) => unsub()).catch(() => {});
    this._unsub = null;
  }

  getCardSize() {
    return 5;
  }

  _subscribe() {
    if (this._unsub) return;
    this._unsub = this._hass.connection.subscribeMessage(
      (status) => {
        this._status = status;
        this._offset = status.now - Date.now() / 1000;
        this._error = "";
        // Do not pull the form away while somebody is typing, unless there is an alarm.
        if (this._root.activeElement?.matches("input, select") && !status.incidents.length) return;
        this._render();
      },
      { type: "roomflow_guard/subscribe" },
    );
    this._unsub.catch(() => {
      this._unsub = null;
      this._error = this._t("notLoaded");
      this._render();
      // The integration may still be starting.
      setTimeout(() => { if (this.isConnected && this._hass) this._subscribe(); }, 10000);
    });
  }

  _t(key, params = {}) {
    const lang = ((this._hass && this._hass.language) || "en").split("-")[0];
    const table = CARD_TEXTS[lang] || CARD_TEXTS.en;
    const value = key.split(".").reduce((obj, part) => (obj ? obj[part] : undefined), table);
    if (typeof value !== "string") return key;
    return value.replace(/\{(\w+)\}/g, (_m, name) => String(params[name] ?? ""));
  }

  _left(until) {
    return Math.max(0, Math.ceil(until - (Date.now() / 1000 + this._offset)));
  }

  _tick() {
    for (const node of this._root.querySelectorAll("[data-until]")) node.textContent = `${this._left(Number(node.dataset.until))} s`;
    const image = this._root.querySelector("img[data-camera]");
    if (image && Date.now() - this._cameraAt > CAMERA_REFRESH_MS) {
      this._cameraAt = Date.now();
      image.src = this._cameraUrl(image.dataset.camera);
    }
    if (this._message && Date.now() > this._message.until) {
      this._message = null;
      this._render();
    }
    if (this._delivery?.hideAt && Date.now() > this._delivery.hideAt) {
      // A one-time code must not stay readable on a wall tablet.
      this._delivery = null;
      this._render();
    }
    const locked = this._status?.locked_until;
    if (locked && !this._left(locked)) {
      this._status.locked_until = null;
      this._render();
    }
  }

  _cameraUrl(entity) {
    const picture = this._hass.states[entity]?.attributes.entity_picture;
    return picture ? `${picture}&time=${Date.now()}` : "";
  }

  // ----- actions -----

  _say(text, error = false) {
    this._message = { text, error, until: Date.now() + MESSAGE_MS };
  }

  /** Run an action; if a code is missing, keep it and ask on the pad. */
  async _action(action, params = {}, after = null) {
    this._force = null;
    let result = null;
    try {
      result = await this._hass.callWS({ type: "roomflow_guard/action", action, ...params });
      this._pending = null;
      this._digits = "";
      if (after) after(result);
    } catch (err) {
      this._digits = "";
      if (err.code === "code_required") {
        this._pending = { action, params, after };
      } else {
        this._say(err.message || String(err), true);
        if (err.code === "open") {
          this._pending = null;
          this._force = { action, params: { ...params, force: true } };
        }
      }
    }
    this._render();
  }

  _submit() {
    if (!this._digits) return;
    const code = this._digits;
    if (this._pending) {
      this._action(this._pending.action, { ...this._pending.params, code }, this._pending.after);
    } else {
      this._action("enter_code", { code }, (result) => {
        this._say(result.done.length ? this._t("hello", { name: result.name }) : this._t("nothing"));
      });
    }
  }

  _key(key) {
    if (key === "ok") { this._submit(); return; }
    if (key === "clear") {
      if (!this._digits) this._pending = null;
      this._digits = "";
    } else if (this._digits.length < 10) this._digits += key;
    this._render();
  }

  // ----- view -----

  _icon(icon) {
    return el("ha-icon", { icon });
  }

  _view() {
    const s = this._status;
    const scope = this._config.scope || "house";
    if (scope === "house") return { id: "house", state: s.state, mode: s.mode, open: s.open, partial: s.partial };
    const [kind, id] = scope.split(/:(.*)/);
    const list = kind === "group" ? s.groups : s.rooms;
    const item = list.find((entry) => entry.id === id);
    if (!item) return null;
    const rooms = kind === "group" ? s.rooms.filter((room) => item.rooms.includes(room.id)) : [item];
    return { ...item, id: scope, open: rooms.flatMap((room) => room.open), partial: false };
  }

  _render() {
    const card = el("ha-card");
    this._root.replaceChildren(el("style", {}, CARD_STYLES), card);
    if (!this._status) {
      card.append(el("div", { class: "info" }, this._error || "…"));
      return;
    }
    const s = this._status;
    const view = this._view();
    if (!view) {
      card.append(el("div", { class: "info" }, this._t("unknownScope", { scope: this._config.scope })));
      return;
    }
    const house = view.id === "house";
    const armed = view.state.startsWith("armed");
    const cls = armed ? (view.partial ? "partial" : "armed") : view.state;
    const mode = s.modes.find((m) => m.id === view.mode);
    const label = armed && !view.partial && mode ? `${this._t("state.armed")}: ${mode.name}` : this._t(`state.${cls}`);
    const icon = { armed: "mdi:shield-lock", partial: "mdi:shield-half-full", arming: "mdi:shield-sync", pending: "mdi:shield-key", triggered: "mdi:shield-alert" }[cls] || "mdi:shield-check";
    card.className = `s-${cls}`;
    card.append(el("div", { class: "head" },
      el("div", { class: "shield" }, this._icon(icon)),
      el("div", { class: "main" }, el("div", { class: "title" }, this._config.title || view.name || this._t("title")), el("div", { class: "state" }, label)),
      s.trial ? el("span", { class: "badge" }, this._t("trial")) : null));

    const incidents = s.incidents.filter((i) => house || this._touches(view, i));
    if (s.incidents.length) this._delivery = null;
    for (const incident of incidents) card.append(this._incident(incident));
    if (s.arming && (s.arming.scope === view.id || house)) card.append(this._arming(s.arming));

    if (this._message) card.append(el("div", { class: `msg ${this._message.error ? "error" : ""}`, role: "status" }, this._message.text));
    if (this._force) {
      const force = this._force;
      card.append(el("div", { class: "actions" }, el("button", { onclick: () => this._action(force.action, force.params) }, this._t("force"))));
    }

    const locked = s.locked_until && this._left(s.locked_until);
    const needsCode = s.codes && (armed || ["arming", "pending", "triggered"].includes(view.state));
    if (this._pending || this._config.keypad === "always" || needsCode) card.append(this._pad(locked));

    if (!incidents.length && !s.arming) card.append(this._modes(s, view));
    if (view.open.length) card.append(el("div", { class: "info" }, el("b", {}, `${this._t("open")}: `), view.open.join(", ")));
    if (house && s.missing.length) card.append(el("div", { class: "info" }, el("b", {}, `${this._t("missing")}: `), s.missing.join(", ")));

    // During an alarm only the alarm itself and the code pad matter.
    if (incidents.length) return;
    if (house && this._config.show_groups !== false && s.groups.length > 1) card.append(this._groups(s));
    if (house && this._config.show_doors !== false && s.doors.length) card.append(this._doors(s));
    if (house && this._config.show_panic) {
      card.append(el("div", { class: "actions" }, el("button", {
        class: "danger", onclick: () => { if (window.confirm(this._t("panicAsk"))) this._action("panic"); },
      }, this._t("panic"))));
    }
  }

  _touches(view, incident) {
    const [kind, id] = view.id.split(/:(.*)/);
    const rooms = kind === "group" ? view.rooms : [id];
    return incident.kind === "panic" || incident.rooms.some((room) => rooms.includes(room));
  }

  _incident(incident) {
    const pre = incident.phase === "prealarm";
    const hazard = ["fire", "water"].includes(incident.kind);
    const picture = incident.camera ? this._cameraUrl(incident.camera) : "";
    const acked = incident.acknowledged_by !== null;
    return el("div", { class: `alarm ${pre ? "pre" : ""}`, role: "alert" },
      el("h3", {}, pre ? this._t("state.pending") : incident.title),
      el("div", {}, `${incident.sensor} · ${incident.room}`),
      pre ? el("div", { class: "count", "data-until": String(incident.until) }, `${this._left(incident.until)} s`) : null,
      acked ? el("div", { class: "info" }, this._t("acked", { name: incident.acknowledged_by })) : null,
      picture && !pre ? el("img", { src: picture, "data-camera": incident.camera, alt: incident.room }) : null,
      pre || acked ? null : el("div", { class: "actions" },
        el("button", { onclick: () => this._action("acknowledge") }, this._t(hazard ? "silence" : "ack"))),
      !hazard && !this._status.codes ? el("div", { class: "actions" },
        el("button", { class: "primary", onclick: () => this._action("disarm") }, this._t("disarm"))) : null);
  }

  _arming(arming) {
    return el("div", { class: "alarm pre" },
      el("h3", {}, `${this._t("state.arming")}: ${arming.mode}`),
      el("div", { class: "count", "data-until": String(arming.until) }, `${this._left(arming.until)} s`),
      el("div", { class: "actions" },
        el("button", { onclick: () => this._action("skip_delay") }, this._t("skip")),
        el("button", { onclick: () => this._action("disarm", { scope: arming.scope }) }, this._t("cancel"))));
  }

  _pad(locked) {
    const keys = ["1", "2", "3", "4", "5", "6", "7", "8", "9", "clear", "0", "ok"];
    return el("div", { class: "pad" },
      el("div", { class: "label" }, locked ? [`${this._t("locked", { n: "" }).replace(/\s*s$/, "")} `, el("span", { "data-until": String(this._status.locked_until) }, `${locked} s`)] : this._t("enter")),
      el("div", { class: "dots", "aria-hidden": "true" }, "•".repeat(this._digits.length)),
      el("div", { class: "keys" }, keys.map((key) => el("button", {
        class: `${key === "ok" ? "primary " : ""}${key.length > 1 ? "small" : ""}`, disabled: Boolean(locked), onclick: () => this._key(key),
      }, key === "ok" ? this._t("ok") : key === "clear" ? this._t(this._digits || !this._pending ? "clear" : "cancel") : key))));
  }

  _modes(s, view) {
    return el("div", { class: "modes" }, s.modes.map((mode) => el("button", {
      class: mode.id === view.mode ? "sel" : "",
      "aria-pressed": String(mode.id === view.mode),
      onclick: () => this._action("set_mode", { mode: mode.id, scope: view.id }),
    }, this._icon(mode.icon), mode.name)));
  }

  _groups(s) {
    const target = s.modes.find((m) => m.armed);
    return el("div", {}, el("h4", {}, this._t("groups")), s.groups.map((group) => {
      const armed = group.state !== "disarmed";
      const mode = s.modes.find((m) => m.id === group.mode);
      const open = s.rooms.filter((room) => group.rooms.includes(room.id)).flatMap((room) => room.open);
      const known = { arming: "arming", pending: "pending", triggered: "triggered", disarmed: "disarmed" }[group.state];
      return el("div", { class: "row" },
        el("div", { class: "grow" }, group.name, el("small", {},
          known ? this._t(`state.${known}`) : `${this._t("state.armed")}: ${mode ? mode.name : ""}`,
          open.length ? ` · ${this._t("open")}: ${open.join(", ")}` : "")),
        armed
          ? el("button", { onclick: () => this._action("disarm", { scope: `group:${group.id}` }) }, this._t("disarm"))
          : el("button", { onclick: () => this._action("set_mode", { mode: (s.modes.find((m) => m.id === "away") || target).id, scope: `group:${group.id}` }) }, this._t("arm")));
    }));
  }

  _doors(s) {
    const rows = s.doors.map((door) => el("div", { class: "row" },
      el("div", { class: "grow" }, door.name, door.open_until ? el("small", {}, this._t("isOpen")) : null),
      el("button", { disabled: Boolean(door.open_until), onclick: () => this._action("open_door", { door: door.id }) }, this._t("openDoor"))));
    return el("div", {}, el("h4", {}, this._t("doors")), rows, this._deliveryForm(s));
  }

  _deliveryForm(s) {
    const form = this._delivery;
    if (!form) {
      return el("div", { class: "actions" }, el("button", {
        onclick: () => { this._delivery = { name: "", door: s.doors[0].id, hours: 12 }; this._render(); },
      }, this._t("delivery")));
    }
    if (form.code) {
      const until = new Date(form.valid_until * 1000).toLocaleString(this._hass.language, { weekday: "short", hour: "2-digit", minute: "2-digit" });
      return el("div", { class: "msg" }, this._t("newCode"), el("div", { class: "code" }, form.code), this._t("until", { t: until }),
        el("div", { class: "actions" }, el("button", { onclick: () => { this._delivery = null; this._render(); } }, this._t("close"))));
    }
    const input = (key, label, attrs) => el("label", {}, label, el("input", {
      ...attrs, value: String(form[key]), oninput: (ev) => { form[key] = ev.target.value; },
    }));
    return el("div", { class: "form" },
      input("name", this._t("who"), { type: "text", maxlength: 60 }),
      input("hours", this._t("hours"), { type: "number", min: 1, max: 336 }),
      s.doors.length > 1 ? el("select", { "aria-label": this._t("doors"), onchange: (ev) => { form.door = ev.target.value; } },
        s.doors.map((door) => el("option", { value: door.id, selected: door.id === form.door }, door.name))) : null,
      el("div", { class: "actions" },
        el("button", { onclick: () => { this._delivery = null; this._pending = null; this._render(); } }, this._t("cancel")),
        el("button", {
          class: "primary",
          onclick: () => this._action(
            "delivery",
            { name: form.name, door: form.door, hours: Math.min(336, Math.max(1, Math.round(Number(form.hours)) || 12)) },
            (result) => { this._delivery = { ...result, hideAt: Date.now() + CODE_VISIBLE_MS }; },
          ),
        }, this._t("create"))));
  }
}

if (!customElements.get("roomflow-guard-card")) {
  customElements.define("roomflow-guard-card", RoomFlowGuardCard);
  window.customCards = window.customCards || [];
  window.customCards.push({
    type: "roomflow-guard-card",
    name: "RoomFlow Guard",
    description: "Alarm system: modes, areas, code pad, alarm view and deliveries.",
  });
}
