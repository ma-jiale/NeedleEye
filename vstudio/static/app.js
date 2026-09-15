let activeTaskId = null;
let activeTaskStartTime = null;

function formatSeconds(seconds) {
  const m = Math.floor(seconds / 60);
  const s = Math.floor(seconds % 60);
  return `${m.toString().padStart(2, '0')}:${s.toString().padStart(2, '0')}`;
}

function setPrompt(text) {
  document.getElementById('input-prompt').value = text;
}

function randomizeSeed() {
  document.getElementById('input-seed').value = Math.floor(Math.random() * 1000000);
}

async function fetchStatus() {
  try {
    const res = await fetch('/api/status');
    if (!res.ok) return;
    const data = await res.json();

    // GPU Telemetry
    if (data.gpu) {
      document.getElementById('gpu-name').innerText = data.gpu.name || 'NVIDIA GPU';
      const usedGiB = (parseFloat(data.gpu.used_mb || 0) / 1024).toFixed(1);
      const totalGiB = (parseFloat(data.gpu.total_mb || 143771) / 1024).toFixed(1);
      document.getElementById('gpu-mem-text').innerText = `${usedGiB} / ${totalGiB} GiB`;
      
      const percent = Math.min(100, Math.round((parseFloat(data.gpu.used_mb) / parseFloat(data.gpu.total_mb)) * 100)) || 0;
      const bar = document.getElementById('gpu-mem-bar');
      bar.style.width = `${percent}%`;
      if (percent > 85) {
        bar.className = 'bg-red-500 h-full progress-bar-fill';
      } else if (percent > 60) {
        bar.className = 'bg-amber-500 h-full progress-bar-fill';
      } else {
        bar.className = 'bg-sky-500 h-full progress-bar-fill';
      }

      document.getElementById('gpu-util').innerText = `${data.gpu.util_percent || 0}%`;
      document.getElementById('gpu-temp-power').innerText = `${data.gpu.temp_c || '--'}°C / ${Math.round(data.gpu.power_w || 0)}W`;
    }

    // Engine State
    const badge = document.getElementById('engine-status-badge');
    const dot = document.getElementById('engine-status-dot');
    const text = document.getElementById('engine-status-text');
    const idleBox = document.getElementById('idle-countdown-box');
    const idleText = document.getElementById('idle-countdown-text');

    if (data.state === 'READY') {
      badge.className = 'flex items-center space-x-2 px-3 py-1.5 rounded-full text-xs font-medium border border-emerald-700/60 bg-emerald-950/40 text-emerald-300';
      dot.className = 'w-2 h-2 rounded-full bg-emerald-400';
      text.innerText = '引擎已就绪 (快速生成模式)';
      
      if (data.idle_remaining_seconds > 0) {
        idleBox.classList.remove('hidden');
        idleText.innerText = `${formatSeconds(data.idle_remaining_seconds)} 后自动释放显存`;
      } else {
        idleBox.classList.add('hidden');
      }
    } else if (data.state === 'GENERATING') {
      badge.className = 'flex items-center space-x-2 px-3 py-1.5 rounded-full text-xs font-medium border border-sky-700/60 bg-sky-950/40 text-sky-300';
      dot.className = 'w-2 h-2 rounded-full bg-sky-400 animate-ping';
      text.innerText = '正在去噪生成中...';
      idleBox.classList.add('hidden');
    } else if (data.state === 'STARTING') {
      badge.className = 'flex items-center space-x-2 px-3 py-1.5 rounded-full text-xs font-medium border border-amber-700/60 bg-amber-950/40 text-amber-300';
      dot.className = 'w-2 h-2 rounded-full bg-amber-400 animate-pulse';
      text.innerText = '冷启动载入模型中...';
      idleBox.classList.add('hidden');
    } else { // STOPPED / STOPPING
      badge.className = 'flex items-center space-x-2 px-3 py-1.5 rounded-full text-xs font-medium border border-gray-700 bg-gray-800/80 text-gray-400';
      dot.className = 'w-2 h-2 rounded-full bg-gray-500';
      text.innerText = '已休眠 (0 显存占用)';
      idleBox.classList.add('hidden');
    }

  } catch (err) {
    console.error('fetchStatus error:', err);
  }
}

async function fetchTasks() {
  try {
    const res = await fetch('/api/tasks');
    if (!res.ok) return;
    const tasks = await res.json();

    const galleryList = document.getElementById('gallery-list');
    document.getElementById('gallery-count').innerText = `共 ${tasks.length} 个记录`;

    // Check if there's an active processing task
    const currentProcessing = tasks.find(t => t.status === 'PROCESSING' || t.status === 'QUEUED');
    const activeBox = document.getElementById('active-task-container');

    if (currentProcessing) {
      activeBox.classList.remove('hidden');
      document.getElementById('active-task-id').innerText = currentProcessing.task_id;
      document.getElementById('active-task-prompt').innerText = currentProcessing.prompt;

      if (!activeTaskStartTime && currentProcessing.started_at) {
        activeTaskStartTime = currentProcessing.started_at;
      }
      if (activeTaskStartTime) {
        const elapsed = Math.floor(Date.now() / 1000 - activeTaskStartTime);
        document.getElementById('active-task-elapsed').innerText = `已耗时: ${formatSeconds(elapsed)}`;
      }

      // Fetch live log
      const logRes = await fetch(`/api/tasks/${currentProcessing.task_id}/log?tail_lines=30`);
      if (logRes.ok) {
        const logContent = await logRes.text();
        const pre = document.getElementById('active-task-log');
        pre.innerText = logContent || '初始化引擎环境中...';
        pre.scrollTop = pre.scrollHeight;
      }
    } else {
      activeBox.classList.add('hidden');
      activeTaskStartTime = null;
    }

    // Render gallery
    if (tasks.length === 0) {
      galleryList.innerHTML = '<div class="text-center py-12 text-gray-500 text-sm">暂无生成的视频记录</div>';
      return;
    }

    galleryList.innerHTML = tasks.map(t => {
      const isDone = t.status === 'COMPLETED';
      const isFailed = t.status === 'FAILED';
      const createdStr = new Date(t.created_at * 1000).toLocaleString('zh-CN', { month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit' });

      return `
        <div class="bg-[#11161d] rounded-xl p-4 border border-gray-800 space-y-3 hover:border-gray-700 transition">
          <div class="flex items-center justify-between text-xs">
            <span class="font-mono text-gray-400 bg-gray-800/80 px-2 py-0.5 rounded">${t.task_id}</span>
            <span class="text-gray-500">${createdStr}</span>
          </div>

          <p class="text-xs text-gray-200 font-medium line-clamp-2">${t.prompt}</p>

          ${isDone ? `
            <div class="rounded-lg overflow-hidden border border-gray-800 bg-black aspect-video max-h-80 flex items-center justify-center">
              <video controls preload="metadata" class="w-full h-full object-contain">
                <source src="/api/tasks/${t.task_id}/video" type="video/mp4">
                您的浏览器不支持视频播放。
              </video>
            </div>
          ` : isFailed ? `
            <div class="p-3 bg-red-950/30 border border-red-800/40 rounded-lg text-xs text-red-400">
              ❌ 生成失败: ${t.error_message || '未知错误'}
            </div>
          ` : `
            <div class="p-4 bg-sky-950/20 border border-sky-800/30 rounded-lg text-xs text-sky-300 flex items-center space-x-2">
              <span class="animate-spin text-sm">🔄</span>
              <span>正在排队处理中...</span>
            </div>
          `}

          <div class="flex items-center justify-between pt-1 border-t border-gray-800/60 text-[11px] text-gray-400">
            <div>
              <span>${t.aspect_ratio}</span>
              <span class="mx-1.5">•</span>
              <span>${t.duration_seconds}秒</span>
              <span class="mx-1.5">•</span>
              <span>种子: ${t.seed}</span>
            </div>
            ${isDone ? `
              <a href="/api/tasks/${t.task_id}/video" download="${t.task_id}.mp4" class="text-sky-400 hover:text-sky-300 font-medium flex items-center space-x-1">
                <span>⬇️ 下载 MP4</span>
              </a>
            ` : ''}
          </div>
        </div>
      `;
    }).join('');

  } catch (err) {
    console.error('fetchTasks error:', err);
  }
}

async function submitTask(e) {
  e.preventDefault();
  const prompt = document.getElementById('input-prompt').value.trim();
  if (!prompt) return;

  const btn = document.getElementById('btn-submit-task');
  btn.disabled = true;
  btn.innerHTML = '<span>⏳ 正在提交...</span>';

  const payload = {
    prompt: prompt,
    aspect_ratio: document.getElementById('input-aspect-ratio').value,
    duration_seconds: parseInt(document.getElementById('input-duration').value),
    short_edge: parseInt(document.getElementById('input-short-edge').value),
    num_inference_steps: parseInt(document.getElementById('input-steps').value),
    seed: parseInt(document.getElementById('input-seed').value) || 42
  };

  try {
    const res = await fetch('/api/tasks', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload)
    });

    if (!res.ok) {
      const err = await res.json();
      alert(`提交失败: ${err.detail || '未知错误'}`);
      return;
    }

    // Refresh immediately
    await fetchTasks();
    await fetchStatus();
  } catch (err) {
    alert(`网络错误: ${err}`);
  } finally {
    btn.disabled = false;
    btn.innerHTML = '<span>🚀 提交并开始生成</span>';
  }
}

async function stopEngine() {
  if (!confirm('确定要立即释放 GPU 显存吗？这将优雅终止当前正在或闲置的推理引擎进程，将显存全部归还给服务器。')) {
    return;
  }
  try {
    const res = await fetch('/api/engine/stop', { method: 'POST' });
    if (res.ok) {
      await fetchStatus();
      alert('已成功触发显存释放！');
    }
  } catch (err) {
    alert(`操作失败: ${err}`);
  }
}

// Polling interval
fetchStatus();
fetchTasks();
setInterval(fetchStatus, 3000);
setInterval(fetchTasks, 4000);
