/*
 * V Studio 动态方案文档。
 *
 * 每个章节是一个独立的教学情景，只改变该章节的页面状态。
 * 这里没有业务后端、文件上传或模型请求，也不把示例状态写入浏览器存储。
 * 将示意拆成独立初始化函数，便于逐条对照规范、修改说明和检查交互。
 */
(() => {
  'use strict';

  const { art, icon, esc } = globalThis.DocVisuals;
  const $ = (id) => document.getElementById(id);
  const $$ = (selector) => Array.from(document.querySelectorAll(selector));
  const on = (id, action) => $(id).addEventListener('click', action);
  const clone = (value) => JSON.parse(JSON.stringify(value));

  // 只有本文内预先声明的 SVG 插画及转义后的示例文字进入 innerHTML。
  $$('[data-icon]').forEach((element) => { element.innerHTML = icon(element.dataset.icon); });
  $$('[data-art]').forEach((element) => {
    element.innerHTML = art(Number(element.dataset.art), element.dataset.artLabel || '');
  });

  const results = [
    { name: 'A1', variant: 0, prompt: '湖面映着远山，清晨的光线柔和而安静。', reference: '素材 R1', model: 'Studio Image · 示意', ratio: '16:9', resolution: '1024' },
    { name: 'A2', variant: 1, prompt: '沙丘与落日，暖色天空下的电影感构图。', reference: '素材 R2', model: 'Studio Image · 示意', ratio: '16:9', resolution: '1024' },
    { name: 'A3', variant: 2, prompt: '青绿的山谷和蜿蜒河流，空气清澈明亮。', reference: '素材 R3', model: 'Studio Image · 示意', ratio: '16:9', resolution: '1024' },
  ];

  function selectButtons(selector, attribute, selected) {
    $$(selector).forEach((button) => {
      const active = button.getAttribute(attribute) === selected;
      button.classList.toggle('selected', active);
      button.setAttribute('aria-pressed', String(active));
    });
  }

  function initDocumentControls() {
    const media = window.matchMedia('(prefers-reduced-motion: reduce)');
    let reduced = media.matches;
    const applyMotion = () => {
      document.documentElement.classList.toggle('reduce-motion', reduced);
      $('motion-toggle').setAttribute('aria-pressed', String(reduced));
      $('motion-toggle').innerHTML = `${icon(reduced ? 'play' : 'pause')}<span>${reduced ? '动态已减少' : '减少动态'}</span>`;
      document.dispatchEvent(new CustomEvent('document-motion-change', { detail: reduced }));
    };
    on('motion-toggle', () => { reduced = !reduced; applyMotion(); });
    media.addEventListener('change', (event) => { reduced = event.matches; applyMotion(); });
    applyMotion();

    const chapters = $$('.chapter');
    const navigation = $$('#chapter-nav a');
    let scheduled = false;
    function updateReadingPosition() {
      const current = [...chapters].reverse().find((section) => section.getBoundingClientRect().top <= 150) || chapters[0];
      navigation.forEach((link) => {
        const active = link.hash === `#${current.id}`;
        link.classList.toggle('active', active);
        if (active) link.setAttribute('aria-current', 'location');
        else link.removeAttribute('aria-current');
      });
      const scrollable = document.documentElement.scrollHeight - window.innerHeight;
      $('reading-progress').style.width = `${scrollable > 0 ? Math.min(100, window.scrollY / scrollable * 100) : 100}%`;
      scheduled = false;
    }
    window.addEventListener('scroll', () => {
      if (!scheduled) { scheduled = true; requestAnimationFrame(updateReadingPosition); }
    }, { passive: true });
    window.addEventListener('resize', updateReadingPosition);
    updateReadingPosition();

    on('expand-reference', () => { $$('#full-spec details').forEach((item) => { item.open = true; }); });
    on('collapse-reference', () => { $$('#full-spec details').forEach((item) => { item.open = false; }); });
    // 打印展开全部细则，返回阅读后恢复读者原先展开的章节。
    let openBeforePrint = null;
    window.addEventListener('beforeprint', () => {
      if (openBeforePrint) return;
      openBeforePrint = $$('details').map((element) => [element, element.open]);
      openBeforePrint.forEach(([element]) => { element.open = true; });
    });
    window.addEventListener('afterprint', () => {
      openBeforePrint?.forEach(([element, wasOpen]) => { element.open = wasOpen; });
      openBeforePrint = null;
    });
    on('print-doc', () => window.print());
  }

  function initGuiAndStory() {
    const workspace = document.querySelector('.gui-mock');
    const wire = workspace.querySelector('.gui-wire');
    const outputPort = document.createElement('span');
    const inputPort = document.createElement('span');
    outputPort.className = 'gui-port gui-output-port';
    inputPort.className = 'gui-port gui-input-port';
    workspace.querySelector('.gui-source').append(outputPort);
    workspace.querySelector('.gui-generator').append(inputPort);
    // 节点位置会随屏幕宽度改变；连线端点以实际端口坐标计算，避免缩放后悬空。
    function updateGuiWire() {
      const bounds = wire.getBoundingClientRect();
      const source = outputPort.getBoundingClientRect();
      const target = inputPort.getBoundingClientRect();
      if (!bounds.width || !bounds.height) return;
      const start = { x: source.left - bounds.left + source.width / 2, y: source.top - bounds.top + source.height / 2 };
      const end = { x: target.left - bounds.left + target.width / 2, y: target.top - bounds.top + target.height / 2 };
      const bend = Math.max(20, (end.x - start.x) * .5);
      wire.setAttribute('viewBox', `0 0 ${bounds.width} ${bounds.height}`);
      wire.querySelector('path').setAttribute('d', `M${start.x} ${start.y} C${start.x + bend} ${start.y} ${end.x - bend} ${end.y} ${end.x} ${end.y}`);
    }
    const resizeObserver = new ResizeObserver(updateGuiWire);
    resizeObserver.observe(workspace);
    resizeObserver.observe(workspace.querySelector('.gui-generator'));
    const descriptions = {
      empty: '首次进入或新建画布时为空。加号与右键菜单创建节点；导入的图片落在用户松开的位置。',
      selected: '选中节点后展开编辑区：引用图片在文字上方，模型与参数在下方。未选中的节点保留预览和状态。',
      generating: '生成时仅预览区域模糊，竖直光条从左向右移动。文字和参数保持清晰，任务输入已在提交时固定。',
    };
    $$('[data-gui]').forEach((button) => button.addEventListener('click', () => {
      workspace.dataset.scene = button.dataset.gui;
      const generating = button.dataset.gui === 'generating';
      workspace.querySelector('.fake-generate').classList.toggle('gui-task-actions', generating);
      workspace.querySelector('.fake-generate').innerHTML = generating
        ? '<span>生成中 · 已固定本次输入</span><span class="gui-cancel">取消</span>'
        : '✦ 生成图像';
      selectButtons('[data-gui]', 'data-gui', button.dataset.gui);
      $('gui-caption').textContent = descriptions[button.dataset.gui];
      updateGuiWire();
    }));

    const steps = [
      ['空白画布', '创建起点', '首次进入得到一张空白画布。先创建图像或视频节点，也可以先导入图片。', 'nodes'],
      ['导入素材', '拖入图片', '把图片拖到画布中，松开的位置出现固定素材节点；多张图片按导入顺序排列。', 'image'],
      ['连接引用', '线即输入', '从素材输出端连到生成节点。输入缩略图与引用连线同时出现，并遵循所选模型的能力。', 'link'],
      ['描述与生成', '提交时固定', '输入文字、选择模型与参数，点击生成。本次输入立即固定；排队和生成期间仍能编辑下一次设置。', 'settings'],
      ['翻选结果', '顶部即输出', '新成品自动放到牌堆顶部。翻到喜欢的一张，直接下游的引用随之更新，但不会自动生成。', 'history'],
      ['抽出分支', '带着记录继续', '将选中成品抽出为新节点，继承当时的提示词、模型参数和固定历史图片，形成新的创作分支。', 'copy'],
    ];
    let index = 0;
    let timer = null;
    function renderStory() {
      $('story-track').innerHTML = steps.map(([title, subtitle, , symbol], position) => `<button class="story-step ${position === index ? 'active' : ''} ${position < index ? 'complete' : ''}" data-step="${position}" aria-pressed="${position === index}"><span class="step-number">${icon(symbol)}</span><b class="step-title">${esc(title)}</b><small class="step-subtitle">${esc(subtitle)}</small></button>`).join('');
      $('story-index').textContent = `${String(index + 1).padStart(2, '0')} / 06`;
      $('story-copy').textContent = steps[index][2];
      $('story-prev').disabled = index === 0;
      $('story-next').disabled = index === steps.length - 1;
      $('story-play').innerHTML = `${icon(timer ? 'pause' : 'play')}${timer ? '暂停流程' : '播放流程'}`;
      $('story-play').setAttribute('aria-pressed', String(Boolean(timer)));
    }
    function stopStory() { clearInterval(timer); timer = null; renderStory(); }
    on('story-prev', () => { stopStory(); index = Math.max(0, index - 1); renderStory(); });
    on('story-next', () => { stopStory(); index = Math.min(steps.length - 1, index + 1); renderStory(); });
    $('story-track').addEventListener('click', (event) => {
      const button = event.target.closest('[data-step]');
      if (!button) return;
      stopStory(); index = Number(button.dataset.step); renderStory();
    });
    on('story-play', () => {
      if (timer) { stopStory(); return; }
      if (index === steps.length - 1) index = 0;
      timer = setInterval(() => {
        if (index === steps.length - 1) { stopStory(); return; }
        index += 1; renderStory();
      }, 2600);
      renderStory();
    });
    document.addEventListener('document-motion-change', (event) => { if (event.detail) stopStory(); });
    renderStory();
  }

  function initNodeLayers() {
    let selected = 0;
    let edited = false;
    function render() {
      const result = results[selected];
      const prompt = edited ? '把画面调整为夜色，加入星空与柔和的灯光。' : results[0].prompt;
      $('draft-text').textContent = prompt;
      $('draft-output-name').textContent = result.name;
      $('draft-output-art').innerHTML = art(result.variant, result.name);
      $('draft-record-text').textContent = `提示词：${result.prompt} 实际引用：${result.reference}；${result.model}，${result.ratio}，${result.resolution}。`;
      $('draft-layer').classList.toggle('is-dirty', prompt !== result.prompt);
      $('draft-caption').textContent = prompt !== result.prompt
        ? '当前设置与此结果不同。编辑区保留你的草稿；当前输出与历史记录共同指向所选成品，下游只跟随当前输出。'
        : '当前设置与顶部成品一致。试着只修改提示词，或翻到另一张成品，观察三份内容的变化。';
    }
    on('draft-edit', () => { edited = !edited; render(); });
    on('draft-flip', () => { selected = (selected + 1) % 2; render(); });
    on('draft-reset', () => { selected = 0; edited = false; render(); });
    render();
  }

  function initConnections() {
    function render(connected) {
      $('connection-scene').classList.toggle('is-connected', connected);
      $('connection-thumbnail').innerHTML = connected ? `<span class="reference-art">${art(0)}</span><span>素材 A · 参考图 1</span>` : '引用图片将出现在这里';
      $('connection-label').textContent = connected ? '引用关系已建立' : '尚未引用';
      $('connect-action').disabled = connected;
      $('disconnect-action').disabled = !connected;
      $('connection-caption').textContent = connected
        ? '连线和引用缩略图同时出现。删除引用缩略图时，对应连线也会消失，左侧素材节点继续保留。'
        : '没有引用时，不显示连接线。点击“建立引用”观察连线与缩略图同步出现。';
    }
    on('connect-action', () => render(true));
    on('disconnect-action', () => render(false));
    render(false);
  }

  function initVideoModes() {
    // slots 分别代表首帧、尾帧；空位使用 null，删除和交换都不会偷偷移动另一张图。
    let state = { mode: 'keyframes', slots: ['A', null], references: [], sources: ['A'] };
    const undo = [];
    const variantOf = (name) => 'ABCD'.indexOf(name) % 3;
    const currentInputs = () => state.mode === 'keyframes' ? state.slots.filter(Boolean) : state.references;
    function imageSlot(name, label, position, frame) {
      return `<div class="${frame ? 'frame-slot' : 'reference-item'} ${name ? '' : 'is-empty'}"><div class="${frame ? 'frame-label' : 'reference-label'}">${esc(label)}${name ? `<button class="remove-reference" data-remove-input="${position}" aria-label="移除${esc(label)}图片">${icon('x', 14)}</button>` : ''}</div><div class="${frame ? 'frame-art' : 'reference-art'}">${name ? art(variantOf(name), name) : `<span>${icon('image', 24)}<small>未设置${esc(label)}</small></span>`}</div></div>`;
    }
    function render(message) {
      const inputs = currentInputs();
      $('video-sources').innerHTML = state.sources.map((name) => `<div class="source-card ${inputs.includes(name) ? 'active' : 'is-unused'}">${art(variantOf(name), name)}<small>${inputs.includes(name) ? '正在引用' : '仍在画布 · 未引用'}</small></div>`).join('');
      selectButtons('[data-video-mode]', 'data-video-mode', state.mode);
      $('video-inputs').innerHTML = state.mode === 'keyframes'
        ? `<div class="frame-pair">${imageSlot(state.slots[0], '首帧', 0, true)}<button class="swap-button icon-button" id="video-swap" aria-label="交换首尾帧" ${inputs.length ? '' : 'disabled'}>${icon('swap')}</button>${imageSlot(state.slots[1], '尾帧', 1, true)}</div>`
        : `<div class="reference-grid">${state.references.length ? state.references.map((name, index) => imageSlot(name, `参考 ${index + 1}`, index, false)).join('') : '<p class="empty-reference">没有参考图，可使用模型支持的文字生成。</p>'}</div>`;
      $('video-undo').disabled = undo.length === 0;
      if (message) $('video-caption').textContent = message;
    }
    $$('[data-video-preset]').forEach((button) => button.addEventListener('click', () => {
      const preset = button.dataset.videoPreset;
      state = preset === 'four'
        ? { mode: 'reference', slots: [null, null], references: ['A', 'B', 'C', 'D'], sources: ['A', 'B', 'C', 'D'] }
        : { mode: 'keyframes', slots: ['A', preset === 'two' ? 'B' : null], references: [], sources: preset === 'two' ? ['A', 'B'] : ['A'] };
      undo.length = 0;
      selectButtons('[data-video-preset]', 'data-video-preset', preset);
      render(preset === 'four' ? '四张图片按 A、B、C、D 的顺序引用。切换到首尾帧，观察哪些输入会保留。' : preset === 'two' ? 'A 是首帧，B 是尾帧。点击中间的交换按钮，同时交换图片与角色。' : '唯一的 A 默认进入首帧。点击中间的交换按钮，可以把它移到尾帧。');
    }));
    $$('[data-video-mode]').forEach((button) => button.addEventListener('click', () => {
      const mode = button.dataset.videoMode;
      if (mode === state.mode) return;
      undo.push(clone(state));
      const inputs = currentInputs();
      state.mode = mode;
      if (mode === 'keyframes') {
        state.slots = [inputs[0] || null, inputs[1] || null];
        state.references = [];
        const removed = Math.max(0, inputs.length - 2);
        render(`按原顺序保留${inputs.slice(0, 2).join('、') || '零张图片'}。${removed ? `移除了 ${removed} 张多余引用及其连线，来源素材仍在画布。` : '首尾帧各有一个位置。'}可以撤销此次切换。`);
      } else {
        state.references = inputs;
        state.slots = [null, null];
        render(`参考图按首帧、尾帧顺序接收当前存在的 ${inputs.length} 张图片。之前移除的输入不会自动恢复。`);
      }
    }));
    $('video-inputs').addEventListener('click', (event) => {
      if (event.target.closest('#video-swap')) {
        [state.slots[0], state.slots[1]] = [state.slots[1], state.slots[0]];
        render(`角色已交换：首帧 ${state.slots[0] || '为空'}，尾帧 ${state.slots[1] || '为空'}。实际提交使用交换后的角色。`);
      }
      const remove = event.target.closest('[data-remove-input]');
      if (remove) {
        const index = Number(remove.dataset.removeInput);
        if (state.mode === 'keyframes') state.slots[index] = null;
        else state.references.splice(index, 1);
        render('这张图片的引用与连线一起移除，来源节点保留。首尾帧的剩余图片保持原角色。');
      }
    });
    on('video-undo', () => {
      if (!undo.length) return;
      state = undo.pop();
      render(`已撤销切换，恢复${state.mode === 'reference' ? '参考图' : '首尾帧'}模式、原来的 ${currentInputs().length} 张图片、顺序及对应连线。`);
    });
    selectButtons('[data-video-preset]', 'data-video-preset', 'one');
    render('唯一的 A 默认进入首帧。点击中间的交换按钮，可以把它移到尾帧。');
  }

  function initHistory() {
    let selected = 0;
    let extracted = null;
    function render() {
      const result = results[selected];
      $('deck-card').innerHTML = art(result.variant, result.name);
      $('deck-downstream').innerHTML = art(result.variant, `引用 ${result.name}`);
      $('deck-active-name').textContent = result.name;
      $('deck-count').textContent = `${selected + 1} / ${results.length}`;
      $('deck-prev').disabled = selected === 0;
      $('deck-next').disabled = selected === results.length - 1;
      $('extracted-panel').hidden = !extracted;
      if (extracted) {
        $('extracted-panel').innerHTML = `<div class="extracted-art">${art(extracted.variant, `新节点 · ${extracted.name}`)}</div><div class="extracted-copy"><span class="scope-label current">已抽出 · 独立生成节点</span><h3>完整继承 ${esc(extracted.name)} 的生成记录</h3><p>${esc(extracted.prompt)}</p><p class="muted">${esc(extracted.model)} · ${esc(extracted.ratio)} · ${esc(extracted.resolution)}<br>实际输入：${esc(extracted.reference)} · 参考图 1</p><div class="extracted-input">${icon('link', 16)}固定历史素材 → 新节点，保留原有引用顺序和用途</div></div>`;
        $('deck-caption').textContent = `原节点顶部现在是 ${result.name}，B 的引用随之更新。抽出的节点仍保留 ${extracted.name} 及它自己的历史设置和固定输入。原牌堆仍有 3 张成品。`;
      } else {
        $('deck-caption').textContent = `当前输出 ${result.name}，B 的引用同步为 ${result.name}。翻牌不重新生成 B；抽出后再翻牌，可观察独立分支的稳定性。`;
      }
    }
    on('deck-prev', () => { selected = Math.max(0, selected - 1); render(); });
    on('deck-next', () => { selected = Math.min(results.length - 1, selected + 1); render(); });
    // 抽出读取所选结果的记录，并复制到新情景；以后翻牌不能改写这份记录。
    on('deck-extract', () => { extracted = clone(results[selected]); render(); });
    on('deck-reset', () => { selected = 0; extracted = null; render(); });
    render();
  }

  function initGeneration() {
    const timeline = [['queued', '排队'], ['preparing', '模型准备'], ['generating', '生成'], ['success', '成品入栈']];
    let currentInput = 0;
    let submittedInput = null;
    let output = 0;
    let status = 'idle';
    let taskVersion = 0;
    let timers = [];
    const active = () => ['queued', 'preparing', 'generating', 'cancelling'].includes(status);
    const statusLabels = { idle: '准备好开始演示', queued: '排队中', preparing: '模型准备中', generating: '正在生成', success: '生成成功', failed: '生成失败', cancelling: '取消中', cancelled: '已取消' };
    function clearTaskTimers() { timers.forEach(clearTimeout); timers = []; taskVersion += 1; }
    function later(delay, nextStatus, version) {
      timers.push(setTimeout(() => {
        // 取消和重置使旧任务版本失效，迟到回调不能覆盖新任务或当前输出。
        if (taskVersion !== version) return;
        status = nextStatus;
        if (nextStatus === 'success') output = submittedInput;
        render();
      }, delay));
    }
    function render() {
      $('task-current-label').textContent = results[currentInput].name;
      $('task-current-art').innerHTML = art(currentInput, results[currentInput].name);
      $('task-snapshot-label').textContent = submittedInput === null ? '提交后固定本次输入' : `本次任务输入：${results[submittedInput].name}（已固定）`;
      $('task-preview').dataset.state = status;
      $('task-preview').classList.toggle('is-generating', status === 'generating');
      $('task-preview-art').innerHTML = art(output, status === 'success' ? '新成品 · 示意' : '已有成品 · 示意');
      $('task-status-text').textContent = statusLabels[status];
      $('task-status-icon').innerHTML = icon(status === 'success' ? 'check' : status === 'failed' ? 'x' : status === 'idle' ? 'play' : 'history', 26);
      $('task-status-detail').textContent = status === 'idle' ? '整个流程约 7 秒，可随时取消'
        : status === 'success' ? `使用 ${results[submittedInput].name} 完成，成功后新成品才进入牌堆`
        : status === 'failed' ? '示例：服务中断。原有成品保留，可按原输入重试'
        : status === 'cancelled' ? '取消已确认，旧成品与当前设置保留'
        : status === 'cancelling' ? '等待停止确认，确认后才能再次提交'
        : `使用已固定的 ${results[submittedInput].name}，当前编辑不会影响本次任务`;
      $('task-start').disabled = active();
      $('task-cancel').disabled = !active() || status === 'cancelling';
      $('task-fail').disabled = !active() || status === 'cancelling';
      $('task-retry').hidden = status !== 'failed';
      const stage = timeline.findIndex(([key]) => key === status);
      $('task-timeline').innerHTML = timeline.map(([key, label], index) => `<div class="timeline-step ${status === key ? 'active' : ''} ${stage > index ? 'complete' : ''}"><span>${stage > index ? '✓' : index + 1}</span><b>${label}</b></div>`).join('');
      $('task-caption').textContent = submittedInput === null
        ? '提交后立即切换上游图片，观察“当前引用”和“本次任务输入”的区别。'
        : currentInput !== submittedInput
          ? `当前引用已是 ${results[currentInput].name}，本次任务仍使用提交时的 ${results[submittedInput].name}。${status === 'success' ? '当前设置与新成品记录仍有差异。' : '新设置只作用于下一次提交。'}`
          : `本次任务和当前引用都是 ${results[currentInput].name}。${status === 'failed' ? '重试沿用此次提交；点击“提交一次生成”则使用当前设置。' : status === 'success' ? '成功后新成品才会成为下游可以引用的输出。' : '可以切换上游，查看固定输入的规则。'}`;
    }
    function start(retry) {
      if (active()) return;
      clearTaskTimers();
      // 普通提交读取当前输入；失败重试复用原快照，不混入之后的编辑。
      if (!retry || submittedInput === null) submittedInput = currentInput;
      status = 'queued';
      const version = taskVersion;
      later(1000, 'preparing', version);
      later(2200, 'generating', version);
      later(7000, 'success', version);
      render();
    }
    on('task-start', () => start(false));
    on('task-retry', () => start(true));
    on('task-change', () => { currentInput = (currentInput + 1) % 2; render(); });
    on('task-fail', () => {
      if (!active() || status === 'cancelling') return;
      clearTaskTimers(); status = 'failed'; render();
    });
    on('task-cancel', () => {
      if (!active() || status === 'cancelling') return;
      clearTaskTimers(); status = 'cancelling'; render();
      later(650, 'cancelled', taskVersion);
    });
    on('task-reset', () => {
      clearTaskTimers(); currentInput = 0; submittedInput = null; output = 0; status = 'idle'; render();
    });
    render();
  }

  function initPropagation() {
    let a = 0;
    let b = 0;
    let bUsedInput = 0;
    let running = false;
    let timer = null;
    const node = (name, title, variant, input, dirty, generating) => `<div class="chain-node ${dirty ? 'is-dirty' : ''} ${generating ? 'is-generating' : ''}"><div class="chain-heading"><b>${name}</b><span>${title}</span></div>${input ? `<div class="chain-input">当前输入：${input}</div>` : '<div class="chain-input">手动翻选顶部成品</div>'}<div class="chain-art">${art(variant)}</div><div class="chain-output">当前输出：${name === 'A' ? `A${a + 1}` : name === 'B' ? `B${b + 1}` : 'C1'}</div><p class="chain-status">${generating ? '正在生成 · 旧输出仍保留' : dirty ? '当前设置与此结果不同' : '输入与成品记录一致'}</p></div>`;
    function render() {
      $('chain-scene').innerHTML = node('A', '上游节点', a, null, false, false)
        + `<div class="chain-arrow">${icon('arrow')}<small>更新 B 输入</small></div>`
        + node('B', '中间节点', b % 3, `A${a + 1}`, a !== bUsedInput, running)
        + `<div class="chain-arrow">${icon('arrow')}<small>取 B 当前输出</small></div>`
        + node('C', '下游节点', 2, `B${b + 1}`, b !== 0, false);
      $('chain-generate').disabled = running;
      $('chain-caption').textContent = running
        ? 'B 正在使用提交时的 A 生成。B 的旧成品继续作为输出，因此 C 仍引用原有图片。'
        : a !== bUsedInput
          ? `A 现在输出 A${a + 1}，B 的输入已更新，但仍输出 B${b + 1}。C 仍引用 B${b + 1}，变化没有越过 B。`
          : b > 0 ? `B 的新成品 B${b + 1} 已置顶，C 的输入此时才更新。C 保留旧成品，等待用户手动生成。`
            : '起始关系：B 引用 A1，C 引用 B1。先让 A 翻牌，再手动生成 B，观察两次变化的边界。';
    }
    on('chain-flip', () => { a = (a + 1) % 2; render(); });
    on('chain-generate', () => {
      if (running) return;
      const snapshot = a;
      running = true; render();
      timer = setTimeout(() => { b += 1; bUsedInput = snapshot; running = false; render(); }, 1400);
    });
    on('chain-reset', () => { clearTimeout(timer); a = 0; b = 0; bUsedInput = 0; running = false; render(); });
    render();
  }

  function initPersistence() {
    let edited = false;
    let saved = false;
    let saving = false;
    let reloading = false;
    let timer = null;
    function render() {
      $('save-node').classList.toggle('is-edited', edited);
      $('save-node').querySelector('[data-art]').innerHTML = art(edited ? 1 : 0);
      $('save-node-text').textContent = edited ? '暖色沙丘 · A2' : '湖畔日落 · A1';
      $('save-status').textContent = reloading ? '恢复中' : saving ? '保存中…' : '已保存';
      $('save-status').classList.toggle('is-saving', saving);
      $('save-canvas').classList.toggle('is-reloading', reloading);
      $('save-note').textContent = reloading ? '读取最近成功保存的状态…' : saving ? '正在同步位置、提示词和顶部选择…' : '提示词、位置、顶部选择已保存';
      $('save-edit').disabled = reloading;
      $('save-reload').disabled = saving || reloading;
    }
    on('save-edit', () => {
      edited = !edited; saving = true; clearTimeout(timer); render();
      $('save-caption').textContent = '位置、草稿与顶部成品已修改。等待“已保存”后，试着重新打开。';
      timer = setTimeout(() => {
        saved = edited; saving = false; render();
        $('save-caption').textContent = '画布状态已保存。点击“模拟重新打开”查看恢复；这个情景只在本页内运行。';
      }, 850);
    });
    on('save-reload', () => {
      if (saving || reloading) return;
      reloading = true; render();
      timer = setTimeout(() => {
        edited = saved; reloading = false; render();
        $('save-caption').textContent = '已恢复最近保存的位置、文字与顶部选择。真实产品同时恢复服务记录中的任务状态，不会重新提交任务。';
      }, 900);
    });
    on('save-reset', () => {
      clearTimeout(timer); edited = false; saved = false; saving = false; reloading = false; render();
      $('save-caption').textContent = '先修改画布，再模拟重新打开，观察位置、文字和顶部结果的恢复。本情景仅在页面内演示。';
    });
    render();
  }

  function initAcceptance() {
    const cases = [
      ['connections', '导入与连接', '素材、引用缩略图与连线对应；上传未就绪时禁止提交。'],
      ['video-modes', '唯一首帧换到尾帧', '保留正确角色；模型不支持时说明原因。'],
      ['video-modes', '两张首尾帧互换', '缩略图、连线角色与实际提交保持一致。'],
      ['video-modes', '四张参考图切首尾帧', '仅保留前两张，来源素材保留，撤销恢复完整列表。'],
      ['video-modes', '切回参考图', '不自动恢复之前删除的输入。'],
      ['generation', '生成期间编辑或翻牌', '本次固定输入保持不变，后续设置差异继续显示。'],
      ['propagation', 'A → B → C 的变化', 'B 的输出没变时，C 的输入保持不变。'],
      ['history', '从旧成品抽出', '原牌堆保留，新节点准确继承历史记录与固定输入。'],
      ['generation', '失败后重试', '沿用失败任务的原提交，不混入之后的编辑。'],
      ['persistence', '重新打开画布', '恢复位置、输入、牌顶和任务，不重复提交。'],
      ['persistence', '删除后撤销', '恢复节点和合法连线，不重发已执行的任务。'],
    ];
    $('acceptance-list').innerHTML = cases.map(([target, title, description], index) => `<a class="acceptance-item" href="#${target}"><span class="acceptance-number">${String(index + 1).padStart(2, '0')}</span><span class="acceptance-copy"><b>${esc(title)}</b><small>${esc(description)}</small></span>${icon('arrow', 18)}</a>`).join('');
  }

  initDocumentControls();
  initGuiAndStory();
  initNodeLayers();
  initConnections();
  initVideoModes();
  initHistory();
  initGeneration();
  initPropagation();
  initPersistence();
  initAcceptance();
})();
