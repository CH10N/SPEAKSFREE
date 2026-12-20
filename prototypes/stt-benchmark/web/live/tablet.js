// Leesscherm voor de tablet, "Oma-modus". Alleen lezen: haalt /api/status op
// en toont alleen de laatste paar zinnen, heel groot, met per spreker een grote
// naam in de eigen kleur en een dikke kleurbalk.
//
// - Alleen A-/A+ rechtsonder in beeld. Overige instellingen (letters, licht/donker, wie volgen,
//   volledig scherm): houd de rechterbovenhoek 2 tellen ingedrukt.
// - Live woorden: vaste woorden staan meteen zwart, alleen de laatste paar
//   onzekere woorden zijn grijs.
// - Meedoen: begint iemand te praten die een tijd stil was, dan staat zijn naam
//   rustig bovenaan.
// - Nieuwe tekst komt met een zachte fade-in; verder beweegt er niets.
const MAX_LINES = 4;
const SIZES = [28, 34, 40, 48, 56, 64, 72, 82, 94, 108];
const DEFAULT_SIZE = 5;
const QUIET_BEFORE_CUE_MS = 20000;
const CUE_VISIBLE_MS = 6000;
const HOLD_MS = 2000;
const PANEL_IDLE_MS = 60000;

const el = {
  conversation: document.querySelector('#conversation'),
  empty: document.querySelector('#empty'),
  offline: document.querySelector('#offline'),
  cue: document.querySelector('#cue'),
  corner: document.querySelector('#corner'),
  panel: document.querySelector('#panel'),
  speakers: document.querySelector('#speakers'),
  smaller: document.querySelector('#smaller'),
  sizeDown: document.querySelector('#sizeDown'),
  sizeUp: document.querySelector('#sizeUp'),
  bigger: document.querySelector('#bigger'),
  sizeLabel: document.querySelector('#sizeLabel'),
  theme: document.querySelector('#theme'),
  full: document.querySelector('#full'),
  kerst: document.querySelector('#kerst'),
  close: document.querySelector('#close'),
  screenHint: document.querySelector('#screenHint'),
};

// Older versions stored a smaller size scale; start Oma-modus at its own default.
// Two smaller steps were added in front: an older stored size moves up by two.
const oldSize = localStorage.getItem('oma.size');
let sizeIndex = Number(localStorage.getItem('oma.size2') ?? (oldSize !== null ? Number(oldSize) + 2 : DEFAULT_SIZE));
if (!(sizeIndex >= 0 && sizeIndex < SIZES.length)) sizeIndex = DEFAULT_SIZE;
let theme = localStorage.getItem('tablet.theme') || 'light';
// Kerst look: off unless chosen in the settings or started with ?kerst=1.
const kerstParam = new URLSearchParams(window.location.search).get('kerst');
if (kerstParam !== null) localStorage.setItem('tablet.kerst', kerstParam === '0' ? 'off' : 'on');
let kerst = localStorage.getItem('tablet.kerst') === 'on';
let following = new Set(JSON.parse(localStorage.getItem('tablet.following') || '[]'));
let lastStatus = null;
let lastConversationKey = '';
let lastSpeakersKey = '';
let failures = 0;
const lastHeard = new Map();
let newestSeenId = null;
let cueTimer = null;

function applyView() {
  document.documentElement.style.setProperty('--size', `${SIZES[sizeIndex]}px`);
  document.documentElement.dataset.theme = theme;
  document.documentElement.dataset.kerst = kerst ? 'on' : 'off';
  el.kerst.textContent = kerst ? 'Kerst: aan' : 'Kerst: uit';
  localStorage.setItem('tablet.kerst', kerst ? 'on' : 'off');
  el.theme.textContent = theme === 'dark' ? 'Licht' : 'Donker';
  el.sizeLabel.textContent = `Letters ${sizeIndex + 1} / ${SIZES.length}`;
  localStorage.setItem('oma.size2', String(sizeIndex));
  localStorage.setItem('tablet.theme', theme);
  localStorage.setItem('tablet.following', JSON.stringify([...following]));
}

function escapeText(value) {
  const node = document.createElement('span');
  node.textContent = value;
  return node.innerHTML;
}

function isFollowed(channel) {
  return following.size === 0 || following.has(channel);
}

// Consecutive sentences of one speaker form one turn. Each turn gets a key
// that stays the same while it grows, so only new turns fade in.
function groupTurns(messages, partials, short = false) {
  const turns = [];
  for (const message of messages) {
    const last = turns[turns.length - 1];
    // Samenvattingsmodus: the shorter version; a sentence that was only a nod is left out.
    const text = short && typeof message.short_text === 'string' ? message.short_text : (message.display_text || message.text);
    if (!text) continue;
    const line = { text, live: false };
    // Table-mic lines can carry different names (recognised voices): group by name too.
    if (last && last.channel === message.channel && last.speaker === message.speaker) last.lines.push(line);
    else turns.push({ key: `${message.channel}:${message.id}`, channel: message.channel, speaker: message.speaker, color: message.color, lines: [line] });
  }
  for (const partial of partials) {
    const last = turns[turns.length - 1];
    let line = { text: partial.text, stable: partial.stable ?? '', tail: partial.tail ?? partial.text, live: true };
    if (short && typeof partial.short_stable === 'string') {
      line = { ...line, stable: partial.short_stable, tail: partial.short_tail ?? '' };
      if (!line.stable && !line.tail) continue;
    }
    if (last && last.channel === partial.channel) last.lines.push(line);
    else turns.push({ key: `${partial.channel}:live`, channel: partial.channel, speaker: partial.speaker, color: partial.color, lines: [line] });
  }
  return turns;
}

// Keep only the newest few sentences, counted from the bottom.
function lastLines(turns, maxLines) {
  const kept = [];
  let room = maxLines;
  for (let index = turns.length - 1; index >= 0 && room > 0; index -= 1) {
    const turn = turns[index];
    const lines = turn.lines.slice(-room);
    room -= lines.length;
    kept.unshift({ ...turn, lines });
  }
  return kept;
}

function renderLine(line) {
  if (!line.live) return `<p class="line">${escapeText(line.text)}</p>`;
  const stable = line.stable ? `<span class="stable">${escapeText(line.stable)}</span> ` : '';
  const tail = line.tail ? `<span class="tail">${escapeText(line.tail)}</span>` : '';
  return `<p class="line live">${stable}${tail}</p>`;
}

function renderConversation(messages, partials, names, short = false) {
  const key = messages.map((m) => m.id).join(',') + '|' + partials.map((p) => `${p.channel}:${p.text}`).join('/')
    + '|' + names.join(',') + '|' + [...following] + '|' + sizeIndex + '|' + short;
  if (key === lastConversationKey) return;
  lastConversationKey = key;

  const turns = lastLines(groupTurns(messages, partials, short), MAX_LINES);
  el.empty.classList.toggle('hidden', turns.length > 0);

  const existing = new Map();
  el.conversation.querySelectorAll('.turn').forEach((node) => existing.set(node.dataset.key, node));
  let latestIndex = -1;
  turns.forEach((turn, index) => { if (isFollowed(turn.channel)) latestIndex = index; });

  const nodes = turns.map((turn, index) => {
    let node = existing.get(turn.key);
    // Live words that just became a final sentence keep their place: no new fade.
    if (!node) node = existing.get(`${turn.channel}:live`);
    if (node) existing.delete(node.dataset.key);
    else {
      node = document.createElement('article');
      node.classList.add('fade-in');
      node.addEventListener('animationend', () => node.classList.remove('fade-in'), { once: true });
    }
    node.dataset.key = turn.key;
    const classes = ['turn'];
    if (node.classList.contains('fade-in')) classes.push('fade-in');
    if (!isFollowed(turn.channel)) classes.push('aside');
    else if (index === latestIndex) classes.push('latest');
    else if (index === latestIndex - 1) classes.push('recent');
    node.className = classes.join(' ');
    node.style.setProperty('--c', turn.color);
    const name = names[turn.channel - 1] || turn.speaker;
    const html = `<span class="who">${escapeText(name)}</span>${turn.lines.map(renderLine).join('')}`;
    if (node.innerHTML !== html) node.innerHTML = html;
    return node;
  });
  existing.forEach((node) => node.remove());
  // Only move nodes that are out of place: moving a node restarts its fade-in.
  nodes.forEach((node, index) => {
    const current = el.conversation.querySelectorAll('.turn')[index];
    if (current !== node) el.conversation.insertBefore(node, current || null);
  });
  hideCutOffTurns(nodes);
}

// Long sentences: rather than showing half a turn at the top edge, leave out
// whole older turns until the rest fits. The newest turn always stays.
function hideCutOffTurns(nodes) {
  nodes.forEach((node) => { node.hidden = false; });
  const top = el.conversation.getBoundingClientRect().top;
  for (let index = 0; index < nodes.length - 1; index += 1) {
    if (nodes[index].getBoundingClientRect().top >= top) break;
    nodes[index].hidden = true;
  }
}

function renderSpeakers(channels) {
  const key = channels.map((c) => `${c.speaker}|${c.color}`).join('#') + `|${[...following]}`;
  if (key === lastSpeakersKey) return;
  lastSpeakersKey = key;
  el.speakers.innerHTML = channels.map((c) => {
    const classes = ['speaker-pill'];
    if (following.size && !following.has(c.number)) classes.push('unfollowed');
    if (following.has(c.number)) classes.push('followed');
    return `<button type="button" class="${classes.join(' ')}" data-channel="${c.number}" style="--c:${escapeText(c.color)}"
      aria-pressed="${following.has(c.number)}"><span class="dot"></span>${escapeText(c.speaker)}</button>`;
  }).join('');
}

function hideCue() {
  el.cue.classList.add('hidden');
}

function showCue(channel) {
  el.cue.style.setProperty('--c', channel.color);
  el.cue.innerHTML = `<strong>${escapeText(channel.speaker)}</strong> praat nu ook mee`;
  el.cue.classList.remove('hidden');
  clearTimeout(cueTimer);
  cueTimer = setTimeout(hideCue, CUE_VISIBLE_MS);
}

// A cue when someone who was quiet for a while starts talking; none at load.
function detectJoinIns(status) {
  const now = Date.now();
  const channels = status.channels || [];
  const heardNow = new Set((status.partials || []).map((p) => p.channel));
  const messages = status.messages || [];
  if (newestSeenId === null) {
    channels.forEach((c) => lastHeard.set(c.number, now));
  } else {
    messages.filter((m) => m.id > newestSeenId).forEach((m) => heardNow.add(m.channel));
  }
  newestSeenId = messages.length ? messages[messages.length - 1].id : (newestSeenId ?? 0);
  for (const number of heardNow) {
    const before = lastHeard.get(number);
    if (before === undefined || now - before > QUIET_BEFORE_CUE_MS) {
      const channel = channels.find((c) => c.number === number);
      if (channel && isFollowed(number)) showCue(channel);
    }
    lastHeard.set(number, now);
  }
}

function render() {
  if (!lastStatus) return;
  const channels = lastStatus.channels || [];
  renderSpeakers(channels);
  const short = Boolean(lastStatus.settings && lastStatus.settings.summary_mode);
  renderConversation(lastStatus.messages || [], lastStatus.partials || [], channels.map((c) => c.speaker), short);
}

// After the app restarts with new screen code, reload this page once by itself.
let seenAppStart = null;
function reloadIfAppRestarted(status) {
  if (!status || !status.app_started) return;
  if (seenAppStart === null) seenAppStart = status.app_started;
  else if (status.app_started !== seenAppStart) window.location.reload();
}

async function refresh() {
  try {
    const response = await fetch('/api/status', { cache: 'no-store' });
    if (!response.ok) throw new Error(String(response.status));
    lastStatus = await response.json();
    reloadIfAppRestarted(lastStatus);
    failures = 0;
    showHealth(lastStatus.health);
    detectJoinIns(lastStatus);
    render();
  } catch (error) {
    failures += 1;
    // One missed poll is normal on wifi; only say something after ~2 s.
    if (failures >= 8) showWaiting('Even geduld… de laptop is even niet bereikbaar.');
  }
}

// Calm notice while something comes back by itself; the text stays readable.
function showWaiting(text) {
  el.offline.textContent = text;
  el.offline.classList.remove('hidden');
}

function showHealth(health) {
  if (health === 'audio') showWaiting('Even geduld… de microfoons komen terug.');
  else if (health === 'model') showWaiting('Even geduld… de ondertiteling start opnieuw.');
  else el.offline.classList.add('hidden');
}

// Screen stays on: Wake Lock where the browser allows it, else a tip in the panel.
let wakeLock = null;
async function keepScreenOn() {
  if (!('wakeLock' in navigator) || !window.isSecureContext) {
    el.screenHint.classList.remove('hidden');
    return;
  }
  try {
    if (document.visibilityState === 'visible' && !wakeLock) {
      wakeLock = await navigator.wakeLock.request('screen');
      wakeLock.addEventListener('release', () => { wakeLock = null; });
    }
  } catch (error) {
    el.screenHint.classList.remove('hidden');
  }
}

// --- Hidden settings: hold the top-right corner for 2 seconds. ---
let holdTimer = null;
let panelTimer = null;

function openPanel() {
  el.panel.classList.remove('hidden');
  touchPanel();
}

function closePanel() {
  el.panel.classList.add('hidden');
  clearTimeout(panelTimer);
}

function touchPanel() {
  clearTimeout(panelTimer);
  panelTimer = setTimeout(closePanel, PANEL_IDLE_MS);
}

function cancelHold() {
  clearTimeout(holdTimer);
  el.corner.classList.remove('holding');
}

el.corner.addEventListener('pointerdown', (event) => {
  event.preventDefault();
  el.corner.classList.add('holding');
  holdTimer = setTimeout(() => { cancelHold(); openPanel(); }, HOLD_MS);
});
['pointerup', 'pointerleave', 'pointercancel'].forEach((name) => el.corner.addEventListener(name, cancelHold));
el.corner.addEventListener('contextmenu', (event) => event.preventDefault());

el.panel.addEventListener('pointerdown', touchPanel);
el.panel.addEventListener('click', (event) => { if (event.target === el.panel) closePanel(); });
el.close.addEventListener('click', closePanel);
document.addEventListener('keydown', (event) => {
  if (event.key === 'Escape') closePanel();
  if (event.key === 'i' || event.key === 'I') openPanel();
});

function changeSize(step) {
  sizeIndex = Math.min(SIZES.length - 1, Math.max(0, sizeIndex + step));
  applyView();
  lastConversationKey = '';
  render();
}

el.smaller.addEventListener('click', () => changeSize(-1));
el.bigger.addEventListener('click', () => changeSize(1));
el.sizeDown.addEventListener('click', () => changeSize(-1));
el.sizeUp.addEventListener('click', () => changeSize(1));
el.kerst.addEventListener('click', () => { kerst = !kerst; applyView(); });
el.theme.addEventListener('click', () => { theme = theme === 'dark' ? 'light' : 'dark'; applyView(); });
el.full.addEventListener('click', () => {
  if (document.fullscreenElement) document.exitFullscreen();
  else document.documentElement.requestFullscreen?.().catch(() => {});
  keepScreenOn();
});
el.speakers.addEventListener('click', (event) => {
  const pill = event.target.closest('.speaker-pill');
  if (!pill) return;
  const channel = Number(pill.dataset.channel);
  if (following.has(channel)) following.delete(channel);
  else following.add(channel);
  applyView();
  render();
});

// The first tap on the reading screen (by whoever sets it up) goes full screen
// and asks to keep the screen on; browsers only allow that after a tap.
el.conversation.addEventListener('pointerup', () => {
  if (!document.fullscreenElement) document.documentElement.requestFullscreen?.().catch(() => {});
  keepScreenOn();
}, { once: true });
document.addEventListener('visibilitychange', keepScreenOn);

applyView();
keepScreenOn();
refresh();
setInterval(refresh, 250);
