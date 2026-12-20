const elements = {
  badge: document.querySelector('#connectionBadge'),
  listen: document.querySelector('#listenButton'),
  clear: document.querySelector('#clearButton'),
  reconnect: document.querySelector('#reconnectButton'),
  fullscreen: document.querySelector('#fullscreenButton'),
  settingsButton: document.querySelector('#settingsButton'),
  settingsPanel: document.querySelector('#settingsPanel'),
  warning: document.querySelector('#warningPanel'),
  deviceName: document.querySelector('#deviceName'),
  deviceDetails: document.querySelector('#deviceDetails'),
  transcript: document.querySelector('#transcriptList'),
  transcriptPanel: document.querySelector('.transcript-panel'),
  viewOptions: [...document.querySelectorAll('.view-option')],
  empty: document.querySelector('#emptyState'),
  speakerGrid: document.querySelector('#speakerGrid'),
  // Filled by buildSpeakerCards(): one entry per transmitter.
  names: [],
  meters: [],
  db: [],
  thresholds: [],
  active: [],
  absoluteThreshold: document.querySelector('#absoluteThresholdSlider'),
  absoluteThresholdValue: document.querySelector('#absoluteThresholdValue'),
  margin: document.querySelector('#marginSlider'),
  marginValue: document.querySelector('#marginValue'),
  calibrate: document.querySelector('#calibrateButton'),
  silence: document.querySelector('#silenceSlider'),
  silenceValue: document.querySelector('#silenceValue'),
  crosstalk: document.querySelector('#crosstalkToggle'),
  crosstalkInfo: document.querySelector('#crosstalkInfo'),
  liveWords: document.querySelector('#liveWordsToggle'),
  summary: document.querySelector('#summaryToggle'),
  voiceprint: document.querySelector('#voiceprintToggle'),
  voiceprintInfo: document.querySelector('#voiceprintInfo'),
  voices: [],
  tableSetting: document.querySelector('#tableSetting'),
  table: document.querySelector('#tableSlider'),
  tableValue: document.querySelector('#tableValue'),
};

let currentStatus = null;
let renderedIds = new Set();
let renderedView = null;
let settingsLoaded = false;
let saveTimer = null;

async function post(path, body = {}) {
  const response = await fetch(path, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  });
  const result = await response.json();
  if (!response.ok || !result.ok) throw new Error(result.error || 'Opdracht mislukt');
}

function escapeText(value) {
  const node = document.createElement('span');
  node.textContent = value;
  return node.innerHTML;
}

function renderMessages(messages) {
  const view = elements.transcriptPanel.dataset.view || 'cards';
  if (renderedView !== view) {
    renderedView = view;
    renderedIds.clear();
    elements.transcript.innerHTML = '';
  }

  if (!messages.length) {
    elements.empty.classList.remove('hidden');
    elements.transcript.innerHTML = '';
    renderedIds.clear();
    return;
  }
  elements.empty.classList.add('hidden');

  if (view === 'speakers' && !elements.transcript.querySelector('.speaker-lane')) {
    elements.names.forEach((input, index) => {
      const lane = document.createElement('section');
      lane.className = 'speaker-lane';
      lane.dataset.channel = String(index + 1);
      const channel = currentStatus && currentStatus.channels[index];
      lane.style.setProperty('--lane-color', channel ? channel.color : '#2563eb');
      lane.innerHTML = `<h2 class="speaker-lane-heading">${escapeText(input.value || `Spreker ${index + 1}`)}</h2>`;
      elements.transcript.appendChild(lane);
    });
  }

  if (view === 'speakers') {
    elements.transcript.querySelectorAll('.speaker-lane-heading').forEach((heading, index) => {
      heading.textContent = elements.names[index].value || `Spreker ${index + 1}`;
    });
  }

  // The crosstalk filter can withdraw a softer duplicate; drop it here too.
  const liveIds = new Set(messages.map((message) => message.id));
  elements.transcript.querySelectorAll('.message[data-id]').forEach((node) => {
    const id = Number(node.dataset.id);
    if (!liveIds.has(id)) {
      node.remove();
      renderedIds.delete(id);
    }
  });

  let added = false;
  for (const message of messages) {
    if (renderedIds.has(message.id)) continue;
    renderedIds.add(message.id);
    const article = document.createElement('article');
    article.className = 'message';
    article.dataset.id = String(message.id);
    article.style.setProperty('--speaker-color', message.color);
    const correction = message.corrected
      ? `<p class="corrected-note">Modeltekst: ${escapeText(message.raw_text)}</p>`
      : '';
    article.innerHTML = `
      <div class="message-head">
        <span class="message-speaker">${escapeText(message.speaker)}</span>
        <span class="message-time">${escapeText(message.time)}</span>
        <span class="message-stats">${message.processing_seconds.toFixed(1)} s verwerking</span>
      </div>
      <p class="message-text">${escapeText(message.text)}</p>
      ${correction}
    `;
    if (view === 'speakers') {
      const lane = elements.transcript.querySelector(`.speaker-lane[data-channel="${message.channel}"]`);
      (lane || elements.transcript).appendChild(article);
    } else {
      elements.transcript.appendChild(article);
    }
    added = true;
  }
  if (added) elements.transcript.scrollTop = elements.transcript.scrollHeight;
}

// One card per transmitter (2 to 8), rebuilt only when the number changes.
function buildSpeakerCards(channels) {
  if (elements.names.length === channels.length) return;
  elements.speakerGrid.innerHTML = channels.map((channel) => `
    <article class="speaker-card" data-channel="${channel.number - 1}" style="--c:${escapeText(channel.color)}">
      <div class="speaker-heading">
        <span class="channel-dot"></span>
        <label for="speakerName${channel.number}">Zender ${channel.number}</label>
        <span class="listening-pill">Stil</span>
      </div>
      <input id="speakerName${channel.number}" class="speaker-name" maxlength="40" ${channel.table ? "readonly" : ""}
        value="${escapeText(channel.speaker)}" aria-label="Naam van spreker ${channel.number}" />
      <div class="meter-track" aria-label="Geluidsniveau zender ${channel.number}">
        <div class="meter-fill"></div>
      </div>
      <div class="meter-meta"><span class="meter-db">−60 dBFS</span><span class="meter-threshold"></span></div>
      <div class="voice-row" data-channel="${channel.number - 1}"></div>
    </article>`).join('');
  const cards = [...elements.speakerGrid.querySelectorAll('.speaker-card')];
  elements.names = cards.map((card) => card.querySelector('.speaker-name'));
  elements.meters = cards.map((card) => card.querySelector('.meter-fill'));
  elements.db = cards.map((card) => card.querySelector('.meter-db'));
  elements.thresholds = cards.map((card) => card.querySelector('.meter-threshold'));
  elements.active = cards.map((card) => card.querySelector('.listening-pill'));
  elements.voices = cards.map((card) => card.querySelector('.voice-row'));
  elements.voices.forEach((row) => row.addEventListener('click', onVoiceClick));
  elements.names.forEach((input) => input.addEventListener('input', scheduleSave));
  elements.speakerGrid.classList.toggle('many', channels.length > 2);
  // Lanes in the "per speaker" view follow the new set of speakers.
  elements.transcript.querySelectorAll('.speaker-lane').forEach((lane) => lane.remove());
  renderedIds.clear();
  elements.transcript.innerHTML = '';
}

function renderStatus(status) {
  buildSpeakerCards(status.channels);
  currentStatus = status;
  elements.badge.textContent = status.health === 'audio' ? 'Microfoon herstellen…'
    : status.health === 'model' ? 'Model start opnieuw…'
    : status.calibrating ? 'Kalibreert…' : status.running ? 'Luistert' : 'Gepauzeerd';
  elements.badge.className = `status-badge ${status.calibrating ? 'waiting' : status.running ? 'live' : 'paused'}`;
  elements.listen.textContent = status.running ? 'Pauzeren' : 'Start luisteren';
  elements.deviceName.textContent = status.device.name;
  elements.deviceDetails.textContent = `${status.device.host_api} · ${status.device.channels} USB-kanalen · ${status.device.processed_channels} gebruikt · ${status.device.sample_rate / 1000} kHz`
    + ((status.device.devices || []).length > 1 ? ` · ${status.device.devices.map((d) => `${d.name} (${d.channels})`).join(' + ')}` : '');

  status.channels.forEach((channel, index) => {
    elements.meters[index].style.width = `${Math.round(channel.level * 100)}%`;
    elements.db[index].textContent = `${channel.dbfs.toFixed(0)} dBFS`;
    elements.thresholds[index].textContent = channel.calibrating
      ? 'grens wordt gemeten…'
      : `grens ${channel.start_threshold_dbfs.toFixed(0)} dBFS`;
    elements.active[index].textContent = channel.no_signal ? 'Geen signaal: zender aan en binnen bereik?'
    : channel.calibrating ? 'Kalibreert…' : channel.active ? 'Luistert…' : 'Stil';
    elements.active[index].classList.toggle('active', channel.active);
    if (document.activeElement !== elements.names[index]) elements.names[index].value = channel.speaker;
  });

  if (!settingsLoaded) {
    elements.absoluteThreshold.value = status.settings.minimum_voice_dbfs;
    elements.absoluteThresholdValue.textContent = `${status.settings.minimum_voice_dbfs.toFixed(0)} dBFS`;
    elements.margin.value = status.settings.noise_margin_db;
    elements.marginValue.textContent = `${status.settings.noise_margin_db.toFixed(0)} dB`;
    elements.silence.value = status.settings.silence_ms;
    elements.silenceValue.textContent = `${status.settings.silence_ms} ms`;
    elements.crosstalk.checked = status.settings.crosstalk_enabled;
    elements.liveWords.checked = status.settings.live_words;
    elements.summary.checked = status.settings.summary_mode === true;
    if (elements.voiceprint) elements.voiceprint.checked = status.settings.voiceprint_enabled !== false;
    if (status.settings.table_min_dbfs !== undefined) {
      elements.table.value = status.settings.table_min_dbfs;
      elements.tableValue.textContent = `${status.settings.table_min_dbfs.toFixed(0)} dBFS`;
    }
    settingsLoaded = true;
  }

  if (status.crosstalk) {
    elements.crosstalkInfo.textContent = `Weggefilterd: ${status.crosstalk.dropped_audio} fragmenten (geluid), ${status.crosstalk.dropped_text} dubbele zinnen, ${status.crosstalk.trimmed_text || 0} zinnen ingekort.`
      + ((status.crosstalk.muted_share || []).length
        ? ` Nu gedempt per zender: ${status.crosstalk.muted_share.map((share) => `${Math.round(share * 100)} %`).join(' · ')}.`
        : '');
  }

  renderVoices(status);
  elements.tableSetting.classList.toggle('hidden', !status.channels.some((c) => c.table));

  const warnings = [];
  if (status.calibrating && status.running) {
    const seconds = Math.max(0, 3 * (1 - status.calibration_progress));
    warnings.push(`Kalibratie: blijf nog ${seconds.toFixed(1)} seconde stil.`);
  }
  if (status.mono_suspected) {
    warnings.push('De twee kanalen lijken identiek. Controleer of de ontvanger nog in de afzonderlijke meerkanaalsmodus staat.');
  }
  if (status.dropped_blocks) warnings.push(`${status.dropped_blocks} audioblokken overgeslagen; sluit zware programma’s.`);
  if (status.stream_status) warnings.push(`Audio: ${status.stream_status}`);
  if (status.audio_error) warnings.push(`Microfoon: ${status.audio_error}`);
  if (status.model_error) warnings.push(`Transcriptie: ${status.model_error}`);
  if (status.table_mic && status.table_mic.error) warnings.push(`${status.table_mic.error}. De app werkt gewoon door zonder.`);
  elements.warning.textContent = warnings.join(' ');
  elements.warning.classList.toggle('hidden', warnings.length === 0);
  renderMessages(status.messages);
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
    if (!response.ok) throw new Error('Geen verbinding');
    const status = await response.json();
    reloadIfAppRestarted(status);
    renderStatus(status);
  } catch (error) {
    elements.badge.textContent = 'Geen verbinding';
    elements.badge.className = 'status-badge waiting';
  }
}

function scheduleSave() {
  clearTimeout(saveTimer);
  saveTimer = setTimeout(async () => {
    try {
      await post('/api/config', {
        speakers: elements.names.map((input) => ({ name: input.value })),
        minimum_voice_dbfs: Number(elements.absoluteThreshold.value),
        noise_margin_db: Number(elements.margin.value),
        silence_ms: Number(elements.silence.value),
        crosstalk_enabled: elements.crosstalk.checked,
        live_words: elements.liveWords.checked,
        summary_mode: elements.summary.checked,
        voiceprint_enabled: elements.voiceprint.checked,
        table_min_dbfs: Number(elements.table.value),
      });
    } catch (error) {
      elements.warning.textContent = error.message;
      elements.warning.classList.remove('hidden');
    }
  }, 250);
}

elements.listen.addEventListener('click', async () => {
  if (!currentStatus) return;
  await post(currentStatus.running ? '/api/stop' : '/api/start');
  await refresh();
});
elements.clear.addEventListener('click', async () => {
  await post('/api/clear');
  renderedIds.clear();
  elements.transcript.innerHTML = '';
  await refresh();
});

elements.reconnect.addEventListener('click', async () => {
  elements.reconnect.disabled = true;
  elements.reconnect.textContent = 'Verbinden…';
  try {
    await post('/api/reconnect');
    await refresh();
  } catch (error) {
    elements.warning.textContent = error.message;
    elements.warning.classList.remove('hidden');
  } finally {
    elements.reconnect.disabled = false;
    elements.reconnect.textContent = 'Microfoon opnieuw verbinden';
  }
});
elements.fullscreen.addEventListener('click', () => {
  if (document.fullscreenElement) document.exitFullscreen();
  else document.documentElement.requestFullscreen();
});
elements.settingsButton.addEventListener('click', () => {
  const open = elements.settingsPanel.classList.toggle('hidden') === false;
  elements.settingsButton.setAttribute('aria-expanded', String(open));
});
elements.absoluteThreshold.addEventListener('input', () => {
  elements.absoluteThresholdValue.textContent = `${elements.absoluteThreshold.value} dBFS`;
  scheduleSave();
});
elements.margin.addEventListener('input', () => {
  elements.marginValue.textContent = `${elements.margin.value} dB`;
  scheduleSave();
});
elements.calibrate.addEventListener('click', async () => {
  elements.calibrate.disabled = true;
  try {
    await post('/api/calibrate');
    await refresh();
  } finally {
    elements.calibrate.disabled = false;
  }
});
elements.silence.addEventListener('input', () => {
  elements.silenceValue.textContent = `${elements.silence.value} ms`;
  scheduleSave();
});

elements.crosstalk.addEventListener('change', scheduleSave);
elements.liveWords.addEventListener('change', scheduleSave);
elements.summary.addEventListener('change', scheduleSave);
elements.voiceprint.addEventListener('change', scheduleSave);
elements.table.addEventListener('input', () => {
  elements.tableValue.textContent = `${elements.table.value} dBFS`;
  scheduleSave();
});

// Voice fingerprints: one small row per transmitter card.
let voiceKeys = [];
function renderVoices(status) {
  const vp = status.voiceprint;
  if (!vp) return;
  vp.channels.forEach((info, index) => {
    const row = elements.voices[index];
    if (!row) return;
    if (status.channels[index] && status.channels[index].table) {
      const tm = status.table_mic || {};
      const html = `<span class="voice-state">Tafelmicrofoon: toont alleen wat geen zender had (${tm.kept || 0} zinnen, ${tm.named || 0} met naam via stem).</span>`;
      if (voiceKeys[index] !== html) { voiceKeys[index] = html; row.innerHTML = html; }
      return;
    }
    let html;
    if (info.enroll_state === 'luistert') {
      const seconds = Math.round(info.enroll_progress * 10);
      html = `<span class="voice-state busy">Praat gewoon tegen deze microfoon… ${seconds}/10 s</span>
        <span class="voice-bar"><i style="width:${Math.round(info.enroll_progress * 100)}%"></i></span>
        <button class="voice-button" data-action="cancel">Stop</button>`;
    } else if (info.enroll_state === 'rekent') {
      html = '<span class="voice-state busy">Stem wordt geleerd…</span>';
    } else if (info.voices > 0) {
      const names = info.names.filter(Boolean).join(' + ') || 'eigenaar';
      const score = info.last_score === null ? '' : ` · laatste ${info.last_verdict === 'own' || info.last_verdict === 'mixed' ? 'past' : info.last_verdict === 'doubt' ? 'twijfel' : 'andere stem'} (${info.last_score.toFixed(2)})`;
      html = `<span class="voice-state ok" title="Gelijkenis met de geleerde stem: 1 = zelfde, 0 = anders">Stem geleerd: ${escapeText(names)}${score}</span>
        ${info.voices < 2 ? '<button class="voice-button" data-action="enroll" data-add="1" title="Voor een stel dat één zender deelt">+ 2e stem</button>' : ''}
        <button class="voice-button" data-action="enroll">Opnieuw</button>
        <button class="voice-button quiet" data-action="forget">Vergeten</button>`;
    } else {
      html = `<span class="voice-state">${info.enroll_state === 'mislukt' ? escapeText(info.enroll_error || 'Mislukt') : 'Stem nog niet geleerd'}</span>
        <button class="voice-button" data-action="enroll">Stem leren (10 s)</button>`;
    }
    if (voiceKeys[index] !== html) {
      voiceKeys[index] = html;
      row.innerHTML = html;
    }
  });
  elements.voiceprintInfo.textContent = vp.model_error
    ? `Stemmodel niet beschikbaar: ${vp.model_error}`
    : `Stem gecontroleerd: ${vp.checked} zinnen · weg als andere stem: ${vp.dropped} · buurman stilgezet: ${vp.muted || 0} · gered (eigen stem, luidheid twijfelde): ${vp.rescued}.`;
}

async function onVoiceClick(event) {
  const button = event.target.closest('button[data-action]');
  if (!button) return;
  const channel = Number(event.currentTarget.dataset.channel);
  const action = button.dataset.action;
  if (action === 'forget' && !window.confirm('Geleerde stem van deze zender vergeten?')) return;
  try {
    await post('/api/voiceprint', {
      channel,
      action,
      add: button.dataset.add === '1',
      name: elements.names[channel] ? elements.names[channel].value : '',
    });
    await refresh();
  } catch (error) {
    elements.warning.textContent = error.message;
    elements.warning.classList.remove('hidden');
  }
}

elements.viewOptions.forEach((button) => button.addEventListener('click', () => {
  const view = button.dataset.view;
  elements.transcriptPanel.dataset.view = view;
  elements.viewOptions.forEach((option) => {
    const selected = option === button;
    option.classList.toggle('selected', selected);
    option.setAttribute('aria-pressed', String(selected));
  });
  if (currentStatus) renderMessages(currentStatus.messages);
}));

refresh();
setInterval(refresh, 250);
