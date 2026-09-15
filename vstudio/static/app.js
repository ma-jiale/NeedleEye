/**
 * V Studio · 极简前端核心控制器
 * 落实“非必要勿增加实体”：单输入框、素材自驱动、真实排队反馈、稳定任务卡与防重绘
 */

let currentLockedTaskId = null;
let allTasksCache = [];
let firstFrameDataUrl = null;
let lastFrameDataUrl = null;
let isSubmitting = false;

// ==================== 1. 路由切换 ====================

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

  const baseBtnClass = 'w-full flex items-center justify-between px-3.5 py-2.5 rounded-xl text-sm transition';
  const activeClass = `${baseBtnClass} font-semibold bg-gray-100 text-gray-950`;
  const inactiveClass = `${baseBtnClass} font-medium text-gray-600 hover:text-gray-950 hover:bg-gray-50`;

  Object.keys(navBtns).forEach(key => {
    const btn = navBtns[key];
    if (btn) {
      btn.className = (key === target) ? activeClass : inactiveClass;
      const icon = btn.querySelector('svg');
      if (icon) {
        icon.className = `w-4 h-4 ${(key === target) ? 'text-gray-950' : 'text-gray-500'}`;
      }
    }
  });


  if (target === 'queue' || target === 'history') {
    pollTasks();
  }
}

// ==================== 2. 素材自驱动插槽交互 ====================

function triggerPickImage(type) {
  const input = document.getElementById(`file-${type}-input`);
  if (input) input.click();
}

function onImageSelected(event, type) {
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
      document.getElementById('thumb-first-img').src = dataUrl;
      document.getElementById('thumb-first-box').classList.remove('hidden');
      document.getElementById('btn-add-initial-image').classList.add('hidden');
      document.getElementById('thumbnails-strip').classList.remove('hidden');
      document.getElementById('input-prompt').placeholder = '描述希望画面如何运动、镜头如何变化。';
    } else {
      lastFrameDataUrl = dataUrl;
      document.getElementById('thumb-last-img').src = dataUrl;
      document.getElementById('thumb-last-box').classList.remove('hidden');
      document.getElementById('slot-add-last').classList.add('hidden');
    }
    validateMediaState();
  };
  reader.readAsDataURL(file);
}

function removeImage(type) {
  if (type === 'first') {
    firstFrameDataUrl = null;
    document.getElementById('file-first-input').value = '';
    document.getElementById('thumb-first-box').classList.add('hidden');
  } else {
    lastFrameDataUrl = null;
    document.getElementById('file-last-input').value = '';
    document.getElementById('thumb-last-box').classList.add('hidden');
    document.getElementById('slot-add-last').classList.remove('hidden');
  }

  validateMediaState();
}

function validateMediaState() {
  const errorMsg = document.getElementById('media-error-msg');
  const submitBtn = document.getElementById('btn-submit-task');
  const initialBtn = document.getElementById('btn-add-initial-image');
  const strip = document.getElementById('thumbnails-strip');

  // 若移除了首帧，但仍留有尾帧 -> 异常阻断态
  if (!firstFrameDataUrl && lastFrameDataUrl) {
    errorMsg.classList.remove('hidden');
    submitBtn.disabled = true;
    return false;
  }

  errorMsg.classList.add('hidden');

  // 若无任何图片 -> 恢复纯文本模式
  if (!firstFrameDataUrl && !lastFrameDataUrl) {
    strip.classList.add('hidden');
    initialBtn.classList.remove('hidden');
    document.getElementById('input-prompt').placeholder = '描述你想生成的视频，包括画面、动作和镜头变化。';
  } else {
    initialBtn.classList.add('hidden');
    strip.classList.remove('hidden');
  }

  submitBtn.disabled = false;
  return true;
}

// ==================== 3. 提示词填入防覆盖 ====================

function insertPromptIdea(text) {
  const input = document.getElementById('input-prompt');
  const currentVal = input.value.trim();

  if (!currentVal) {
    input.value = text;
  } else {
    if (confirm('是否用该提示词替换当前输入内容？\n点击“取消”将追加到当前内容末尾。')) {
      input.value = text;
    } else {
      input.value = currentVal + '，' + text;
    }
  }
  input.focus();
}

// ==================== 4. 提交创作任务 ====================

async function submitCreation() {
  if (isSubmitting) return;

  const promptInput = document.getElementById('input-prompt');
  const prompt = promptInput.value.trim();

  if (!prompt) {
    promptInput.focus();
    return;
  }

  if (!validateMediaState()) {
    return;
  }

  isSubmitting = true;
  const btn = document.getElementById('btn-submit-task');
  btn.disabled = true;

  const payload = {
    prompt: prompt,
    aspect_ratio: document.getElementById('param-aspect-ratio').value,
    duration_seconds: 4,
    short_edge: 768,
    num_inference_steps: 35,
    seed: Math.floor(Math.random() * 1000000)
  };

  try {
    const res = await fetch('/api/tasks', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload)
    });

    if (!res.ok) {
      const err = await res.json();
      alert(`提交未成功: ${err.detail || '未知错误'}`);
      isSubmitting = false;
      btn.disabled = false;
      return;
    }

    const task = await res.json();
    currentLockedTaskId = task.task_id;
    try { localStorage.setItem('vstudio_active_task', task.task_id); } catch(e){}

    // 展示并锁定单任务卡
    showTaskCard(task);
    await pollTasks();

  } catch (err) {
    alert(`网络连接异常: ${err}`);
  } finally {
    isSubmitting = false;
    btn.disabled = false;
  }
}

// ==================== 5. 单任务卡生命周期承接 ====================

function showTaskCard(task) {
  const card = document.getElementById('unified-task-card');
  card.classList.remove('hidden');

  document.getElementById('task-prompt-snippet').innerText = task.prompt;
  document.getElementById('task-progress-box').classList.remove('hidden');
  document.getElementById('task-player-box').classList.add('hidden');
  document.getElementById('task-error-box').classList.add('hidden');
  document.getElementById('task-stage-icon').innerText = '⏳';
  document.getElementById('task-stage-text').innerText = '任务已进入队列...';
}

async function cancelCurrentTask() {
  if (!currentLockedTaskId) return;
  if (!confirm('确定要取消此生成任务吗？')) return;

  try {
    const res = await fetch(`/api/tasks/${currentLockedTaskId}/cancel`, { method: 'POST' });
    if (res.ok) {
      await pollTasks();
    } else {
      const err = await res.json();
      alert(`取消失败: ${err.detail || '未知错误'}`);
    }
  } catch (err) {
    alert(`操作异常: ${err}`);
  }
}

async function retryCurrentTask() {
  if (!currentLockedTaskId) return;
  const task = allTasksCache.find(t => t.task_id === currentLockedTaskId);
  if (!task) return;

  document.getElementById('input-prompt').value = task.prompt;
  submitCreation();
}

function dismissTaskCard() {
  document.getElementById('unified-task-card').classList.add('hidden');
  currentLockedTaskId = null;
  try { localStorage.removeItem('vstudio_active_task'); } catch(e){}
}

function recreateFromCurrentTask() {
  if (!currentLockedTaskId) return;
  recreateFromTask(currentLockedTaskId);
}

function recreateFromTask(taskId) {
  const task = allTasksCache.find(t => t.task_id === taskId);
  if (!task) return;

  switchNav('create');
  document.getElementById('input-prompt').value = task.prompt;
  document.getElementById('param-aspect-ratio').value = task.aspect_ratio || '16:9';
  
  closeDetailModal();
  window.scrollTo({ top: 0, behavior: 'smooth' });
  document.getElementById('input-prompt').focus();
}

// ==================== 6. 后台轮询与状态机更新 ====================

async function pollTasks() {
  try {
    const res = await fetch('/api/tasks');
    if (!res.ok) {
      document.getElementById('connection-warning').classList.remove('hidden');
      return;
    }
    document.getElementById('connection-warning').classList.add('hidden');

    const tasks = await res.json();
    allTasksCache = tasks;

    const pending = tasks.filter(t => t.status === 'QUEUED' || t.status === 'PROCESSING');
    const completed = tasks.filter(t => t.status === 'COMPLETED');

    // 侧栏队列角标（仅在有待处理时显示）
    const badge = document.getElementById('queue-count-badge');
    if (pending.length > 0) {
      badge.classList.remove('hidden');
      badge.innerText = pending.length;
    } else {
      badge.classList.add('hidden');
    }

    // 自动恢复最近正在查看的任务
    if (!currentLockedTaskId) {
      try {
        const saved = localStorage.getItem('vstudio_active_task');
        if (saved && tasks.some(t => t.task_id === saved)) {
          currentLockedTaskId = saved;
        }
      } catch(e){}
    }

    // 如果还没有锁定任务，且当前有进行中任务，默认绑定最早的一个
    if (!currentLockedTaskId && pending.length > 0) {
      currentLockedTaskId = pending[0].task_id;
    }

    // 渲染创作页任务卡 (仅锁定当前任务，防跳动)
    if (currentLockedTaskId) {
      const lockedTask = tasks.find(t => t.task_id === currentLockedTaskId);
      if (lockedTask) {
        updateLockedTaskCard(lockedTask, pending);
      }
    }

    // 渲染最近作品 & 页面列表
    renderRecentWorks(completed.slice(0, 6));
    renderQueuePage(pending, tasks.filter(t => t.status === 'FAILED' || t.status === 'CANCELLED'));
    renderHistoryPage(completed);

  } catch (err) {
    document.getElementById('connection-warning').classList.remove('hidden');
  }
}

function updateLockedTaskCard(task, pendingTasks) {
  const card = document.getElementById('unified-task-card');
  card.classList.remove('hidden');

  document.getElementById('task-prompt-snippet').innerText = task.prompt;

  // 多任务队列引流提示
  const otherCount = pendingTasks.filter(t => t.task_id !== task.task_id).length;
  const linkOther = document.getElementById('link-other-tasks');
  if (otherCount > 0) {
    linkOther.classList.remove('hidden');
    linkOther.innerText = `另有 ${otherCount} 个任务在队列中 →`;
  } else {
    linkOther.classList.add('hidden');
  }

  const stageIcon = document.getElementById('task-stage-icon');
  const stageText = document.getElementById('task-stage-text');
  const progressBox = document.getElementById('task-progress-box');
  const playerBox = document.getElementById('task-player-box');
  const errorBox = document.getElementById('task-error-box');

  if (task.status === 'QUEUED') {
    // 真实排队文案
    const queueIndex = pendingTasks.findIndex(t => t.task_id === task.task_id);
    stageIcon.innerText = '⏳';
    stageText.innerText = queueIndex <= 0 ? '正在准备生成，轮到后会自动开始' : `前面还有 ${queueIndex} 个视频，轮到后会自动开始`;
    progressBox.classList.remove('hidden');
    playerBox.classList.add('hidden');
    errorBox.classList.add('hidden');
  } else if (task.status === 'PROCESSING') {
    // 正在生成（无虚假百分比）
    stageIcon.innerText = '✨';
    stageText.innerText = '正在生成视频...';
    progressBox.classList.remove('hidden');
    playerBox.classList.add('hidden');
    errorBox.classList.add('hidden');
  } else if (task.status === 'COMPLETED') {
    // 成片就地播放（防重绘）
    stageIcon.innerText = '🎬';
    stageText.innerText = '视频生成完成';
    progressBox.classList.add('hidden');
    errorBox.classList.add('hidden');
    playerBox.classList.remove('hidden');

    const player = document.getElementById('task-video-player');
    const videoSrc = `/api/tasks/${task.task_id}/video`;
    if (!player.src.endsWith(videoSrc)) {
      player.src = videoSrc;
    }

    const downloadBtn = document.getElementById('btn-task-download');
    downloadBtn.onclick = () => {
      const a = document.createElement('a');
      a.href = videoSrc;
      a.download = `V-Studio-${task.task_id}.mp4`;
      a.click();
    };
  } else if (task.status === 'FAILED') {
    stageIcon.innerText = '❌';
    stageText.innerText = '生成未成功';
    progressBox.classList.add('hidden');
    playerBox.classList.add('hidden');
    errorBox.classList.remove('hidden');
    document.getElementById('task-error-reason').innerText = task.error_message || '服务异常中断';
  } else if (task.status === 'CANCELLED') {
    stageIcon.innerText = '⏹';
    stageText.innerText = '任务已取消';
    progressBox.classList.add('hidden');
    playerBox.classList.add('hidden');
    errorBox.classList.remove('hidden');
    document.getElementById('task-error-reason').innerText = '已取消本次生成';
  }
}

// ==================== 7. 作品展示与详情弹层 ====================

function renderRecentWorks(tasks) {
  const container = document.getElementById('recent-works-grid');
  if (!container) return;

  if (tasks.length === 0) {
    container.innerHTML = `
      <div class="col-span-3 text-center py-12 text-gray-400 text-xs">
        生成的视频会保存在这里。
      </div>
    `;
    return;
  }

  container.innerHTML = tasks.map(t => {
    const timeStr = formatRelativeTime(t.created_at);
    return `
      <div onclick="openDetailModal('${t.task_id}')" class="bg-white rounded-2xl border border-gray-200/90 overflow-hidden card-shadow-hover transition cursor-pointer flex flex-col justify-between group">
        <div class="relative bg-black aspect-video flex items-center justify-center overflow-hidden">
          <video src="/api/tasks/${t.task_id}/video" preload="metadata" class="w-full h-full object-cover" muted onmouseover="this.play()" onmouseout="this.pause()"></video>
          <span class="absolute bottom-2 right-2 bg-black/60 backdrop-blur-xs text-white text-[10px] font-mono px-2 py-0.5 rounded-full">
            ${t.duration_seconds || 4}s
          </span>
        </div>
        <div class="p-3 space-y-1.5">
          <p class="text-xs font-semibold text-gray-900 line-clamp-1 leading-snug">${escapeHtml(t.prompt)}</p>
          <div class="flex items-center justify-between text-[11px] text-gray-400">
            <span>${timeStr}</span>
            <span class="text-gray-500 group-hover:text-black transition">查看 ›</span>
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
    container.innerHTML = '<div class="col-span-3 text-center py-16 text-gray-400 text-xs">生成的视频会保存在这里。</div>';
    return;
  }

  container.innerHTML = tasks.map(t => {
    const timeStr = formatRelativeTime(t.created_at);
    return `
      <div onclick="openDetailModal('${t.task_id}')" class="bg-white rounded-2xl border border-gray-200 overflow-hidden card-shadow-hover transition cursor-pointer p-3 space-y-2.5">
        <div class="rounded-xl overflow-hidden bg-black aspect-video flex items-center justify-center">
          <video src="/api/tasks/${t.task_id}/video" preload="metadata" class="w-full h-full object-cover" muted></video>
        </div>
        <div class="space-y-1">
          <p class="text-xs font-semibold text-gray-900 line-clamp-2 leading-relaxed">${escapeHtml(t.prompt)}</p>
          <div class="flex items-center justify-between text-[11px] text-gray-400 pt-1 border-t border-gray-100">
            <span>${timeStr}</span>
            <span class="font-mono">${t.aspect_ratio || '16:9'}</span>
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
              ${isProcessing ? '正在生成' : `等待中 #${idx + 1}`}
            </span>
          </div>
          <p class="text-xs text-gray-800 font-medium line-clamp-1 max-w-xl">${escapeHtml(t.prompt)}</p>
        </div>
        <button onclick="cancelTask('${t.task_id}')" class="text-xs text-gray-400 hover:text-red-500 border border-gray-200 hover:border-red-200 px-3 py-1.5 rounded-full transition">
          取消
        </button>
      </div>
    `;
  });

  finishedOrFailed.slice(0, 5).forEach(t => {
    const isFailed = t.status === 'FAILED';
    html += `
      <div class="bg-white/70 rounded-2xl border border-gray-200 p-3.5 flex items-center justify-between text-xs opacity-70">
        <p class="text-gray-600 line-clamp-1 max-w-md">${escapeHtml(t.prompt)} - <span class="${isFailed ? 'text-red-500' : 'text-gray-500'}">${isFailed ? (t.error_message || '失败') : '已取消'}</span></p>
        <button onclick="recreateFromTask('${t.task_id}')" class="text-gray-500 hover:text-black">再次创作</button>
      </div>
    `;
  });

  container.innerHTML = html;
}

// ==================== 8. 详情弹层与播放 ====================

function openDetailModal(taskId) {
  const task = allTasksCache.find(t => t.task_id === taskId);
  if (!task) return;

  const modal = document.getElementById('modal-video-detail');
  const player = document.getElementById('modal-detail-player');
  const promptEl = document.getElementById('modal-detail-prompt');
  const timeEl = document.getElementById('modal-detail-time');
  const downloadBtn = document.getElementById('modal-btn-download');
  const recreateBtn = document.getElementById('modal-btn-recreate');
  const deleteBtn = document.getElementById('modal-btn-delete');

  const videoUrl = `/api/tasks/${task.task_id}/video`;
  player.src = videoUrl;
  promptEl.innerText = task.prompt;
  timeEl.innerText = formatRelativeTime(task.created_at);

  downloadBtn.onclick = () => {
    const a = document.createElement('a');
    a.href = videoUrl;
    a.download = `V-Studio-${task.task_id}.mp4`;
    a.click();
  };

  recreateBtn.onclick = () => recreateFromTask(task.task_id);

  deleteBtn.onclick = async () => {
    if (!confirm('确定要删除该作品吗？')) return;
    try {
      const res = await fetch(`/api/tasks/${task.task_id}`, { method: 'DELETE' });
      if (res.ok) {
        closeDetailModal();
        await pollTasks();
      }
    } catch(e) {}
  };

  modal.classList.remove('hidden');
}

function closeDetailModal() {
  const modal = document.getElementById('modal-video-detail');
  const player = document.getElementById('modal-detail-player');
  if (player) player.pause();
  modal.classList.add('hidden');
}

async function cancelTask(taskId) {
  if (!confirm(`确定要取消此任务吗？`)) return;
  try {
    const res = await fetch(`/api/tasks/${taskId}/cancel`, { method: 'POST' });
    if (res.ok) {
      await pollTasks();
    }
  } catch (err) {}
}

// ==================== 9. 工具函数 ====================

function formatRelativeTime(timestamp) {
  if (!timestamp) return '';
  const now = Date.now() / 1000;
  const diff = now - timestamp;
  if (diff < 60) return '刚刚';
  if (diff < 3600) return `${Math.floor(diff / 60)} 分钟前`;
  if (diff < 86400) return `${Math.floor(diff / 3600)} 小时前`;
  return new Date(timestamp * 1000).toLocaleDateString('zh-CN', { month: 'numeric', day: 'numeric' });
}

function escapeHtml(str) {
  if (!str) return '';
  return str.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;").replace(/'/g, "&#039;");
}

// 快捷键支持 (Ctrl + Enter 提交)
document.addEventListener('keydown', (e) => {
  if ((e.ctrlKey || e.metaKey) && e.key === 'Enter') {
    submitCreation();
  }
});

// 启动轮询
pollTasks();
setInterval(pollTasks, 3000);
