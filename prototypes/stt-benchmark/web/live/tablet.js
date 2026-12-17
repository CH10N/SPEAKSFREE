// Leesscherm voor de tablet. Alleen lezen: haalt /api/status op en toont de
// laatste beurten heel groot, iedere spreker in een eigen kleur.
const MAX_TURNS = 8;
const SIZES = [32, 38, 44, 52, 60, 70, 82, 96];

const el = {
  speakers: document.querySelector('#speakers'),
  conversation: document.querySelector('#conversation'),
  empty: document.querySelector('#empty'),
  offline: document.querySelector('#offline'),
  smaller: document.querySelector('#smaller'),
  bigger: document.querySelector('#bigger'),
  theme: document.querySelector('#theme'),
  full: document.querySelector('#full'),
};

let sizeIndex = Number(localStorage.getItem('tablet.size') ?? 3);
if (!(sizeIndex >= 0 && sizeIndex < SIZES.length)) sizeIndex = 3;
let theme = localStorage.getItem('tablet.theme') || 'light';
let lastConversationKey = '';
let lastSpeakersKey = '';
let failures = 0;

function applyView() {
  document.documentElement.style.setProperty('--size', `${SIZES[sizeIndex]}px`);
  document.documentElement.dataset.theme = theme;
  el.theme.textContent = theme === 'dark' ? 'Licht' : 'Donker';
  localStorage.setItem('tablet.size', String(sizeIndex));
  localStorage.setItem('tablet.theme', theme);
}

function escapeText(value) {
  const node = document.createElement('span');
  node.textContent = value;
  return node.innerHTML;
}

// Opeenvolgende zinnen van dezelfde spreker vormen één beurt.
function groupTurns(messages) {
  const turns = [];
  for (const message of messages) {
    const last = turns[turns.length - 1];
    if (last && last.channel === message.channel) {
      last.lines.push(message.text);
    } else {
      turns.push({ channel: message.channel, speaker: message.speaker, color: message.color, lines: [message.text] });
    }
  }
  return turns.slice(-MAX_TURNS);
}

function renderSpeakers(channels) {
  const key = channels.map((c) => `${c.speaker}|${c.color}|${c.active}`).join('#');
  if (key === lastSpeakersKey) return;
  lastSpeakersKey = key;
  el.speakers.innerHTML = channels.map((c) => `
    <span class="speaker-pill${c.active ? ' talking' : ''}" style="--c:${escapeText(c.color)}">
      <span class="dot"></span>${escapeText(c.speaker)}${c.active ? ' praat…' : ''}
    </span>`).join('');
}

function renderConversation(messages, names) {
  // Names come from the live channel list so a rename shows immediately.
  const key = messages.map((m) => m.id).join(',') + '|' + names.join(',');
  if (key === lastConversationKey) return;
  lastConversationKey = key;

  const turns = groupTurns(messages);
  el.empty.classList.toggle('hidden', turns.length > 0);
  el.conversation.querySelectorAll('.turn').forEach((node) => node.remove());
  turns.forEach((turn, index) => {
    const article = document.createElement('article');
    const fromEnd = turns.length - 1 - index;
    article.className = `turn${fromEnd === 0 ? ' latest' : fromEnd === 1 ? ' recent' : ''}`;
    article.style.setProperty('--c', turn.color);
    const name = names[turn.channel - 1] || turn.speaker;
    const lines = turn.lines.slice(-4).map((line) => `<p class="line">${escapeText(line)}</p>`).join('');
    article.innerHTML = `<span class="who">${escapeText(name)}</span>${lines}`;
    el.conversation.appendChild(article);
  });
  el.conversation.scrollTop = el.conversation.scrollHeight;
}

async function refresh() {
  try {
    const response = await fetch('/api/status', { cache: 'no-store' });
    if (!response.ok) throw new Error(String(response.status));
    const status = await response.json();
    failures = 0;
    el.offline.classList.add('hidden');
    const channels = status.channels || [];
    renderSpeakers(channels);
    renderConversation(status.messages || [], channels.map((c) => c.speaker));
  } catch (error) {
    failures += 1;
    // Eén gemiste poll is normaal op wifi; pas na ~2 s melden.
    if (failures >= 8) el.offline.classList.remove('hidden');
  }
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

el.smaller.addEventListener('click', () => { sizeIndex = Math.max(0, sizeIndex - 1); applyView(); lastConversationKey = ''; });
el.bigger.addEventListener('click', () => { sizeIndex = Math.min(SIZES.length - 1, sizeIndex + 1); applyView(); lastConversationKey = ''; });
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
