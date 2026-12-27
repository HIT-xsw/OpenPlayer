"use strict";

// Keep transport snapshots separate from view state. No game data is persisted.
const $ = selector => document.querySelector(selector);
const localHeaders = {
  "Content-Type":"application/json",
  "X-OpenPlayer":document.querySelector('meta[name="openplayer-session"]')?.content || "1",
};
const esc = value => String(value ?? "").replace(/[&<>"']/g, c =>
  ({"&":"&amp;", "<":"&lt;", ">":"&gt;", '"':"&quot;", "'":"&#39;"})[c]);
const valueOf = (dict, key, fallback = key) => Object.hasOwn(dict, key) ? dict[key] : fallback;
const code = obj => `<pre>${esc(JSON.stringify(obj, null, 2))}</pre>`;
const show = value => value == null || value === "" ? "—" :
  esc(typeof value === "object" ? JSON.stringify(value) : value);
const label = (text, value) => `<div><dt>${text}</dt><dd>${show(value)}</dd></div>`;
const ms = value => Number.isFinite(value) ? `${Math.round(value * 10) / 10} ms` : null;
const icons = {
  room:"M3 4h7v7H3zM14 4h7v7h-7zM3 15h7v6H3zM14 15h7v6h-7z",
  events:"M5 5v14M3 5h4M3 12h4M3 19h4M11 5h10M11 12h6M11 19h9",
  review:"M3 4v16h18M8 15V9m5 6V4m5 11v-3",
  download:"M12 3v12m-5-5 5 5 5-5M4 15v5h16v-5",
  close:"M6 6l12 12M18 6 6 18", next:"M9 5l7 7-7 7",
  stop:"M8 2h8l6 6v8l-6 6H8l-6-6V8zM9 9h6v6H9z",
  bot:"M12 6V3m-1 0h2M5 7h14a2 2 0 0 1 2 2v9a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V9a2 2 0 0 1 2-2zM9 12v3m6-3v3M1 12v3m22-3v3",
  person:"M16 8a4 4 0 1 1-8 0 4 4 0 0 1 8 0zM4 21v-2a6 6 0 0 1 6-6h4a6 6 0 0 1 6 6v2",
  follow:"m3 10 18-7-7 18-3-8z", rally:"M9 3H3v6m12-6h6v6M9 21H3v-6m12 6h6v-6M16 12a4 4 0 1 1-8 0 4 4 0 1 1 8 0",
  hold:"M6 4h3v16H6zM15 4h3v16h-3z", resume:"M6 4v16l14-8z",
  unlock:"M8 10V7a5 5 0 0 1 9-3M5 10h14v11H5zM12 15v2",
  custom:"m13 2-9 12h7l-1 8 10-13h-8z",
  view:"M2 12q10-16 20 0-10 16-20 0M15 12a3 3 0 1 1-6 0 3 3 0 1 1 6 0",
  link:"m9 15 6-6M7 11l-3 3a4 4 0 0 0 6 6l3-3m-2-10 3-3a4 4 0 0 1 6 6l-3 3",
  plug:"m12 6 6 6-4 4a4 4 0 0 1-6-6zM14 8l4-4m-2 6 4-4M8 16l-5 5",
  task:"M4 5h16v14H4zm4 4 3 3-3 3m5 0h3",
  problem:"M12 3 1.5 21h21zM12 9v4m0 4h.01",
  decision:"M5 12h14M14 7l5 5-5 5M4 5v14",
  info:"M22 12a10 10 0 1 1-20 0 10 10 0 1 1 20 0M12 11v5m0-9h.01",
};
const icon = key => `<svg class="icon" viewBox="0 0 24 24" aria-hidden="true"><path d="${icons[key]}"/></svg>`;
document.querySelectorAll("[data-icon]").forEach(el => el.insertAdjacentHTML("afterbegin", icon(el.dataset.icon)));

const states = {
  ACTIVE:"执行中", CONNECTING:"连接中", IDLE:"空闲", WAITING:"等待中", STOPPED:"已锁定",
  BLOCKED:"受阻", ENDED:"已结束", EXTERNAL:"外部接入", DISCONNECTED:"已断开", SYNCING:"同步中",
  ACCEPTED:"已受理", REJECTED:"已拒绝", SUCCEEDED:"成功", FAILED:"失败",
  UNKNOWN:"结果未知", CANCELLED:"已取消", TIMEOUT:"超时", PENDING:"等待回执",
};
const kinds = {
  decision_request:"请求决策", decision:"决策", proposal:"动作提议", command:"下达指令",
  result:"执行结果", ack:"指令回执", error:"错误", ended:"结束", ready:"就绪", init:"初始化",
  observation:"观测", interrupt:"中断", released:"已释放", window:"决策窗口", control:"玩家控制",
  timeout:"超时", event:"事件", rejected:"拒绝", start:"开始", stop:"停止", disconnect:"断开",
  connect:"连接", bind:"绑定", progress:"执行进度", stale:"已过期", resync:"重新同步",
};
const actions = {
  follow:"跟随", rally:"集合", hold:"等待", resume:"继续", stop:"紧急停止", unlock:"解除锁定",
  connect:"连接席位", disconnect:"断开席位", bind:"绑定目标", custom:"自定义动作",
  ...OpenPlayerProfiles.actions,
};
const sources = {agent:"Agent", owner:"玩家", game:"游戏", host:"Host", fallback:"本地兜底"};
const teams = {blue:"蓝队", red:"红队", green:"绿队", yellow:"黄队"};
const scoreText = score => score && typeof score === "object" && !Array.isArray(score)
  ? Object.entries(score).map(([name,points]) =>
    `${valueOf(teams,name.toLowerCase(),name)} ${JSON.stringify(points)}`).join("　") : score;
const shared = {"coop.follow@1":"follow", "coop.rally@1":"rally", "coop.hold@1":"hold"};
const actionText = id => valueOf(actions, valueOf(shared, id));
const humanGame = id => valueOf(OpenPlayerProfiles.games, id, id?.split(".").at(-1) || "本地房间");
const shortId = id => String(id || "").replace(/^org\.openplayer\./, "");
const isExternal = seat => seat.status === "EXTERNAL" || seat.controller === "external-human";
const isError = status => /BLOCKED|FAILED|REJECT|TIMEOUT|UNKNOWN|ERROR|LOST|EXPIRED|STALE/i.test(status);
const tone = status => isError(status) || status === "STOPPED" ? "bad" :
  /^(ACTIVE|SUCCEEDED|ACCEPTED|READY)$/.test(status) ? "good" :
  ["CONNECTING","WAITING","CANCELLED"].includes(status) ? "warn" : "quiet";
const reason = str => /STALE_REV|STALE_CONTROL|CONTROL_CHANGED|SUPERSEDED|STALE_PROPOSAL/i.test(str)
  ? `指令已更新（${str}）` : str;
function put(selector, html) {
  const node = $(selector);
  if (node._rendered !== html) {
    // Replacing buttons on every tick would lose keyboard focus and interrupt clicks.
    const active = node.contains(document.activeElement) && document.activeElement.dataset;
    node.innerHTML = html;
    node._rendered = html;
    if (active) [...node.querySelectorAll("button")].find(
      b => JSON.stringify(b.dataset) === JSON.stringify(active))?.focus({preventScroll:true});
  }
}

let state, selected, frozen, panel, online = false, toastTimer;
let logPage = 0, logCache, reviewCache;
const pending = new Map();
const route = () => ["#events", "#review"].includes(location.hash) ? location.hash.slice(1) : "room";
const seatNow = () => state?.seats.find(s => s.id === selected);
const readOnly = () => state.replay || !state.running;
const roomEnded = () => state.seats.length > 0 && state.seats.every(s => isExternal(s) || s.status === "ENDED");
function toast(message, error = false) {
  const el = $("#toast");
  el.textContent = message;
  el.classList.toggle("error", error);
  el.hidden = false;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => { el.hidden = true; }, error ? 7500 : 3400);
}

function update(snapshot) {
  if (!Array.isArray(snapshot?.seats) || !Array.isArray(snapshot.events)) throw Error("状态格式错误");
  if (state?.match_id !== snapshot.match_id || state?.replay !== snapshot.replay) {
    selected = null;
    frozen = null;
    logCache = reviewCache = null;
    pending.clear();
    closeDrawer();
    clearFilters();
  }
  state = snapshot;
  if (!seatNow()) selected = (state.seats.find(s => !isExternal(s)) || state.seats[0])?.id;
  render();
}

function render() {
  if (!state) return;
  $("#loading").hidden = true;
  $("#app").hidden = false;
  const page = route();
  document.querySelectorAll("nav a").forEach(a => a.setAttribute("aria-current",
    a.hash === "#" + page ? "page" : "false"));
  $("#room").hidden = page !== "room";
  $("#timeline").hidden = page === "review";
  $("#review").hidden = page !== "review";
  const ended = roomEnded();
  $("#phase").className = `tag dot ${readOnly() || ended ? "quiet" : "good"}`;
  put("#phase", state.replay ? "只读回放" : !state.running || ended ? "已结束" : "运行中");
  put("#game", esc(humanGame(state.game)));
  put("#plugin", esc(state.game));
  put("#match", `对局 ${show(state.match_id)}`);
  const seat = seatNow();
  put("#emergency", seat && !readOnly() && !isExternal(seat) &&
    !["DISCONNECTED","ENDED","STOPPED","CONNECTING","BLOCKED"].includes(seat.status) ?
    `<span title="${esc(seat.id)}">${esc(seat.id)}</span>
     <button class="danger" data-do="stop" title="停止并锁定 ${esc(seat.id)}"
       ${pending.get(seat.id)?.action === "stop" ? "disabled" : ""}>${icon("stop")}紧急停止</button>` : "");
  const filter = $("#filter-seat");
  const previousSeat = filter.value;
  put("#filter-seat", '<option value="">全部席位</option>' + state.seats.map(s => option(s.id)).join(""));
  if (filter.value !== previousSeat) filter.value = previousSeat;
  if (page === "room") renderRoom(seat);
  renderPlayback();
  renderBoard();
  if (page === "review") renderReview();
  else renderLog();
  if (panel?.seat && (panel.seat !== selected ||
      (panel.mode !== "view" && !canSend(seat, panel.mode)))) closeDrawer();
}

function renderRoom(seat) {
  const managed = state.seats.filter(s => !isExternal(s));
  const live = managed.filter(s => ["ACTIVE","IDLE","WAITING","STOPPED"].includes(s.status));
  put("#members", readOnly() || roomEnded() ? `${managed.length} 个 Bot` : `Bot 已连接 ${live.length} / ${managed.length}`);
  const scrollToSeat = $("#seats").dataset.active !== selected;
  put("#seats", state.seats.map(s => `
    <button class="seat" title="${esc(s.id)}" data-seat="${esc(s.id)}" aria-pressed="${selected === s.id}">
      <span class="avatar ${s.team === "red" ? "red" : ""}">${icon(isExternal(s) ? "person" : "bot")}</span>
      <span class="names"><b>${esc(s.id)}</b>
        <small>${esc([valueOf(teams, s.team), isExternal(s) ? "外部玩家" : shortId(s.agent)].filter(Boolean).join(" / "))}</small>
      </span>
      <span class="dot ${tone(s.status)}">${esc(valueOf(states, s.status))}</span>
    </button>`).join("") || '<p class="empty">房间暂无席位</p>');
  $(".desk").hidden = !seat;
  const metrics = seat?.metrics;
  put("#agent-summary", metrics && state.seats.length <= 2 && !isExternal(seat) ?
    `<h3>${esc(seat.id)} 的${state.replay ? "全局" : ""}决策</h3><dl>${label("决策次数", metrics.decisions)}
      ${label("决策 p95", ms(metrics.p95_ms))}
      ${label("拒绝次数", metrics.rejected)}${label("超时次数", metrics.timeouts)}</dl>` : "");
  if (!seat) return;
  if (scrollToSeat) {
    const list = $("#seats"), current = $(".seat[aria-pressed=true]");
    list.dataset.active = selected;
    list.scrollLeft = current.offsetLeft - (list.clientWidth - current.offsetWidth) / 2;
    list.scrollTop = current.offsetTop - (list.clientHeight - current.offsetHeight) / 2;
  }
  const squad = seat.view?.["coop.squad@1"];
  const skills = seat.actions || [];
  const disconnected = seat.status === "DISCONNECTED";
  const leader = disconnected ? seat.leader : (seat.leader || squad?.leader_ref);
  const coop = squad || seat.leader || skills.some(id => id === "coop.follow@1" || id === "coop.rally@1");
  const contact = disconnected ? null : squad?.contact;
  const visible = contact === "visible";
  const external = isExternal(seat);
  const status = valueOf(states, seat.status);
  const target = !leader ? "未绑定目标" : visible ?
    (squad.in_range === true ? "已在范围内" : squad.in_range === false ? "范围外" : "目标可见") :
    contact === "lost" ? "目标丢失" : "等待目标可见";
  $("#signal").classList.toggle("lost", !visible);
  $("#signal").classList.toggle("none", !coop || external);
  $("#figure").classList.toggle("none", external);
  put("#identity", `<div class="row"><h2>${esc(seat.id)}</h2><span class="tag">${esc(status)}</span></div>
    <div class="mission">${esc(external ? "外部玩家" : seat.status === "ENDED" && seat.score != null ?
      `得分 ${scoreText(seat.score)}` : actionText(seat.active) || status)}</div>
    <div class="target ${contact === "lost" ? "lost" : ""}">${icon(coop && !external ? "link" : "bot")}
    ${coop && !external ? `${esc(leader)}${leader ? " / " : ""}${target}` :
      esc(external ? "由原游戏客户端控制" : seat.agent || "未配置 Agent")}</div>`);
  put("#readings", `<dl>${label("控制来源", external ? "外部玩家" : valueOf(sources, seat.active_source))}
    ${label("控制版本", seat.control_rev)}${seat.tick == null ? "" : label("Tick", seat.tick)}
    ${label(readOnly() ? "观测时差" : "观测距今", ms(seat.obs_age_ms))}</dl>`);
  const messages = [seat.error && reason(seat.error)];
  if (!external && !readOnly() && !roomEnded()) {
    if (seat.status === "STOPPED") messages.push("已停止并锁定此席位。解除锁定后才能发出新指令。");
    if (coop && !leader) messages.push(disconnected ? "先绑定本局的队友，再连接席位。" : "未绑定目标。断开此席位后可重新绑定队友。");
    else if (coop && !visible && !disconnected) messages.push("暂时无法跟随或集合。请确认队友已入局，且在本席位视野内。");
  }
  put("#notice", messages.filter(Boolean).map(m => `<p class="warning">${esc(m)}</p>`).join(""));
  const button = (action, cls = "", caption = actions[action]) => `<button data-do="${action}" class="${cls}" ${
    canSend(seat, action) && !pending.has(seat.id) ? "" : "disabled"}>${icon(
      ["disconnect","connect"].includes(action) ? "plug" : action === "bind" ? "link" : action)}${caption}</button>`;
  let controls = "", tools = "";
  if (!external && !readOnly() && !roomEnded()) {
    if (seat.status === "ENDED") {
      controls = button("connect","primary") + button("disconnect");
    } else if (disconnected) {
      controls = button("connect","primary") + (coop ? button("bind") : "");
    } else if (seat.status === "STOPPED") {
      controls = button("unlock");
    } else if (seat.status === "BLOCKED") {
      controls = button("connect");
    } else if (seat.status !== "CONNECTING") {
      const common = Object.keys(shared).filter(id => skills.includes(id));
      controls = common.map(id => button(shared[id], seat.active === id ? "current" : "")).join("");
      if (common.length) controls += button("resume");
      const extra = extraActions(seat);
      const caption = extra.length === 1 ? valueOf(actions,extra[0],actions.custom) : actions.custom;
      if (extra.length) controls += button("custom", !common.length ? "primary" : "", caption);
    }
    if (!disconnected && seat.status !== "ENDED") tools = button("disconnect","link");
  }
  put("#controls", controls);
  put("#tools", `<button class="link" data-do="view">${icon("view")}席位详情</button>
    <button class="link" data-scope="${esc(seat.id)}">${icon("events")}查看决策</button>${tools}`);
}


const extraActions = seat => (seat.actions || []).filter(id => !Object.hasOwn(shared, id));
function canSend(seat, action) {
  if (!seat || isExternal(seat) || readOnly() || roomEnded() || !online && action !== "stop") return false;
  if (seat.status === "DISCONNECTED") return ["connect","bind"].includes(action);
  if (action === "disconnect") return true;
  if (["ENDED","BLOCKED"].includes(seat.status)) return action === "connect";
  if (seat.status === "CONNECTING") return false;
  if (seat.status === "STOPPED") return action === "unlock";
  if (action === "stop") return true;
  if (!["IDLE","ACTIVE","WAITING"].includes(seat.status)) return false;
  if (action === "custom") return extraActions(seat).length > 0;
  if (action === "resume") return seat.status === "WAITING";
  if (action === "follow" || action === "rally") {
    const squad = seat.view?.["coop.squad@1"];
    if (squad?.contact !== "visible" || !squad?.leader_ref) return false;
  }
  return (seat.actions || []).some(id => valueOf(shared, id) === action);
}

async function send(seat, action, args = {}) {
  if (!canSend(seat, action) || (pending.has(seat.id) &&
      (action !== "stop" || pending.get(seat.id).action === "stop"))) return;
  const request = {seat:seat.id, action, args};
  pending.set(seat.id, request);
  closeDrawer();
  render();
  try {
    const res = await fetch("/api/control", {
      method:"POST", headers:localHeaders,
      body:JSON.stringify(request), signal:AbortSignal.timeout(12000),
    });
    const result = await res.json();
    if (pending.get(seat.id) !== request) return;
    if (res.ok && result.ok) toast(`${seat.id} · ${actionText(action)}指令已受理`);
    else toast(`${seat.id} · ${reason(result.error || "指令未受理")}`, true);
  } catch {
    if (pending.get(seat.id) === request) toast(`${seat.id} 回执未知，请查时间线。未自动重发。`, true);
  } finally {
    if (pending.get(seat.id) === request) pending.delete(seat.id);
    render();
  }
}

function openDrawer(mode, title, body, seat) {
  closeDrawer();
  panel = {mode, seat:seat?.id, trigger:document.activeElement};
  $("#drawer-title").textContent = title;
  $("#content").innerHTML = body;
  $("#drawer").show(); // Leave emergency control reachable while inspecting details.
  $("#drawer").scrollTop = 0;
  $("#close").focus({preventScroll:true});
}
function closeDrawer() {
  if (!panel) return;
  $("#drawer").close();
  panel.trigger?.focus({preventScroll:true});
  panel = null;
}
function inspect(seat) {
  openDrawer("view", `${seat.id} / 席位详情`, `
    <dl>${label("Agent", seat.agent)}${label("所属队伍", valueOf(teams, seat.team))}
      ${label("游戏身份", seat.username)}${label("绑定目标", seat.leader)}
      ${label("当前动作", seat.active)}${label("来源", seat.active_source)}
      ${label("控制版本", seat.control_rev)}${label("观测编号", seat.obs_seq)}</dl>
    <h3>可用动作</h3>${(seat.actions || []).map(id => `<p><b>${esc(id)}</b><br>${
      esc(seat.action_specs?.[id]?.description)}</p>`).join("") || "无"}
    <h3>本席位观测快照</h3>${code(seat.view || {})}`, seat);
}
function ask(seat, mode) {
  const body = mode === "custom" ?
    `<label>动作<select id="action">${extraActions(seat).map(id =>
      `<option>${esc(id)}</option>`).join("")}</select></label>
    <div id="schema"></div>
    <label id="raw">参数（JSON 对象）<textarea id="args" spellcheck="false" rows="5">{}</textarea></label>` :
    mode === "bind" ?
    `<label>队友身份或本局席位 ID<input id="leader" required maxlength="128" value="${esc(seat.leader)}"></label>
     <p>按游戏包约定填写。保存后请连接席位并核对目标可见性。</p>` :
    mode === "disconnect" ? "<p>将释放这个席位的控制并断开连接。其他席位不受影响。</p>" :
    "<p>解除锁定后，可以再次向该席位发送动作。</p>";
  openDrawer(mode, `${seat.id} / ${actions[mode]}`, `<form id="confirm">${body}
    <p role="alert" id="validation"></p>
    <button class="primary">${mode === "custom" ? "发送动作" : actions[mode]}</button></form>`, seat);
  if (mode === "custom") {
    $("#action").onchange = () => {
      const spec = seat.action_specs?.[$("#action").value] || {};
      const fields = Object.entries(spec.parameters?.properties || {});
      const simple = fields.length === 1 && fields[0][1]?.type === "integer";
      const empty = spec.parameters?.additionalProperties === false && !fields.length;
      $("#raw").hidden = simple || empty;
      $("#schema").innerHTML = `<p>${esc(spec.description)}</p>${spec.parameters ?
        `<details><summary>查看参数要求</summary>${code(spec.parameters)}</details>` : ""}`;
      if (simple) {
        const [[name, field]] = fields;
        const caption = name === "count" ? "数量" : name;
        const required = spec.parameters.required?.includes(name);
        $("#schema").insertAdjacentHTML("beforeend", `<label>${esc(caption)}
          <input type="number" step="1" id="number" data-key="${esc(name)}"
            min="${esc(field.minimum)}" max="${esc(field.maximum)}"
            value="${esc(field.default)}" ${required ? "required" : ""}></label>`);
      }
      const example = Object.create(null);
      for (const [key, field] of fields) {
        if (field?.default !== undefined) example[key] = field.default;
      }
      $("#args").value = JSON.stringify(example);
      $("#validation").textContent = "";
    };
    $("#action").onchange();
  }
  $("#confirm").onsubmit = event => {
    event.preventDefault();
    const current = seatNow();
    let action = mode, args = {};
    if (mode === "bind") {
      args.leader = $("#leader").value.trim();
      if (!args.leader) return $("#validation").textContent = "请填写队友身份。";
    } else if (mode === "custom") {
      action = $("#action").value;
      try {
        const number = $("#number");
        args = number && number.value ? {[number.dataset.key]:number.valueAsNumber} : JSON.parse($("#args").value);
        if (!args || Array.isArray(args) || typeof args !== "object") throw Error();
      } catch {
        return $("#validation").textContent = "请使用 JSON 对象，无参数时填 {}。";
      }
      if (!extraActions(current).includes(action)) return $("#validation").textContent = "该动作已不可用。";
    }
    send(current, action, args);
  };
}

function group(e) {
  if (/decision|proposal|abstain|agent/.test(e.type)) return "decision";
  if (/command|ack|result|interrupt|released|control/.test(e.type)) return "task";
  return "info";
}
const problem = e => isError(e.status) || isError(e.type) || isError(e.reason);
const option = id => `<option value="${esc(id)}">${esc(id)}</option>`;
const dataLog = () => frozen || state.events;
function clearFilters() {
  logPage = 0;
  $("#search").value = $("#filter-kind").value = $("#filter-seat").value = "";
}
function renderLog() {
  const preview = route() === "room";
  $(".filters").hidden = $("#freeze").hidden = preview;
  $("#more").hidden = !preview;
  $("#timeline-title").textContent = preview ? "最近事件" : "事件时间线";
  const list = preview ? state.events : dataLog();
  const selectedSeat = $("#filter-seat").value;
  const kind = $("#filter-kind").value;
  const query = $("#search").value.trim();
  const search = query.toLowerCase();
  const key = JSON.stringify([preview, selectedSeat, kind, query, logPage, readOnly()]);
  if (logCache?.list === list && logCache.key === key) return;
  logCache = {list, key};
  const rows = preview ? list.slice(-6) : list.filter(e =>
    (!selectedSeat || e.seat === selectedSeat) &&
    (!kind || (kind === "problem" ? problem(e) : group(e) === kind)) &&
    (query.startsWith("command_id=") ? e.detail?.command_id === query.slice(11) :
      !search || [JSON.stringify(e), valueOf(kinds,e.type), valueOf(states,e.status), actionText(e.action)]
      .join(" ").toLowerCase().includes(search)));
  $("#freeze").hidden = preview || (readOnly() && !frozen);
  put("#freeze", frozen ? "返回最近事件" : "暂停更新");
  if (!rows.length) put("#log", `<div class="empty">${list.length ?
    "没有符合筛选条件的事件。" : "还没有事件。指令和执行结果将在这里显示。"} </div>`);
  else put("#log", rows.slice().reverse().slice(preview ? 0 : logPage * 150, (logPage + 1) * 150).map(e => {
    const kind = problem(e) ? "problem" : group(e);
    const detail = e.reason ? reason(e.reason) : e.detail?.command_id || "";
    const info = [actionText(e.action), detail].filter(Boolean).join(" / ");
    return `<button class="event" data-seq="${esc(e.seq)}">
      <time>${esc(e.at)}</time>
      <span class="category ${kind}">${icon(kind)}${esc(valueOf(kinds,e.type))}</span>
      <b>${esc(e.seat || "Host")}</b>
      <span class="description" title="${esc(info)}">${esc(info || valueOf(sources,e.source))}</span>
      <span class="result ${tone(e.status)}">${esc(valueOf(states,e.status))}</span>
      ${icon("next")}</button>`;
  }).join(""));
  const pages = Math.ceil(rows.length / 150);
  put("#log-info", preview ? "" : `<span>${frozen ? "日志快照" : readOnly() ? "只读记录" : "实时更新"}　${
    rows.length} / ${list.length} 条</span>
    ${pages > 1 ? `<div class="row"><button data-paging="-1" ${!logPage ? "disabled" : ""}>上一页</button>
      ${logPage + 1} / ${pages}<button data-paging="1" ${logPage + 1 >= pages ? "disabled" : ""}>下一页</button></div>` : ""}
    <button class="link" id="load-log">读取完整脱敏日志</button>`);
}
function inspectEvent(e) {
  if (!e) return;
  const command = e.detail?.command_id;
  openDrawer("event", `#${e.seq} / ${valueOf(kinds,e.type)}`, `
    <dl>${label("席位",e.seat || "Host")}${label("记录时间",e.at)}
    ${label("动作", e.action)}${label("来源", valueOf(sources,e.source))}
    ${label("状态", valueOf(states,e.status))}${label("决策耗时", ms(e.detail?.latency_ms))}</dl>
    ${e.reason ? `<p class="warning">${esc(reason(e.reason))}</p>` : ""}
    ${command ? `<button id="related" data-command="${esc(command)}" data-owner="${esc(e.seat)}">筛选关联任务</button>` : ""}
    <h3>事件记录</h3>${code(e)}`);
}

async function exportEvents(inspectLog) {
  const match = state.match_id;
  try {
    const res = await fetch("/api/export", {cache:"no-store"});
    if (!res.ok) throw Error("无法获取脱敏记录，请检查 Host。");
    if (inspectLog) {
      const limit = 16 * 1024 * 1024;
      const reader = res.body.getReader(), decoder = new TextDecoder();
      let bytes = 0, text = "";
      while (true) {
        const chunk = await reader.read();
        if (chunk.done) break;
        if ((bytes += chunk.value.length) > limit) {
          await reader.cancel();
          throw Error("日志超过 16 MiB，请导出到本地查看。");
        }
        text += decoder.decode(chunk.value, {stream:true});
      }
      const records = (text + decoder.decode()).split("\n").filter(s => s.trim()).map(s => JSON.parse(s));
      if (state.match_id !== match) return;
      frozen = records;
      logPage = 0;
      render();
      toast(`已载入 ${records.length} 条记录，暂停实时更新。`);
    } else {
      const url = URL.createObjectURL(await res.blob());
      const link = document.createElement("a");
      link.href = url;
      link.download = "OpenPlayer-" + String(match).replace(/[^\w.-]/g,"_") + ".jsonl";
      link.click();
      setTimeout(() => URL.revokeObjectURL(url), 30000);
    }
  } catch (error) { toast(error.message || "获取记录失败。", true); }
}

function renderReview() {
  const rows = dataLog();
  const count = state.seats.length;
  const key = JSON.stringify([state.recording, state.seats.map(s => [s.id,s.score,s.metrics])]);
  if (reviewCache?.list === rows && reviewCache.key === key) return;
  reviewCache = {list:rows, key};
  put("#review", `<div class="section-title"><h2>对局复盘</h2>
    <span>${state.recording ? "正在记录" : "未在录制"}</span></div>
    <div class="summary"><p>${count} 个席位　${state.duration_ms == null ? "" :
      `对局时长 ${(state.duration_ms / 1000).toFixed(1)} 秒`}</p>
    <div class="scroll"><table><thead><tr>
    <th>席位</th><th>得分</th><th>决策</th><th>拒绝</th><th>超时</th>
    <th>最近决策</th><th>决策 p95</th><th>动作成功 / 已判定</th></tr></thead><tbody>
    ${state.seats.map(s => {
      const metrics = s.metrics || {};
      const outcomes = rows.filter(e => e.seat === s.id && e.type === "result" &&
        ["SUCCEEDED","FAILED"].includes(e.status));
      const wins = outcomes.filter(e => e.status === "SUCCEEDED").length;
      return `<tr><td><button class="link" data-scope="${esc(s.id)}">${esc(s.id)}</button></td>
        <td>${show(scoreText(s.score))}</td><td>${show(metrics.decisions)}</td><td>${show(metrics.rejected)}</td>
        <td>${show(metrics.timeouts)}</td><td>${show(metrics.decisions ? ms(metrics.latency_ms) : null)}</td>
        <td>${show(ms(metrics.p95_ms))}</td>
        <td>${outcomes.length ? `${wins} / ${outcomes.length}（${Math.round(wins / outcomes.length * 100)}%）` : "—"}</td></tr>`;
    }).join("")}</tbody></table></div>
    <p>动作成功率按${frozen ? "已载入的" : "最近的"} ${rows.length} 条事件统计，只计入执行结果为成功或失败的动作。缺失值显示为“—”。</p>
    <button class="link" id="load-review">读取完整脱敏日志</button>
    <h3>席位指标</h3>${state.seats.filter(s => !isExternal(s)).map(s =>
      `<details><summary>${esc(s.id)}</summary>${code(s.metrics || {})}</details>`).join("")}
    ${state.counts ? `<details><summary>全局事件计数</summary>${code(state.counts)}</details>` : ""}
    </div>`);
}


function filterTo(seat, command = "") {
  clearFilters();
  $("#filter-seat").value = seat || "";
  $("#search").value = command ? "command_id=" + command : "";
  $("#filter-kind").value = command ? "" : "decision";
  if (!command && route() === "room") frozen = null;
  closeDrawer();
  location.hash = "#events";
  render();
}
document.addEventListener("click", event => {
  const el = event.target.closest("button");
  if (!el) return;
  const data = el.dataset;
  if (data.seat) {
    selected = data.seat;
    closeDrawer();
    render();
  } else if (data.paging) {
    logPage += Number(data.paging);
    renderLog();
    window.scrollTo(0,0);
  } else if (data.scope) filterTo(data.scope);
  else if (data.command) filterTo(data.owner, data.command);
  else if (data.seq) {
    const list = route() === "room" ? state.events : dataLog();
    inspectEvent(list.find(e => String(e.seq) === data.seq));
  } else if (data.do) {
    const seat = seatNow();
    if (data.do === "view") inspect(seat);
    else if (["custom","bind","disconnect","unlock"].includes(data.do)) ask(seat, data.do);
    else send(seat, data.do);
  } else if (["load-log","load-review"].includes(el.id)) exportEvents(true);
});
$("#close").onclick = closeDrawer;
document.addEventListener("keydown", e => { if (e.key === "Escape") closeDrawer(); });
$("#clear").onclick = () => { clearFilters(); renderLog(); };
$(".filters").oninput = () => { logPage = 0; renderLog(); };
$("#freeze").onclick = () => { logPage = 0; frozen = frozen ? null : state.events; logCache = null; renderLog(); };
$("#export").onclick = () => exportEvents(false);
window.addEventListener("hashchange", () => {
  closeDrawer();
  window.scrollTo(0,0);
  render();
});

let stream, lastSeen = 0, retryAt = 0, polling = false;
function connection(mode) {
  const changed = online !== !!mode;
  online = !!mode;
  $("#transport").className = `dot ${online ? "good" : "bad"}`;
  put("#transport", mode === "sse" ? "本地已连接" : online ? "本地轮询" : "Host 离线");
  $("#offline").hidden = online;
  if (changed && !online) render();
}
function receive(snapshot, mode) {
  lastSeen = Date.now();
  connection(mode);
  update(snapshot);
}
async function poll() {
  if (polling) return;
  polling = true;
  const started = lastSeen;
  try {
    const res = await fetch("/api/state", {cache:"no-store",signal:AbortSignal.timeout(4000)});
    if (!res.ok) throw Error();
    const snapshot = await res.json();
    if (started === lastSeen) receive(snapshot, "poll");
  } catch {
    if (started === lastSeen) connection(null);
  } finally { polling = false; }
}
function fallback() {
  stream?.close();
  stream = null;
  retryAt = Date.now() + 15000;
  poll();
}
function subscribe() {
  if (!window.EventSource || stream) return;
  stream = new EventSource("/api/stream");
  stream.onmessage = e => {
    try { receive(JSON.parse(e.data), "sse"); }
    catch { fallback(); }
  };
  stream.onerror = fallback;
}
poll();
subscribe();
setInterval(() => {
  if (Date.now() - lastSeen > 5000 && lastSeen) {
    connection(null);
    if (stream) fallback();
  }
  if (!stream && Date.now() > retryAt && !polling) subscribe();
  if (!stream || !lastSeen) poll();
}, 1000);


function renderBoard() {
  const seat = seatNow();
  const visible = route() === "room" && seat && OpenPlayerProfiles.has(seat) &&
    !["DISCONNECTED","CONNECTING","BLOCKED"].includes(seat.status);
  $("#app").classList.toggle("mapped", !!visible);
  $("#map").hidden = !visible;
  if (!visible) {
    OpenPlayerProfiles.reset();
    return;
  }
  const result = OpenPlayerProfiles.paint($("#board"),seat,state.match_id,state.ms);
  if (!result) {
    $("#app").classList.remove("mapped");
    $("#map").hidden = true;
    return;
  }
  put("#map-title", esc(result.title));
  put("#map-stats", esc(result.stats));
  put("#legend", result.legend.map(([key,caption]) => `<span class="dot ${esc(key)}">${esc(caption)}</span>`).join(""));
  put("#caption", esc(result.caption));
}
window.addEventListener("resize", () => { if (state) renderBoard(); });

let scrubbing = false, playbackBusy = false;
function clock(ms) {
  return `${String(Math.floor(ms/60000)).padStart(2,"0")}:${String(Math.floor(ms/1000)%60).padStart(2,"0")}.${Math.floor(ms/100)%10}`;
}
function renderPlayback() {
  $("#playback").hidden = !(state.replay && Number.isFinite(state.duration_ms) && Number.isFinite(state.ms));
  if ($("#playback").hidden) return;
  const duration = Math.max(0,state.duration_ms);
  const seek = $("#seek");
  seek.max = String(duration);
  if (!scrubbing && !playbackBusy) seek.value = String(state.ms);
  const time = clock(seek.valueAsNumber);
  seek.setAttribute("aria-valuetext",time);
  put("#elapsed",time);
  put("#duration",clock(duration));
  put("#play", state.playing ? icon("hold")+"暂停" : icon("resume")+(state.ms >= duration ? "重播" : "播放"));
  $("#play").disabled = $("#rewind").disabled = !online || !duration || playbackBusy;
  seek.disabled = !online || !duration;
}
async function playback(body) {
  if (!online || !state?.replay || playbackBusy) return;
  playbackBusy = true;
  renderPlayback();
  try {
    const response = await fetch("/api/playback",{
      method:"POST",headers:localHeaders,
      body:JSON.stringify(body),signal:AbortSignal.timeout(5000),
    });
    const result = await response.json();
    if (!response.ok || !result.ok) throw Error(result.error || "回放操作未受理");
    // The subsequent snapshot is authoritative, even when SSE falls back to polling.
    const snapshot = await fetch("/api/state",{cache:"no-store",signal:AbortSignal.timeout(4000)});
    if (snapshot.ok) update(await snapshot.json());
  } catch (error) { toast(error.message || "回放操作失败",true); }
  finally { playbackBusy = false; renderPlayback(); }
}
$("#play").onclick = () => playback(state.playing ? {playing:false} :
  state.ms >= state.duration_ms ? {ms:0,playing:true} : {playing:true});
$("#rewind").onclick = () => playback({ms:0,playing:false});
$("#seek").oninput = () => {
  scrubbing = true;
  renderPlayback();
};
$("#seek").onchange = () => {
  scrubbing = false;
  playback({ms:$("#seek").valueAsNumber});
};
$("#seek").onpointercancel = () => { scrubbing = false; renderPlayback(); };
