// Leesscherm voor de tablet. Alleen lezen: haalt /api/status op en toont de
// laatste beurten heel groot, iedere spreker in een eigen kleur.
//
// - Live woorden: wat iemand nu zegt staat in grijs en wordt bij de pauze de
//   definitieve zin.
// - Volgen: tik op een naam bovenaan om alleen die sprekers groot te tonen. De
//   rest wordt klein. Niemand gekozen = iedereen groot.
// - Meedoen: begint iemand te praten die een tijd stil was, dan verschijnt zijn
//   naam groot bovenaan (en trilt de tablet als dat kan).
const MAX_TURNS = 8;
const SIZES = [32, 38, 44, 52, 60, 70, 82, 96];
const QUIET_BEFORE_CUE_MS = 20000;
const CUE_VISIBLE_MS = 5000;

const el = {
  speakers: document.querySelector('#speakers'),
  conversation: document.querySelector('#conversation'),
  empty: document.querySelector('#empty'),
  offline: document.querySelector('#offline'),
  cue: document.querySelector('#cue'),
  smaller: document.querySelector('#smaller'),
  bigger: document.querySelector('#bigger'),
  theme: document.querySelector('#theme'),
  full: document.querySelector('#full'),
};

let sizeIndex = Number(localStorage.getItem('tablet.size') ?? 3);
if (!(sizeIndex >= 0 && sizeIndex < SIZES.length)) sizeIndex = 3;
let theme = localStorage.getItem('tablet.theme') || 'light';
let following = new Set(JSON.parse(localStorage.getItem('tablet.following') || '[]'));
let lastStatus = null;
let lastConversationKey = '';
let lastSpeakersKey = '';
let failures = 0;
// Per channel: when we last saw words from them, and the newest message id seen.
const lastHeard = new Map();
let newestSeenId = null;
let cueTimer = null;

function applyView() {
  document.documentElement.style.setProperty('--size', `${SIZES[sizeIndex]}px`);
  document.documentElement.dataset.theme = theme;
  el.theme.textContent = theme === 'dark' ? 'Licht' : 'Donker';
  localStorage.setItem('tablet.size', String(sizeIndex));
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

// Opeenvolgende zinnen van dezelfde spreker vormen één beurt. Live woorden
// komen achter de beurt van die spreker, of als nieuwe beurt onderaan.
function groupTurns(messages, partials) {
  const turns = [];
  for (const message of messages) {
    const last = turns[turns.length - 1];
    // display_text keeps the words that were already locked while live.
    const line = { text: message.display_text || message.text, live: false };
    if (last && last.channel === message.channel) {
      last.lines.push(line);
    } else {
      turns.push({ channel: message.channel, speaker: message.speaker, color: message.color, lines: [line] });
    }
  }
  for (const partial of partials) {
    const last = turns[turns.length - 1];
    const line = {
      text: partial.text,
      stable: partial.stable ?? '',
      tail: partial.tail ?? partial.text,
      live: true,
    };
    if (last && last.channel === partial.channel) last.lines.push(line);
    else turns.push({ channel: partial.channel, speaker: partial.speaker, color: partial.color, lines: [line] });
  }
  return turns.slice(-MAX_TURNS);
}

function renderSpeakers(channels) {
  const key = channels.map((c) => `${c.speaker}|${c.color}|${c.active}`).join('#') + `|${[...following]}`;
  if (key === lastSpeakersKey) return;
  lastSpeakersKey = key;
  // Talking is shown by colour only, so the bar never changes width and the
  // conversation below it never jumps.
  el.speakers.classList.toggle('many', channels.length > 4);
  el.speakers.innerHTML = channels.map((c) => {
    const classes = ['speaker-pill'];
    if (c.active) classes.push('talking');
    if (following.size && !following.has(c.number)) classes.push('unfollowed');
    if (following.has(c.number)) classes.push('followed');
    return `<button type="button" class="${classes.join(' ')}" data-channel="${c.number}" style="--c:${escapeText(c.color)}"
      aria-pressed="${following.has(c.number)}">
      <span class="dot"></span>${escapeText(c.speaker)}<span class="visually-hidden">${c.active ? ' praat' : ''}</span>
    </button>`;
  }).join('');
}

function renderConversation(messages, partials, names) {
  const key = messages.map((m) => m.id).join(',') + '|' + partials.map((p) => `${p.channel}:${p.text}`).join('/')
    + '|' + names.join(',') + '|' + [...following];
  if (key === lastConversationKey) return;
  lastConversationKey = key;

  const turns = groupTurns(messages, partials);
  el.empty.classList.toggle('hidden', turns.length > 0);
  el.conversation.querySelectorAll('.turn').forEach((node) => node.remove());
  // "Latest" = the newest turn of someone she follows, so a side remark
  // from someone else doesn't take the big spot.
  let latestIndex = -1;
  turns.forEach((turn, index) => { if (isFollowed(turn.channel)) latestIndex = index; });
  turns.forEach((turn, index) => {
    const article = document.createElement('article');
    const classes = ['turn'];
    if (!isFollowed(turn.channel)) classes.push('aside');
    else if (index === latestIndex) classes.push('latest');
    else if (index >= latestIndex - 1) classes.push('recent');
    article.className = classes.join(' ');
    article.style.setProperty('--c', turn.color);
    const name = names[turn.channel - 1] || turn.speaker;
    const lines = turn.lines.slice(-4).map(renderLine).join('');
    article.innerHTML = `<span class="who">${escapeText(name)}</span>${lines}`;
    el.conversation.appendChild(article);
  });
  scrollToEnd();
}

// Live words: locked words in normal ink (they never change again), only the
// last few unconfirmed words grey. That keeps long sentences readable.
function renderLine(line) {
  if (!line.live) return `<p class="line">${escapeText(line.text)}</p>`;
  const stable = line.stable ? `<span class="stable">${escapeText(line.stable)}</span> ` : '';
  const tail = line.tail ? `<span class="tail">${escapeText(line.tail)}</span>` : '';
  return `<p class="line live">${stable}${tail}<span class="typing">…</span></p>`;
}

// Follow new text, but leave the screen alone when someone scrolled back to read.
let pinnedToEnd = true;
el.conversation.addEventListener('scroll', () => {
  const gap = el.conversation.scrollHeight - el.conversation.scrollTop - el.conversation.clientHeight;
  pinnedToEnd = gap < 80;
});

function scrollToEnd(force = false) {
  if (force || pinnedToEnd) el.conversation.scrollTop = el.conversation.scrollHeight;
}

function hideCue() {
  el.cue.classList.add('hidden');
  scrollToEnd(true);
}

function showCue(channel) {
  const name = channel.speaker;
  el.cue.style.setProperty('--c', channel.color);
  el.cue.dataset.channel = String(channel.number);
  el.cue.innerHTML = `<span class="dot"></span><strong>${escapeText(name)}</strong>&nbsp;doet mee`
    + (following.size && !following.has(channel.number) ? '<small>Tik om te volgen</small>' : '');
  el.cue.classList.remove('hidden');
  el.cue.classList.remove('flash');
  void el.cue.offsetWidth; // restart the flash animation
  el.cue.classList.add('flash');
  if (navigator.vibrate) navigator.vibrate([180, 90, 180]);
  clearTimeout(cueTimer);
  cueTimer = setTimeout(hideCue, CUE_VISIBLE_MS);
  scrollToEnd();
}

// Words from a channel = a new final message or live words. A cue is shown
// when that channel was quiet for a while; at page load nobody gets a cue.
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
      if (channel) showCue(channel);
    }
    lastHeard.set(number, now);
  }
}

function render() {
  if (!lastStatus) return;
  const channels = lastStatus.channels || [];
  renderSpeakers(channels);
  renderConversation(lastStatus.messages || [], lastStatus.partials || [], channels.map((c) => c.speaker));
}

// After the app restarts with new screen code, reload this page once by itself,
// so a tablet that stayed open never keeps running old code.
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
    el.offline.classList.add('hidden');
    detectJoinIns(lastStatus);
    render();
  } catch (error) {
    failures += 1;
    // Eén gemiste poll is normaal op wifi; pas na ~2 s melden.
    if (failures >= 8) el.offline.classList.remove('hidden');
  }
}

function toggleFollow(channel) {
  if (following.has(channel)) following.delete(channel);
  else following.add(channel);
  applyView();
  render();
}

async function keepScreenOn() {
  try {
    if ('wakeLock' in navigator && document.visibilityState === 'visible') {
      await navigator.wakeLock.request('screen');
    }
  } catch (error) {
    // Werkt alleen op https; zet anders 'scherm uit' op de tablet op nooit.
  }
}

el.speakers.addEventListener('click', (event) => {
  const pill = event.target.closest('.speaker-pill');
  if (pill) toggleFollow(Number(pill.dataset.channel));
});
el.cue.addEventListener('click', () => {
  const channel = Number(el.cue.dataset.channel);
  if (following.size && !following.has(channel)) toggleFollow(channel);
  hideCue();
});
el.smaller.addEventListener('click', () => { sizeIndex = Math.max(0, sizeIndex - 1); applyView(); lastConversationKey = ''; render(); });
el.bigger.addEventListener('click', () => { sizeIndex = Math.min(SIZES.length - 1, sizeIndex + 1); applyView(); lastConversationKey = ''; render(); });
el.theme.addEventListener('click', () => { theme = theme === 'dark' ? 'light' : 'dark'; applyView(); });
el.full.addEventListener('click', () => {
  if (document.fullscreenElement) document.exitFullscreen();
  else document.documentElement.requestFullscreen?.().catch(() => {});
  keepScreenOn();
});
document.addEventListener('visibilitychange', keepScreenOn);

applyView();
keepScreenOn();
refresh();
setInterval(refresh, 250);
