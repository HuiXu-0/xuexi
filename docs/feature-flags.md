# 分项功能开关与回退方法（批次 5）

计划书《校园学习平台_前端与架构统一开发计划》要求批次 5 的每个新功能都有**独立开关、回退方法和验收记录**。
所有开关由后端 `GET /api/config/features` 下发，前端按开关决定是否渲染入口；后端接口同样二次校验，关闭后即使直接调接口也返回 403（或空列表）。

## 开关一览

| 功能 | 后端开关（环境变量 / 默认） | 前端表现（关闭时） | 数据影响 |
|---|---|---|---|
| 长文编辑（`/notes/new`、`/notes/:id/edit`、Markdown） | `FEATURE_LONG_FORM_EDITOR=true` | 「写一篇长文」与「编辑笔记」入口不可用，页面提示功能未开启；仍可在笔记页用简版发布 | 已保存的 Markdown 笔记**仍按 Markdown 渲染阅读**（内容格式随数据保存，不依赖开关）；不删除任何版本记录 |
| 最近阅读 / 续读 | `FEATURE_READING_HISTORY=true` | 首页「继续阅读」、个人中心「最近阅读」不显示；阅读器不记录位置 | 关闭后接口 403、列表为空；重新开启后旧记录仍在；清空历史不影响收藏与任务 |
| 学习规划生成 / 试算 | `FEATURE_PLANNER_GENERATION=true` | 规划页只读已有计划，生成与确认按钮提示未开启 | 已保存的目标、计划、阶段、任务全部保留；关闭期间不落新计划 |
| 论坛讨论写入（发帖 / 回复 / 解决标记） | `FEATURE_FORUM_DISCUSSION=true` **且** 环境为本地/测试（`APP_ENV=development/test`） | 不显示发布、回复与解决标记操作，仍可阅读已发布讨论 | 已有帖子与回复保留；试点环境仍需人工复核流程验收后才允许在非本地环境放开 |
| 相关推荐 | `FEATURE_RELATED_RECOMMENDATIONS=true` | 阅读器不显示「相关学习内容」区块 | 无数据写入；服务端始终按当前用户可见的已发布条目查询 |

> 说明：论坛讨论写入仍叠加原来的「本地环境」限制（`local_mode`）。试点服务器（`APP_ENV=production`）即使打开
> `FEATURE_FORUM_DISCUSSION=true` 也不会开放写入，避免绕过「帖子与回复通过审核流程验收」的前置条件。

## 修改方式

1. 编辑服务器 `~/campus-platform/.env`（本地为 `backend/.env`），追加或修改对应变量，例如：
   ```dotenv
   FEATURE_READING_HISTORY=false
   ```
2. 重启后端容器/进程（Compose：`docker compose restart backend`；本地：重启 `uvicorn`）。
3. 前端刷新页面即可（开关在启动时读取；`/api/config/features` 读取失败时可选写入默认关闭，基础阅读保留）。

## 回退步骤

- **只回退展示层**：关闭对应开关即可，不涉及数据库结构或数据删除，登录、阅读、已保存内容仍可用。
- **回退某个功能的代码**：单独 revert 该功能提交；新增的列/表保留（`schema.sql` 与 `COLUMN_ADDITIONS` 中为可选字段，旧代码不读取）。
- **回退学习规划确认**：关闭 `FEATURE_PLANNER_GENERATION`；已落库的计划与目标保留，旧接口 `POST /api/learning/goals` + `/api/agents/learning-plans/generate` + `/plans/confirm`（只传 `goal_id`）保持兼容。
- **回退最近阅读**：关闭开关后接口不可用；如确需清空数据，由本人在「最近阅读 → 清空历史」操作，或运维按 `reading_history` 表清理（不影响 `resource_favorites` 与学习任务）。
- **回退论坛写入**：关闭开关或保持非本地环境；帖子/回复数据保留，可正常阅读。

## 验收记录（对应计划 §8.2）

| 场景 | 证据 |
|---|---|
| T12 长文编辑 | `backend/tests/test_batch45_features.py::test_long_form_note_markdown_format_and_working_draft`；前端编辑页自动保存 / 离开提醒 / 预览与阅读共用 `renderMarkdown` |
| T13 最近阅读 | `test_reading_history_private_version_change_and_visibility`（仅本人、换版提示、撤权隐藏、清空不影响收藏） |
| T14 学习规划 | `test_planner_trial_confirm_idempotent_and_budget`（试算不落库、4 周 × 180 分钟 = 720 预算、确认幂等、超预算拒绝且回滚） |
| T15 论坛讨论 | `test_forum_discussion_detail_reply_notify_and_resolve`（详情、回复通知、解决标记权限、版本号） |
| 开关关闭 | 关闭开关后前端不渲染入口、后端 403；`frontend contract` 检查通过 |
