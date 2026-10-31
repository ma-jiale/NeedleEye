/**
 * 可视化方案文档的本地图形工具。
 *
 * 这些 SVG 只用于说明交互，避免把方案演示误认为真实生成结果。
 * 所有图形直接嵌入 HTML，不依赖字体服务、远程图片或第三方图标库。
 */
(function exposeDocumentVisuals(global) {
  'use strict';

  // 同一插画会同时出现在节点、缩略图与历史记录里。
  // 为每次调用创建独立 ID，防止 SVG 渐变引用到页面中的另一张插画。
  let illustrationSequence = 0;

  /** 转义插入 HTML / SVG 的文字，也可用于带引号的属性值。 */
  function esc(value) {
    return String(value ?? '').replace(/[&<>"']/g, character => ({
      '&': '&amp;',
      '<': '&lt;',
      '>': '&gt;',
      '"': '&quot;',
      "'": '&#39;',
    })[character]);
  }

  /**
   * 返回 600 × 360 的示意插画。variant 循环使用三组不同风景。
   * label 是可选的角标，例如 A1、A2、B；调用方无需自行转义它。
   */
  function art(variant = 0, label = '') {
    const numericVariant = Number(variant);
    const selected = Number.isFinite(numericVariant)
      ? ((Math.trunc(numericVariant) % 3) + 3) % 3
      : 0;
    const id = `doc-landscape-${++illustrationSequence}`;
    const descriptions = ['蓝紫色山峰与平静湖面', '珊瑚色落日与沙丘', '青绿色群山与薄雾'];

    const scenes = [
      // A1：较冷的蓝紫色山湖，让变化前后的成品容易区分。
      `<defs>
        <linearGradient id="${id}-sky" x1="0" y1="0" x2="0" y2="1">
          <stop offset="0" stop-color="#8b8ed5"/>
          <stop offset="1" stop-color="#e5d8e8"/>
        </linearGradient>
        <linearGradient id="${id}-water" x1="0" y1="0" x2="0.8" y2="1">
          <stop offset="0" stop-color="#9b9ed4"/>
          <stop offset="1" stop-color="#454b83"/>
        </linearGradient>
        <linearGradient id="${id}-mountain" x1="0" y1="0" x2="1" y2="1">
          <stop offset="0" stop-color="#706aab"/>
          <stop offset="1" stop-color="#414574"/>
        </linearGradient>
      </defs>
      <path fill="url(#${id}-sky)" d="M0 0h600v360H0z"/>
      <circle cx="423" cy="103" r="43" fill="#faf1df"/>
      <path fill="#b4a7cf" d="M0 192 75 132 125 162 222 74 313 175 368 128 463 199 541 138 600 183v104H0z"/>
      <path fill="#d9c9e2" d="m181 117 41-43 51 57-35-16-17 8-17-15z"/>
      <path fill="url(#${id}-mountain)" d="M0 219 74 179 127 202 216 156 314 225 393 185 481 236 600 193v101H0z"/>
      <path fill="url(#${id}-water)" d="M0 232c98-11 185 10 290 1s206 9 310-2v129H0z"/>
      <path fill="#c9c5e6" opacity=".28" d="m423 232 19 20-36 4 57 16-66 8 91 32-144 10 54-33-39-14 48-13-14-12z"/>
      <g fill="none" stroke="#ece4f2" stroke-linecap="round" opacity=".38">
        <path d="M286 256h58m83-14h47M176 279h109m162 12h56M330 320h77m-252-11h50"/>
      </g>
      <path fill="#34395e" d="M0 278c29-12 49-10 75 4s66 33 99 39l43 39H0z"/>
      <path fill="#34395e" d="M600 278c-31 9-53 25-78 44l-62 38h140z"/>
      <path fill="#29304d" d="m45 273 13-37 13 37h-9v17h-8v-17zm32 14 16-49 16 49H98v20H88v-20z"/>`,

      // A2：暖色落日与层叠沙丘，缩到小尺寸也能看出与 A1 的区别。
      `<defs>
        <linearGradient id="${id}-sky" x1="0" y1="0" x2="0" y2="1">
          <stop offset="0" stop-color="#d78b91"/>
          <stop offset="1" stop-color="#f7d9bc"/>
        </linearGradient>
        <linearGradient id="${id}-dune" x1="0" y1="0" x2="1" y2="1">
          <stop offset="0" stop-color="#e9aa8e"/>
          <stop offset="1" stop-color="#b9636e"/>
        </linearGradient>
        <linearGradient id="${id}-foreground" x1="0" y1="0" x2="0" y2="1">
          <stop offset="0" stop-color="#a85e72"/>
          <stop offset="1" stop-color="#754b68"/>
        </linearGradient>
      </defs>
      <path fill="url(#${id}-sky)" d="M0 0h600v360H0z"/>
      <circle cx="397" cy="123" r="56" fill="#fff1ce"/>
      <path fill="#e9bbb0" d="M0 199c88-33 128-20 193-4 87 22 123-27 212-16 63 7 133 39 195 6v175H0z"/>
      <path fill="#ce8d8c" d="M0 240c84 10 117-54 202-56 84-2 135 66 210 59 76-7 126-39 188-30v147H0z"/>
      <path fill="url(#${id}-dune)" d="M0 247c86-44 145-37 217 2 73 40 141 66 230 38 63-20 112-47 153-34v107H0z"/>
      <path fill="#f0bd9b" d="M0 247c86-44 145-37 217 2 46 25 83 43 130 46-70 0-121-23-166-42-60-25-113-33-181-6z"/>
      <path fill="url(#${id}-foreground)" d="M0 344c96-17 122-69 217-67 82 2 154 77 240 53 48-13 88-47 143-44v74H0z"/>
      <g fill="none" stroke="#f7d3b8" stroke-width="1.5" opacity=".52">
        <path d="M320 303c34 9 66 8 97 0m-64 16c29 4 53 0 77-7M49 250c42-8 77-5 110 6"/>
      </g>
      <g fill="none" stroke="#865f78" stroke-width="2" stroke-linecap="round">
        <path d="M126 110q8-8 16 0 8-8 16 0m27-25q6-6 12 0 6-6 12 0"/>
      </g>`,

      // B：青绿色薄雾山谷，可用于展示下游成品或抽出的独立节点。
      `<defs>
        <linearGradient id="${id}-sky" x1="0" y1="0" x2="0" y2="1">
          <stop offset="0" stop-color="#91bbb5"/>
          <stop offset="1" stop-color="#e3e7ce"/>
        </linearGradient>
        <linearGradient id="${id}-water" x1="0" y1="0" x2="0" y2="1">
          <stop offset="0" stop-color="#9bc5b8"/>
          <stop offset="1" stop-color="#4c8983"/>
        </linearGradient>
        <linearGradient id="${id}-ridge" x1="0" y1="0" x2="1" y2="1">
          <stop offset="0" stop-color="#3b827a"/>
          <stop offset="1" stop-color="#265e62"/>
        </linearGradient>
      </defs>
      <path fill="url(#${id}-sky)" d="M0 0h600v360H0z"/>
      <circle cx="185" cy="106" r="39" fill="#f2efd3"/>
      <path fill="#acc7b7" d="M0 180 86 128 148 165 234 94 321 180 403 117 491 186 559 146 600 174v186H0z"/>
      <path fill="#79a99d" d="M0 211 92 178 175 203 274 151 360 223 445 174 525 227 600 193v167H0z"/>
      <path fill="#d3dfca" opacity=".64" d="M0 220c83-15 153 3 231-6s131-3 201 5 121 8 168-3v18c-77 8-142-6-215-1s-131 8-205-1S67 236 0 240z"/>
      <path fill="url(#${id}-water)" d="M0 241c127-16 227 9 345-2 104-9 191 8 255-1v122H0z"/>
      <path fill="#e7e6c7" opacity=".3" d="m185 239 23 9-37 12 52 9-70 16 67 11-97 29 147 35H98l35-41-17-15 35-24-20-11 33-16z"/>
      <g fill="none" stroke="#e6ebd8" stroke-linecap="round" opacity=".44">
        <path d="M274 266h66m-164 14h44m154 17h94M218 321h88m-211-1h56"/>
      </g>
      <path fill="url(#${id}-ridge)" d="M600 180c-43 27-58 52-98 73-33 18-36 38-81 51-37 11-72 25-101 56h280z"/>
      <path fill="#245958" d="M0 289c38-8 68 13 98 26 32 14 56 19 84 45H0z"/>
      <path fill="#1e4f50" d="m506 246 12-35 12 35h-8v15h-8v-15zm30-13 15-48 15 48h-10v22h-10v-22z"/>`,
    ];

    // 角标长度受限制只是为了保持图面整洁；无论长短都先进行 HTML 转义。
    const labelText = String(label ?? '');
    const shortLabel = Array.from(labelText).slice(0, 18).join('');
    const labelWidth = Math.min(250, Math.max(48, Array.from(shortLabel).length * 14 + 26));
    const badge = shortLabel
      ? `<g transform="translate(22 20)">
          <rect width="${labelWidth}" height="34" rx="17" fill="#fffdf9" fill-opacity=".92"/>
          <text x="${labelWidth / 2}" y="22" text-anchor="middle" fill="#343044"
            font-family="ui-sans-serif,system-ui,sans-serif" font-size="14" font-weight="600">${esc(shortLabel)}</text>
        </g>`
      : '';

    return `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 600 360" width="600" height="360"
      role="img" aria-label="${esc(labelText || descriptions[selected])}" focusable="false"
      preserveAspectRatio="xMidYMid slice">${scenes[selected]}${badge}</svg>`;
  }

  // 图标统一使用 24 单位坐标。路径只负责轮廓，颜色由正文的 currentColor 决定。
  const iconPaths = {
    image: '<rect x="3" y="3" width="18" height="18" rx="3"/><circle cx="8.5" cy="8.5" r="1.5"/><path d="m3 17 5-5 4 4 4-6 5 7"/>',
    video: '<rect x="3" y="5" width="13" height="14" rx="3"/><path d="m16 10 5-3v10l-5-3z"/>',
    link: '<path d="m10 13 4-4m-5 6-2 2a4 4 0 0 1-5-6l4-4a4 4 0 0 1 6 0m0 2 3-3a4 4 0 0 1 6 6l-4 4a4 4 0 0 1-6 0"/>',
    arrow: '<path d="M4 12h16m-6-6 6 6-6 6"/>',
    swap: '<path d="M4 8h16m-4-4 4 4-4 4M20 16H4m4-4-4 4 4 4"/>',
    play: '<path d="m8 5 11 7-11 7z"/>',
    pause: '<path d="M8 5v14M16 5v14"/>',
    check: '<path d="m5 12 4 4L19 6"/>',
    x: '<path d="m6 6 12 12M6 18 18 6"/>',
    plus: '<path d="M12 5v14M5 12h14"/>',
    chevron: '<path d="m9 5 7 7-7 7"/>',
    download: '<path d="M12 3v12m-5-5 5 5 5-5M4 16v4a1 1 0 0 0 1 1h14a1 1 0 0 0 1-1v-4"/>',
    copy: '<rect x="8" y="8" width="13" height="13" rx="2"/><path d="M16 8V5a2 2 0 0 0-2-2H5a2 2 0 0 0-2 2v9a2 2 0 0 0 2 2h3"/>',
    settings: '<path d="M4 7h10m4 0h2M4 17h2m4 0h10"/><circle cx="16" cy="7" r="2"/><circle cx="8" cy="17" r="2"/>',
    history: '<path d="M3 11a9 9 0 1 1 2.6 7.4M3 4v7h7m2-4v5l3 2"/>',
    save: '<path d="M5 3h12l4 4v12a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2zM7 3v6h9V3M7 21v-7h10v7"/>',
    trash: '<path d="M3 6h18M9 6V3h6v3M5 6l1 14h12l1-14M10 10v6m4-6v6"/>',
    undo: '<path d="M3 5v6h6m-6 0 4-4a8 8 0 1 1 1 12"/>',
    cursor: '<path d="m4 3 16 10-7 1-4 7z"/>',
    zoom: '<circle cx="10.5" cy="10.5" r="6.5"/><path d="m16 16 5 5M7.5 10.5h6m-3-3v6"/>',
    nodes: '<rect x="2" y="8" width="6" height="8" rx="1.5"/><rect x="16" y="2" width="6" height="7" rx="1.5"/><rect x="16" y="15" width="6" height="7" rx="1.5"/><path d="M8 12h4V5.5h4m-4 6.5v6.5h4"/>',
  };

  /**
   * 返回装饰用途的线性图标。按钮的可访问名称应由按钮本身提供。
   * 未知名称回退为 image；尺寸只接受有效数值，防止属性注入。
   */
  function icon(name, size = 20) {
    const numericSize = Number(size);
    const safeSize = Number.isFinite(numericSize) && numericSize > 0 ? numericSize : 20;
    const path = Object.prototype.hasOwnProperty.call(iconPaths, name) ? iconPaths[name] : iconPaths.image;
    return `<svg xmlns="http://www.w3.org/2000/svg" width="${safeSize}" height="${safeSize}"
      viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7"
      stroke-linecap="round" stroke-linejoin="round" aria-hidden="true" focusable="false">${path}</svg>`;
  }

  global.DocVisuals = Object.freeze({ art, icon, esc });
})(globalThis);
