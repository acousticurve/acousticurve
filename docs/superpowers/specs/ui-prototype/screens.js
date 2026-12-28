// Every screen returns { body, foot, custody?, veil?, after? }.
const btn = (text, go, cls = '', extra = '') => `<button class="btn ${cls}" data-go="${go}" ${extra}>${text}</button>`;
const foot = (back, why, next) => `${back ? btn('Back', back, 'plain') : ''}<p class="why small">${why || ''}</p>${next || ''}`;
// Lamp, who controls the fans, temperatures, and what keeps a test from starting.
const OWN = ['own', 'On your own settings', 'CPU 45 °C · Graphics 40 °C'];
const WARM = ['own', 'On your own settings', 'CPU 84 °C · Graphics 52 °C', 'CPU too warm to test'];
const TOO_WARM = `<p><b>The CPU is at 84 °C.</b> The test starts below 75 °C.</p><p class="small quiet">Close games and other heavy programs, then wait a few minutes.</p>`;
const UNDER = ['test', 'Under test', 'CPU 47 °C · Graphics 41 °C'];

const SCREENS = {
  start: {
    states: { ready: 'Ready', missing: 'FanControl missing', warm: 'PC too warm' },
    draw(st) {
      const miss = st === 'missing', warm = st === 'warm';
      const need = (ok, name, text, act = '') => `<div class="need">${ok === null ? icon('info', 'quiet') : icon(ok ? 'check' : 'warn', ok ? 'ok' : 'warn')}<h3>${name}</h3><div class="${ok === false ? '' : 'quiet'}">${text}</div><span>${act}</span></div>`;
      return {
        custody: miss ? ['off', 'Not connected', 'FanControl isn’t running'] : warm ? WARM : OWN,
        body: `<div class="intro"><div><h1>Find the speeds at which your fans hum</h1>
          <p class="lead">AcoustiCurve runs each fan from slow to fast, listens with your microphone, and tells you which speeds to avoid.</p></div>
          <figure class="example">${strip(FANS[1])}<figcaption class="small">Example: this fan hums at 45 to 55 %.</figcaption></figure></div>
          <h2 class="mt6">What you need</h2>
          <div class="panel rows mt3">
            ${miss ? need(false, 'FanControl', 'FanControl isn’t running. Start it, then try again.', '<button class="btn" data-set="ready">Try again</button>') : need(true, 'FanControl', 'Running, with 6 fans')}
            ${need(true, 'A microphone', 'HD Webcam, USB Headset and 1 more')}
            ${miss ? need(null, 'A cool PC', 'Shown once FanControl runs.') : warm ? need(false, 'A cool PC', TOO_WARM) : need(true, 'A cool PC', 'CPU 45 °C, graphics card 40 °C')}
          </div>
          <div class="promises mt6">
            <div><h3>${icon('own')}Your settings stay yours</h3><p>AcoustiCurve never changes your FanControl config.</p></div>
            <div><h3>${icon('stop')}Stop at any time</h3><p>Your fans are back on your own settings within seconds.</p></div>
            <div><h3>${icon('heat')}Heat comes first</h3><p>If a part gets warm, the fans speed up by themselves.</p></div>
          </div>`,
        foot: foot('', miss ? 'Start FanControl first.' : warm ? 'You can set everything up while the PC cools down.' : 'About 30 minutes, mostly waiting', btn('Set up the microphone', 'microphone', 'primary', miss ? 'disabled' : '')),
      };
    },
  },

  microphone: {
    states: { hears: 'Hears you', off: 'Not listening yet', unsure: 'Kind unknown', virtual: 'Virtual chosen', none: 'Only virtual ones', silent: 'No signal', filtered: 'Windows may filter', calibration: 'Measurement microphone' },
    draw(st) {
      const none = st === 'none', real = MICS.filter((m) => !m.virtual), fake = MICS.filter((m) => m.virtual);
      const id = none ? null : st === 'virtual' ? 'v1' : st === 'unsure' ? 'line' : S.mic, mic = MICS.find((m) => m.id === id);
      const guess = mic?.kind || null;
      const kind = st === 'calibration' ? 'measurement' : S.kind || guess, k = KINDS.find((x) => x[0] === (kind || 'unknown'));
      const on = !['off', 'none', 'virtual'].includes(st);
      const says = none ? ['info', 'quiet', 'Plug in a webcam or a headset, then press Refresh.']
        : st === 'virtual' ? ['warn', 'warn', 'Another program makes this sound and may remove the hum from it. Choose a real microphone if you can.']
        : st === 'off' ? ['info', 'quiet', 'Start listening, then tap the desk. Meanwhile, other programs may lose the microphone.']
        : st === 'silent' ? ['warn', 'warn', 'No signal. Is the microphone muted?']
        : st === 'filtered' ? ['warn', 'warn', 'It hears you. Windows may be filtering this microphone, so a steady hum can read too low.']
        : ['check', 'ok', 'It hears you. The bar jumped when you tapped the desk.'];
      const level = st === 'silent' || !on ? 0 : 19;
      const row = (m) => `<button class="kind" role="radio" aria-checked="${m.id === id}" data-mic="${m.id}" tabindex="${m.id === id || (!id && m === real[0]) ? 0 : -1}">${st === 'calibration' && m.id === id ? icon('measurement') + 'Measurement Mic' : icon(m.virtual ? 'mixer' : m.kind || 'desk') + m.name}${m.virtual ? '<span class="guess small">Virtual</span>' : ''}</button>`;
      const open = S.virtual || st === 'virtual' || none;
      return {
        body: `<h1>${none ? 'No real microphone found' : 'Which microphone will listen?'}</h1><p class="lead">${none ? 'There are only virtual inputs, which other programs make. They can remove the hum you are looking for.' : 'Any real one will do. The nearer to the PC, the better.'}</p>
          <div class="duo mt5"><div class="panel kinds" role="radiogroup" aria-label="Microphone">${none ? '' : real.map(row).join('') + '<hr>'}
            <button class="kind" data-act="virtual" aria-expanded="${open}">${icon(open ? 'down' : 'right')}${fake.length} virtual inputs</button>${open ? fake.map(row).join('') : ''}</div>
            <div class="panel scene">${scene(k[0])}<div class="ask"><div ${none ? 'hidden style="display:none"' : ''}><h3>What is it?</h3><label class="select"><select aria-label="Kind of microphone" data-kind-pick ${none ? 'disabled' : ''}>${kind ? '' : '<option selected value="">Choose, if you know</option>'}${KINDS.map(([v, n]) => `<option value="${v}" ${v === kind ? 'selected' : ''}>${n}</option>`).join('')}</select>${icon('down')}</label></div><p>${none ? 'A webcam on the monitor or a headset laid next to the PC is enough.' : k[2]}</p></div></div></div>
          <div class="panel hear mt4"><p style="display:flex;gap:.5rem" role="status">${icon(says[0], says[1])}<span>${says[2]}</span></p>
            <span style="display:flex;gap:.25rem"><button class="btn plain">Refresh</button>${none ? '' : `<button class="btn" data-set="${on ? 'off' : 'hears'}">${on ? 'Stop listening' : 'Start listening'}</button>`}</span>
            <div class="meter" role="meter" aria-label="Microphone level" aria-valuemin="0" aria-valuemax="100" aria-valuenow="${level * 2}">${Array.from({ length: 48 }, (_, i) => `<i class="${i < level ? 'on' : i === level + 9 && level ? 'peak' : ''}"></i>`).join('')}</div>
            ${st === 'calibration' ? '<div style="grid-column:1/-1;display:flex;gap:1rem;align-items:center"><button class="btn">Choose calibration file</button><p class="quiet small">It came with the microphone, and makes its levels right at every pitch.</p></div>' : ''}</div>`,
        foot: foot('start', none ? '' : ['off', 'virtual'].includes(st) ? 'Start listening to check the microphone.' : st === 'silent' ? 'The microphone has to hear something first.' : '', btn('Choose the fans', 'fans', 'primary', !on || st === 'silent' ? 'disabled' : '')),
        after: on && level ? () => { const c = [...document.querySelectorAll('.meter i')]; return setInterval(() => { const v = 15 + Math.random() * 7; c.forEach((x, i) => { if (!x.classList.contains('peak')) x.className = i < v ? 'on' : ''; }); }, 120); } : null,
      };
    },
  },

  fans: {
    states: { chosen: 'Chosen', warm: 'PC too warm', none: 'None chosen' },
    draw(st) {
      const warm = st === 'warm';
      const row = (id, name, percent, rpm) => `<label class="fan"><input class="check" type="checkbox" ${S.ticks[id] && st !== 'none' ? 'checked' : ''} data-fan="${id}"><h3>${name}</h3>
        <span class="run"><span class="track"><i style="width:${percent}%"></i></span><span class="num quiet">${percent} %</span></span><span class="r num quiet nowrap">${rpm ? rpm + ' rpm' : 'No signal'}</span></label>`;
      const n = st === 'none' ? 0 : Object.values(S.ticks).filter(Boolean).length;
      const temp = (name, now, limit, sensor) => `<div title="${sensor}"><div class="top"><h3>${name}</h3><span class="num ${now >= limit - 10 ? 'warn' : ''}">${now} °C</span></div><div class="track"><i style="width:${now}%;${now >= limit - 10 ? 'background:var(--hum)' : ''}"></i><b style="left:${limit}%"></b></div><p class="small quiet mt3">Fans at full speed from ${limit} °C</p></div>`;
      return {
        custody: warm ? WARM : OWN,
        body: `<h1>Which fans should be tested?</h1><p class="lead">The ones that are certainly fans are ticked. Each takes about 6 minutes.</p>
          ${warm ? `<div class="notice mt4">${icon('heat', 'warn')}<div>${TOO_WARM}</div></div>` : ''}
          <div class="panel ${warm ? 'mt4' : 'mt5'}">${FANS.map((f) => row(f.id, f.name, f.percent, f.rpm)).join('')}
          <div class="group" style="border-top:1px solid var(--line)"><div><h3 class="warn">Could be pumps</h3><p class="small quiet">A pump has to keep running, so these are left out. Tick one only if you know it is a fan.</p></div></div>
          ${row('pump', 'AIO pump', 100, '2,800')}${row('chassis', 'Chassis Fan 4', 60, 0)}
          <p class="small quiet" style="border-top:1px solid var(--line);padding:.625rem 1rem">Not listed, because they look unused: System Fan #2 and System Fan #3.</p></div>
          <h2 class="mt5">Protection against heat</h2>
          <div class="panel temps mt3">${temp('CPU', warm ? 84 : 45, 85, 'CPU package')}${temp('Graphics card', warm ? 52 : 40, 80, 'GPU core')}${temp('Memory', 42, 70, 'The hotter of 2 modules')}</div>`,
        foot: foot('microphone', n ? `${n} fan${n > 1 ? 's' : ''}, about ${Math.ceil(1.3 + n * 5.8)} minutes` : 'Tick at least one fan.', btn('Continue to the sound test', warm ? 'test/warm' : 'test', 'primary', n ? '' : 'disabled')),
      };
    },
  },

  test: {
    states: { before: 'Before', warm: 'PC too warm', countdown: 'Countdown', room: 'All fans off', running: 'Running', noise: 'Heard a noise', stopping: 'Stopping', stopped: 'Stopped', failed: 'Ended by itself' },
    draw(st) {
      if (['before', 'warm', 'stopped', 'failed'].includes(st)) return {
        custody: st === 'warm' ? WARM : OWN,
        body: `${st === 'stopped' ? `<div class="notice calm" style="margin-bottom:1.5rem">${icon('check', 'ok')}<p><b>You stopped the test.</b> Your fans are back on your own settings.</p></div>` : ''}
          ${st === 'failed' ? `<div class="notice" style="margin-bottom:1.5rem">${icon('warn', 'warn')}<p><b>The test ended, because the CPU got too warm.</b> Your fans are back on your own settings. Close heavy programs, let the PC cool down and start again.</p></div>` : ''}
          <h1>What happens in the sound test</h1><p class="lead">It takes about 25 minutes for 4 fans, and works by itself.</p>
          <ol class="steps mt5">
            <li><span class="n">1</span><div><h3>Your microphone is checked</h3><p>The fans run quietly, then at full speed once. That is loud.</p></div><span class="t small">1 minute</span></li>
            <li><span class="n">2</span><div><h3>All fans stop for about 10 seconds</h3><p>This is to hear how quiet your room is. Pumps keep running.</p></div><span class="t small">10 seconds</span></li>
            <li><span class="n">3</span><div><h3>Each fan runs from slow to fast</h3><p>CPU cooler, Rear exhaust, Front intake and Top exhaust.</p></div><span class="t small">6 minutes each</span></li>
            <li><span class="n">4</span><div><h3>Your own fan settings come back</h3><p>Also when you press Stop, or if AcoustiCurve closes.</p></div><span class="t small">A few seconds</span></li></ol>
          ${st === 'warm' ? `<div class="notice" style="margin-bottom:.75rem">${icon('heat', 'warn')}<div>${TOO_WARM}</div></div>` : ''}<div class="notice">${icon('warn', 'warn')}<p><b>Did you change something in FanControl?</b> Save it there first. Unsaved changes are lost when the test starts.</p></div>
          <p class="mt4 quiet">Stay quiet and leave the PC alone until it is done. Windows tells you when it is.</p>`,
        foot: foot('fans', st === 'warm' ? 'You can start once the CPU is below 75 °C.' : '', btn(['before', 'warm'].includes(st) ? 'Start the sound test' : 'Start again', 'test/running', 'primary', st === 'warm' ? 'disabled' : '')),
      };
      const running = st === 'running' || st === 'noise' || st === 'stopping';
      const at = running ? 6 : -1, done = running ? 6 : 0;
      const head = { countdown: ['Starting in 3 seconds', 'Please keep quiet.'], room: ['All fans are off', 'Hearing how quiet your room is. They start again in a few seconds.'],
        running: ['Listening to Rear exhaust at 50 %', 'Fan 2 of 4. It gets loud at times.'], noise: ['Listening to Rear exhaust at 50 %, once more', 'There was a noise. This speed is recorded again.'],
        stopping: ['Stopping', 'Giving your fans back to FanControl.'] }[st];
      const seg = running ? [100, 100, 34, 0, 0] : [st === 'room' ? 70 : 5, 0, 0, 0, 0], cur = running ? 2 : 0;
      const cols = 'grid-template-columns:3fr 9fr 9fr 9fr 9fr';
      const row = (f, i) => {
        const fin = running && i === 0, act = running && i === 1;
        return `<div class="testfan"><div><h3>${f.name}</h3><p class="st small">${fin ? icon('check', 'ok') + 'No hum at any speed' : act ? 'Now at 50 %, 760 rpm' : 'Waiting'}</p></div>${strip(f, { done: fin ? 17 : act ? done : 0, now: act ? at : -1, label: false, verdict: fin })}</div>`;
      };
      return {
        custody: st === 'stopping' ? ['test', 'Going back', 'To your own settings'] : UNDER, busy: true,
        body: `<div class="now"><div aria-live="polite"><h1>${head[0]}</h1><p class="lead">${head[1]}</p></div><div class="left"><b class="num">${running ? 17 : 25}</b><span class="quiet">minutes left</span></div></div>
          <div class="segs mt5" style="${cols}" role="progressbar" aria-label="Sound test" aria-valuenow="${running ? 34 : 3}" aria-valuemin="0" aria-valuemax="100">${seg.map((v) => `<div><i style="width:${v}%"></i></div>`).join('')}</div>
          <div class="seglabels small" style="${cols}">${['Room', ...FANS.map((f) => f.name)].map((n, i) => `<span class="${i === cur ? 'on' : ''}">${n}</span>`).join('')}</div>
          <div class="panel rows mt5">${FANS.map(row).join('')}</div>
          <p class="mt4 quiet small">Each bar is one speed; the taller, the louder. Whether a fan hums is known once all its speeds are measured.</p>`,
        foot: `<p class="small quiet">Stop works at once. Your fans go back to your own settings.</p><button class="btn stop" style="margin-left:auto" data-go="test/stopped" ${st === 'stopping' ? 'disabled' : ''}>${icon('stop')}Stop the test</button>`,
      };
    },
  },

  results: {
    states: { found: 'Hum found', saved: 'Saved', none: 'No hum found', filtered: 'Windows may filter' },
    draw(st) {
      const clean = { hums: [], pulsing: null, say: FANS[0].say };
      const all = st === 'none' ? FANS.map((f) => ({ ...f, ...clean, title: f.name + ' does not hum', level: f.id === 'rear' ? FANS[2].level : f.level })) : FANS;
      const weight = (f) => (f.hums.length ? 0 : f.pulsing ? 1 : 2), fans = [...all].sort((a, b) => weight(a) - weight(b));
      return {
        body: `<div class="head"><h1>${st === 'none' ? 'None of your 4 fans hums' : 'One of your 4 fans hums, and one pulses'}</h1></div>
          <p class="lead">${st === 'none' ? 'You can use every speed. Slower is still quieter.' : 'Keep Rear exhaust away from 45 to 55 %, and the hum is gone.'}</p>
          ${st === 'filtered' ? `<div class="notice mt4">${icon('warn', 'warn')}<p>Windows may have filtered this microphone, so a steady hum can read too low.</p></div>` : ''}
          <div class="panel rows mt5">${fans.map((f) => `<div class="result"><div><h2>${f.hums.length ? icon('wave', 'warn') : f.pulsing ? icon('pulse', 'warn') : icon('check', 'ok')}${f.title}</h2><p class="do">${f.say}</p>
            <button class="link" data-go="fan/${f.id}">${f.hums.length ? 'How to avoid it' : f.pulsing ? 'What you can do' : 'Details'}${icon('right')}</button></div>${strip(f)}</div>`).join('')}</div>
          <div class="mt4">${KEY}</div>`,
        foot: `<p class="small quiet" role="status">${st === 'saved' ? 'Saved as Results 28 December.' : 'Measured today with HD Webcam'}</p>${st === 'saved' ? '<button class="btn" style="margin-left:auto">Show the file</button>' : '<button class="btn" style="margin-left:auto" data-set="saved">Save result</button>'}${btn('Continue to the cooling test', 'cooling', 'primary')}`,
      };
    },
  },

  fan: {
    states: { rear: 'Hums', front: 'Pulses', cpu: 'No hum' }, parent: 'results',
    draw(st) {
      const f = FANS.find((x) => x.id === st);
      return {
        body: `<button class="link crumb" data-go="results">${icon('back')}All fans</button><h1>${f.title}</h1><p class="lead">${f.say}</p>
          <div class="panel todo-list mt5"><h2>What to do</h2>${f.todo.length > 1 ? `<ol>${f.todo.map((t) => `<li>${t}</li>`).join('')}</ol>` : `<p>${f.todo[0]}</p>`}</div>
          <div class="panel chart mt4" id="chart"></div>
          ${f.notes.length ? `<ul class="notes mt5">${f.notes.map(([a, b]) => `<li>${icon('info')}<span><b>${a}</b> ${b}</span></li>`).join('')}</ul>` : ''}
          <details class="mt5"><summary class="link">Show all values</summary><table class="mt3"><tr><th>Speed</th><th>Turns per minute</th><th>dB above the room</th><th>Hums</th></tr>${SPEEDS.map((p, i) => `<tr><td>${p} %</td><td>${Math.round(p * 14.6)}</td><td>${p <= f.hiddenTo ? 'at most ' : ''}${f.level[i].toFixed(1)}</td><td>${isHum(f, p) ? 'Yes' : ''}</td></tr>`).join('')}</table></details>`,
        foot: foot('results', '', ''),
        after: () => { loudnessChart(document.getElementById('chart'), f); },
      };
    },
  },

  cooling: {
    states: { before: 'Before', everyday: 'Normal use', load: 'Under load' },
    draw(st) {
      if (st === 'before') return {
        body: `<h1>How much cooling does each fan give?</h1><p class="lead">The cooling test finds out which fans you can slow down without your PC getting warm.</p>
          <ol class="steps mt5">
            <li><span class="n">1</span><div><h3>Use your PC as you always do</h3><p>Your fans stay on your own settings. AcoustiCurve only watches the temperatures.</p></div><span class="t small">30 minutes</span></li>
            <li><span class="n">2</span><div><h3>Leave the PC alone</h3><p>It works hard, first the CPU, then the graphics card, then both. The fans run at three speeds each.</p></div><span class="t small">2 to 3 hours</span></li>
            <li><span class="n">3</span><div><h3>Your own fan settings come back</h3><p>You can stop at any time and keep what is measured so far.</p></div><span class="t small">A few seconds</span></li></ol>
          <div class="notice calm">${icon('heat', 'acc')}<p><b>The PC gets hot, but not too hot.</b> The work stops at once if the CPU reaches 85 °C or the graphics card 80 °C.</p></div>`,
        foot: foot('results', 'You can do this another day.', btn('Start with normal use', 'cooling/everyday', 'primary')),
      };
      const load = st === 'load';
      const wob = (a, b, n = 40) => Array.from({ length: n }, (_, i) => a + (b - a) * (1 - Math.exp(-i / 9)) + Math.sin(i * 1.7) * 1.1 + Math.sin(i * 0.6) * 1.6);
      const t = (name, now, limit, v, watts) => `<div><h3>${name}</h3><b class="num">${now} °C</b>${watts ? `<span class="quiet num"> at ${watts} W</span>` : ''}<p class="small quiet">Limit ${limit} °C</p>${sparkTemp(v, limit)}</div>`;
      const cols = 'grid-template-columns:30fr 45fr 45fr 45fr';
      const seg = load ? [100, 60, 0, 0] : [40, 0, 0, 0];
      return {
        custody: load ? ['test', 'Under test', 'CPU 72 °C · Graphics 46 °C'] : OWN, busy: load,
        body: `<div class="now"><div aria-live="polite"><h1>${load ? 'The CPU is working hard' : 'Use your PC as you always do'}</h1><p class="lead">${load ? 'Rear exhaust runs at 50 % until the temperatures settle. Leave the PC alone.' : 'AcoustiCurve watches the temperatures. You can minimise this window.'}</p></div>
          <div class="left"><b class="num">${load ? '1:50' : 18}</b><span class="quiet">${load ? 'hours left' : 'minutes left'}</span></div></div>
          <div class="segs mt5" style="${cols}" role="progressbar" aria-label="Cooling test" aria-valuenow="${load ? 34 : 7}" aria-valuemin="0" aria-valuemax="100">${seg.map((v) => `<div><i style="width:${v}%"></i></div>`).join('')}</div>
          <div class="seglabels small" style="${cols}">${['Normal use', 'CPU busy', 'Graphics busy', 'Everything busy'].map((n, i) => `<span class="${i === (load ? 1 : 0) ? 'on' : ''}">${n}</span>`).join('')}</div>
          <div class="panel temps3 mt5">${load ? t('CPU', 72, 85, wob(46, 71), 142) + t('Graphics card', 46, 80, wob(41, 45), 21) + t('Memory', 49, 70, wob(42, 48)) : t('CPU', 48, 85, wob(47, 48), 38) + t('Graphics card', 41, 80, wob(40, 41), 17) + t('Memory', 42, 70, wob(41, 42))}</div>
          ${load ? `<h2 class="mt5">Found so far</h2><ul class="notes mt3"><li>${icon('check', 'ok')}<span><b>CPU cooler matters most to the CPU.</b> From 100 to 50 %, it gets 6.2 °C warmer.</span></li><li>${icon('check', 'ok')}<span><b>Front intake hardly changes the CPU.</b> From 100 to 50 %, it gets 0.4 °C warmer.</span></li></ul>`
          : `<div class="notice calm mt5">${icon('info', 'acc')}<p><b>In 18 minutes the PC starts to work hard.</b> Windows tells you a minute before, and you can put it off.</p></div>`}`,
        foot: `<p class="small quiet">${load ? 'Stop works at once. What is measured so far is kept.' : 'Your fans run as they always do.'}</p><button class="btn stop" style="margin-left:auto" data-go="cooling">${icon('stop')}Stop the test</button>`,
      };
    },
  },

  curves: {
    states: { choose: 'Choose', saved: 'Saved' },
    draw(st) {
      if (st === 'saved') return {
        body: `<div class="done">${icon('check', 'ok')}<h1>Your quiet curves are saved</h1><p class="lead">They are in a new FanControl config. Your old one is unchanged.</p>
          <div class="panel todo-list mt5"><h2>Use them in FanControl</h2><ol><li>Open FanControl.</li><li>Choose the config <b>Quiet, 28 December</b> in its menu.</li><li>To go back, choose your old config in the same place.</li></ol></div>
          <div class="mt4" style="display:flex;gap:.5rem"><button class="btn">Show the file</button><button class="btn plain" data-go="curves">Change the curves</button></div></div>`,
        foot: foot('', 'Your FanControl still uses your old config.', btn('Switch to it now', 'curves/saved', 'primary')),
      };
      const f = FANS.find((x) => x.id === S.curve);
      return {
        body: `<h1>How quiet should a busy PC be?</h1><p class="lead">All three avoid the humming speeds and keep every part below its limit.</p>
          <div class="choices mt5" role="radiogroup" aria-label="How quiet">${Object.entries(PLANS).map(([id, p]) => `<button class="choice" role="radio" aria-checked="${id === S.plan}" data-plan="${id}"><span class="t">${p.name}${p.pick ? '<span>Suggested</span>' : ''}</span><dl><dt>Noise</dt><dd>${p.noise}</dd><dt>CPU at 142 W</dt><dd>${p.heat}</dd></dl></button>`).join('')}</div>
          <div class="panel chart mt4"><div class="head"><div class="tabs" role="tablist" aria-label="Fan">${FANS.map((x) => `<button class="tab" role="tab" aria-selected="${x.id === S.curve}" data-curve="${x.id}">${x.name}</button>`).join('')}</div><div class="key small"><span><i class="line old"></i>Your curve now</span><span><i class="line"></i>New curve</span></div></div><div class="plotbox mt3"></div></div>
          <p class="mt4 quiet small">${S.curve === 'rear' ? 'At 66 °C the new curve jumps from 40 to 60 %, so Rear exhaust never runs at a speed where it hums.' : S.curve === 'front' ? 'Front intake hardly cools the CPU, so it can stay slow for longer.' : 'CPU cooler has no humming speeds. It runs slower until the CPU gets busy.'} You can drag the points.</p>`,
        foot: foot('results', 'Saved as a new config. Yours is not changed.', btn('Save the curves', 'curves/saved', 'primary')),
        after: () => { curveChart(document.querySelector('.chart'), f, PLANS[S.plan].shift); },
      };
    },
  },

  live: {
    states: { on: 'Listening', off: 'Off' },
    draw(st) {
      return {
        body: `<div class="head"><div><h1>What your microphone hears</h1><p class="lead">A fan’s hum is a tall, narrow peak that moves when the fan changes speed.</p></div></div>
          ${st === 'on' ? `<div class="panel chart mt5"><div class="head"><div class="key small"><span><i class="line"></i>Now</span><span><i class="line old"></i>Highest so far</span></div><button class="btn">Clear highest</button></div><div class="plotbox mt3"></div></div>`
            : `<div class="panel mt5" style="padding:3rem 1.5rem"><h2>The microphone is off</h2><p class="quiet mt3">Start it to see its sound here. Other programs may lose the microphone meanwhile.</p><button class="btn mt4" data-set="on">Start listening</button></div>`}`,
        foot: `<p class="small quiet">Only for looking. The sound test does not need it.</p>`,
        after: st === 'on' ? () => spectrumChart(document.querySelector('.chart')) : null,
      };
    },
  },

  settings: {
    states: { usual: 'Usual' },
    draw() {
      const sel = (label, opts, attr = '') => `<label class="select"><select aria-label="${label}" ${attr}>${opts.map((o) => `<option ${o[1] ? 'selected' : ''} value="${o[2] || ''}">${o[0]}</option>`).join('')}</select>${icon('down')}</label>`;
      return {
        body: `<h1>Settings</h1>
          <h2 class="mt5">Display</h2><div class="panel rows mt3">
            <div class="set"><div><h3>Temperatures</h3><p>Your FanControl uses Celsius.</p></div>${sel('Temperatures', [['Same as FanControl', 1], ['Celsius'], ['Fahrenheit']])}</div>
            <div class="set"><div><h3>Colours</h3><p>Light, dark, or whatever Windows uses.</p></div>${sel('Colours', [['Dark', S.theme === 'dark', 'dark'], ['Light', S.theme === 'light', 'light']], 'data-theme-pick')}</div></div>
          <h2 class="mt5">Measurement microphone</h2><div class="panel rows mt3">
            <div class="set"><div><h3>Calibration file</h3><p>None. It comes with the microphone, and makes its levels right at every pitch.</p></div><button class="btn">Choose file</button></div>
            <label class="set"><div><h3>The input volume is at 100 % in Windows</h3><p>Only then can levels be shown as estimated dB(A).</p></div><input class="check" type="checkbox"></label></div>
          <h2 class="mt5">Files</h2><div class="panel rows mt3">
            <div class="set"><div><h3>Results and settings</h3><p>In the folder of AcoustiCurve. Delete that folder and nothing is left behind.</p></div><button class="btn">Show folder</button></div>
            <div class="set"><div><h3>AcoustiCurve 0.1</h3><p>Open source. Sound is never saved or sent.</p></div><button class="btn plain">Licences</button></div></div>`,
        foot: '<p class="small quiet">Changes are saved at once.</p>',
      };
    },
  },
};
