# T6 — #110 真机验收环境（Mac Safari / iPhone Safari）

目标：在真实 Safari 上验证 #110 **精确 HEAD** 的 Dictionary Popover 行为，产出 `REAL-MAC VERIFIED` / `REAL-IOS VERIFIED` 证据。
Playwright WebKit 不是 Safari：CI 的 webkit / mobile-webkit 通过只算 TESTED，不算真机验证。

| 项 | 值 |
|---|---|
| PR | #110 `claude/project-thread-ajlkba` |
| 精确 HEAD | `22421d3`（含 T6-F1 焦点修复） |
| 被测页面 | `frontend/harness/popover-repro.html`：真实 `ListeningWorkspace` + `DictionaryPanel`，假媒体时钟 + 页内 fetch stub |
| 数据 | 无后端、无账号、无学习数据、无网络请求出本机 |

> 若 #110 HEAD 变化，必须用新 SHA 重做，旧证据作废。

## 1. 环境准备（Mac，约 5 分钟）

**必须用全新目录**，不要用 `/Users/lin/备份/语言网站/language-ai-platform`（含 stash 与真实数据）。

```bash
mkdir -p ~/frontend-t6 && cd ~/frontend-t6
git clone https://github.com/KIHL-11/language-ai-platform.git && cd language-ai-platform
git fetch origin claude/project-thread-ajlkba
git checkout --detach 22421d3
git rev-parse HEAD          # 截图留证：必须是 22421d3…
cd frontend && npm ci
npx vite --host 0.0.0.0 --port 5179 --strictPort
```

- Mac Safari：打开 `http://127.0.0.1:5179/harness/popover-repro.html`
- iPhone（与 Mac 同一 Wi-Fi）：`ipconfig getifaddr en0` 取 Mac 局域网 IP，Safari 打开 `http://<Mac-IP>:5179/harness/popover-repro.html`
  - macOS 若弹出“允许 node 接受传入连接”，选允许；测完 `Ctrl+C` 关闭 Vite 即停止对外服务。
- 长单词场景：URL 末尾加 `?longToken=1`。

**驱动播放（auto-follow）**：页面的播放时钟由 `window.__repro.setTime(秒)` 控制。
- Mac：Safari › 设置 › 高级 › 勾选“显示网页开发者功能”，然后 开发 › 显示 JavaScript 控制台。
- iPhone：设置 › App › Safari › 高级 › 打开“网页检查器”，数据线连 Mac，Mac Safari › 开发 › <iPhone 名> › 该页面，即可在 Mac 控制台对 iPhone 执行命令。
- 逐句推进（每 1.2 秒一句）：
  ```js
  let i = 0; const t = setInterval(() => { __repro.setTime(__repro.sentenceStart(++i)); if (i > 14) clearInterval(t) }, 1200)
  ```

**记录版本**：Safari › 关于 Safari（Mac）；设置 › 通用 › 关于本机 › iOS 版本（iPhone）。
Safari 26.2 起原生支持 `scrollend`；更早版本走 150ms 静止 fallback。控制台执行 `'onscrollend' in window` 并记录结果。

## 2. Mac Safari 检查项（窗口 ≥ 1024 宽）

| # | 操作 | 预期 |
|---|---|---|
| M1 | 点击第 2 行 “harbour” | 弹出 Popover，不遮挡该词，焦点在 Close |
| M2 | M1 状态下运行逐句推进脚本 | 词仍可见时 Popover 始终打开并贴着词移动；词被滚出视野且滚动停止后才关闭 |
| M3 | 打开后在转写列表内轻滚（触控板一小下） | Popover 跟随，不关闭，不遮挡 |
| M4 | 把词滚出列表并停手 | 滚动结束后关闭，焦点回到该词（按 Tab 从该词继续） |
| M5 | 窗口高度拖到约 500px，点击靠下的词 | Popover 放在空间较大的一侧，内容区可滚动，不压住词 |
| M6 | 打开后把窗口拖窄到 < 640px | 变成底部 Sheet，在可视区内 |
| M7 | 打开后按 Esc | 关闭，焦点回到词 |
| M8（T6-F1） | 打开后快速把词滚出再滚回（同一手势内） | Popover 重现且焦点在 Popover 内，或关闭且焦点回到该词；焦点不得落在 body（控制台 `document.activeElement`） |

## 3. iPhone Safari 检查项（竖屏起步）

| # | 操作 | 预期 |
|---|---|---|
| I1 | 点击已在屏幕上方可见的词 | 底部 Sheet 打开，页面**不滚动** |
| I2 | 滚动到靠屏幕底部、会被 Sheet 盖住的词并点击 | 页面/列表最小滚动，词出现在 Sheet 上方，尽量带整句 |
| I3 | Sheet 打开时运行逐句推进脚本 | auto-follow 暂停（不滚动）；关闭 Sheet 后不跳动，下一句才恢复跟随 |
| I4 | Sheet 打开后用手指滚动页面 | 用户滚动优先，Sheet 不再把页面滚回去 |
| I5 | 底部工具栏收起/展开（上下滑动） | Sheet 始终贴在可视区底部，不被工具栏挡住、不悬空 |
| I6 | 双指放大页面后点击词 | Sheet 位于放大后的可视区内（visualViewport） |
| I7 | Sheet 打开时旋转为横屏 | 词不被遮挡，或安全关闭；不出现错位 |
| I8 | 横屏、矮可视区点击词 | 若放不下，Sheet 内显示原句并高亮该词 |
| I9 | `?longToken=1`，点第 2 句的词 | Sheet 在屏幕内（不随页面横向溢出被推出屏幕） |
| I10 | 刘海/Home 指示条区域 | Sheet 不进入安全区 |

## 4. 证据与判定

每项提交：截图或录屏（iPhone 用屏幕录制），并附 Safari/iOS 版本、`git rev-parse HEAD` 截图、`'onscrollend' in window` 结果。
放到 `docs/frontend-reliability/evidence/t6-real-device/`（或直接发到项目线程，由 Claude 归档进 PR）。

- 全部符合预期 → `#110 REAL-MAC VERIFIED` / `REAL-IOS VERIFIED`（注明设备、版本、SHA）。
- 任一不符 → 记录现象与步骤，Claude 判定 High/Medium/Low，High/Medium 暂停 #110 合并。
- 只有本表格、没有真机证据 → 不得标记 VERIFIED。
