/**
 * V Studio · 极简前端核心控制器
 * 落实“非必要勿增加实体”：单输入框、素材自驱动、真实排队反馈、稳定任务卡与账户会话隔离
 */

let currentUser = null;
let hasDismissedLogin = false;
let currentLockedTaskId = null;
let allTasksCache = [];
let firstFrameDataUrl = null;
let lastFrameDataUrl = null;
let firstFrameId = null;
let lastFrameId = null;
let firstFrameFile = null;
let lastFrameFile = null;
let isSubmitting = false;
let taskCardDismissed = false;
let taskPollInFlight = false;

// 引擎状态缓存（用于区分「模型加载中」与「正在生成」）
let engineStatus = null;
let prevEngineState = null;
// 任务状态跃迁记录（用于生成完成/失败提醒，首次见到的任务不通知）
let trackedTaskStates = {};

const LOAD_EXPECT_SECONDS = 30 * 60; // 加载预计上限 30 分钟，用于估算进度条

// ==================== 1. 账户认证与弹窗状态机 ====================

async function checkAuth(isInitial = false) {
  try {
    const res = await fetch('api/auth/me');
    if (res.ok) {
      const data = await res.json();
      currentUser = data.user;
      updateAuthUI();
      await pollTasks();
      await pollEngineStatus();
      maybeShowNotifyOptin();
    } else {
      currentUser = null;
      updateAuthUI();
      if (isInitial && !hasDismissedLogin) {
        openLoginModal();
      }
    }
  } catch (err) {
    currentUser = null;
    updateAuthUI();
  }
}

function updateAuthUI() {
  const loginBtn = document.getElementById('sidebar-btn-login');
  const userInfo = document.getElementById('sidebar-user-info');

  if (currentUser) {
    if (loginBtn) loginBtn.classList.add('hidden');
    if (userInfo) userInfo.classList.remove('hidden');
    renderIdentityUI();
  } else {
    if (loginBtn) loginBtn.classList.remove('hidden');
    if (userInfo) userInfo.classList.add('hidden');
  }
}

// ==================== 账户点阵头像与分级设置 ====================

let avatarVersion = Date.now();

// 未上传头像时按用户名生成稳定的黑白点阵头像（5×5 左右对称，与像素 Logo 同一视觉语言）
function identiconSvg(seed) {
  let hash = 2166136261;
  for (const ch of String(seed || '')) {
    hash ^= ch.charCodeAt(0);
    hash = Math.imul(hash, 16777619) >>> 0;
  }
  const nextBit = () => {
    hash ^= hash << 13; hash >>>= 0;
    hash ^= hash >>> 17; hash >>>= 0;
    hash ^= hash << 5; hash >>>= 0;
    return hash & 1;
  };
  let rects = '';
  for (let row = 0; row < 5; row++) {
    for (let col = 0; col < 3; col++) {
      if (nextBit()) {
        rects += `<rect x="${col}" y="${row}" width="1" height="1"/>`;
        if (col < 2) rects += `<rect x="${4 - col}" y="${row}" width="1" height="1"/>`;
      }
    }
  }
  return `<svg viewBox="0 0 5 5" width="100%" height="100%" shape-rendering="crispEdges" fill="#111827" aria-hidden="true" focusable="false">${rects}</svg>`;
}

function applyAvatar(imgEl, boxEl) {
  if (!imgEl || !boxEl) return;
  const seed = currentUser ? currentUser.username : 'guest';
  if (currentUser && currentUser.has_avatar) {
    imgEl.onerror = () => { imgEl.classList.add('hidden'); boxEl.classList.remove('hidden'); };
    imgEl.src = `api/auth/avatar?v=${avatarVersion}`;
    imgEl.classList.remove('hidden');
    boxEl.classList.add('hidden');
  } else {
    boxEl.innerHTML = identiconSvg(seed);
    boxEl.classList.remove('hidden');
    imgEl.classList.add('hidden');
    if (imgEl.removeAttribute) imgEl.removeAttribute('src');
  }
}

function renderIdentityUI() {
  if (!currentUser) return;
  const nickname = currentUser.nickname || currentUser.username;
  const btn = document.getElementById('sidebar-user-btn');
  if (btn) {
    btn.title = `${nickname} (@${currentUser.username})`;
    btn.setAttribute('aria-label', `设置 · ${nickname}`);
  }
  const nick = document.getElementById('sidebar-nickname');
  if (nick) nick.innerText = nickname;
  const uname = document.getElementById('sidebar-handle');
  if (uname) uname.innerText = `@${currentUser.username}`;
  const setNick = document.getElementById('settings-nickname');
  if (setNick) setNick.innerText = nickname;
  const setHandle = document.getElementById('settings-username');
  if (setHandle) setHandle.innerText = `@${currentUser.username}`;
  applyAvatar(document.getElementById('sidebar-avatar-img'), document.getElementById('sidebar-avatar-identicon'));
  applyAvatar(document.getElementById('settings-avatar-img'), document.getElementById('settings-avatar-identicon'));
  applyAvatar(document.getElementById('profile-avatar-img'), document.getElementById('profile-avatar-identicon'));
}

// ---- 分级设置弹窗（设置首页 → 用户信息） ----

function formatProfileDetail(detail, fallback) {
  if (!detail) return fallback;
  if (Array.isArray(detail)) return detail.map(d => d.msg || JSON.stringify(d)).join('；');
  return String(detail);
}

function setProfileMsg(id, text, ok) {
  const el = document.getElementById(id);
  if (!el) return;
  if (!text) { el.classList.add('hidden'); el.innerText = ''; return; }
  el.innerText = text;
  el.classList.remove('hidden');
  el.classList.toggle('text-emerald-600', !!ok);
  el.classList.toggle('text-red-500', !ok);
}

function showSettingsPage(page) {
  const root = document.getElementById('settings-page-root');
  const user = document.getElementById('settings-page-user');
  const toUser = page === 'user';
  if (root) root.classList.toggle('hidden', toUser);
  if (user) user.classList.toggle('hidden', !toUser);
  if (!toUser || !currentUser) return;

  // 进入「用户信息」页时刷新表单
  renderIdentityUI();
  const nickInput = document.getElementById('profile-nickname');
  if (nickInput) nickInput.value = currentUser.nickname || currentUser.username;
  setProfileMsg('profile-nickname-msg', '');
  setProfileMsg('profile-password-msg', '');
  setProfileMsg('profile-avatar-msg', '');
  for (const id of ['profile-old-password', 'profile-new-password', 'profile-confirm-password']) {
    const el = document.getElementById(id);
    if (el) el.value = '';
  }
  const fileInput = document.getElementById('profile-avatar-input');
  if (fileInput) fileInput.value = '';
  const removeBtn = document.getElementById('btn-remove-avatar');
  if (removeBtn) removeBtn.classList.toggle('hidden', !currentUser.has_avatar);
}

function openSettingsModal() {
  const modal = document.getElementById('modal-settings');
  if (!modal || !currentUser) return;
  if (!modal.classList.contains('hidden')) return;
  renderIdentityUI();
  showSettingsPage('root');
  modal.classList.remove('hidden');
  beginDialog(modal);
}

function closeSettingsModal() {
  const modal = document.getElementById('modal-settings');
  if (modal && !modal.classList.contains('hidden')) {
    modal.classList.add('hidden');
    endDialog(modal);
  }
}

function handleSettingsOverlayClick(e) {
  if (e.target === e.currentTarget) closeSettingsModal();
}

async function uploadAvatar(event) {
  const input = event.target;
  const file = input.files && input.files[0];
  if (!file) return;
  setProfileMsg('profile-avatar-msg', '');
  if (file.size > 5 * 1024 * 1024) {
    setProfileMsg('profile-avatar-msg', '头像不能超过 5MB', false);
    input.value = '';
    return;
  }
  const form = new FormData();
  form.append('avatar', file);
  try {
    const res = await fetch('api/auth/avatar', { method: 'POST', body: form });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) {
      setProfileMsg('profile-avatar-msg', formatProfileDetail(data.detail, '上传失败，请重试'), false);
      return;
    }
    currentUser = data.user || { ...currentUser, has_avatar: true };
    avatarVersion = Date.now();
    renderIdentityUI();
    const removeBtn = document.getElementById('btn-remove-avatar');
    if (removeBtn) removeBtn.classList.remove('hidden');
    setProfileMsg('profile-avatar-msg', '头像已更新', true);
    showToast('头像已更新', '你的新头像已生效');
  } catch (err) {
    setProfileMsg('profile-avatar-msg', '暂时无法连接服务器，请稍后重试', false);
  } finally {
    input.value = '';
  }
}

async function removeAvatar() {
  if (!currentUser || !currentUser.has_avatar) return;
  setProfileMsg('profile-avatar-msg', '');
  try {
    const res = await fetch('api/auth/avatar', { method: 'DELETE' });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) {
      setProfileMsg('profile-avatar-msg', formatProfileDetail(data.detail, '移除失败，请重试'), false);
      return;
    }
    currentUser = data.user || { ...currentUser, has_avatar: false };
    avatarVersion = Date.now();
    renderIdentityUI();
    const removeBtn = document.getElementById('btn-remove-avatar');
    if (removeBtn) removeBtn.classList.add('hidden');
    setProfileMsg('profile-avatar-msg', '已恢复默认头像', true);
    showToast('头像已移除', '已恢复为默认字母头像');
  } catch (err) {
    setProfileMsg('profile-avatar-msg', '暂时无法连接服务器，请稍后重试', false);
  }
}

async function saveNickname() {
  const input = document.getElementById('profile-nickname');
  const btn = document.getElementById('btn-save-nickname');
  if (!input || !currentUser) return;
  const nickname = input.value.trim();
  if (!nickname) {
    setProfileMsg('profile-nickname-msg', '昵称不能为空', false);
    input.focus();
    return;
  }
  if (btn) btn.disabled = true;
  try {
    const res = await fetch('api/auth/nickname', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ nickname })
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) {
      setProfileMsg('profile-nickname-msg', formatProfileDetail(data.detail, '昵称更新失败，请重试'), false);
      return;
    }
    currentUser = data.user || { ...currentUser, nickname };
    renderIdentityUI();
    setProfileMsg('profile-nickname-msg', '昵称已更新', true);
    showToast('昵称已更新', `当前昵称：${currentUser.nickname}`);
  } catch (err) {
    setProfileMsg('profile-nickname-msg', '暂时无法连接服务器，请稍后重试', false);
  } finally {
    if (btn) btn.disabled = false;
  }
}

async function changePassword() {
  const oldInput = document.getElementById('profile-old-password');
  const newInput = document.getElementById('profile-new-password');
  const confirmInput = document.getElementById('profile-confirm-password');
  const btn = document.getElementById('btn-change-password');
  if (!oldInput || !newInput || !confirmInput) return;

  const oldPw = oldInput.value, newPw = newInput.value, confirmPw = confirmInput.value;
  if (!oldPw) { setProfileMsg('profile-password-msg', '请输入当前密码', false); oldInput.focus(); return; }
  if (newPw.length < 6) { setProfileMsg('profile-password-msg', '新密码至少 6 位', false); newInput.focus(); return; }
  if (newPw !== confirmPw) { setProfileMsg('profile-password-msg', '两次输入的新密码不一致', false); confirmInput.focus(); return; }

  if (btn) btn.disabled = true;
  try {
    const res = await fetch('api/auth/password', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ old_password: oldPw, new_password: newPw })
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) {
      setProfileMsg('profile-password-msg', formatProfileDetail(data.detail, '密码修改失败，请重试'), false);
      return;
    }
    oldInput.value = newInput.value = confirmInput.value = '';
    setProfileMsg('profile-password-msg', '密码已修改，其他设备已退出登录', true);
    showToast('密码修改成功', '其他设备已自动退出登录');
  } catch (err) {
    setProfileMsg('profile-password-msg', '暂时无法连接服务器，请稍后重试', false);
  } finally {
    if (btn) btn.disabled = false;
  }
}

function openLoginModal() {
  const modal = document.getElementById('modal-login');
  if (!modal) return;

  if (!modal.classList.contains('hidden')) return;
  // 清除旧错误与旧密码
  const generalError = document.getElementById('login-error-general');
  if (generalError) {
    generalError.classList.add('hidden');
    generalError.innerText = '';
  }
  const pwdInput = document.getElementById('login-password');
  if (pwdInput) pwdInput.value = '';

  modal.classList.remove('hidden');
  beginDialog(modal);

  // 键盘自动聚焦用户名
  setTimeout(() => {
    const userInput = document.getElementById('login-username');
    if (userInput && !modal.classList.contains('hidden')) userInput.focus();
  }, 100);
}

function closeLoginModal() {
  const modal = document.getElementById('modal-login');
  if (modal && !modal.classList.contains('hidden')) {
    modal.classList.add('hidden');
    endDialog(modal);
  }
  hasDismissedLogin = true;

  // 清理密码框避免内存泄露
  const pwdInput = document.getElementById('login-password');
  if (pwdInput) pwdInput.value = '';
}

function handleLoginOverlayClick(e) {
  if (e.target === e.currentTarget) closeLoginModal();
}

function togglePasswordVisibility() {
  const pwdInput = document.getElementById('login-password');
  const btn = document.getElementById('btn-pwd-toggle');
  if (!pwdInput || !btn) return;

  if (pwdInput.type === 'password') {
    pwdInput.type = 'text';
    btn.innerText = '隐藏';
  } else {
    pwdInput.type = 'password';
    btn.innerText = '显示';
  }
}

async function handleLoginSubmit(e) {
  e.preventDefault();

  const usernameInput = document.getElementById('login-username');
  const passwordInput = document.getElementById('login-password');
  const errorGeneral = document.getElementById('login-error-general');
  const submitBtn = document.getElementById('btn-login-submit');

  const username = usernameInput.value.trim();
  const password = passwordInput.value;

  if (!username) {
    usernameInput.focus();
    return;
  }
  if (!password) {
    passwordInput.focus();
    return;
  }

  errorGeneral.classList.add('hidden');
  submitBtn.disabled = true;
  submitBtn.innerText = '正在登录...';

  try {
    const res = await fetch('api/auth/login', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ username, password })
    });

    if (!res.ok) {
      const err = await res.json();
      errorGeneral.innerText = err.detail || '用户名或密码不正确';
      errorGeneral.classList.remove('hidden');
      return;
    }

    const data = await res.json();
    currentUser = data.user;
    updateAuthUI();
    closeLoginModal();
    hasDismissedLogin = false;

    // 登录后拉取私人作品，草稿完全保留
    await pollTasks();

  } catch (err) {
    errorGeneral.innerText = '暂时无法连接服务器，请稍后重试';
    errorGeneral.classList.remove('hidden');
  } finally {
    submitBtn.disabled = false;
    submitBtn.innerText = '登 录';
  }
}

async function handleLogout() {
  if (isSubmitting) return;
  closeSettingsModal();
  if (!confirm('确定要退出登录吗？退出后将清除页面中的私人作品展示。')) return;

  try {
    await fetch('api/auth/logout', { method: 'POST' });
  } catch(e) {}

  currentUser = null;
  updateAuthUI();
  allTasksCache = [];
  currentLockedTaskId = null;

  removeImage('last');
  removeImage('first');
  showMediaMessage('');

  // 清空页面中的私人任务卡与列表
  dismissTaskCard();
  renderRecentWorks([]);
  renderQueuePage([], []);
  renderHistoryPage([]);
  switchNav('create');
}

// ==================== 2. 路由切换 ====================

function switchNav(target) {
  closeMobileNav();
  if (target !== 'create') document.getElementById('task-video-player')?.pause();
  // 未登录时点击「队列」或「作品」，引导登录
  if ((target === 'queue' || target === 'history') && !currentUser) {
    openLoginModal();
    return;
  }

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

  if ((target === 'queue' || target === 'history') && currentUser) {
    pollTasks();
  }
}

// ==================== 3. 素材自驱动插槽交互 ====================

function triggerPickImage(type) {
  if (isSubmitting) return;
  const input = document.getElementById(`file-${type}-input`);
  if (input) input.click();
}

function onImageSelected(event, type) {
  if (isSubmitting) return;
  const file = event.target.files[0];
  if (!file) return;
  if (file.size > 15 * 1024 * 1024 || !['image/png', 'image/jpeg', 'image/webp'].includes(file.type)) {
    showMediaMessage('请选择 15MB 以内的 PNG、JPEG 或 WebP 图片');
    event.target.value = '';
    return;
  }
  const url = URL.createObjectURL(file);
  if (type === 'first') {
    if (firstFrameDataUrl) URL.revokeObjectURL(firstFrameDataUrl);
    firstFrameDataUrl = url;
    firstFrameFile = file;
    firstFrameId = null;
  } else {
    if (lastFrameDataUrl) URL.revokeObjectURL(lastFrameDataUrl);
    lastFrameDataUrl = url;
    lastFrameFile = file;
    lastFrameId = null;
  }
  showMediaMessage('');
  renderFramePreviews();
}

function showMediaMessage(message) {
  const el = document.getElementById('media-upload-status');
  el.textContent = message;
  el.classList.toggle('hidden', !message);
}

function renderFramePreviews() {
  document.getElementById('media-fit-hint').classList.toggle('hidden', !firstFrameDataUrl && !lastFrameDataUrl);
  for (const [type, url] of [['first', firstFrameDataUrl], ['last', lastFrameDataUrl]]) {
    document.getElementById(`thumb-${type}-img`).src = url || '';
    document.getElementById(`thumb-${type}-box`).classList.toggle('hidden', !url);
  }
  document.getElementById('slot-add-last').classList.toggle('hidden', !!lastFrameDataUrl || !firstFrameDataUrl);
  validateMediaState();
}

async function uploadFrame(file) {
  const response = await fetch('api/images', {
    method: 'POST', headers: {'Content-Type': file.type}, body: file
  });
  if (response.status === 401) {
    currentUser = null;
    updateAuthUI();
    openLoginModal();
    throw new Error('请登录后重新提交，图片仍保留在输入框中');
  }
  const result = await response.json();
  if (!response.ok) throw new Error(result.detail || '图片上传失败');
  return result.image_id;
}

function removeImage(type) {
  if (isSubmitting) return;
  if (type === 'first') {
    if (firstFrameDataUrl) URL.revokeObjectURL(firstFrameDataUrl);
    firstFrameDataUrl = null;
    firstFrameFile = null;
    firstFrameId = null;
    document.getElementById('file-first-input').value = '';
    document.getElementById('thumb-first-box').classList.add('hidden');
  } else {
    if (lastFrameDataUrl) URL.revokeObjectURL(lastFrameDataUrl);
    lastFrameDataUrl = null;
    lastFrameFile = null;
    lastFrameId = null;
    document.getElementById('file-last-input').value = '';
    document.getElementById('thumb-last-box').classList.add('hidden');
    document.getElementById('slot-add-last').classList.remove('hidden');
  }

  renderFramePreviews();
}

function validateMediaState() {
  const errorMsg = document.getElementById('media-error-msg');
  const submitBtn = document.getElementById('btn-submit-task');
  const initialBtn = document.getElementById('btn-add-initial-image');
  const strip = document.getElementById('thumbnails-strip');

  // 若移除了首帧，但仍留有尾帧 -> 异常阻断态
  if (!firstFrameDataUrl && lastFrameDataUrl) {
    initialBtn.classList.remove('hidden');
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

  submitBtn.disabled = isSubmitting;
  if (firstFrameDataUrl) document.getElementById('input-prompt').placeholder = '描述希望画面如何运动、镜头如何变化。';
  return true;
}

// ==================== 4. 提示词填入防覆盖 ====================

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

// ==================== 5. 提交创作任务 ====================

async function submitCreation() {
  if (isSubmitting) return;

  // 未登录时拦截并打开登录弹窗，严格保留草稿
  if (!currentUser) {
    openLoginModal();
    return;
  }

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
    duration_seconds: parseInt(document.getElementById('param-duration').value, 10) || 4,
    short_edge: parseInt(document.getElementById('param-resolution').value, 10) || 768,
    num_inference_steps: 35,
    seed: Math.floor(Math.random() * 1000000)
  };

  try {
    const owner = currentUser.username;
    if (firstFrameFile && !firstFrameId) {
      showMediaMessage('正在上传首帧…');
      firstFrameId = await uploadFrame(firstFrameFile);
    }
    if (lastFrameFile && !lastFrameId) {
      showMediaMessage('正在上传尾帧…');
      lastFrameId = await uploadFrame(lastFrameFile);
    }
    if (!currentUser || currentUser.username !== owner) throw new Error('账号已改变，请重新选择图片');
    payload.first_frame_id = firstFrameId;
    payload.last_frame_id = lastFrameId;
    showMediaMessage('');
    const res = await fetch('api/tasks', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload)
    });

    if (res.status === 401) {
      currentUser = null;
      updateAuthUI();
      openLoginModal();
      return;
    }

    if (!res.ok) {
      const err = await res.json();
      const detail = Array.isArray(err.detail)
        ? err.detail.map(d => d.msg || JSON.stringify(d)).join('；')
        : (err.detail || '未知错误');
      showMediaMessage(`提交未成功：${detail}`);
      return;
    }

    const task = await res.json();
    currentLockedTaskId = task.task_id;
    try { localStorage.setItem('vstudio_active_task', task.task_id); } catch(e){}

    showTaskCard(task);
    await pollTasks();
    await pollEngineStatus();
    maybeShowNotifyOptin();

  } catch (err) {
    showMediaMessage(err.message || '提交失败，请稍后重试');
  } finally {
    isSubmitting = false;
    validateMediaState();
  }
}

// ==================== 6. 单任务卡生命周期承接 ====================

function showTaskCard(task) {
  taskCardDismissed = false;
  if (!allTasksCache.some(t => t.task_id === task.task_id)) allTasksCache.unshift(task);
  updateLockedTaskCard(task, allTasksCache.filter(t => ['QUEUED', 'PROCESSING'].includes(t.status)));
  document.getElementById('unified-task-card').scrollIntoView({behavior: 'smooth', block: 'nearest'});
}

async function cancelCurrentTask() {
  if (currentLockedTaskId) await cancelTask(currentLockedTaskId);
}

async function retryCurrentTask() {
  if (!currentLockedTaskId) return;
  const task = allTasksCache.find(t => t.task_id === currentLockedTaskId);
  if (!task) return;

  recreateFromTask(task.task_id);
  submitCreation();
}

function dismissTaskCard() {
  stopActiveTaskTimer();
  document.getElementById('task-video-player')?.pause();
  taskCardDismissed = true;
  const card = document.getElementById('unified-task-card');
  if (card) card.classList.add('hidden');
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

  if (isSubmitting) return;
  switchNav('create');
  firstFrameFile = lastFrameFile = null;
  if (firstFrameDataUrl) URL.revokeObjectURL(firstFrameDataUrl);
  if (lastFrameDataUrl) URL.revokeObjectURL(lastFrameDataUrl);
  firstFrameId = task.first_frame_id || null;
  lastFrameId = task.last_frame_id || null;
  firstFrameDataUrl = firstFrameId ? `api/images/${firstFrameId}` : null;
  lastFrameDataUrl = lastFrameId ? `api/images/${lastFrameId}` : null;
  renderFramePreviews();
  document.getElementById('input-prompt').value = task.prompt;
  document.getElementById('param-aspect-ratio').value = task.aspect_ratio || '16:9';
  const durSelect = document.getElementById('param-duration');
  if (durSelect) durSelect.value = String(task.duration_seconds || 4);
  const resSelect = document.getElementById('param-resolution');
  if (resSelect) resSelect.value = String(task.short_edge || 768);
  
  closeDetailModal();
  document.getElementById('workspace-scroll').scrollTo({ top: 0, behavior: 'smooth' });
  document.getElementById('input-prompt').focus();
}

// ==================== 7. 后台轮询与状态机更新 ====================

async function pollTasks() {
  if (!currentUser || taskPollInFlight) return;
  taskPollInFlight = true;
  const owner = currentUser.username;

  try {
    const res = await fetch('api/tasks', {signal: AbortSignal.timeout(15000)});
    if (!currentUser || currentUser.username !== owner) return;
    if (res.status === 401) {
      currentUser = null;
      updateAuthUI();
      openLoginModal();
      return;
    }

    if (!res.ok) {
      document.getElementById('connection-warning').classList.remove('hidden');
      return;
    }
    document.getElementById('connection-warning').classList.add('hidden');

    const tasks = await res.json();
    if (!currentUser || currentUser.username !== owner) return;
    allTasksCache = tasks;

    // 终态跃迁检测：仅通知「本页面亲眼见过排队/运行中」的任务，刷新页面不补发历史通知
    tasks.forEach(t => {
      const prev = trackedTaskStates[t.task_id];
      trackedTaskStates[t.task_id] = t.status;
      if (!prev || prev === t.status) return;
      const wasActive = prev === 'QUEUED' || prev === 'PROCESSING';
      if (!wasActive) return;
      if (t.status === 'COMPLETED') {
        const preview = t.prompt && t.prompt.length > 30 ? t.prompt.slice(0, 30) + '…' : (t.prompt || '');
        announce('视频生成完成 ✅', preview);
        dismissNotifyOptin(true);
      } else if (t.status === 'FAILED') {
        announce('生成未成功', t.error_message || '点击查看原因');
      }
    });
    // 清理已不存在的任务记录，避免字典无限增长
    if (Object.keys(trackedTaskStates).length > 200) {
      const liveIds = new Set(tasks.map(t => t.task_id));
      Object.keys(trackedTaskStates).forEach(id => { if (!liveIds.has(id)) delete trackedTaskStates[id]; });
    }

    const pending = tasks.filter(t => t.status === 'QUEUED' || t.status === 'PROCESSING')
      .sort((a, b) => (a.status === 'PROCESSING' ? 0 : 1) - (b.status === 'PROCESSING' ? 0 : 1) || a.created_at - b.created_at);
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
    if (!currentLockedTaskId && !taskCardDismissed) {
      try {
        const saved = localStorage.getItem('vstudio_active_task');
        if (saved && tasks.some(t => t.task_id === saved)) {
          currentLockedTaskId = saved;
        }
      } catch(e){}
    }

    // 如果还没有锁定任务，且当前有进行中任务，默认绑定最早的一个
    if (!currentLockedTaskId && !taskCardDismissed && pending.length > 0) {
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
    if (currentUser && currentUser.username === owner) document.getElementById('connection-warning').classList.remove('hidden');
  } finally {
    taskPollInFlight = false;
  }
}

// ==================== 实时动态耗时计时器 (Elapsed Timer) ====================
let activeTaskTimer = null;
let activeTaskForTimer = null;
let pendingTasksForTimer = [];

/**
 * 格式化秒数为 mm:ss 或 hh:mm:ss
 */
function formatDuration(totalSeconds) {
  if (isNaN(totalSeconds) || totalSeconds < 0) return '00:00';
  const s = Math.max(0, Math.floor(totalSeconds));
  const hours = Math.floor(s / 3600);
  const minutes = Math.floor((s % 3600) / 60);
  const seconds = s % 60;
  if (hours > 0) {
    return `${hours}:${String(minutes).padStart(2, '0')}:${String(seconds).padStart(2, '0')}`;
  }
  return `${String(minutes).padStart(2, '0')}:${String(seconds).padStart(2, '0')}`;
}

/**
 * 基于后端稳定时间戳（created_at / started_at）的秒级无漂移实时计算
 */
function updateTaskElapsedText() {
  if (!activeTaskForTimer) return;
  const statusText = document.getElementById('task-status-text');
  if (!statusText) return;

  const task = activeTaskForTimer;
  const now = Date.now();
  const createdMs = typeof task.created_at === 'number' ? task.created_at * 1000 : now;

  if (task.status === 'QUEUED') {
    const queueIndex = pendingTasksForTimer.findIndex(t => t.task_id === task.task_id);
    const queueElapsed = Math.max(0, Math.floor((now - createdMs) / 1000));
    const timeStr = formatDuration(queueElapsed);
    if (queueIndex > 0) {
      statusText.innerText = `你的第 ${queueIndex + 1} 个待处理任务 · 已等待 ${timeStr}`;
    } else {
      statusText.innerText = `排队中 · 已等待 ${timeStr}`;
    }
  } else if (task.status === 'PROCESSING') {
    const startedMs = typeof task.started_at === 'number' ? task.started_at * 1000 : createdMs;
    const runElapsed = Math.max(0, Math.floor((now - startedMs) / 1000));
    const runStr = formatDuration(runElapsed);
    const queueDuration = (task.started_at && task.created_at && (task.started_at - task.created_at >= 3))
      ? Math.floor(task.started_at - task.created_at)
      : 0;
    const engineState = engineStatus ? engineStatus.state : null;

    if (engineState === 'STARTING') {
      // 模型冷启动加载阶段：展示加载耗时而非「正在生成」
      const loadStartMs = (engineStatus && engineStatus.loading_started_at)
        ? engineStatus.loading_started_at * 1000
        : startedMs;
      const loadElapsed = Math.max(0, Math.floor((now - loadStartMs) / 1000));
      statusText.innerText = `模型加载中 · 已用 ${formatDuration(loadElapsed)}（预计 20~30 分钟）`;
      updateLoadProgress(loadElapsed);
    } else if (!engineState) {
      statusText.innerText = `准备中 · 已运行 ${runStr}`;
      hideLoadProgress();
    } else {
      hideLoadProgress();
      if (queueDuration > 0) {
        statusText.innerText = `正在生成 · 已运行 ${runStr}（排队耗时 ${formatDuration(queueDuration)}）`;
      } else {
        statusText.innerText = `正在生成 · 已运行 ${runStr}`;
      }
    }
  }
}

/**
 * 模型加载估算进度：按 20~30 分钟区间推算，超时改为文字说明，不伪造真实百分比
 */
function computeLoadProgress(elapsedSeconds) {
  if (elapsedSeconds > LOAD_EXPECT_SECONDS) {
    return { pct: '95', eta: '已超过参考时间，仍在等待模型就绪' };
  }
  return {
    pct: Math.min(95, elapsedSeconds / LOAD_EXPECT_SECONDS * 100).toFixed(1),
    eta: '参考耗时 20–30 分钟，非实时加载进度'
  };
}

function updateLoadProgress(elapsedSeconds) {
  const box = document.getElementById('task-load-progress');
  const bar = document.getElementById('task-load-progress-bar');
  const eta = document.getElementById('task-load-progress-eta');
  if (!box || !bar || !eta) return;
  box.classList.remove('hidden');
  const p = computeLoadProgress(elapsedSeconds);
  bar.style.width = `${p.pct}%`;
  eta.innerText = p.eta;
}

function hideLoadProgress() {
  const box = document.getElementById('task-load-progress');
  if (box) box.classList.add('hidden');
}

function startActiveTaskTimer(task, pendingTasks) {
  activeTaskForTimer = task;
  pendingTasksForTimer = pendingTasks || [];

  // 立即刷新文本，消除视觉延迟
  updateTaskElapsedText();

  // 如果尚未启动秒级定时器，则启动
  if (!activeTaskTimer && (task.status === 'QUEUED' || task.status === 'PROCESSING')) {
    activeTaskTimer = setInterval(updateTaskElapsedText, 1000);
  }
}

function stopActiveTaskTimer() {
  if (activeTaskTimer) {
    clearInterval(activeTaskTimer);
    activeTaskTimer = null;
  }
  activeTaskForTimer = null;
}

function updateLockedTaskCard(task, pendingTasks) {
  const card = document.getElementById('unified-task-card');
  card.classList.remove('hidden');

  // Prompt snippet & aspect badge
  document.getElementById('task-prompt-snippet').innerText = task.prompt;
  const aspectBadge = document.getElementById('task-aspect-badge');
  if (aspectBadge) aspectBadge.innerText = task.aspect_ratio || '16:9';
  const durationBadge = document.getElementById('task-duration-badge');
  if (durationBadge) durationBadge.innerText = `${task.duration_seconds || 4}s`;
  const resolutionBadge = document.getElementById('task-resolution-badge');
  if (resolutionBadge) resolutionBadge.innerText = `${task.short_edge || 768}P`;

  // 多任务队列引流提示
  const otherCount = pendingTasks.filter(t => t.task_id !== task.task_id).length;
  const linkOther = document.getElementById('link-other-tasks');
  if (otherCount > 0) {
    linkOther.classList.remove('hidden');
    linkOther.innerText = `另有 ${otherCount} 个任务在队列中 →`;
  } else {
    linkOther.classList.add('hidden');
  }

  // Adjust aspect ratio styling on canvas wrapper
  const canvasWrapper = document.getElementById('task-canvas-wrapper');
  if (canvasWrapper) {
    if (task.aspect_ratio === '9:16') {
      canvasWrapper.className = 'relative w-full max-w-xs aspect-[9/16] rounded-2xl overflow-hidden border border-blue-100/60 shadow-xs bg-[#eef5fc]';
    } else if (task.aspect_ratio === '1:1') {
      canvasWrapper.className = 'relative w-full max-w-md aspect-square rounded-2xl overflow-hidden border border-blue-100/60 shadow-xs bg-[#eef5fc]';
    } else {
      canvasWrapper.className = 'relative w-full max-w-2xl aspect-video rounded-2xl overflow-hidden border border-blue-100/60 shadow-xs bg-[#eef5fc]';
    }
  }

  const dreamyBox = document.getElementById('task-dreamy-box');
  const playerBox = document.getElementById('task-player-box');
  const errorBox = document.getElementById('task-error-box');
  const waitingActions = document.getElementById('task-waiting-actions');
  const completedActions = document.getElementById('task-completed-actions');
  const statusIcon = document.getElementById('task-status-icon');
  const statusText = document.getElementById('task-status-text');
  const cancelBtn = document.getElementById('btn-cancel-task');

  if (task.status === 'QUEUED') {
    dreamyBox.classList.remove('hidden');
    playerBox.classList.add('hidden');
    errorBox.classList.add('hidden');
    waitingActions.classList.remove('hidden');
    completedActions.classList.add('hidden');
    statusIcon.classList.remove('hidden');
    hideLoadProgress();
    if (cancelBtn) cancelBtn.innerText = '取消生成';
    startActiveTaskTimer(task, pendingTasks);
  } else if (task.status === 'PROCESSING') {
    dreamyBox.classList.remove('hidden');
    playerBox.classList.add('hidden');
    errorBox.classList.add('hidden');
    waitingActions.classList.remove('hidden');
    completedActions.classList.add('hidden');
    statusIcon.classList.remove('hidden');
    // 加载阶段取消的语义是「停止加载并释放已启动的进程」
    if (cancelBtn) {
      cancelBtn.innerText = (engineStatus && engineStatus.state === 'STARTING') ? '取消加载' : '取消生成';
    }
    startActiveTaskTimer(task, pendingTasks);
  } else if (task.status === 'COMPLETED') {
    stopActiveTaskTimer();
    hideLoadProgress();
    dreamyBox.classList.add('hidden');
    errorBox.classList.add('hidden');
    playerBox.classList.remove('hidden');
    waitingActions.classList.add('hidden');
    completedActions.classList.remove('hidden');
    statusIcon.classList.add('hidden');

    const runDuration = (task.started_at && task.completed_at)
      ? Math.max(0, Math.floor(task.completed_at - task.started_at))
      : (task.completed_at && task.created_at ? Math.max(0, Math.floor(task.completed_at - task.created_at)) : 0);
    const queueDuration = (task.started_at && task.created_at && (task.started_at - task.created_at >= 3))
      ? Math.floor(task.started_at - task.created_at)
      : 0;

    let timeSummary = `耗时 ${formatDuration(runDuration)}`;
    if (queueDuration > 0) {
      timeSummary += `（排队 ${formatDuration(queueDuration)}）`;
    }
    statusText.innerHTML = `<span class="text-emerald-600 font-medium flex items-center space-x-1"><span>●</span><span>生成完成 · ${timeSummary}</span></span>`;

    const player = document.getElementById('task-video-player');
    const videoSrc = `api/tasks/${task.task_id}/video`;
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
    stopActiveTaskTimer();
    hideLoadProgress();
    dreamyBox.classList.add('hidden');
    playerBox.classList.add('hidden');
    errorBox.classList.remove('hidden');
    waitingActions.classList.add('hidden');
    completedActions.classList.add('hidden');
    statusIcon.classList.add('hidden');
    statusText.innerText = '生成未成功';
    document.getElementById('task-error-reason').innerText = task.error_message || '服务异常中断';
  } else if (task.status === 'CANCELLED') {
    stopActiveTaskTimer();
    hideLoadProgress();
    dreamyBox.classList.add('hidden');
    playerBox.classList.add('hidden');
    errorBox.classList.remove('hidden');
    waitingActions.classList.add('hidden');
    completedActions.classList.add('hidden');
    statusIcon.classList.add('hidden');
    statusText.innerText = '已取消生成';
    document.getElementById('task-error-reason').innerText = '已取消本次生成';
  }
}

// ==================== 8. 作品展示与详情弹层 ====================

function renderRecentWorks(tasks) {
  const container = document.getElementById('recent-works-grid');
  if (!container) return;
  const signature = JSON.stringify(tasks);
  if (container.dataset.signature === signature) return;
  container.dataset.signature = signature;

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
          <video src="api/tasks/${t.task_id}/video" preload="metadata" class="w-full h-full object-cover" muted onmouseover="this.play().catch(() => {})" onmouseout="this.pause()"></video>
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
  const signature = JSON.stringify(tasks);
  if (container.dataset.signature === signature) return;
  container.dataset.signature = signature;

  if (tasks.length === 0) {
    container.innerHTML = '<div class="col-span-3 text-center py-16 text-gray-400 text-xs">生成的视频会保存在这里。</div>';
    return;
  }

  container.innerHTML = tasks.map(t => {
    const timeStr = formatRelativeTime(t.created_at);
    return `
      <div onclick="openDetailModal('${t.task_id}')" class="bg-white rounded-2xl border border-gray-200 overflow-hidden card-shadow-hover transition cursor-pointer p-3 space-y-2.5">
        <div class="rounded-xl overflow-hidden bg-black aspect-video flex items-center justify-center">
          <video src="api/tasks/${t.task_id}/video" preload="metadata" class="w-full h-full object-cover" muted></video>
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
  let html = '';

  if (pending.length === 0 && finishedOrFailed.length === 0) {
    container.innerHTML = '<div class="text-center py-12 bg-white rounded-2xl border border-gray-200 text-gray-400 text-xs">当前没有排队或执行中的任务</div>';
    return;
  }

  const now = Date.now();
  pending.forEach((t, idx) => {
    const isProcessing = t.status === 'PROCESSING';
    let timeLabel = '';
    const createdMs = typeof t.created_at === 'number' ? t.created_at * 1000 : now;
    if (isProcessing) {
      const startedMs = typeof t.started_at === 'number' ? t.started_at * 1000 : createdMs;
      const elapsed = Math.max(0, Math.floor((now - startedMs) / 1000));
      timeLabel = `已运行 ${formatDuration(elapsed)}`;
    } else {
      const elapsed = Math.max(0, Math.floor((now - createdMs) / 1000));
      timeLabel = `已等待 ${formatDuration(elapsed)}`;
    }

    html += `
      <div class="bg-white rounded-2xl border ${isProcessing ? 'border-blue-200 shadow-xs' : 'border-gray-200'} p-4 flex items-center justify-between">
        <div class="flex items-center space-x-3 min-w-0">
          <div class="w-14 h-9 rounded-lg overflow-hidden flex-shrink-0 ${isProcessing ? 'dreamy-waiting-canvas border border-blue-100/60' : 'bg-gray-100 flex items-center justify-center text-[10px] text-gray-400 font-mono'}">
            ${isProcessing ? '' : '#' + (idx + 1)}
          </div>
          <div class="space-y-0.5 min-w-0">
            <div class="flex items-center space-x-2 text-xs">
              <span class="font-medium ${isProcessing ? 'text-blue-600' : 'text-gray-500'}">
                ${isProcessing ? (engineStatus?.state === 'STARTING' ? '准备生成' : '正在生成') : `你的待处理任务 #${idx + 1}`} · ${timeLabel}
              </span>
              <span class="text-gray-300">｜</span>
              <span class="text-gray-400 font-mono text-[11px]">${t.aspect_ratio || '16:9'}</span>
            </div>
            <button type="button" onclick="viewQueuedTask('${t.task_id}')" title="查看任务" class="text-left text-xs text-gray-800 hover:underline font-medium line-clamp-1 truncate max-w-lg">${escapeHtml(t.prompt)}</button>
          </div>
        </div>
        <button onclick="cancelTask('${t.task_id}')" class="text-xs text-gray-400 hover:text-red-500 border border-gray-200 hover:border-red-200 px-3 py-1.5 rounded-full transition flex-shrink-0 ml-3">
          取消
        </button>
      </div>
    `;
  });

  finishedOrFailed.slice(0, 5).forEach(t => {
    const isFailed = t.status === 'FAILED';
    const isCompleted = t.status === 'COMPLETED';
    let durationNote = '';
    if (isCompleted && t.started_at && t.completed_at) {
      durationNote = ` · 耗时 ${formatDuration(t.completed_at - t.started_at)}`;
    }
    html += `
      <div class="bg-white/70 rounded-2xl border border-gray-200 p-3.5 flex items-center justify-between text-xs opacity-70">
        <p class="text-gray-600 line-clamp-1 max-w-md">${escapeHtml(t.prompt)} - <span class="${isFailed ? 'text-red-500' : 'text-gray-500'}">${isFailed ? escapeHtml(t.error_message || '失败') : (isCompleted ? ('完成' + durationNote) : '已取消')}</span></p>
        <button onclick="recreateFromTask('${t.task_id}')" class="text-gray-500 hover:text-black">再次创作</button>
      </div>
    `;
  });

  container.innerHTML = html;
}

// ==================== 9. 详情弹层与播放 ====================

function viewQueuedTask(taskId) {
  const task = allTasksCache.find(t => t.task_id === taskId);
  if (!task) return;
  currentLockedTaskId = taskId;
  try { localStorage.setItem('vstudio_active_task', taskId); } catch(e) {}
  switchNav('create');
  showTaskCard(task);
}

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

  const videoUrl = `api/tasks/${task.task_id}/video`;
  player.src = videoUrl;
  promptEl.innerText = task.prompt;

  let timeStr = formatRelativeTime(task.created_at);
  if (task.started_at && task.completed_at) {
    timeStr += ` · 耗时 ${formatDuration(task.completed_at - task.started_at)}`;
  }
  timeEl.innerText = timeStr;

  downloadBtn.onclick = () => {
    const a = document.createElement('a');
    a.href = videoUrl;
    a.download = `V-Studio-${task.task_id}.mp4`;
    a.click();
  };

  recreateBtn.onclick = () => recreateFromTask(task.task_id);

  deleteBtn.onclick = async () => {
    if (deleteBtn.disabled || !confirm('确定要删除该作品吗？')) return;
    deleteBtn.disabled = true;
    try {
      const res = await fetch(`api/tasks/${task.task_id}`, { method: 'DELETE' });
      if (res.ok) {
        closeDetailModal();
        if (currentLockedTaskId === task.task_id) dismissTaskCard();
        await pollTasks();
      } else {
        const error = await res.json();
        throw new Error(error.detail || '删除失败');
      }
    } catch(e) { showToast('删除未成功', e.message); }
    finally { deleteBtn.disabled = false; }
  };

  document.getElementById('task-video-player')?.pause();
  modal.classList.remove('hidden');
  beginDialog(modal);
}

function closeDetailModal() {
  const modal = document.getElementById('modal-video-detail');
  const player = document.getElementById('modal-detail-player');
  if (player) player.pause();
  if (!modal.classList.contains('hidden')) {
    modal.classList.add('hidden');
    endDialog(modal);
  }
}

const cancellingTasks = new Set();
async function cancelTask(taskId) {
  if (cancellingTasks.has(taskId) || !confirm('确定要取消此任务吗？')) return;
  cancellingTasks.add(taskId);
  try {
    const res = await fetch(`api/tasks/${taskId}/cancel`, {method: 'POST'});
    if (!res.ok) {
      const error = await res.json();
      throw new Error(error.detail || '取消失败，请稍后重试');
    }
    showToast('任务已取消', '');
    await pollTasks();
  } catch (err) { showToast('取消未成功', err.message); }
  finally { cancellingTasks.delete(taskId); }
}

// ==================== 10. 工具与快捷键 ====================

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

// 快捷键支持
document.addEventListener('keydown', (e) => {
  if ((e.ctrlKey || e.metaKey) && e.key === 'Enter' &&
      e.target.id === 'input-prompt' && !e.isComposing && !activeDialog()) {
    e.preventDefault();
    submitCreation();
  }
  if (e.key === 'Escape') {
    const dialog = activeDialog();
    if (dialog?.id === 'modal-login') closeLoginModal();
    else if (dialog?.id === 'modal-settings') closeSettingsModal();
    else if (dialog) closeDetailModal();
    closeMobileNav();
  }
});

// 初始化启动
checkAuth(true);
setInterval(() => {
  if (currentUser) {
    pollTasks();
    pollEngineStatus();
  }
}, 3000);

// ==================== 11. 引擎状态轮询 · 加载完成/任务完成提醒 ====================

/**
 * 轮询引擎状态；检测 STARTING → BUSY 跃迁 = 模型加载完成
 */
async function pollEngineStatus() {
  try {
    const res = await fetch('api/status');
    if (!res.ok) return;
    const st = await res.json();
    const prev = prevEngineState;
    engineStatus = st;
    prevEngineState = st.state;

    if (prev === 'STARTING' && st.state === 'BUSY') {
      // 仅当本人有正在运行的任务时才提醒（引擎是全局的，任务列表只含本人任务）
      const hasOwnProcessing = allTasksCache.some(t => t.status === 'PROCESSING');
      if (hasOwnProcessing) {
        announce('模型加载完成', '模型已就绪，开始生成视频（通常约 6 分钟）…');
      }
    }
    // 任务卡处于 PROCESSING 时，加载阶段的取消按钮文案随状态刷新
    const cancelBtn = document.getElementById('btn-cancel-task');
    if (cancelBtn && st.state) {
      const locked = allTasksCache.find(t => t.task_id === currentLockedTaskId);
      if (locked && locked.status === 'PROCESSING') {
        cancelBtn.innerText = st.state === 'STARTING' ? '取消加载' : '取消生成';
      }
    }
    renderModelPanel();
  } catch (e) { /* 网络抖动静默降级，下一轮重试 */ }
}

/**
 * 三层降级提醒：站内 toast（前台） + 系统通知（后台且已授权） + 标题闪烁（始终）
 */
function announce(title, body) {
  showToast(title, body);
  flashTitle(title);
  const pageVisible = !document.hidden && document.hasFocus();
  if (!pageVisible && 'Notification' in window && Notification.permission === 'granted') {
    try {
      const n = new Notification(title, { body: body || '', tag: 'vstudio-notify' });
      n.onclick = () => { window.focus(); n.close(); };
    } catch (e) { /* 部分环境构造可能抛错，toast 已兜底 */ }
  }
}

function showToast(title, body) {
  const stack = document.getElementById('toast-stack');
  if (!stack) return;
  const el = document.createElement('div');
  el.className = 'pointer-events-auto bg-white border border-gray-200 rounded-2xl shadow-lg px-4 py-3 cursor-pointer opacity-0 translate-y-2 transition-all duration-300';
  el.innerHTML = `
    <p class="text-xs font-semibold text-gray-900 mb-0.5">${escapeHtml(title)}</p>
    ${body ? `<p class="text-[11px] text-gray-500 line-clamp-2">${escapeHtml(body)}</p>` : ''}
  `;
  el.onclick = () => { window.focus(); el.remove(); };
  stack.appendChild(el);
  requestAnimationFrame(() => el.classList.remove('opacity-0', 'translate-y-2'));
  setTimeout(() => {
    el.classList.add('opacity-0', 'translate-y-2');
    setTimeout(() => el.remove(), 350);
  }, 5000);
}

let flashTitleTimer = null;
let flashTitleToggle = false;
const BASE_DOCUMENT_TITLE = document.title;

function flashTitle(message) {
  stopFlashTitle();
  flashTitleTimer = setInterval(() => {
    flashTitleToggle = !flashTitleToggle;
    document.title = flashTitleToggle ? `● ${message}` : BASE_DOCUMENT_TITLE;
  }, 1200);
}

function stopFlashTitle() {
  if (flashTitleTimer) {
    clearInterval(flashTitleTimer);
    flashTitleTimer = null;
  }
  flashTitleToggle = false;
  document.title = BASE_DOCUMENT_TITLE;
}

window.addEventListener('focus', stopFlashTitle);

// ==================== 12. 通知授权引导（一次性，绝不进站就弹权限） ====================

function maybeShowNotifyOptin() {
  if (!('Notification' in window)) return;
  if (Notification.permission !== 'default') return;
  if (localStorage.getItem('vstudio_notify_optin')) return;
  const hasPendingTask = allTasksCache.some(t => t.status === 'QUEUED' || t.status === 'PROCESSING');
  const el = document.getElementById('notify-optin');
  if (el && hasPendingTask) el.classList.remove('hidden');
}

function hideNotifyOptin() {
  const el = document.getElementById('notify-optin');
  if (el) el.classList.add('hidden');
}

function enableNotifications() {
  if (!('Notification' in window)) return;
  Notification.requestPermission().then(permission => {
    localStorage.setItem('vstudio_notify_optin', permission === 'granted' ? 'granted' : 'dismissed');
    hideNotifyOptin();
    if (permission === 'granted') {
      showToast('通知已开启', '模型加载完成和视频完成时会提醒你。');
    }
  }).catch(() => {
    localStorage.setItem('vstudio_notify_optin', 'dismissed');
    hideNotifyOptin();
  });
}

function dismissNotifyOptin(completed) {
  // completed=true 表示任务已走到终态，提示条自然收起但不写入「不再询问」
  if (!completed && localStorage.getItem('vstudio_notify_optin')) return;
  if (!completed) localStorage.setItem('vstudio_notify_optin', 'dismissed');
  hideNotifyOptin();
}

// ==================== 13. 模型装入/弹出面板 (LM Studio 风格常驻实体) ====================

let modelPanelOpen = false;
let modelPanelTimer = null;

const BADGE_BASE = 'text-[10px] px-2 py-0.5 rounded-full font-medium flex-shrink-0';

function toggleModelPanel(e) {
  if (e) e.stopPropagation();
  modelPanelOpen = !modelPanelOpen;
  const panel = document.getElementById('model-panel');
  if (panel) panel.classList.toggle('hidden', !modelPanelOpen);
  if (modelPanelOpen) {
    renderModelPanel();
    if (!modelPanelTimer) modelPanelTimer = setInterval(renderModelPanel, 1000);
  } else {
    stopModelPanelTimer();
  }
}

function stopModelPanelTimer() {
  if (modelPanelTimer) {
    clearInterval(modelPanelTimer);
    modelPanelTimer = null;
  }
}

// 点击面板外任意处收起
document.addEventListener('click', (e) => {
  if (!modelPanelOpen) return;
  const panel = document.getElementById('model-panel');
  const btn = document.getElementById('model-control-btn');
  if (panel && btn && !panel.contains(e.target) && !btn.contains(e.target)) {
    modelPanelOpen = false;
    panel.classList.add('hidden');
    stopModelPanelTimer();
  }
});

/**
 * 渲染模型实体状态：参数栏小圆点 + 面板（状态徽标 / 进度 / 空闲倒计时 / 装入弹出按钮）
 * 每次引擎轮询都会调用；面板打开时额外每秒调用以刷新倒计时与进度。
 */
function renderModelPanel() {
  const st = engineStatus;
  if (!st) return;

  const dot = document.getElementById('model-status-dot');
  const label = document.getElementById('model-state-label');
  const badge = document.getElementById('panel-state-badge');
  const detail = document.getElementById('panel-state-detail');
  const loadBtn = document.getElementById('btn-model-load');
  const unloadBtn = document.getElementById('btn-model-unload');
  const progressBox = document.getElementById('panel-load-progress');
  const bar = document.getElementById('panel-load-progress-bar');
  const eta = document.getElementById('panel-load-eta');
  const memory = document.getElementById('panel-gpu-memory');
  const planDetail = document.getElementById('panel-memory-plan');
  const gib = value => Number.isFinite(Number(value)) && value !== null && value !== undefined
    ? `${(Number(value) / 1024).toFixed(1)} GiB` : '暂无数据';
  if (memory) {
    const gpu = st.gpu;
    const model = st.model_memory;
    const parts = [gpu?.available ? `整卡剩余 ${gib(gpu.free_mb)}` : 'GPU 状态不可用'];
    if (model?.available) {
      parts.push(`模型占用 ${gib(model.model_mib)}`);
      if (model.task_peak_mib != null) parts.push(`${st.state === 'BUSY' ? '本次' : '最近任务'}采样峰值 ${gib(model.task_peak_mib)}`);
    }
    memory.innerText = parts.join(' · ');
  }
  if (planDetail) {
    const plan = st.memory_plan;
    planDetail.classList.toggle('hidden', !plan);
    if (plan) {
      planDetail.innerText = `${plan.mode === 'auto' ? '自动分配' : '固定配置'} · DiT 常驻 ${plan.resident_layers}/${plan.total_layers} 层 · 共用余量 ${gib(plan.reserve_mib)}`;
    }
  }
  if (!dot || !label || !badge || !detail || !loadBtn || !unloadBtn) return;

  const hasActiveTask = allTasksCache.some(t => t.status === 'QUEUED' || t.status === 'PROCESSING');
  const state = st.state;
  const dotBase = 'w-2 h-2 rounded-full flex-shrink-0 transition-colors ';
  if (progressBox) progressBox.classList.add('hidden');

  if (state === 'STARTING') {
    const loadStartMs = st.loading_started_at ? st.loading_started_at * 1000 : Date.now();
    const elapsed = Math.max(0, Math.floor((Date.now() - loadStartMs) / 1000));
    dot.className = dotBase + 'bg-blue-500 animate-pulse';
    label.innerText = '装入中';
    badge.className = BADGE_BASE + ' bg-blue-50 text-blue-600';
    badge.innerText = '装入中';
    detail.innerText = `模型装入中 · 已用 ${formatDuration(elapsed)}。可自由离开页面，完成后会通知你。`;
    if (progressBox && bar && eta) {
      progressBox.classList.remove('hidden');
      const p = computeLoadProgress(elapsed);
      bar.style.width = `${p.pct}%`;
      eta.innerText = p.eta;
    }
    loadBtn.disabled = true;
    loadBtn.innerText = '装入中…';
    // 队列非空时后端会拒绝弹出（409），按钮同步禁用；手动装入时可随时停止
    unloadBtn.disabled = hasActiveTask;
    unloadBtn.innerText = hasActiveTask ? '任务进行中' : '停止装入';
  } else if (state === 'BUSY') {
    dot.className = dotBase + 'bg-indigo-500 animate-pulse';
    label.innerText = '生成中';
    badge.className = BADGE_BASE + ' bg-indigo-50 text-indigo-600';
    badge.innerText = '生成中';
    detail.innerText = '正在生成任务；完成后模型保持就绪，热态提交无需冷启动。';
    loadBtn.disabled = true;
    loadBtn.innerText = '已装入';
    unloadBtn.disabled = true;
    unloadBtn.innerText = '任务进行中';
  } else if (state === 'READY') {
    const remain = st.idle_remaining_seconds || 0;
    dot.className = dotBase + 'bg-emerald-500';
    label.innerText = '已装入';
    badge.className = BADGE_BASE + ' bg-emerald-50 text-emerald-600';
    badge.innerText = '已装入 · 热态';
    detail.innerText = remain > 0
      ? `模型已就绪，提交任务无需冷启动。无任务时 ${formatDuration(remain)} 后自动弹出释放显存。`
      : '模型已就绪，提交任务无需冷启动。';
    loadBtn.disabled = true;
    loadBtn.innerText = '已装入';
    unloadBtn.disabled = false;
    unloadBtn.innerText = '弹出模型';
  } else if (state === 'STOPPING') {
    dot.className = dotBase + 'bg-amber-500 animate-pulse';
    label.innerText = '弹出中';
    badge.className = BADGE_BASE + ' bg-amber-50 text-amber-600';
    badge.innerText = '弹出中';
    detail.innerText = '正在停止模型服务并释放显存…';
    loadBtn.disabled = true;
    loadBtn.innerText = '弹出中…';
    unloadBtn.disabled = true;
    unloadBtn.innerText = '弹出中…';
  } else { // IDLE
    dot.className = dotBase + 'bg-gray-300';
    label.innerText = '未装入';
    badge.className = BADGE_BASE + ' bg-gray-100 text-gray-500';
    badge.innerText = '未装入';
    detail.innerText = st.model_error
      ? `上次装入失败：${st.model_error}`
      : '模型未装入（0 显存占用）。提交任务会自动装入，也可手动装入。';
    loadBtn.disabled = false;
    loadBtn.innerText = '装入模型';
    unloadBtn.disabled = true;
    unloadBtn.innerText = '弹出模型';
  }
}

async function loadModelManually() {
  try {
    const res = await fetch('api/engine/load', { method: 'POST' });
    if (res.status === 401) {
      openLoginModal();
      return;
    }
    if (!res.ok) {
      const err = await res.json().catch(() => ({}));
      showToast('装入请求失败', err.detail || '请稍后重试');
      return;
    }
    showToast('开始装入模型', '预计 20~30 分钟，期间你可以去做别的事。');
    await pollEngineStatus();
    renderModelPanel();
  } catch (err) {
    showToast('装入请求失败', '无法连接服务器');
  }
}

async function unloadModelManually() {
  if (!confirm('弹出模型将立即释放显存？下次任务需要重新冷启动（约 20~30 分钟）。')) return;
  try {
    const res = await fetch('api/engine/unload', { method: 'POST' });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) {
      showToast('无法弹出模型', data.detail || '请稍后重试');
      return;
    }
    showToast('模型已弹出', '显存已完全释放，共用显卡不受影响。');
    await pollEngineStatus();
    renderModelPanel();
  } catch (err) {
    showToast('弹出请求失败', '无法连接服务器');
  }
}

// Dialog focus and scroll management shared by login, settings and video details.
function activeDialog() {
  return ['modal-login', 'modal-settings', 'modal-video-detail'].map(id => document.getElementById(id))
    .find(el => el && !el.classList.contains('hidden'));
}
function beginDialog(modal) {
  modal._returnFocus = document.activeElement;
  document.getElementById('workspace-scroll').style.overflowY = 'hidden';
  modal.querySelector('input, button, [tabindex="0"]')?.focus();
}
function endDialog(modal) {
  if (!activeDialog()) document.getElementById('workspace-scroll').style.overflowY = '';
  modal._returnFocus?.focus();
}
document.addEventListener('keydown', event => {
  const modal = activeDialog();
  if (event.key !== 'Tab' || !modal) return;
  const controls = [...modal.querySelectorAll('button, input, a[href], video[controls], [tabindex="0"]')]
    .filter(el => !el.disabled && el.getClientRects().length);
  if (!controls.length) return;
  const first = controls[0], last = controls[controls.length - 1];
  if (event.shiftKey && (document.activeElement === first || !modal.contains(document.activeElement))) {
    event.preventDefault(); last.focus();
  } else if (!event.shiftKey && (document.activeElement === last || !modal.contains(document.activeElement))) {
    event.preventDefault(); first.focus();
  }
});
function closeMobileNav() {
  document.getElementById('sidebar').classList.remove('mobile-open');
  document.getElementById('sidebar-backdrop').classList.add('hidden');
  document.getElementById('mobile-menu-btn').setAttribute('aria-expanded', 'false');
}
document.getElementById('mobile-menu-btn').addEventListener('click', () => {
  const sidebar = document.getElementById('sidebar');
  const opening = !sidebar.classList.contains('mobile-open');
  sidebar.classList.toggle('mobile-open', opening);
  document.getElementById('sidebar-backdrop').classList.toggle('hidden', !opening);
  document.getElementById('mobile-menu-btn').setAttribute('aria-expanded', String(opening));
});
