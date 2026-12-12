'use strict';
const tracks = [
  {
    title: '河堤', seconds: 36, inputs: 'river36.json',
    files: ['river-cuda', 'river-ascend'], labels: ['RTX 6000D · graph', 'Ascend 910C · fast'],
    times: ['生成 22.15 秒', '生成 43.67 秒'],
    note: '同一份中文歌词，两个独立演唱版本。旋律和节奏不同，切换时保留时间位置。',
    details: [['主歌', audioData.verse], ['副歌', audioData.chorus]]
  },
  {
    title: '爵士三重奏', seconds: 8, inputs: 'jazz.json',
    files: ['910c-graph-jazz', '910c-fast-jazz'], labels: ['910C · graph', '910C · fast'],
    times: ['生成 16.54 秒', '生成 11.06 秒'],
    note: '在同一台 910C 上用相同种子生成。切换 A 和 B，听钢琴起音、贝斯和鼓刷的变化。',
    details: [
      ['听什么', '从第二秒开始留意钢琴和弦衰减时的余音。可拖动波形定位，然后反复切换。'],
      ['如何比较', 'A 与标准路径的 FLAC 字节相同。B 相对标准路径的波形信噪比为 29.35 dB。耗时取两次生成的中位数。']
    ]
  },
  {
    title: '电子乐', seconds: 12, inputs: 'synth.json',
    files: ['910c-graph-synth', '910c-fast-synth'], labels: ['910C · graph', '910C · fast'],
    times: ['生成 23.61 秒', '生成 15.22 秒'],
    note: '同一台 910C 的两种求解方式。可切换对比合成器的高音、鼓点和低频。',
    details: [
      ['听什么', '选择一个短乐句，在两档间切换。信噪比描述波形差异，无法据此判断哪个版本更好听。'],
      ['如何比较', 'A 与标准路径的 FLAC 字节相同。B 相对标准路径的波形信噪比为 23.10 dB。耗时来自单次生成。']
    ]
  }
];
const get = id => document.getElementById(id);
const scores = audioData.scores.map(s => URL.createObjectURL(new Blob([s], {type:'text/plain;charset=utf-8'})));
const tabs = [...document.querySelectorAll('[data-track]')];
const versions = [...document.querySelectorAll('[data-version]')];
const bars = Array.from({length: 180}, () => get('wave').appendChild(document.createElement('b')));
const audio = tracks.map(t => t.files.map(file => {
  const player = new Audio(file + '.flac');
  player.preload = 'metadata';
  return player;
}));
const format = seconds => Math.floor(seconds / 60) + ':' + String(Math.floor(seconds % 60)).padStart(2,'0');
let track = 0, version = 0, player = audio[0][0];
function position(time) {
  const duration = tracks[track].seconds;
  get('seek').value = time;
  get('seek').setAttribute('aria-valuetext', format(time));
  get('elapsed').textContent = format(time);
  bars.forEach((bar, i) => bar.classList.toggle('lit', i < time * bars.length / duration));
}
function sync() {
  const paused = player.paused;
  get('play').setAttribute('aria-label', paused ? '播放' : '暂停');
  get('play').querySelector('path').setAttribute('d', paused ? 'M7 4v16l13-8Z' : 'M6 4h4v16H6zM14 4h4v16h-4z');
  position(player.currentTime);
}
function start() {
  const current = player;
  get('error').hidden = true;
  current.play().catch(err => {
    if (current !== player || err.name === 'AbortError') return;
    get('error').textContent = '无法播放。请完整解压试听包，或用支持 FLAC 的本地播放器打开对应音频。';
    get('error').hidden = false;
    sync();
  });
}
function choose(idx, slot) {
  const playing = !player.paused;
  const time = idx === track && !player.ended ? player.currentTime : 0;
  player.pause();
  track = idx;
  version = slot;
  player = audio[track][version];
  player.currentTime = time;
  const song = tracks[track], name = song.files[slot];
  get('error').hidden = true;
  get('name').textContent = song.title;
  document.title = song.title + ' · ACE Music 试听对照';
  get('note').textContent = song.note;
  tabs.forEach((b,i) => b.setAttribute('aria-pressed', String(i === track)));
  versions.forEach((b,i) => {
    b.setAttribute('aria-pressed', String(i === version));
    b.querySelector('span').textContent = song.labels[i];
    b.querySelector('small').textContent = song.times[i];
  });
  get('seek').max = song.seconds;
  get('total').textContent = format(song.seconds);
  bars.forEach((bar,i) => { bar.style.height = audioData.peaks[name][i] + '%'; });
  get('active').textContent = song.labels[slot];
  get('audio').href = name + '.flac';
  get('score').hidden = idx !== 0;
  if (idx === 0) {
    get('score').download = name + '.abc';
    get('score').href = scores[slot];
  }
  get('request').href = song.inputs;
  get('details').replaceChildren(...song.details.map(([heading, text]) => {
    const p = document.createElement('p');
    const title = document.createElement('strong');
    title.textContent = heading;
    p.append(title, text);
    return p;
  }));
  sync();
  if (playing) start();
}
tabs.forEach((b,i) => b.addEventListener('click', () => { if (i !== track) choose(i, 0); }));
versions.forEach((b,i) => b.addEventListener('click', () => { if (i !== version) choose(track, i); }));
get('play').addEventListener('click', () => { if (player.paused) start(); else player.pause(); });
document.addEventListener('keydown', e => {
  if (e.repeat || e.altKey || e.ctrlKey || e.metaKey || e.isComposing) return;
  const slot = ['a','b'].indexOf(e.key.toLowerCase());
  if (slot >= 0 && slot !== version) choose(track, slot);
});
get('seek').addEventListener('input', e => { player.currentTime = Number(e.target.value); sync(); });
for (const a of audio.flat()) {
  for (const event of ['play','pause','timeupdate','ended','loadedmetadata']) {
    a.addEventListener(event, () => { if (a === player) sync(); });
  }
}
choose(0,0);
