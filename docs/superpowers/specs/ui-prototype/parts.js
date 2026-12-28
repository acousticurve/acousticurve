// Pieces that more than one screen uses.
const I = {
  check: '<circle cx="10" cy="10" r="7.5"/><path d="m6.8 10.2 2.2 2.2 4.3-4.6"/>',
  tick: '<path d="m4.5 10.5 3.6 3.6 7.4-8"/>',
  warn: '<path d="M10 3 2.5 16.5h15z"/><path d="M10 8.2v3.6M10 14v.1"/>',
  bad: '<circle cx="10" cy="10" r="7.5"/><path d="m7.4 7.4 5.2 5.2m0-5.2-5.2 5.2"/>',
  info: '<circle cx="10" cy="10" r="7.5"/><path d="M10 9.2v4.3M10 6.5v.1"/>',
  down: '<path d="m5.5 8 4.5 4.5L14.5 8"/>', right: '<path d="m8 5 5 5-5 5"/>', back: '<path d="m12 5-5 5 5 5"/>',
  wave: '<path d="M2.5 10h1.7l2-5.5 3.3 11 2.8-8 1.6 2.5h3.6"/>',
  gear: '<path d="M3 6h7m4 0h3M3 14h3m4 0h7"/><circle cx="12" cy="6" r="2"/><circle cx="8" cy="14" r="2"/>',
  pulse: '<path d="M2.5 10c1.5-6 3-6 4.5 0s3 6 4.5 0 3-6 4.5 0"/>',
  own: '<path d="M10 2.8 3.8 5v4.600c0 3.7 2.6 6.3 6.2 7.6 3.6-1.3 6.2-3.9 6.2-7.600V5z"/><path d="m7.3 9.9 2 2 3.5-3.8"/>',
  stop: '<rect x="5" y="5" width="10" height="10" rx="1.5"/>',
  heat: '<path d="M8 11.500V4.500a2 2 0 0 1 4 0v7a3.5 3.5 0 1 1-4 0z"/><path d="M10 9v5"/>',
  mixer: '<path d="M5 3v5m0 4v5M10 3v2m0 4v8M15 3v7m0 4v3"/><circle cx="5" cy="10" r="2"/><circle cx="10" cy="7" r="2"/><circle cx="15" cy="12" r="2"/>',
  webcam: '<circle cx="10" cy="8.5" r="5.5"/><circle cx="10" cy="8.5" r="2"/><path d="M6 17h8"/>',
  headset: '<path d="M4 12V9.500a6 6 0 0 1 12 0V12"/><rect x="3" y="11" width="3" height="5" rx="1.2"/><rect x="14" y="11" width="3" height="5" rx="1.2"/><path d="M15.5 16c0 1.5-2 2-4 2"/>',
  bluetooth: '<path d="m6 6.5 8 7-4 3.500V3l4 3.5-8 7"/>',
  builtin: '<rect x="4" y="4" width="12" height="8.5" rx="1"/><path d="M2.5 16h15"/>',
  desk: '<rect x="7.5" y="2.5" width="5" height="9" rx="2.5"/><path d="M5 9.500a5 5 0 0 0 10 0M10 14.500V17M7 17.500h6"/>',
  measurement: '<path d="M10 2.500v7M8.6 9.500h2.800v3.500H8.600zM10 13v1.500M10 14.5 6 18M10 14.500l4 3.5"/>',
  unknown: '<path d="M7.3 7.500a2.7 2.7 0 1 1 3.8 2.500c-.8.4-1.1.9-1.1 1.900M10 14.800v.1"/>',
};
const icon = (name, cls = '') => `<svg class="i ${cls}" viewBox="0 0 20 20" aria-hidden="true">${I[name]}</svg>`;
const LOGO = '<svg viewBox="0 0 24 20" aria-hidden="true"><g fill="var(--data)"><rect x="0" y="13" width="3.6" height="7" rx="1"/><rect x="5.1" y="9" width="3.6" height="11" rx="1"/><rect x="15.3" y="7" width="3.6" height="13" rx="1"/><rect x="20.4" y="4" width="3.6" height="16" rx="1"/></g><rect x="10.2" y="0" width="3.6" height="20" rx="1" fill="var(--hum)"/></svg>';

const isHum = (fan, p) => fan.hums.some(([a, b]) => p >= a && p <= b);

// The speed strip. done: how many speeds are measured; now: the one being heard.
function strip(fan, { done = 17, now = -1, label = true, verdict = true } = {}) {
  const top = 22;
  const cells = SPEEDS.map((p, i) => {
    let cls = '';
    if (i === now) cls = 'now';
    else if (i >= done) cls = 'todo';
    else if (verdict && isHum(fan, p)) cls = 'hum';
    else if (p <= fan.hiddenTo) cls = 'hidden';
    return `<span class="cell ${cls}"><i style="height:${Math.max(9, (fan.level[i] / top) * 100)}%"></i></span>`;
  }).join('');
  const tags = !label || !verdict || done < 17 ? '' : fan.hums.map(([a, b]) =>
    `<span class="tag" style="left:${(((a + b) / 2 - 17.5) / 85) * 100}%">Hums</span>`).join('');
  const axis = SPEEDS.map((p) => `<span>${p % 20 === 0 ? p + (p === 20 ? ' %' : '') : ''}</span>`).join('');
  const words = done < 17 ? `${fan.name}: ${done} of 17 speeds measured`
    : `${fan.name}, loudness from 20 to 100 % speed. ${fan.title}.`;
  return `<div class="strip ${label ? 'tagged' : ''}" role="img" aria-label="${words}">${tags}
    <div class="bars">${cells}</div><div class="axis">${axis}</div></div>`;
}

const KEY = '<div class="key small"><span><i></i>Loudness: taller is louder</span><span><i class="hum"></i>Hums</span><span><i class="hidden"></i>Too quiet to hear in your room</span></div>';

// Room, desk, PC and the microphone, for the advice on where to put it.
function scene(kind) {
  const mic = {
    webcam: '<rect x="126" y="59" width="22" height="9" rx="4.5"/><circle cx="137" cy="63.5" r="2" fill="var(--surface)"/>',
    builtin: '<circle cx="137" cy="73" r="3.5"/>',
    headset: '<path d="M214 150v-7a11 11 0 0 1 22 0v7" fill="none" stroke="var(--accent)" stroke-width="3.5"/><rect x="210" y="145" width="8" height="12" rx="3"/><rect x="232" y="145" width="8" height="12" rx="3"/>',
    bluetooth: '<path d="M214 150v-7a11 11 0 0 1 22 0v7" fill="none" stroke="var(--accent)" stroke-width="3.5"/><rect x="210" y="145" width="8" height="12" rx="3"/><rect x="232" y="145" width="8" height="12" rx="3"/>',
    desk: '<rect x="219" y="122" width="12" height="22" rx="6"/><path d="M225 144v12M217 156h16" stroke="var(--accent)" stroke-width="3" fill="none"/>',
    measurement: '<path d="M225 112v20" stroke="var(--accent)" stroke-width="3.5"/><rect x="221.5" y="130" width="7" height="12" rx="2"/><path d="M225 142v5l-8 10m8-10 8 10" stroke="var(--accent)" stroke-width="2" fill="none"/>',
    unknown: '<circle cx="225" cy="142" r="13" fill="none" stroke="var(--accent)" stroke-width="2.5" stroke-dasharray="5 4"/>',
  }[kind];
  const at = kind === 'webcam' ? [152, 64] : kind === 'builtin' ? [146, 73] : [243, 138];
  const fan = (x, y) => `<circle cx="${x}" cy="${y}" r="15"/><path d="M${x} ${y}m0-12a6 6 0 0 1 0 12a6 6 0 0 1 0 12M${x - 12} ${y}a6 6 0 0 1 12 0a6 6 0 0 1 12 0"/>`;
  return `<svg viewBox="0 0 400 190" preserveAspectRatio="xMidYMid slice" role="img" aria-label="Where the microphone goes: on a desk with a monitor and the PC">
    <g fill="var(--surface)" stroke="var(--control)" stroke-width="1.750">
      <rect x="80" y="68" width="114" height="68" rx="4"/><path d="M137 136v18M116 156h42"/>
      <rect x="268" y="48" width="76" height="108" rx="5"/>
      <g fill="none">${fan(306, 76)}${fan(306, 112)}<path d="M290 143h32"/></g>
      <path d="M36 157.500h340" stroke-width="3" stroke-linecap="round"/><path d="M60 158v32M352 158v32" stroke-width="3"/>
    </g>
    <path d="M${at[0]} ${at[1]}L264 ${kind === 'webcam' || kind === 'builtin' ? 88 : 128}" stroke="var(--accent)" stroke-width="1.5" stroke-dasharray="2 5" stroke-linecap="round"/>
    <g fill="var(--accent)">${mic}</g></svg>`;
}

const el = (html) => { const t = document.createElement('template'); t.innerHTML = html.trim(); return t.content.firstElementChild; };
const rem = () => parseFloat(getComputedStyle(document.documentElement).fontSize);

// Loudness against speed, one fan. Every number is also in the table below it.
function loudnessChart(host, fan) {
  const w = host.clientWidth - 2 * rem(), r = rem() / 16, h = Math.max(230 * r, Math.min(300 * r, innerHeight - 560 * r));
  const L = 34 * r, R = 8 * r, T = 24 * r, B = 44 * r;
  const x = (p) => L + ((p - 17.5) / 85) * (w - L - R);
  const y = (d) => T + (1 - d / 24) * (h - T - B);
  const grid = [0, 6, 12, 18, 24].map((d) => `<line class="${d ? 'grid' : 'base'}" x1="${L}" x2="${w - R}" y1="${y(d)}" y2="${y(d)}"/><text x="${L - 8 * r}" y="${y(d) + 4 * r}" text-anchor="end">${d}</text>`).join('');
  const xs = SPEEDS.filter((p) => p % 10 === 0).map((p) => `<text x="${x(p)}" y="${h - B + 18 * r}" text-anchor="middle">${p}${p === 20 ? ' %' : ''}</text>`).join('');
  const bands = fan.hums.map(([a, b]) => `<rect class="band" x="${x(a - 2.5)}" width="${x(b + 2.5) - x(a - 2.5)}" y="${T}" height="${h - T - B}"/><line class="edge" x1="${x(a - 2.5)}" x2="${x(b + 2.5)}" y1="${T}" y2="${T}"/><text class="humt" x="${x((a + b) / 2)}" y="${T - 8 * r}" text-anchor="middle">Hums ${a} to ${b} %</text>`).join('');
  const heard = SPEEDS.map((p, i) => [p, fan.level[i]]).filter(([p]) => p > fan.hiddenTo);
  const path = heard.map(([p, d], i) => `${i ? 'L' : 'M'}${x(p)} ${y(d)}`).join('');
  const pts = SPEEDS.map((p, i) => `<circle class="pt ${p <= fan.hiddenTo ? 'hid' : isHum(fan, p) ? 'hum' : ''}" cx="${x(p)}" cy="${y(fan.level[i])}" r="${4.5 * r}"/>`).join('');
  host.innerHTML = `<h3>Loudness at each speed</h3><p class="small quiet">dB above your quiet room. Hollow points: the room is louder than the fan.</p>
    <svg class="plot" height="${h}" viewBox="0 0 ${w} ${h}" role="img" aria-label="${fan.title}. All values are in the table.">${bands}${grid}${xs}
    <path class="d" d="${path}"/>${pts}<line class="cross" y1="${T}" y2="${h - B}" opacity="0"/><text x="${(L + w - R) / 2}" y="${h - 4 * r}" text-anchor="middle">Fan speed</text></svg><div class="tip"></div>`;
  const svg = host.querySelector('svg.plot'), tip = host.querySelector('.tip'), cross = host.querySelector('.cross');
  svg.onpointermove = (e) => {
    const box = svg.getBoundingClientRect(), px = e.clientX - box.left;
    let i = 0; SPEEDS.forEach((p, k) => { if (Math.abs(x(p) - px) < Math.abs(x(SPEEDS[i]) - px)) i = k; });
    const p = SPEEDS[i], cx = x(p);
    cross.setAttribute('x1', cx); cross.setAttribute('x2', cx); cross.setAttribute('opacity', 0.5);
    tip.innerHTML = `<b>${p} %</b> · ${Math.round(p * 14.6)} rpm<br>${p <= fan.hiddenTo ? 'at most ' : ''}${fan.level[i].toFixed(1)} dB above the room${isHum(fan, p) ? '<br><span class="warn">Hums</span>' : ''}`;
    tip.style.opacity = 1; tip.style.top = svg.offsetTop + T + 8 + 'px';
    tip.style.left = (cx > w * 0.65 ? cx - tip.offsetWidth : cx + 2 * rem()) + 'px';
  };
  svg.onpointerleave = () => { tip.style.opacity = 0; cross.setAttribute('opacity', 0); };
}

// The live sound: thin line now, fainter line the highest so far.
function spectrumChart(host) {
  const r = rem() / 16, w = host.clientWidth - 2 * rem(), h = Math.max(300 * r, Math.min(440 * r, innerHeight - 420 * r));
  const L = 8 * r, R = 8 * r, T = 26 * r, B = 42 * r, N = 260;
  const x = (f) => L + (Math.log(f / 20) / Math.log(1000)) * (w - L - R), y = (d) => T + (1 - d / 46) * (h - T - B);
  const fs = Array.from({ length: N }, (_, i) => 20 * 1000 ** (i / (N - 1)));
  const base = fs.map((f) => 6 + 17 * Math.exp(-((Math.log2(f / 900)) ** 2) / 14)
    + 30 * Math.exp(-((Math.log2(f / 113)) ** 2) * 900) + 11 * Math.exp(-((Math.log2(f / 226)) ** 2) * 900) + 7 * Math.exp(-((Math.log2(f / 339)) ** 2) * 900));
  const ticks = [50, 100, 200, 500, 1000, 2000, 5000, 10000].map((f) => `<line class="grid" x1="${x(f)}" x2="${x(f)}" y1="${T}" y2="${h - B}"/><text x="${x(f)}" y="${h - B + 18 * r}" text-anchor="middle">${f >= 1000 ? f / 1000 + ' kHz' : f + ' Hz'}</text>`).join('');
  const mark = (f, d, t) => `<text class="strong" x="${x(f) + 8 * r}" y="${y(d) + 4 * r}">${t}</text>`;
  host.querySelector('.plotbox').innerHTML = `<svg class="plot" height="${h}" viewBox="0 0 ${w} ${h}" role="img" aria-label="Live sound by pitch. Two steady tones: 113 and 226 hertz.">${ticks}
    <line class="base" x1="${L}" x2="${w - R}" y1="${h - B}" y2="${h - B}"/><path class="peaks"/><path class="area"/><path class="d" style="stroke-width:1.5"/>${mark(113, 43, 'Tone at 113 Hz')}${mark(226, 26.5, '226 Hz')}
    <text x="${L}" y="${h - 4 * r}">Low, like a hum</text><text x="${w - R}" y="${h - 4 * r}" text-anchor="end">High, like a hiss</text></svg>`;
  const [pk, ar, ln] = host.querySelectorAll('path'); let high = base.map((b) => b + 1);
  const draw = () => {
    const now = base.map((b) => Math.max(0.5, b + (Math.random() - 0.5) * 3.2));
    high = high.map((v, i) => Math.min(base[i] + 3.4, Math.max(v, now[i])));
    const line = (a) => a.map((d, i) => `${i ? 'L' : 'M'}${x(fs[i]).toFixed(1)} ${y(d).toFixed(1)}`).join('');
    ln.setAttribute('d', line(now)); pk.setAttribute('d', line(high)); ar.setAttribute('d', `${line(now)}L${w - R} ${h - B}L${L} ${h - B}Z`);
  };
  for (let i = 0; i < 12; i++) draw();
  return setInterval(draw, 100);
}

// Old and new curve of one fan. The humming speeds lie across the chart, and the new curve jumps them.
function curveChart(host, fan, shift) {
  const r = rem() / 16, w = host.clientWidth - 2 * rem(), h = Math.max(226 * r, Math.min(360 * r, innerHeight - 536 * r));
  const L = 44 * r, R = 92 * r, T = 10 * r, B = 42 * r;
  const x = (t) => L + ((t - 30) / 60) * (w - L - R), y = (p) => T + (1 - p / 100) * (h - T - B);
  const old = fan.id === 'cpu' ? [[30, 35], [50, 45], [70, 75], [80, 100], [90, 100]] : [[30, 40], [50, 50], [70, 70], [85, 100], [90, 100]];
  const s = shift / 2;
  const neu = fan.id === 'rear' ? [[30, 25], [48 - s, 25], [66 - s, 40], [67 - s, 60], [85, 95], [90, 100]]
    : [[30, 25], [50 - s, 25], [72 - s, 55 + s], [85, 95], [90, 100]];
  const line = (a) => a.map(([t, p], i) => `${i ? 'L' : 'M'}${x(t)} ${y(p)}`).join('');
  const grid = [0, 25, 50, 75, 100].map((p) => `<line class="${p ? 'grid' : 'base'}" x1="${L}" x2="${w - R}" y1="${y(p)}" y2="${y(p)}"/><text x="${L - 8 * r}" y="${y(p) + 4 * r}" text-anchor="end">${p} %</text>`).join('');
  const xs = [30, 40, 50, 60, 70, 80, 90].map((t) => `<text x="${x(t)}" y="${h - B + 18 * r}" text-anchor="middle">${t} °C</text>`).join('');
  const band = fan.hums.map(([a, b]) => `<rect class="band" x="${L}" width="${w - L - R}" y="${y(b + 2.5)}" height="${y(a - 2.5) - y(b + 2.5)}"/><text class="humt" x="${w - R + 8 * r}" y="${y((a + b) / 2) + 4 * r}">Hums</text>`).join('');
  const dots = neu.slice(1, -1).map(([t, p]) => `<circle class="pt" cx="${x(t)}" cy="${y(p)}" r="${4.5 * r}"/>`).join('');
  host.querySelector('.plotbox').innerHTML = `<svg class="plot" height="${h}" viewBox="0 0 ${w} ${h}" role="img" aria-label="Fan speed against temperature for ${fan.name}, your curve and the new one">${band}${grid}${xs}
    <path class="old" d="${line(old)}"/><path class="d" d="${line(neu)}"/>${dots}<text x="${(L + w - R) / 2}" y="${h - 4 * r}" text-anchor="middle">Temperature of the CPU</text></svg>`;
}

// A temperature over the last minutes, with its limit.
function sparkTemp(values, limit) {
  const w = 220, h = 64, y = (v) => h - 4 - ((v - 30) / (limit + 6 - 30)) * (h - 10);
  const path = values.map((v, i) => `${i ? 'L' : 'M'}${(i / (values.length - 1)) * w} ${y(v)}`).join('');
  return `<svg class="plot" viewBox="0 0 ${w} ${h}" preserveAspectRatio="none" style="height:4rem;margin-top:.5rem" aria-hidden="true"><line class="limit" x1="0" x2="${w}" y1="${y(limit)}" y2="${y(limit)}" vector-effect="non-scaling-stroke"/><path class="d" d="${path}" vector-effect="non-scaling-stroke"/></svg>`;
}
