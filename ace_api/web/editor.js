(() => {
const link = document.getElementById('ace-api');
const narrow = matchMedia('(max-width: 860px)');
let backend = '';
function label() {
  if (link) link.textContent = (!narrow.matches && backend ? backend + ' / ' : '') + 'API';
}
narrow.addEventListener('change', label);
awaitInfo();
function awaitInfo() {
  if (!link) return;
  fetch('/v1/info').then(async res => {
    if (res.status === 401) return location.replace('/login');
    if (!res.ok) throw new Error();
    const s = await res.json();
    link.classList.toggle('ready', s.readiness === 'ready');
    link.classList.toggle('failed', s.readiness === 'failed');
    link.title = [s.backend, s.acceleration, s.readiness].join(' · ');
    backend = s.backend.toUpperCase();
    label();
    if (s.readiness !== 'ready' && s.readiness !== 'failed') setTimeout(awaitInfo, 3000);
  }).catch(() => setTimeout(awaitInfo, 5000));
}

})();
