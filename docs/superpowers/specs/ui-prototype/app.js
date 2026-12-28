// Moves between screens. The address holds screen, state and theme: #results/found?theme=dark&clean
const S = { screen: 'start', state: 'ready', theme: 'dark', mic: 'cam', kind: null, virtual: false, plan: 'balanced', curve: 'rear', ticks: { cpu: true, rear: true, front: true, top: true, pump: false, chassis: false }, closing: false, reached: 3 };
const FLOW = ['start', 'microphone', 'fans', 'test', 'results'], TUNE = ['cooling', 'curves'];
const NAMES = { start: 'Start', microphone: 'Microphone', fans: 'Fans', test: 'Sound test', results: 'Results', fan: 'One fan', cooling: 'Cooling test', curves: 'Quiet curves', live: 'Live sound', settings: 'Settings' };
let timer = null;

function read() {
  const [path, query = ''] = location.hash.slice(1).split('?'), [screen, state] = path.split('/'), q = new URLSearchParams(query);
  S.screen = SCREENS[screen] ? screen : 'start';
  const states = SCREENS[S.screen].states;
  S.state = states[state] ? state : Object.keys(states)[0];
  if (q.has('theme')) S.theme = q.get('theme');
  if (q.has('closing')) S.closing = true;
  document.documentElement.classList.toggle('clean', q.has('clean') || document.documentElement.classList.contains('clean'));
}
const go = (to) => { S.closing = false; if (location.hash === '#' + to) draw(); else location.hash = to; };

function rail(view) {
  const here = SCREENS[S.screen].parent || S.screen, own = [...FLOW, ...TUNE].indexOf(here);
  const at = own < 0 ? S.reached : (S.reached = own);
  const item = (id, i) => {
    const done = at > i, cur = id === here;
    return `<li><button class="nav" data-go="${id}" ${cur ? 'aria-current="step"' : ''} ${view.busy && !cur ? 'disabled' : ''}><span class="mark">${done ? icon('tick', 'acc') : '<span class="dot"></span>'}</span>${NAMES[id]}</button></li>`;
  };
  const side = (id, ic) => `<li><button class="nav" data-go="${id}" ${id === here ? 'aria-current="page"' : ''} ${view.busy && id === 'settings' ? 'disabled' : ''}><span class="mark">${icon(ic)}</span>${NAMES[id]}</button></li>`;
  const [lamp, now, detail, hold] = view.custody || OWN;
  return `<nav class="rail" aria-label="Steps"><div class="brand">${LOGO}AcoustiCurve</div>
    <h2>Find the hum</h2><ol>${FLOW.map(item).join('')}</ol><h2>Make it quiet</h2><ol>${TUNE.map((id, i) => item(id, i + FLOW.length)).join('')}</ol>
    <div class="grow"></div><ul style="margin-bottom:.5rem">${side('live', 'wave')}${side('settings', 'gear')}</ul>
    <div class="custody" role="status"><p class="small">Your fans</p><b><span class="lamp ${lamp === 'own' ? '' : lamp}"></span>${now}</b><p class="small num">${detail}</p>${hold ? `<p class="small verdict warn">${icon('heat')}${hold}</p>` : ''}</div></nav>`;
}

function draw() {
  clearInterval(timer);
  document.documentElement.dataset.theme = S.theme;
  const view = SCREENS[S.screen].draw(S.state);
  const veil = S.closing ? `<div class="veil"><div class="dialog" role="alertdialog" aria-modal="true" aria-labelledby="ct"><h2 id="ct">Giving your fans back</h2><p class="quiet mt3">The window closes in a moment.</p><div class="segs mt4"><div><i style="width:60%"></i></div></div></div></div>` : '';
  document.getElementById('app').innerHTML = `${rail(view)}<main><div class="page"><div class="col">${view.body}</div></div><footer class="foot"><div>${view.foot}</div></footer></main>${veil}`;
  timer = view.after ? view.after() : null;
  const names = SCREENS[S.screen].states;
  document.getElementById('proto').innerHTML = `<b>Prototype</b><span>${NAMES[S.screen]}:</span>${Object.entries(names).map(([k, n]) => `<button data-set="${k}" aria-pressed="${k === S.state}">${n}</button>`).join('')}<span style="margin-left:auto"></span><button data-act="closing">Close the window mid-test</button><button data-act="theme">${S.theme === 'dark' ? 'Light' : 'Dark'}</button>`;
}

document.addEventListener('click', (e) => {
  const b = e.target.closest('button, input'); if (!b || b.disabled) return;
  const d = b.dataset;
  if (d.go) go(d.go);
  else if (d.set) go(`${S.screen}/${d.set}`);
  else if (d.mic) { S.kind = null; if (d.mic[0] === 'v') go('microphone/virtual'); else { S.mic = d.mic; if (S.state === 'virtual' || S.state === 'unsure' || S.state === 'calibration') go('microphone/hears'); else draw(); } }
  else if (d.act === 'virtual') { S.virtual = !S.virtual; draw(); }
  else if (d.plan) { S.plan = d.plan; draw(); }
  else if (d.curve) { S.curve = d.curve; draw(); }
  else if (d.fan) { if (S.state === 'none') { S.ticks = { [d.fan]: b.checked }; go('fans/chosen'); } else { S.ticks[d.fan] = b.checked; draw(); } }
  else if (d.act === 'theme') { S.theme = S.theme === 'dark' ? 'light' : 'dark'; draw(); }
  else if (d.act === 'closing') { S.closing = !S.closing; draw(); }
});
document.addEventListener('change', (e) => { if ('themePick' in e.target.dataset) { S.theme = e.target.value; draw(); }
  if ('kindPick' in e.target.dataset) { S.kind = e.target.value; draw(); } });
document.addEventListener('keydown', (e) => {
  const group = e.target.closest?.('[role=radiogroup], [role=tablist]'), step = { ArrowDown: 1, ArrowRight: 1, ArrowUp: -1, ArrowLeft: -1 }[e.key];
  if (!group || !step) return;
  e.preventDefault();
  const all = [...group.querySelectorAll('[role=radio], [role=tab]')], label = group.getAttribute('aria-label');
  const i = (all.indexOf(e.target) + step + all.length) % all.length; all[i].click();
  document.querySelector(`[aria-label="${label}"]`).querySelectorAll('[role=radio], [role=tab]')[i].focus();
});
addEventListener('hashchange', () => { read(); draw(); document.querySelector('.page').scrollTop = 0; });
let again; addEventListener('resize', () => { clearTimeout(again); again = setTimeout(draw, 80); });
read(); draw();
