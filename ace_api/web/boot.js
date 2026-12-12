async function update() {
  try {
    const health = await (await fetch('/health')).json();
    if (health.status === 'failed') {
      document.getElementById('phase').textContent = '模型未能启动';
      document.getElementById('detail').textContent = '请检查服务日志、模型校验结果和设备映射，再重新启动。';
      return;
    }
    if (health.status === 'starting') document.getElementById('phase').textContent = '正在启动音频引擎';
    if (!['starting', 'verifying'].includes(health.status)) return location.reload();
  } catch {
    document.getElementById('detail').textContent = '正在重新连接服务…';
  }
  setTimeout(update, 1600);
}
update();
