# 校园学习平台

陕西科技大学镐京学院校园学习资源共享与知识协作平台。项目包含 Vue 3 前端、
FastAPI 后端与 MySQL 数据层；前端保留静态演示内容，账号、权限、资源、论坛、
审核、管理操作和部分 Agent 流程已连接后端。

后端配置与启动说明见 [backend/README.md](backend/README.md)。
上线主线见 [V1.0 正式上线开发计划](未完成计划书/V1.0正式上线开发计划.md)、
[产品上线验收清单](未完成计划书/V1.0产品上线验收清单.md) 和 [全站功能缺陷与修复清单](未完成计划书/全站功能缺陷与修复清单.md)。
长期技术路线见 [项目进度与后续规划](未完成计划书/项目进度与后续规划.md)。

## 文档导航

- `设计文档/`：产品设计书、三大 Agent 可执行设计与领域本体、技术架构与详细设计、框架选择建议、项目需求与开发文档
- `未完成计划书/`：V1.0 正式上线开发计划、产品上线验收清单、全站功能缺陷与修复清单、项目进度与后续规划、前端视觉优化设计/施工计划、架构与学生使用逻辑审查建议
- `已完成计划书/`：修复与开发计划（历史记录，M0–M13 工程项已完成）
- `废稿/`：旧版首页静态预览 `campus-homepage-preview.html`、历史截图 `tmp-shots/`
- `docs/`：技术文档（`architecture/mvvm.md`）、M14 验收截图、M19/M20 内测与发布模板

## 快速开始

```bash
npm install
npm run dev      # 开发服务器 http://localhost:5173
npm run build    # 产物输出到 dist/
npm run preview  # 预览构建产物
```

后端使用 Python 3.11+、FastAPI、SQLAlchemy 2 和 MySQL 8.4。
数据库环境变量、建表与启动步骤见后端说明。

## 技术栈

- Vue 3（`<script setup>` 组合式 API）
- Vite 6 构建
- Vue Router 4（history 模式）
- 无 UI 组件库、无状态库 —— 全局状态用模块级 `reactive` 即可满足
- FastAPI + SQLAlchemy 2 + MySQL 8.4 后端
- JWT 登录、服务端角色/能力权限、Agent 统一 envelope

## 目录结构（MVVM 分层：View / ViewModel / Model）

> 分层规则、接口契约与迭代规约见 [docs/architecture/mvvm.md](docs/architecture/mvvm.md)；
> 由 `npm run check:layers`（已并入 `npm run build`）强制校验依赖方向与模板契约。

```
src/
├── main.js                 应用入口（装配：挂路由 + 主题/设备初始化）
├── App.vue                 View · 应用外壳（导组件 + 调 AppViewModel）
├── router/index.js         路由（URL ↔ View，全部懒加载）
├── contracts/              层间契约
│   ├── layers.js           机器可读的层定义与允许依赖（check:layers 读它）
│   └── dto.js              跨层数据形状（ResourceCard / UserContext / AgentEnvelope …）
├── views/                  View · 页面（只有：组件导入 + useXxxViewModel() + 模板）
│   ├── HomeView.vue / ForumView.vue / NotesView.vue / …
│   ├── teacher/            教师端页面
│   └── admin/              管理员控制台页面
├── components/             View · 可复用组件（有逻辑的组件也有自己的 VM）
├── layouts/                View · 两套布局（PlatformLayout / WelcomeLayout）
├── viewmodels/             ViewModel · 状态与交互（固定契约：useXxxViewModel() 返回扁平对象）
│   ├── views/              与 src/views 同构的页面 VM（ForumViewModel.js …）
│   ├── components/         组件 VM（SiteHeaderViewModel / ModalHostViewModel …）
│   ├── layouts/            PlatformLayoutViewModel / WelcomeLayoutViewModel
│   ├── AppViewModel.js     全局 data-* 事件委托
│   └── shared/             共享交互（resourceActions 阅读器导航、createActions 提交动作）
├── composables/            ViewModel · 共享能力（useModal / useToast / useApiList / useSearch / useDevice / useTheme）
├── models/                 Model · 数据与规则（不知道谁在用它；不 import router / composables / .vue）
│   ├── data/               受控词表、静态内容、表单 schema（dict/pages/content/details/createSchemas/adminNav/teacher）
│   ├── services/           api.js（apiFetch/错误信封）、resourceCard（形状映射）、resourceActions、agentRuntime/agentContract
│   └── stores/             全局状态仓库（auth / demo / admin / caseAuth / teacher）与事件总线（forumBus / feedbackBus / createBus）
└── styles/                 样式（main / welcome / reading）
```

## 相对原 HTML 的改动

| 原实现 | Vue 实现 |
| --- | --- |
| 1530 行单文件，`<style>` + DOM + 600 行内联脚本 | 拆分为组件、数据、组合式函数 |
| 手写 `goPage()` 切换 `hidden` + CSS class | Vue Router + `<transition>`（`page-enter` / `page-exit`） |
| 卡片、列表全部硬编码在 HTML | `data/*.js` 数据 + `v-for` 渲染 |
| 全局 `document` click 委托处理所有 `data-*` | 只保留跨页面动作的委托（`data-item` / `data-modal` / `data-route` / `data-create` / `data-page-item`）；带本地状态的交互下沉到各组件 `@click` |
| 搜索靠遍历 DOM 中的 `.searchable` | `useSearch.js` 聚合各模块数据建索引（含本地新建内容） |
| 筛选 / 加入 / 收藏 / 审核 直接改 `style.display` 或 DOM 文本 | 响应式 `ref` / `computed` 驱动 |
| 手动 `cancelAnimationFrame` / `ResizeObserver` / `IntersectionObserver` | `HeroCanvas.vue` 的 `onMounted` / `onBeforeUnmount` |
| 弹窗 FLIP 用 `innerHTML` 拼字符串 | `ModalHost.vue` 模板按 `kind` 分支渲染，无 `v-html` |

## 行为保持不变

- 弹窗从来源卡片位置放大展开、关闭时缩回（Web Animations API FLIP）
- 首页粒子网络动画，遵守 `prefers-reduced-motion`
- 全局搜索覆盖所有模块（含子页与本地新建内容）
- 静态演示数据保留在前端；已接后端的创建和管理操作会落库，连接失败时会明确提示未保存
- 页面转场沿用原 `pageEnter` / `pageLeave` 关键帧

## 关于资源文件

`assets/` 为原页面图片，未改动。Vite 会将其打包进 `dist/static/`（带内容哈希）。
原 `campus-homepage-preview.html` 保留在 `废稿/`，可直接用浏览器打开对照。
