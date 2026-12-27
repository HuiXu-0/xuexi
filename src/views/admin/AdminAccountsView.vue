<script setup>
import AdminShell from '../../components/AdminShell.vue'
import AppIcon from '../../components/AppIcon.vue'
import AdminReasonForm from '../../components/AdminReasonForm.vue'
import { useAdminAccountsViewModel } from '../../viewmodels/views/admin/AdminAccountsViewModel.js'

const { roleFilter, statusFilter, keyword, loading, loadError, CAPABILITY_OPTIONS, loadAccounts, resetRequests, teacherConfirms, requestError, requestBusy, issuedResetCode, loadRequests, approveReset, rejectReset, approveTeacherConfirm, rejectTeacherConfirm, filtered, stats, pending, selectedCapability, selectedRole, BASE_ROLE_OPTIONS, actionMeta, ask, cancel, confirm, accountStates, punishmentLevels } = useAdminAccountsViewModel()
</script>

<template>
  <AdminShell module="accounts" title="账号与权限管理" desc="查看账号基础信息与授权范围，分配或撤销能力位权限，限制功能、封禁与解封，并处理申诉。">
    <div class="page-callout">
      <AppIcon name="i-shield" />
      <div>
        处罚应按情节分级，不应仅因一次低风险内容问题就自动实施永久封禁。
        封禁与限制支持申诉；涉及权限变化与封禁解封的操作都会写入操作审计记录。
        <button class="mini-btn" :disabled="loading" @click="loadAccounts">刷新列表</button>
      </div>
    </div>

    <div v-if="loadError" class="page-empty">{{ loadError }}</div>

    <template v-else>
      <div class="page-stats">
        <div v-for="s in stats" :key="s.label" class="page-stat">
          <span>{{ s.label }}</span>
          <strong>{{ s.value }}</strong>
          <small>{{ s.note }}</small>
        </div>
      </div>

      <div class="page-toolbar mt-18">
        <div class="page-toolbar-left">
          <button class="page-filter-btn" :class="{ active: roleFilter === 'all' }" @click="roleFilter = 'all'">
            全部角色
          </button>
          <button
            v-for="r in ['学生', '教师', '管理员']"
            :key="r"
            class="page-filter-btn"
            :class="{ active: roleFilter === r }"
            @click="roleFilter = r"
          >
            {{ r }}
          </button>
        </div>
        <div class="page-toolbar-right">
          <input
            v-model="keyword"
            class="page-input"
            type="search"
            placeholder="搜索姓名、账号或邮箱"
          />
          <select v-model="statusFilter" class="page-select" aria-label="按状态筛选">
            <option value="all">全部状态</option>
            <option v-for="(m, k) in accountStates" :key="k" :value="k">{{ m.label }}</option>
          </select>
        </div>
      </div>

      <div v-for="a in filtered" :key="a.id" class="page-list-row">
        <span class="page-list-icon"><AppIcon name="i-users" /></span>
        <div class="page-list-content">
          <strong>{{ a.name }}</strong>
          <p>角色：{{ a.role }} · 授权范围：{{ a.scope }}</p>
          <div class="admin-item-meta">
            <span class="admin-item-chip">账号编号：{{ a.id }}</span>
            <span v-if="a.email" class="admin-item-chip">{{ a.email }}</span>
            <span class="admin-item-chip" :class="accountStates[a.status]?.tone">
              状态：{{ accountStates[a.status]?.label }}
            </span>
            <span class="admin-item-chip">违规记录：{{ a.violations }} 条</span>
            <span class="admin-item-chip">创建于 {{ a.registeredAt }}</span>
          </div>
          <p v-if="a.appealNote" class="auth-case-note">
            申诉处理说明：{{ a.appealNote }} → {{ a.appealResult }}
          </p>

          <div class="page-actions mt-12">
            <button class="mini-btn" @click="ask(a, 'assign')">授予能力位</button>
            <button class="mini-btn" @click="ask(a, 'revoke')">撤销能力位</button>
            <!--
              基础角色授予 / 撤销。
              注册出来的账号一律是学生 —— 教师与平台管理员的唯一来源就是这里。
            -->
            <button class="mini-btn" @click="ask(a, 'assignRole')">授予基础角色</button>
            <button class="mini-btn" @click="ask(a, 'revokeRole')">撤销基础角色</button>
            <button
              v-if="a.status !== 'restricted'"
              class="mini-btn"
              @click="ask(a, 'restrict')"
            >
              限制功能
            </button>
            <button
              v-if="a.status === 'restricted'"
              class="mini-btn"
              @click="ask(a, 'release')"
            >
              解除限制
            </button>
            <button v-if="a.status !== 'banned'" class="mini-btn" @click="ask(a, 'ban')">暂时封禁</button>
            <button v-if="a.status === 'banned'" class="mini-btn" @click="ask(a, 'unban')">解封</button>
            <button
              v-if="a.status === 'appealing' || a.status === 'restricted'"
              class="mini-btn"
              @click="ask(a, 'appeal')"
            >
              受理申诉
            </button>
          </div>

          <div
            v-if="pending.id === a.id && (pending.action === 'assign' || pending.action === 'revoke')"
            class="form-row mt-10"
          >
            <label :for="`cap-${a.id}`">选择目标能力位</label>
            <select :id="`cap-${a.id}`" v-model="selectedCapability" class="page-select">
              <option v-for="c in CAPABILITY_OPTIONS" :key="c.code" :value="c.code">
                {{ c.label }}
              </option>
            </select>
          </div>

          <div
            v-if="pending.id === a.id && (pending.action === 'assignRole' || pending.action === 'revokeRole')"
            class="form-row mt-10"
          >
            <label :for="`role-${a.id}`">选择基础角色</label>
            <select :id="`role-${a.id}`" v-model="selectedRole" class="page-select">
              <option v-for="r in BASE_ROLE_OPTIONS" :key="r.code" :value="r.code">
                {{ r.label }}
              </option>
            </select>
          </div>

          <AdminReasonForm
            :open="pending.id === a.id"
            :action="actionMeta[pending.action]?.label || ''"
            :hint="actionMeta[pending.action]?.hint || ''"
            :case-no="a.id"
            :danger="actionMeta[pending.action]?.danger"
            :confirm-text="actionMeta[pending.action]?.danger ? '确认执行（高影响）' : '确认执行'"
            @cancel="cancel"
            @confirm="confirm"
          />
        </div>
      </div>

      <div v-if="!filtered.length && !loading" class="page-empty">当前筛选条件下没有账号。</div>
    </template>

    <!-- 待处理申请（V1.0 M16）：密码重置 / 教师资格确认 -->
    <div class="page-section-head mt-18">
      <div>
        <h3>待处理申请</h3>
        <p>密码重置（核验后发一次性码）与教师资格确认。批准 / 拒绝都会写审计并通知本人。</p>
      </div>
      <button class="mini-btn" @click="loadRequests">刷新申请</button>
    </div>

    <p v-if="requestError" class="auth-case-note">{{ requestError }}</p>
    <p v-if="issuedResetCode" class="auth-case-note">
      一次性重置码（只显示这一次，请线下交给本人）：<strong>{{ issuedResetCode }}</strong>
    </p>

    <div v-if="!resetRequests.length && !teacherConfirms.length && !requestError" class="page-empty">
      当前没有待处理的重置申请或教师资格确认。
    </div>

    <div v-for="r in resetRequests" :key="'pr-' + r.id" class="page-list-row">
      <div class="page-list-content">
        <strong>密码重置申请 · {{ r.display_name || r.user_id }}</strong>
        <p>{{ r.email || '—' }} · 申请于 {{ (r.requested_at || '').slice(0, 16).replace('T', ' ') }}</p>
        <div class="page-actions mt-12">
          <button class="mini-btn" :disabled="requestBusy === r.id" @click="approveReset(r)">
            核验通过 · 生成重置码
          </button>
          <button class="mini-btn is-danger" :disabled="requestBusy === r.id" @click="rejectReset(r)">
            拒绝
          </button>
        </div>
      </div>
    </div>

    <div v-for="t in teacherConfirms" :key="'tc-' + t.id" class="page-list-row">
      <div class="page-list-content">
        <strong>教师资格确认 · {{ t.display_name || t.user_id }}</strong>
        <p>
          工号 {{ t.teacher_no }} · {{ t.department || '未填院系' }}
          <span v-if="t.note"> · {{ t.note }}</span>
        </p>
        <div class="page-actions mt-12">
          <button class="mini-btn" :disabled="requestBusy === t.id" @click="approveTeacherConfirm(t)">
            确认并授予教师角色
          </button>
          <button class="mini-btn is-danger" :disabled="requestBusy === t.id" @click="rejectTeacherConfirm(t)">
            拒绝
          </button>
        </div>
      </div>
    </div>

    <div class="page-section-head mt-18">
      <div>
        <h3>处罚层级</h3>
        <p>按情节采用，不应仅因一次低风险内容问题就自动实施永久封禁。</p>
      </div>
    </div>
    <div class="punish-grid">
      <div v-for="p in punishmentLevels" :key="p.key" class="punish-item">
        <strong>{{ p.label }}</strong>
        <small>{{ p.desc }}</small>
      </div>
    </div>
  </AdminShell>
</template>
