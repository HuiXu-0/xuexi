<script setup>
import AppIcon from '../components/AppIcon.vue'
import { useProfileViewModel } from '../viewmodels/views/ProfileViewModel.js'

const { profileTabs, activeTab, setTab, savedItems, savedBusy, savedError, loadSaved, toggleSaved, readResource, works, worksLoading, worksError, workTypeLabels, workStatusLabels, loadWorks, goNotesMine, readingItems, readingBusy, readingError, loadReading, removeReading, clearReading, displayName, direction, bio, profileVersion, profileLoading, profileSaving, profileError, myFeedbacks, feedbackError, myReports, reportError, myAppeals, appealError, myModerationCases, moderationCaseError, refreshProgress, loadProfile, privacy, privacySaving, privacyError, savePrivacy, teacherConfirm, isTeacherRole, tcTeacherNo, tcDepartment, tcNote, tcBusy, tcError, submitTeacherConfirmation, appealCase, feedbackStatusLabels, caseStatusLabels, reportStatusLabels, appealStatusLabels, currentRole, currentRoute, profileTitle, availableRoles, saveProfile, onLogout, profileContentLinks, feedbackLabel, authStore } = useProfileViewModel()
</script>

<template>
  <section class="subpage">
    <div class="page-heading">
      <div>
        <div class="page-kicker">YOUR LEARNING SPACE</div>
        <h1>个人中心</h1>
        <p>管理个人资料、内容、收藏、反馈和隐私设置。真实身份信息与公开展示资料应分开管理。</p>
      </div>
      <div class="page-heading-actions">
        <button class="outline-btn" data-modal="privacy">隐私说明</button>
        <button class="solid-btn" data-create="note">发布笔记</button>
      </div>
    </div>

    <div class="page-toolbar" role="tablist" aria-label="个人中心分区">
      <div class="page-toolbar-left">
        <button
          v-for="t in profileTabs"
          :key="t.value"
          class="page-filter-btn"
          role="tab"
          :aria-selected="activeTab === t.value"
          :class="{ active: activeTab === t.value }"
          @click="setTab(t.value)"
        >{{ t.label }}</button>
      </div>
    </div>

    <div class="page-layout-two">
      <div>
        <div v-show="activeTab === 'learning'" class="page-panel">
          <div class="stack-row">
            <div class="avatar avatar-lg">{{ currentRole.initial }}</div>
            <div>
              <h2 class="title-md">{{ profileTitle }}</h2>
              <div class="page-card-meta">
                <span class="page-badge" :class="authStore.loggedIn ? 'green' : 'amber'">
                  {{ authStore.loggedIn ? '已登录' : '未登录' }}
                </span>
                <span>专业与年级待完善</span>
              </div>
            </div>
          </div>

          <div class="form-grid-two mt-18">
            <div class="form-row">
              <label for="profileDisplayName">显示名称</label>
              <input id="profileDisplayName" v-model="displayName" />
            </div>
            <div class="form-row">
              <label for="profileDirection">学习方向</label>
              <input id="profileDirection" v-model="direction" placeholder="例如：人工智能 / 嵌入式" />
            </div>
          </div>
          <div class="form-row">
            <label for="profileBio">个人简介</label>
            <textarea
              id="profileBio"
              v-model="bio"
              placeholder="介绍你的学习兴趣（可选）"
              class="textarea-md"
            ></textarea>
          </div>
          <div class="page-actions">
            <button class="solid-btn" :disabled="!authStore.loggedIn || profileVersion === null || profileLoading || profileSaving" @click="saveProfile">
              {{ profileSaving ? '正在保存…' : '保存资料' }}
            </button>
            <button v-if="profileError" class="mini-btn" @click="loadProfile">重新读取服务器资料</button>
            <button class="outline-btn" data-modal="privacy">隐私与公开设置说明</button>
          </div>
          <p v-if="profileError" class="auth-case-note mt-12">{{ profileError }}</p>
          <p v-else-if="!authStore.loggedIn" class="auth-case-note mt-12">登录后可保存个人资料。</p>
        </div>

        <!-- 隐私设置（V1.0 M16）：每个开关都有真实生效点 -->
        <div v-show="activeTab === 'account'" class="page-section">
          <div class="page-section-head">
            <div>
              <h2>隐私设置</h2>
              <p>关掉后对应操作会被服务端拒绝或隐藏，不只是界面上不显示。</p>
            </div>
          </div>
          <div class="page-actions">
            <label class="auth-check">
              <input type="checkbox" v-model="privacy.allow_teacher_remind" /> 允许教师提醒我确认展示范围
            </label>
            <label class="auth-check">
              <input type="checkbox" v-model="privacy.show_in_member_list" /> 在小组「成员列表」显示我的名称
            </label>
            <label class="auth-check">
              <input type="checkbox" v-model="privacy.allow_case_recommend" /> 接受教师推荐我的案例
            </label>
          </div>
          <div class="page-actions mt-12">
            <button
              class="solid-btn"
              :disabled="!authStore.loggedIn || privacySaving"
              @click="savePrivacy"
            >
              {{ privacySaving ? '正在保存…' : '保存隐私设置' }}
            </button>
          </div>
          <p v-if="privacyError" class="auth-case-note mt-12">{{ privacyError }}</p>
        </div>

        <!-- 教师资格确认（V1.0 M16）：注册一律学生，教师由管理员核验授予 -->
        <div v-show="activeTab === 'account'" class="page-section">
          <div class="page-section-head">
            <div>
              <h2>教师资格确认</h2>
              <p>教师身份由管理员核验后授予；通过后重新登录即可使用教师端。</p>
            </div>
          </div>

          <p v-if="isTeacherRole" class="auth-case-note">当前账号已是教师身份。</p>
          <p v-else-if="teacherConfirm && teacherConfirm.status === 'pending'" class="auth-case-note">
            已提交教师资格确认申请（工号 {{ teacherConfirm.teacher_no }}），等待管理员核验。
          </p>
          <template v-else>
            <p v-if="teacherConfirm && teacherConfirm.status === 'rejected'" class="auth-case-note">
              上次申请未通过：{{ teacherConfirm.review_note || '未说明原因' }}。可修改后重新提交。
            </p>
            <div class="form-grid-two">
              <div class="form-row">
                <label for="tcTeacherNo">工号 / 教工编号</label>
                <input id="tcTeacherNo" v-model="tcTeacherNo" />
              </div>
              <div class="form-row">
                <label for="tcDepartment">院系 / 部门</label>
                <input id="tcDepartment" v-model="tcDepartment" />
              </div>
            </div>
            <div class="form-row">
              <label for="tcNote">补充说明（可选）</label>
              <textarea id="tcNote" v-model="tcNote" class="textarea-md"></textarea>
            </div>
            <div class="page-actions">
              <button
                class="solid-btn"
                :disabled="!authStore.loggedIn || tcBusy"
                @click="submitTeacherConfirmation"
              >
                {{ tcBusy ? '提交中…' : '提交教师资格确认申请' }}
              </button>
            </div>
            <p v-if="tcError" class="auth-case-note mt-12">{{ tcError }}</p>
          </template>
        </div>

        <div v-show="activeTab === 'learning'" class="page-section">
          <div class="page-section-head">
            <div>
              <h2>最近阅读</h2>
              <p>仅本人可见。按账号保存最近打开的资料与段落位置，换设备登录后可继续阅读。</p>
            </div>
            <div class="page-actions">
              <button class="mini-btn" :disabled="readingBusy" @click="loadReading">刷新</button>
              <button v-if="readingItems.length" class="mini-btn" :disabled="readingBusy" @click="clearReading">清空历史</button>
            </div>
          </div>
          <p v-if="readingError" class="auth-case-note mt-12">最近阅读读取失败：{{ readingError }}</p>
          <p v-else-if="!readingBusy && !readingItems.length" class="auth-case-note mt-12">还没有阅读记录。打开任意资料后会自动记录，可随时关闭或清空。</p>
          <div v-else class="page-list mt-12">
            <div v-for="item in readingItems" :key="item.resource_id" class="page-list-row">
              <div class="page-list-content">
                <strong>{{ item.title }}</strong>
                <p>{{ item.summary || '暂无摘要' }}</p>
                <small>
                  上次读到第 {{ (item.paragraph || 0) + 1 }} 段 · {{ (item.updated_at || '').slice(0, 10) }}
                  <template v-if="item.version_changed"> · 已更新版本，重开回到开头</template>
                </small>
              </div>
              <button class="mini-btn" @click="readResource(item.resource_id, $event)">
                {{ item.version_changed ? '重新阅读' : '继续阅读' }}
              </button>
              <button class="mini-btn" @click="removeReading(item.resource_id)">移除</button>
            </div>
          </div>

          <div class="page-section-head mt-18">
            <div>
              <h2>学习入口</h2>
              <p>收藏、作品、小组与学习规划的统一入口。</p>
            </div>
          </div>
          <div class="page-card-grid">
            <button v-for="item in profileContentLinks" :key="item.route" class="role-card" :data-route="item.route">
              <AppIcon :name="item.icon" />
              <strong>{{ item.title }}</strong>
              <span>{{ item.desc }}</span>
            </button>
          </div>
        </div>

        <div v-show="activeTab === 'saved'" class="page-section">
          <div class="page-section-head">
            <div>
              <h2>我的收藏</h2>
              <p>跨类型列出收藏（笔记、资源、案例等）；取消收藏只移除书签，不影响内容本身。</p>
            </div>
            <button class="mini-btn" :disabled="savedBusy" @click="loadSaved">刷新收藏</button>
          </div>
          <p v-if="savedError" class="auth-case-note mt-12">收藏读取失败：{{ savedError }}</p>
          <p v-else-if="!savedItems.length" class="auth-case-note mt-12">还没有收藏，阅读时点「收藏」即可在这里找回。</p>
          <div v-else class="page-list mt-12">
            <div v-for="item in savedItems" :key="item.resource_id" class="page-list-row">
              <div class="page-list-content">
                <strong>{{ item.title }}</strong>
                <p>{{ item.summary || '暂无摘要' }}</p>
                <small>{{ workTypeLabels[item.resource_type] || item.resource_type }}</small>
              </div>
              <button class="mini-btn" @click="readResource(item.resource_id, $event)">阅读</button>
              <button class="mini-btn" :disabled="savedBusy" @click="toggleSaved(item.resource_id)">取消收藏</button>
            </div>
          </div>
        </div>

        <div v-show="activeTab === 'works'" class="page-section">
          <div class="page-section-head">
            <div>
              <h2>我的作品</h2>
              <p>本人提交的内容与当前状态；点开笔记进入独立编辑页修改工作稿，读者仍看到已发布版本。</p>
            </div>
            <button class="mini-btn" :disabled="worksLoading" @click="loadWorks">刷新作品</button>
          </div>
          <p v-if="worksError" class="auth-case-note mt-12">作品读取失败：{{ worksError }}</p>
          <p v-else-if="!worksLoading && !works.length" class="auth-case-note mt-12">还没有提交过内容。</p>
          <div v-else class="page-list mt-12">
            <div v-for="w in works" :key="w.resource_id" class="page-list-row">
              <div class="page-list-content">
                <strong>{{ w.title }}</strong>
                <p>{{ w.summary || '暂无摘要' }}</p>
                <small>{{ workTypeLabels[w.resource_type] || w.resource_type }} · {{ workStatusLabels[w.status] || w.status }}</small>
              </div>
              <RouterLink v-if="w.resource_type === 'platform_note'" class="mini-btn" :to="{ name: 'noteEdit', params: { id: w.resource_id } }">编辑笔记</RouterLink>
              <button v-else class="mini-btn" @click="goNotesMine">查看内容</button>
            </div>
          </div>
        </div>

        <div v-show="activeTab === 'progress'" class="page-section">
          <div class="page-section-head">
            <div>
              <h2>我的反馈与申诉</h2>
              <p>查看反馈、举报和审核记录。处理说明仅向相关用户展示。</p>
            </div>
            <button class="mini-btn" @click="refreshProgress">刷新进度</button>
          </div>
          <div class="page-actions">
            <button class="outline-btn" data-create="feedbackBug">提交 Bug 反馈</button>
            <button class="outline-btn" data-create="feedbackContent">反馈平台内容</button>
            <button class="outline-btn" data-create="feedbackSuggest">提出功能建议</button>
            <button class="outline-btn" data-create="reportContent">举报平台内容</button>
            <button class="outline-btn" data-create="moderationAppeal">提交审核申诉</button>
          </div>

          <p v-if="feedbackError" class="auth-case-note mt-12">
            反馈读取失败：{{ feedbackError }}
          </p>
          <p v-else-if="!myFeedbacks.length" class="auth-case-note mt-12">
            还没有提交过反馈。反馈会进入管理员的分诊队列，处理结论会回到这里。
          </p>
          <div v-else class="page-list mt-12">
            <div v-for="f in myFeedbacks" :key="f.feedback_id" class="page-list-row">
              <div class="page-list-content">
                <strong>{{ feedbackLabel(f) }}</strong>
                <p>{{ f.reason_text }}</p>
                <div class="admin-item-meta">
                  <span class="admin-item-chip">编号：{{ f.feedback_id }}</span>
                  <span v-if="f.target_id && f.target_id !== '-'" class="admin-item-chip">
                    目标 {{ f.target_id }}
                  </span>
                </div>
                <p v-if="f.resolution_note" class="auth-case-note">
                  {{ f.status === 'triaged' ? '处理进展' : '处理结论' }}：{{ f.resolution_note }}
                </p>
              </div>
              <span class="page-badge" :class="f.status === 'resolved' ? 'green' : 'amber'">
                {{ feedbackStatusLabels[f.status] || f.status }}
              </span>
            </div>
          </div>
          <p v-if="reportError" class="auth-case-note mt-12">
            举报进度读取失败：{{ reportError }}
          </p>
          <div v-else-if="myReports.length" class="page-list mt-12">
            <div v-for="r in myReports" :key="r.report_id" class="page-list-row">
              <div class="page-list-content">
                <strong>举报{{ r.target_type === 'forum_post' ? '论坛帖子' : '学习资源' }} · {{ r.target_id }}</strong>
                <small>编号：{{ r.report_id }}</small>
                <p>{{ r.reason }}</p>
                <p v-if="r.resolution_note" class="auth-case-note">
                  处理结论：{{ r.resolution_note }}
                </p>
              </div>
              <span class="page-badge" :class="['resolved', 'closed'].includes(r.status) ? 'green' : 'amber'">
                {{ reportStatusLabels[r.status] || r.status }}
              </span>
            </div>
          </div>
          <p v-if="appealError" class="auth-case-note mt-12">
            申诉进度读取失败：{{ appealError }}
          </p>
          <p v-if="moderationCaseError" class="auth-case-note mt-12">
            审核案件读取失败：{{ moderationCaseError }}
          </p>
          <div v-if="!moderationCaseError && myModerationCases.length" class="page-list mt-12">
            <div v-for="c in myModerationCases" :key="c.case_id" class="page-list-row">
              <div class="page-list-content">
                <strong>审核案件 {{ c.case_id }}</strong>
                <p>内容 {{ c.content_id }} · {{ caseStatusLabels[c.status] || c.status }}</p>
                <p v-if="c.reason">审核说明：{{ c.reason }}</p>
              </div>
              <button v-if="['rejected', 'returned_to_author'].includes(c.status)"
                      class="mini-btn" @click="appealCase(c.case_id, $event)">对此申诉</button>
            </div>
          </div>
          <div v-if="!appealError && myAppeals.length" class="page-list mt-12">
            <div v-for="a in myAppeals" :key="a.appeal_id" class="page-list-row">
              <div class="page-list-content">
                <strong>审核申诉 · 案件 {{ a.case_id }}</strong>
                <small>编号：{{ a.appeal_id }}</small>
                <p>{{ a.reason }}</p>
                <p v-if="a.resolution_note" class="auth-case-note">
                  复核结论：{{ a.resolution_note }}
                </p>
              </div>
              <span class="page-badge" :class="a.status === 'appeal_accepted' ? 'green' : 'amber'">
                {{ appealStatusLabels[a.status] || a.status }}
              </span>
            </div>
          </div>
        </div>
      </div>

      <aside class="page-panel">
        <div class="page-section-head">
          <div>
            <h2>当前身份与权限</h2>
            <p>身份在登录界面选定，此处显示当前身份可用的工作台。</p>
          </div>
        </div>
        <div class="identity-card">
          <span class="identity-icon"><AppIcon :name="currentRole.icon" /></span>
          <div>
            <strong>{{ currentRole.label }}</strong>
            <small>{{ authStore.displayName }}</small>
            <span class="identity-badge">{{ currentRole.badge }}</span>
          </div>
        </div>
        <p class="text-soft-12 mt-12">{{ currentRole.desc }}</p>

        <div class="page-section-head mt-15">
          <div>
            <h2>可用工作台</h2>
            <p>不同身份可见的工作台不同。</p>
          </div>
        </div>
        <div class="role-switch-grid">
          <button
            v-for="role in availableRoles"
            :key="role.route"
            class="role-card"
            :class="{ 'is-current': role.route === currentRoute }"
            :data-route="role.route"
          >
            <AppIcon :name="role.icon" />
            <strong>{{ role.title }}</strong>
            <span>{{ role.desc }}</span>
          </button>
        </div>

        <div class="page-callout mt-12">
          <AppIcon name="i-info" />
          <div>操作权限由平台根据当前账号和授权范围确定。更换账号请先退出登录。</div>
        </div>

        <button class="outline-btn w-full justify-center mt-12" @click="onLogout">
          退出登录 <AppIcon name="i-arrow" />
        </button>
      </aside>
    </div>
  </section>
</template>
