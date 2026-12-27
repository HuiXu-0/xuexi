<script setup>
import AdminShell from '../../components/AdminShell.vue'
import AppIcon from '../../components/AppIcon.vue'
import AdminReasonForm from '../../components/AdminReasonForm.vue'
import { useAdminRulesViewModel } from '../../viewmodels/views/admin/AdminRulesViewModel.js'

const { listError, loadList, rules, stats, pending, ruleDrafts, actionDef, ask, cancel, confirm, ruleMeta } = useAdminRulesViewModel()
</script>

<template>
  <AdminShell module="rules" title="审核规则管理" desc="维护违禁词、辱骂骚扰、垃圾广告、恶意链接、隐私泄露与侵权风险规则，可回滚不合理变更。">
    <div class="page-callout">
      <AppIcon name="i-shield" />
      <div>
        规则应区分确定性与需上下文判断两类。敏感词不能只依赖庞大词库 ——
        需考虑引用、技术讨论与教学用途，避免把所有包含某个词的文本都认定为违规。
        规则变更后可回滚不合理版本。
      </div>
    </div>

    <p v-if="listError" role="alert">读取失败：{{ listError }} <button class="mini-btn" @click="loadList">重试</button></p>
    <div v-else class="page-stats">
      <div v-for="s in stats" :key="s.label" class="page-stat">
        <span>{{ s.label }}</span>
        <strong>{{ s.value }}</strong>
        <small>{{ s.note }}</small>
      </div>
    </div>

    <div v-for="r in rules" :key="r.id" class="review-card">
      <div class="review-head">
        <span class="page-list-icon"><AppIcon name="i-shield" /></span>
        <div class="page-list-content">
          <strong>{{ r.name }}</strong>
          <p>适用范围：{{ r.scope }}</p>
        </div>
        <span class="page-badge" :class="ruleMeta(r.state).tone">{{ ruleMeta(r.state).label }}</span>
      </div>

      <div class="admin-item-meta">
        <span class="admin-item-chip">编号：{{ r.id }}</span>
        <span class="admin-item-chip">类型：{{ r.type }}</span>
        <span class="admin-item-chip">版本：{{ r.version }}</span>
      </div>
      <details class="mt-12">
        <summary>查看当前规则内容</summary>
        <pre class="review-snippet">{{ r.body || '当前规则未填写正文。' }}</pre>
      </details>

      <div v-if="pending.id === r.id && pending.action === 'update'" class="form-row mt-12">
        <label :for="`ruleBody-${r.id}`">规则内容</label>
        <textarea :id="`ruleBody-${r.id}`" v-model="ruleDrafts[r.id]" class="textarea-md" />
        <small v-if="r.type === '确定性规则'">
          配置格式：limit=20000、threshold=3、blocked_domains=example.test,other.test；
          必填规则可配置 required_fields=title 和 require_any=body,url。
        </small>
      </div>

      <div class="review-actions">
        <button class="mini-btn" @click="ask(r, 'update')">修改规则</button>
        <button v-if="r.state === 'active'" class="mini-btn" @click="ask(r, 'disable')">停用</button>
        <button v-else class="mini-btn" @click="ask(r, 'enable')">启用</button>
        <button v-if="r.versions.length > 1" class="mini-btn" @click="ask(r, 'rollback')">回滚到上一版本</button>
      </div>

      <div v-if="r.history.length" class="review-history">
        <div v-for="(h, i) in r.history" :key="i" class="review-history-row">
          <strong>{{ h.time }}</strong>
          <span>{{ h.action }} {{ h.version }} — {{ h.reason }}</span>
        </div>
      </div>

      <AdminReasonForm
        :open="pending.id === r.id"
        :action="actionDef[pending.action]?.label || ''"
        :hint="actionDef[pending.action]?.hint || ''"
        :case-no="r.id"
        :danger="actionDef[pending.action]?.danger"
        :confirm-text="actionDef[pending.action]?.confirm || '确认'"
        @cancel="cancel"
        @confirm="confirm"
      />
    </div>
  </AdminShell>
</template>
