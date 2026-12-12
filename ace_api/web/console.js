'use strict';
const el = id => document.getElementById(id);
const phase = {
  verifying: '校验权重', starting: '启动中', warming: '预热中', loading: '载入中',
  ready: '可以生成', failed: '失败', created: '已提交', queued: '排队中',
  running: '生成中', pausing: '即将暂停', paused: '已暂停', stopped: '已停止', complete: '已完成',
};
let ready = false, active = false, job = '', state = '', timer = 0, cursor = 0, newest = '';
function message(text) {
  el('detail').textContent = text || '';
  el('detail').hidden = !text;
}
function buttons() {
  el('run').disabled = active || !ready;
  el('pause').hidden = !['running','paused'].includes(state);
  el('pause').textContent = state === 'paused' ? '继续' : '暂停';
  el('cancel').hidden = !active;
}
async function api(path, data) {
  const options = data === undefined ? {} : {
    method: 'POST', headers: {'Content-Type':'application/json'}, body: JSON.stringify(data),
  };
  const reply = await fetch(path, options);
  if (reply.status === 401) location.replace('/login');
  const obj = await reply.json();
  if (!reply.ok) {
    const issue = Array.isArray(obj.detail) ? obj.detail[0].loc.slice(1).join('.') + ' · ' + obj.detail[0].msg : obj.detail;
    throw new Error(issue || obj.error || reply.statusText);
  }
  return obj;
}
function payload() {
  const req = {
    caption: el('caption').value.trim(), duration: el('seconds').valueAsNumber,
    max_duration: el('seconds').valueAsNumber, seed: el('seed').valueAsNumber,
  };
  if (el('lyrics').value.trim()) req.lyrics = el('lyrics').value;
  if (el('abc').checked) req.abc = true;
  return req;
}
function example() {
  const json = JSON.stringify(payload()).replaceAll("'", "'\\''");
  el('curl').textContent = 'curl -fsS ' + location.origin + '/v1/generate \\\n' +
    '  -H "Authorization: Bearer $ACE_API_TOKEN" \\\n' +
    "  -H 'Content-Type: application/json' \\\n  -d '" + json + "'";
}
async function refresh() {
  try {
    const info = await api('/v1/info');
    ready = info.readiness === 'ready';
    el('state').textContent = phase[info.readiness] || info.readiness;
    el('state').className = 'pill ' + info.readiness;
    el('device').textContent = info.backend === 'ascend' ? 'Ascend · ' + info.device : 'NVIDIA · ' + info.device;
    el('mode').textContent = {graph:'图回放', standard:'标准', fast:'图回放 + 分块求解'}[info.acceleration];
    el('precision').textContent = info.precision;
    el('queue').textContent = info.queued + ' 首';
  } catch {
    ready = false;
    el('state').textContent = '连接中断';
    el('state').className = 'pill failed';
  }
  buttons();
  setTimeout(refresh, ready ? 8000 : 2500);
}
function showJob(id) {
  job = id; state = 'created'; active = true; cursor = 0; newest = '';
  el('job').href = '/v1/jobs/' + id;
  el('job').hidden = false;
  el('player').pause();
  el('player').removeAttribute('src');
  el('player').hidden = el('download').hidden = el('score').hidden = true;
  el('stage').textContent = '已提交';
  el('message').textContent = '等待引擎返回进度。';
  el('elapsed').textContent = '';
  sessionStorage.setItem('ace-latest', id);
  buttons();
  poll();
}
async function poll() {
  clearTimeout(timer);
  const id = job;
  try {
    const data = await api('/v1/jobs/' + id + '/events?since=' + cursor);
    if (job !== id) return;
    for (const e of data.events) {
      cursor = e.seq;
      if (typeof e.elapsed === 'number') el('elapsed').textContent = e.elapsed.toFixed(1) + ' s';
      if (e.event === 'lm_progress') {
        const label = {plan:'编排', abc:'乐谱', music:'音乐'}[e.stage] || e.stage;
        newest = label + ' · ' + e.tokens + ' tokens';
      }
      if (e.event === 'abc' || e.event === 'abc_final') el('score').dataset.id = id;
      if (e.event === 'audio') newest = '已有音频 ' + (e.end / 48000).toFixed(1) + ' 秒';
      if (e.event === 'error') message(e.message);
    }
    state = data.status;
    active = !['stopped', 'complete', 'failed'].includes(state);
    el('stage').textContent = phase[state] || state;
    el('message').textContent = newest || '正在读取任务状态。';
    buttons();
    if (data.events.length >= 256 || (active && state !== 'paused')) {
      timer = setTimeout(poll, data.events.length >= 256 ? 0 : 700);
    } else if (state === 'complete') {
      const result = '/v1/jobs/' + id + '/result';
      el('player').src = el('download').href = result;
      el('player').hidden = el('download').hidden = false;
      if (el('score').dataset.id === id) {
        el('score').href = '/v1/jobs/' + id + '/score';
        el('score').hidden = false;
      }
    }
  } catch (e) {
    message(e.message);
    if (active) timer = setTimeout(poll, 3000);
  }
}
async function control(action) {
  try {
    clearTimeout(timer);
    await api('/v1/jobs/' + job + '/' + action, {});
    message('');
    await poll();
  } catch(e) { message(e.message); timer = setTimeout(poll, 1700); }
}
el('request').addEventListener('input', example);
el('request').addEventListener('submit', async e => {
  e.preventDefault();
  if (!ready || active) return;
  try {
    message(''); active = true; buttons();
    const data = await api('/v1/generate', payload());
    showJob(data.id);
  } catch(err) { active = false; buttons(); message(err.message); }
});
el('copy').onclick = async () => {
  try {
    await navigator.clipboard.writeText(el('curl').textContent);
    el('copy').textContent = '已复制';
    setTimeout(() => {el('copy').textContent = '复制命令';}, 1700);
  } catch { message('请选中并复制命令。'); }
};
el('pause').onclick = () => control(state === 'paused' ? 'resume' : 'pause');
el('cancel').onclick = () => control('cancel');
example();
refresh();
const last = sessionStorage.getItem('ace-latest');
if (last && /^[a-f0-9]{32}$/.test(last)) {
  api('/v1/jobs/' + last).then(() => { if (!job) showJob(last); })
    .catch(() => sessionStorage.removeItem('ace-latest'));
}
