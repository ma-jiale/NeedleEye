// Estimates are advisory; never drive task execution or completion state.
function estimateVideoTime(task, history, log = '', now = Date.now() / 1000) {
  if (task.status === 'QUEUED') return '排队时间暂不确定，开始后显示预计剩余时间';
  if (task.status !== 'PROCESSING') return '';
  const elapsed = Math.max(0, now - (task.started_at || now));
  const prefix = `已用 ${Math.floor(elapsed / 60)} 分钟 · `;
  if (/Output saved to/.test(log)) return prefix + '视频已保存，正在完成收尾';
  if (/MiniMaxH3DecodingStage.*started|MiniMaxH3DenoisingStage.*finished/.test(log)) {
    return prefix + '正在整理视频，通常还需约 1–2 分钟';
  }
  const steps = [...log.matchAll(/minimax_h3 denoise:[^\r\n]*?(\d+)\/(\d+)\s*\[([\d:]+)<([\d:]+|\?)/g)];
  const latest = steps.at(-1);
  if (latest && latest[4] !== '?') {
    const seconds = latest[4].split(':').reduce((total, value) => total * 60 + Number(value), 0);
    const minutes = Math.max(1, Math.ceil((seconds + 60) / 60));
    return prefix + `预计还需 ${Math.max(1, minutes - 1)}–${minutes + 2} 分钟（按当前速度估算）`;
  }
  const samples = history.filter(t => t.status === 'COMPLETED' &&
    t.started_at && t.completed_at > t.started_at &&
    ['duration_seconds', 'short_edge', 'aspect_ratio', 'num_inference_steps'].every(k => t[k] === task[k]))
    .sort((a, b) => b.completed_at - a.completed_at).slice(0, 10)
    .map(t => t.completed_at - t.started_at).sort((a, b) => a - b);
  if (!samples.length) return prefix + '正在准备生成，收集到足够数据后显示预估';
  const mid = Math.floor(samples.length / 2);
  const typical = samples.length % 2 ? samples[mid] : (samples[mid - 1] + samples[mid]) / 2;
  if (elapsed >= typical * 1.3) return prefix + '已超过历史预估，仍在处理中';
  const low = Math.max(1, Math.ceil((typical * 0.8 - elapsed) / 60));
  const high = Math.max(low + 1, Math.ceil((typical * 1.3 - elapsed) / 60));
  return prefix + `预计还需 ${low}–${high} 分钟（参考 ${samples.length} 次同配置记录）`;
}
