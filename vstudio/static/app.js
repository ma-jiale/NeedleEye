/**
 * V Studio · 前端核心控制器
 * 对齐即梦浅色视觉基准，支持四态流转、无感刷新与后台调度
 */

let activeTaskId = null;
let activeTaskStartTime = null;
let currentPreviewMode = 'live'; // 'live', 'blank', 'frames', 'generating', 'completed'
let allTasksCache = [];
let firstFrameDataUrl = null;
let lastFrameDataUrl = null;

// ==================== 1. 路由与视图切换 ====================

function switchNav(target) {
  const views = {
    create: document.getElementById('view-create'),
    queue: document.getElementById('view-queue'),
    history: document.getElementById('view-history')
  };

  const navBtns = {
    create: document.getElementById('nav-create'),
    queue: document.getElementById('nav-queue'),
    history: document.getElementById('nav-history')
  };

  Object.keys(views).forEach(key => {
    if (views[key]) {
      if (key === target) {
        views[key].classList.remove('hidden');
      } else {
        views[key].classList.add('hidden');
      }
    }
  });

  Object.keys(navBtns).forEach(key => {
    if (navBtns[key]) {
      if (key === target) {
        navBtns[key].className = 'w-full flex items-center space-x-3 px-3.5 py-2.5 rounded-xl text-sm font-semibold bg-gray-100 text-gray-950 transition';
      } else {
        navBtns[key].className = 'w-full flex items-center justify-between px-3.5 py-2.5 rounded-xl text-sm font-medium text-gray-600 hover:text-gray-950 hover:bg-gray-50 transition';
      }
    }
  });

  if (target === 'queue' || target === 'history') {
    fetchTasks();
  }
}

// ==================== 2. 创作模式切换 (文字生成 / 首尾帧) ====================

function setCreationMode(mode) {
  const btnText = document.getElementById('tab-mode-text');
  const btnFrames = document.getElementById('tab-mode-frames');
  const panelText = document.getElementById('panel-text-mode');
  const panelFrames = document.getElementById('panel-frames-mode');

  if (mode === 'text') {
    btnText.className = 'px-6 py-2 rounded-full text-xs font-semibold bg-[#111111] text-white shadow-sm transition-all duration-200';
    btnFrames.className = 'px-6 py-2 rounded-full text-xs font-medium text-gray-600 hover:text-gray-950 transition-all duration-200';
    panelText.classList.remove('hidden');
    panelFrames.classList.add('hidden');
  } else {
    btnFrames.className = 'px-6 py-2 rounded-full text-xs font-semibold bg-[#111111] text-white shadow-sm transition-all duration-200';
    btnText.className = 'px-6 py-2 rounded-full text-xs font-medium text-gray-600 hover:text-gray-950 transition-all duration-200';
    panelText.classList.add('hidden');
    panelFrames.classList.remove('hidden');
  }
}

// ==================== 3. 图片上传插槽处理 (首帧 / 尾帧) ====================

function triggerImageUpload(type) {
  if (type === 'first' && document.getElementById('panel-text-mode').classList.contains('hidden') === false) {
    // 点击文字模式左侧参考内容，无缝切入首尾帧模式
    setCreationMode('frames');
  }
  const input = document.getElementById(`file-${type}-frame`);
  if (input) input.click();
}

function handleFileSelected(event, type) {
  const file = event.target.files[0];
  if (!file) return;

  if (file.size > 15 * 1024 * 1024) {
    alert('图片大小超出 15MB 限制，请上传压缩后的图片。');
    return;
  }

  const reader = new FileReader();
  reader.onload = (e) => {
    const dataUrl = e.target.result;
    if (type === 'first') {
      firstFrameDataUrl = dataUrl;
      document.getElementById('img-first-preview').src = dataUrl;
      document.getElementById('preview-first-box').classList.remove('hidden');
      document.getElementById('placeholder-first-box').classList.add('hidden');
    } else {
      lastFrameDataUrl = dataUrl;
      document.getElementById('img-last-preview').src = dataUrl;
      document.getElementById('preview-last-box').classList.remove('hidden');
      document.getElementById('placeholder-last-box').classList.add('hidden');
    }
  };
  reader.readAsDataURL(file);
}

function removeFrame(event, type) {
  event.stopPropagation();
  if (type === 'first') {
    firstFrameDataUrl = null;
    document.getElementById('file-first-frame').value = '';
    document.getElementById('preview-first-box').classList.add('hidden');
    document.getElementById('placeholder-first-box').classList.remove('hidden');
  } else {
    lastFrameDataUrl = null;
    document.getElementById('file-last-frame').value = '';
    document.getElementById('preview-last-box').classList.add('hidden');
    document.getElementById('placeholder-last-box').classList.remove('hidden');
  }
}

// ==================== 4. 参数与提示词工具 ====================

function toggleAdvancedSettings() {
  const menu = document.getElementById('menu-advanced-settings');
  menu.classList.toggle('hidden');
}

function randomizeSeed() {
  const seed = Math.floor(Math.random() * 1000000);
  document.getElementById('param-seed').value = seed;
}

function applyPromptIdea(text) {
  const isFrameMode = !document.getElementById('panel-frames-mode').classList.contains('hidden');
  if (isFrameMode) {
    document.getElementById('input-prompt-frames').value = text;
    document.getElementById('input-prompt-frames').focus();
  } else {
    document.getElementById('input-prompt').value = text;
    document.getElementById('input-prompt').focus();
  }
}

function formatSeconds(seconds) {
  const m = Math.floor(seconds / 60);
  const s = Math.floor(seconds % 60);
  return `${m.toString().padStart(2, '0')}:${s.toString().padStart(2, '0')}`;
}

// ==================== 5. 系统状态与后台轮询 ====================

async function fetchStatus() {
  if (currentPreviewMode !== 'live') return;

  try {
    const res = await fetch('/api/status');
    if (!res.ok) return;
    const data = await res.json();

    const dot = document.getElementById('engine-status-dot');
    const text = document.getElementById('engine-status-text');
    const pill = document.getElementById('engine-status-pill');

    if (data.state === 'BUSY' || data.state === 'GENERATING') {
      dot.className = 'w-2 h-2 rounded-full bg-blue-500 animate-ping';
      text.innerText = 'MiniMax-H3 去噪中...';
      pill.className = 'flex items-center space-x-2 px-3 py-1 rounded-full text-xs font-semibold bg-blue-50 text-blue-700 border border-blue-200 shadow-xs';
    } else if (data.state === 'STARTING') {
      dot.className = 'w-2 h-2 rounded-full bg-amber-500 animate-pulse';
      text.innerText = '正在初始化模型权重...';
      pill.className = 'flex items-center space-x-2 px-3 py-1 rounded-full text-xs font-semibold bg-amber-50 text-amber-700 border border-amber-200 shadow-xs';
    } else if (data.state === 'STOPPING') {
      dot.className = 'w-2 h-2 rounded-full bg-amber-400';
      text.innerText = '正在释放 GPU 显存...';
      pill.className = 'flex items-center space-x-2 px-3 py-1 rounded-full text-xs font-medium bg-gray-50 text-gray-600 border border-gray-200';
    } else {
      dot.className = 'w-2 h-2 rounded-full bg-emerald-500';
      text.innerText = '引擎就绪 · 0 显存占用';
      pill.className = 'flex items-center space-x-2 px-3 py-1 rounded-full text-xs font-medium bg-white/90 text-gray-700 border border-gray-200/80 shadow-xs';
    }

    if (data.gpu && data.gpu.available) {
      document.getElementById('modal-gpu-info').innerText = `${data.gpu.name} · 已用: ${(data.gpu.used_mb / 1024).toFixed(1)} / ${(data.gpu.total_mb / 1024).toFixed(1)} GiB (${data.gpu.util_percent || 0}% 负载)`;
    }
  } catch (err) {
    console.warn('fetchStatus error:', err);
  }
}

async function fetchTasks() {
  if (currentPreviewMode !== 'live') return;

  try {
    const res = await fetch('/api/tasks');
    if (!res.ok) return;
    const tasks = await res.json();
    allTasksCache = tasks;

    // Badges update
    const pendingTasks = tasks.filter(t => t.status === 'QUEUED' || t.status === 'PROCESSING');
    const completedTasks = tasks.filter(t => t.status === 'COMPLETED');
    
    const queueBadge = document.getElementById('queue-count-badge');
    if (pendingTasks.length > 0) {
      queueBadge.classList.remove('hidden');
      queueBadge.innerText = pendingTasks.length;
    } else {
      queueBadge.classList.add('hidden');
    }

    const historyBadge = document.getElementById('history-count-badge');
    historyBadge.innerText = completedTasks.length;
    const historyTotal = document.getElementById('history-total-count');
    if (historyTotal) historyTotal.innerText = `共 ${completedTasks.length} 个视频`;

    // Active Task Card on Creation Page (生成中状态)
    const currentActive = tasks.find(t => t.status === 'PROCESSING' || t.status === 'QUEUED');
    const activeBox = document.getElementById('active-task-container');

    if (currentActive) {
      activeTaskId = currentActive.task_id;
      activeBox.classList.remove('hidden');

      document.getElementById('active-task-id').innerText = currentActive.task_id;
      document.getElementById('active-prompt-display').innerText = currentActive.prompt;

      if (!activeTaskStartTime && currentActive.started_at) {
        activeTaskStartTime = currentActive.started_at;
      }
      if (activeTaskStartTime) {
        const elapsed = Math.floor(Date.now() / 1000 - activeTaskStartTime);
        document.getElementById('active-elapsed-time').innerText = `耗时: ${formatSeconds(elapsed)}`;
      } else {
        document.getElementById('active-elapsed-time').innerText = '排队中';
      }

      // Show Generating UI, hide completed UI
      document.getElementById('active-generating-box').classList.remove('hidden');
      document.getElementById('active-completed-box').classList.add('hidden');

      const statusBadge = document.getElementById('active-badge-status');
      const statusText = document.getElementById('active-text-status');

      if (currentActive.status === 'QUEUED') {
        statusBadge.className = 'px-3 py-1 rounded-full text-xs font-semibold bg-amber-50 text-amber-700 flex items-center space-x-1.5';
        statusText.innerText = '排队等待处理中 (#1)';
        document.getElementById('active-step-desc').innerText = '等待 GPU 引擎空闲调度...';
        document.getElementById('active-step-counter').innerText = '排队中';
        document.getElementById('active-progress-bar').style.width = '15%';
      } else {
        statusBadge.className = 'px-3 py-1 rounded-full text-xs font-semibold bg-blue-50 text-blue-700 flex items-center space-x-1.5';
        statusText.innerText = '正在执行去噪生成...';
        document.getElementById('active-step-desc').innerText = 'MiniMax-H3 FL2VA 正在流式推理...';
        document.getElementById('active-step-counter').innerText = `${currentActive.progress || 35}%`;
        document.getElementById('active-progress-bar').style.width = `${currentActive.progress || 35}%`;
      }

      // Live Log fetching
      const logRes = await fetch(`/api/tasks/${currentActive.task_id}/log?tail_lines=25`);
      if (logRes.ok) {
        const logContent = await logRes.text();
        document.getElementById('active-task-log-text').innerText = logContent || '正在准备推理环境...';
      }
    } else {
      // If there is no active generating task, check if the previously active task just finished
      if (activeTaskId) {
        const finishedTask = tasks.find(t => t.task_id === activeTaskId && t.status === 'COMPLETED');
        if (finishedTask) {
          renderCompletedStateOnCard(finishedTask);
        } else {
          activeBox.classList.add('hidden');
        }
      }
    }

    // Render Recent Works (Creation Page) & History Grid (History Page)
    renderRecentWorks(completedTasks.slice(0, 6));
    renderQueuePage(pendingTasks, tasks.filter(t => t.status === 'FAILED' || t.status === 'CANCELLED'));
    renderHistoryPage(completedTasks);

  } catch (err) {
    console.warn('fetchTasks error:', err);
  }
}

// ==================== 6. 渲染方法 (组件与播放器安全挂载) ====================

function renderRecentWorks(tasks) {
  const container = document.getElementById('recent-works-grid');
  if (!container) return;

  if (tasks.length === 0) {
    container.innerHTML = `
      <div class="col-span-3 text-center py-10 bg-white rounded-2xl border border-gray-100 text-gray-400 text-xs">
        暂无已完成的生成作品，快在上方输入提示词开始创作吧！
      </div>
    `;
    return;
  }

  container.innerHTML = tasks.map(t => {
    const createdStr = new Date(t.created_at * 1000).toLocaleTimeString('zh-CN', { hour: '2-digit', minute: '2-digit' });
    return `
      <div class="bg-white rounded-2xl border border-gray-200/90 overflow-hidden card-shadow-hover transition group flex flex-col justify-between">
        <div class="relative bg-black aspect-video flex items-center justify-center overflow-hidden">
          <video src="/api/tasks/${t.task_id}/video" preload="metadata" class="w-full h-full object-cover" muted onmouseover="this.play()" onmouseout="this.pause()"></video>
          <div class="absolute top-2 right-2 bg-black/60 backdrop-blur-xs text-white text-[10px] font-mono px-2 py-0.5 rounded-full">
            ${t.duration_seconds || 4}s · ${t.aspect_ratio || '16:9'}
          </div>
        </div>
        <div class="p-3.5 space-y-2">
          <p class="text-xs font-semibold text-gray-800 line-clamp-2 leading-snug" title="${t.prompt}">${escapeHtml(t.prompt)}</p>
          <div class="flex items-center justify-between text-[11px] text-gray-400 pt-1 border-t border-gray-100">
            <span>${createdStr}</span>
            <div class="flex items-center space-x-2">
              <button onclick="reuseTaskParams('${t.task_id}')" class="text-gray-600 hover:text-black font-medium">复用</button>
              <a href="/api/tasks/${t.task_id}/video" download="${t.task_id}.mp4" class="text-blue-600 hover:text-blue-800 font-medium">下载</a>
            </div>
          </div>
        </div>
      </div>
    `;
  }).join('');
}

function renderHistoryPage(tasks) {
  const container = document.getElementById('history-page-grid');
  if (!container) return;

  if (tasks.length === 0) {
    container.innerHTML = '<div class="col-span-3 text-center py-16 text-gray-400 text-sm">暂无历史作品记录</div>';
    return;
  }

  container.innerHTML = tasks.map(t => {
    const createdStr = new Date(t.created_at * 1000).toLocaleString('zh-CN', { month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit' });
    return `
      <div class="bg-white rounded-2xl border border-gray-200 overflow-hidden card-shadow space-y-3 p-3">
        <div class="rounded-xl overflow-hidden bg-black aspect-video flex items-center justify-center">
          <video controls preload="metadata" class="w-full h-full object-contain">
            <source src="/api/tasks/${t.task_id}/video" type="video/mp4">
          </video>
        </div>
        <div class="space-y-1.5 px-1">
          <div class="flex items-center justify-between text-xs text-gray-400 font-mono">
            <span>${t.task_id}</span>
            <span>${createdStr}</span>
          </div>
          <p class="text-xs font-medium text-gray-800 line-clamp-2 leading-relaxed">${escapeHtml(t.prompt)}</p>
          <div class="flex items-center justify-between pt-2 border-t border-gray-100 text-xs">
            <span class="text-gray-500 font-mono text-[11px]">${t.aspect_ratio} · ${t.duration_seconds}s · Seed:${t.seed}</span>
            <div class="flex items-center space-x-2">
              <button onclick="reuseTaskParams('${t.task_id}')" class="px-2.5 py-1 rounded-lg bg-gray-100 hover:bg-gray-200 text-gray-700 font-medium transition text-xs">复用</button>
              <a href="/api/tasks/${t.task_id}/video" download="${t.task_id}.mp4" class="px-2.5 py-1 rounded-lg bg-black text-white hover:bg-gray-800 font-medium transition text-xs">下载</a>
            </div>
          </div>
        </div>
      </div>
    `;
  }).join('');
}

function renderQueuePage(pending, finishedOrFailed) {
  const container = document.getElementById('queue-page-list');
  if (!container) return;

  if (pending.length === 0 && finishedOrFailed.length === 0) {
    container.innerHTML = '<div class="text-center py-12 bg-white rounded-2xl border border-gray-200 text-gray-400 text-xs">当前没有排队或执行中的任务</div>';
    return;
  }

  let html = '';
  pending.forEach((t, idx) => {
    const isProcessing = t.status === 'PROCESSING';
    html += `
      <div class="bg-white rounded-2xl border ${isProcessing ? 'border-blue-400 shadow-sm' : 'border-gray-200'} p-4 flex items-center justify-between">
        <div class="space-y-1">
          <div class="flex items-center space-x-2">
            <span class="px-2 py-0.5 rounded text-[11px] font-bold ${isProcessing ? 'bg-blue-100 text-blue-700' : 'bg-amber-100 text-amber-700'}">
              ${isProcessing ? '执行中' : `排队 #${idx + 1}`}
            </span>
            <span class="font-mono text-xs text-gray-500">${t.task_id}</span>
          </div>
          <p class="text-xs text-gray-800 font-medium line-clamp-1 max-w-xl">${escapeHtml(t.prompt)}</p>
        </div>
        <button onclick="cancelTask('${t.task_id}')" class="text-xs text-red-500 hover:text-red-700 border border-red-200 hover:bg-red-50 px-3 py-1.5 rounded-full transition font-medium">
          取消
        </button>
      </div>
    `;
  });

  finishedOrFailed.slice(0, 5).forEach(t => {
    const isFailed = t.status === 'FAILED';
    html += `
      <div class="bg-white/80 rounded-2xl border border-gray-200 p-3.5 flex items-center justify-between text-xs opacity-75">
        <div class="space-y-1">
          <div class="flex items-center space-x-2">
            <span class="px-2 py-0.5 rounded text-[10px] font-medium ${isFailed ? 'bg-red-100 text-red-700' : 'bg-gray-100 text-gray-600'}">
              ${isFailed ? '失败' : '已取消'}
            </span>
            <span class="font-mono text-gray-400">${t.task_id}</span>
          </div>
          <p class="text-gray-600 line-clamp-1 max-w-md">${escapeHtml(t.prompt)} - <span class="text-red-500">${t.error_message || ''}</span></p>
        </div>
      </div>
    `;
  });

  container.innerHTML = html;
}

// ==================== 7. 任务提交与操作 ====================

async function handleTaskSubmit() {
  const isFrameMode = !document.getElementById('panel-frames-mode').classList.contains('hidden');
  const promptInput = isFrameMode ? document.getElementById('input-prompt-frames') : document.getElementById('input-prompt');
  const prompt = promptInput.value.trim();

  if (!prompt) {
    alert('请输入提示词描述！');
    promptInput.focus();
    return;
  }

  if (isFrameMode && !firstFrameDataUrl) {
    alert('首尾帧模式需要至少上传首帧图片！');
    return;
  }

  const btn = document.getElementById('btn-submit-task');
  btn.disabled = true;

  const payload = {
    prompt: prompt,
    aspect_ratio: document.getElementById('param-aspect-ratio').value,
    duration_seconds: parseInt(document.getElementById('param-duration').value),
    short_edge: 768,
    num_inference_steps: parseInt(document.getElementById('param-steps').value),
    seed: parseInt(document.getElementById('param-seed').value) || 42
  };

  try {
    const res = await fetch('/api/tasks', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload)
    });

    if (!res.ok) {
      const err = await res.json();
      alert(`创建任务失败: ${err.detail || '未知错误'}`);
      btn.disabled = false;
      return;
    }

    const task = await res.json();
    activeTaskId = task.task_id;
    activeTaskStartTime = Date.now() / 1000;

    // Smooth scroll to active task container
    const activeBox = document.getElementById('active-task-container');
    activeBox.classList.remove('hidden');
    document.getElementById('active-generating-box').classList.remove('hidden');
    document.getElementById('active-completed-box').classList.add('hidden');
    document.getElementById('active-task-id').innerText = task.task_id;
    document.getElementById('active-prompt-display').innerText = task.prompt;
    document.getElementById('active-text-status').innerText = '排队入队成功...';

    await fetchTasks();
    await fetchStatus();
  } catch (err) {
    alert(`网络异常: ${err}`);
  } finally {
    btn.disabled = false;
  }
}

async function cancelActiveTask() {
  if (!activeTaskId) return;
  await cancelTask(activeTaskId);
}

async function cancelTask(taskId) {
  if (!confirm(`确定要取消任务 ${taskId} 吗？`)) return;
  try {
    const res = await fetch(`/api/tasks/${taskId}/cancel`, { method: 'POST' });
    if (res.ok) {
      await fetchTasks();
      await fetchStatus();
    } else {
      const err = await res.json();
      alert(`取消失败: ${err.detail || '未知错误'}`);
    }
  } catch (err) {
    alert(`操作异常: ${err}`);
  }
}

function reuseTaskParams(taskId) {
  const task = allTasksCache.find(t => t.task_id === taskId);
  if (!task) return;

  switchNav('create');
  document.getElementById('input-prompt').value = task.prompt;
  document.getElementById('param-aspect-ratio').value = task.aspect_ratio || '16:9';
  document.getElementById('param-duration').value = task.duration_seconds || 4;
  if (task.num_inference_steps) {
    document.getElementById('param-steps').value = task.num_inference_steps;
    document.getElementById('label-steps-val').innerText = task.num_inference_steps;
  }
  if (task.seed !== undefined) {
    document.getElementById('param-seed').value = task.seed;
  }

  window.scrollTo({ top: 0, behavior: 'smooth' });
}

function reuseActiveParams() {
  if (activeTaskId) {
    reuseTaskParams(activeTaskId);
  }
}

function closeActiveTaskCard() {
  document.getElementById('active-task-container').classList.add('hidden');
  activeTaskId = null;
}

function toggleActiveLogDrawer() {
  const drawer = document.getElementById('active-log-drawer');
  const arrow = document.getElementById('active-log-drawer-arrow');
  drawer.classList.toggle('hidden');
  arrow.innerText = drawer.classList.contains('hidden') ? '▸' : '▾';
}

async function stopEngine() {
  if (!confirm('确定要立即释放 GPU 显存吗？这将安全终止推理进程并将显存回落至底噪。')) return;
  try {
    const res = await fetch('/api/engine/stop', { method: 'POST' });
    if (res.ok) {
      alert('已触发释放显存！');
      await fetchStatus();
      await fetchTasks();
    }
  } catch (err) {
    alert(`操作异常: ${err}`);
  }
}

function toggleSettingsModal() {
  const modal = document.getElementById('modal-settings');
  modal.classList.toggle('hidden');
}

async function saveSettings() {
  const val = parseInt(document.getElementById('setting-idle-timeout').value);
  if (!val || val < 60) {
    alert('超时时间不能小于 60 秒');
    return;
  }
  try {
    const res = await fetch('/api/engine/config', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ timeout_seconds: val })
    });
    if (res.ok) {
      document.getElementById('sidebar-idle-info').innerText = `${Math.round(val / 60)}m`;
      toggleSettingsModal();
    }
  } catch (err) {
    alert(`保存失败: ${err}`);
  }
}

function escapeHtml(str) {
  if (!str) return '';
  return str.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;").replace(/'/g, "&#039;");
}

function renderCompletedStateOnCard(task) {
  const activeBox = document.getElementById('active-task-container');
  activeBox.classList.remove('hidden');

  document.getElementById('active-generating-box').classList.add('hidden');
  document.getElementById('active-completed-box').classList.remove('hidden');

  document.getElementById('active-badge-status').className = 'px-3 py-1 rounded-full text-xs font-semibold bg-emerald-50 text-emerald-700 flex items-center space-x-1.5';
  document.getElementById('active-text-status').innerText = '生成完成！';
  document.getElementById('active-task-id').innerText = task.task_id;
  document.getElementById('active-prompt-display').innerText = task.prompt;

  const player = document.getElementById('active-video-player');
  const videoUrl = `/api/tasks/${task.task_id}/video`;
  if (player.src !== videoUrl) {
    player.src = videoUrl;
  }

  const downloadBtn = document.getElementById('btn-active-download');
  downloadBtn.onclick = () => {
    const a = document.createElement('a');
    a.href = videoUrl;
    a.download = `${task.task_id}.mp4`;
    a.click();
  };
}

// ==================== 8. 状态设计确认与快速预览模式 ====================

function previewDesignState(state) {
  currentPreviewMode = state;

  // Highlight preview switcher buttons
  ['blank', 'frames', 'generating', 'completed', 'live'].forEach(s => {
    const btn = document.getElementById(`preview-btn-${s}`);
    if (btn) {
      if (s === state) {
        btn.className = 'px-3 py-1 rounded-full font-semibold bg-black text-white transition';
      } else {
        btn.className = 'px-3 py-1 rounded-full font-medium transition text-gray-700 hover:bg-gray-100';
      }
    }
  });

  switchNav('create');

  if (state === 'blank') {
    // 状态 1: 空白首页
    setCreationMode('text');
    document.getElementById('input-prompt').value = '';
    document.getElementById('active-task-container').classList.add('hidden');
  } else if (state === 'frames') {
    // 状态 2: 首尾帧输入
    setCreationMode('frames');
    document.getElementById('input-prompt-frames').value = '两只小鸟在树梢对视鸣叫，镜头平滑拉远环绕，阳光透过树叶闪烁微光';
    document.getElementById('active-task-container').classList.add('hidden');
    // Sample frame preview
    firstFrameDataUrl = "data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' width='400' height='225' viewBox='0 0 400 225'%3E%3Crect width='400' height='225' fill='%2338bdf8'/%3E%3Ctext x='50%25' y='50%25' dominant-baseline='middle' text-anchor='middle' font-family='sans-serif' font-size='18' fill='%23ffffff'%3E首帧图片示例 (Frame 0)%3C/text%3E%3C/svg%3E";
    document.getElementById('img-first-preview').src = firstFrameDataUrl;
    document.getElementById('preview-first-box').classList.remove('hidden');
    document.getElementById('placeholder-first-box').classList.add('hidden');
  } else if (state === 'generating') {
    // 状态 3: 生成中
    setCreationMode('text');
    document.getElementById('input-prompt').value = '赛博朋克雨夜繁华街道，霓虹倒影，电影级柔和光影，4k画质超逼真';
    const activeBox = document.getElementById('active-task-container');
    activeBox.classList.remove('hidden');
    document.getElementById('active-generating-box').classList.remove('hidden');
    document.getElementById('active-completed-box').classList.add('hidden');

    document.getElementById('active-badge-status').className = 'px-3 py-1 rounded-full text-xs font-semibold bg-blue-50 text-blue-700 flex items-center space-x-1.5';
    document.getElementById('active-text-status').innerText = '正在执行去噪生成...';
    document.getElementById('active-task-id').innerText = 'run-6c1b8c4ecfad';
    document.getElementById('active-prompt-display').innerText = '赛博朋克雨夜繁华街道，霓虹倒影，电影级柔和光影，4k画质超逼真';
    document.getElementById('active-elapsed-time').innerText = '耗时: 02:45';
    document.getElementById('active-step-desc').innerText = 'MiniMax-H3 去噪第 18 / 35 步...';
    document.getElementById('active-step-counter').innerText = '52%';
    document.getElementById('active-progress-bar').style.width = '52%';
    document.getElementById('active-task-log-text').innerText = '[2026-09-15 17:28:10] sglang.engine: Layerwise offloading 4 layers on H200\n[2026-09-15 17:28:15] Denoising step 18/35 (ETA: 120s)\n[2026-09-15 17:28:20] Peak VRAM: 18.2 GiB (Safe mode)';
  } else if (state === 'completed') {
    // 状态 4: 生成完成就地播放
    setCreationMode('text');
    document.getElementById('input-prompt').value = '一只小橘猫漫步在落日余晖的海滩上，微风拂动毛发，电影级柔和光影';
    renderCompletedStateOnCard({
      task_id: 'run-kRWD1b1P',
      prompt: '一只小橘猫漫步在落日余晖的海滩上，微风拂动毛发，电影级柔和光影'
    });
  } else {
    // 实时模式
    fetchStatus();
    fetchTasks();
  }
}

// 快捷键支持 (Ctrl + Enter 提交)
document.addEventListener('keydown', (e) => {
  if ((e.ctrlKey || e.metaKey) && e.key === 'Enter') {
    handleTaskSubmit();
  }
});

// 初始化启动
fetchStatus();
fetchTasks();
setInterval(fetchStatus, 3000);
setInterval(fetchTasks, 4000);
