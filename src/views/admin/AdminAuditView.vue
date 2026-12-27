<script setup>
import AdminShell from '../../components/AdminShell.vue'
import AppIcon from '../../components/AppIcon.vue'
import { useAdminAuditViewModel } from '../../viewmodels/views/admin/AdminAuditViewModel.js'

const { typeFilter, keyword, loading, loadError, loadAudit, typeLabel, records, types, stats } = useAdminAuditViewModel()
</script>

<template>
  <AdminShell module="audit" title="操作审计记录" desc="记录角色变化、内容删除恢复、封禁解封、规则更新等操作的操作者、时间、对象、原因与结果。">
    <div class="page-callout">
      <AppIcon name="i-file" />
      <div>
        记录操作者、时间、操作对象、操作类型、原因、处理结果及必要的关联案件编号。
        普通用户不应看到内部敏感审计信息，但应能查看与自己有关的处理决定和理由。
        <button class="mini-btn" :disabled="loading" @click="loadAudit">刷新列表</button>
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
          <button class="page-filter-btn" :class="{ active: typeFilter === 'all' }" @click="typeFilter = 'all'">
            全部类型
          </button>
          <button
            v-for="t in types"
            :key="t"
            class="page-filter-btn"
            :class="{ active: typeFilter === t }"
            @click="typeFilter = t"
          >
            {{ typeLabel[t] || t }}
          </button>
        </div>
        <div class="page-toolbar-right">
          <input
            v-model="keyword"
            class="page-input"
            type="search"
            placeholder="搜索对象、原因、操作者或案件编号"
          />
          <button class="mini-btn" type="button" :disabled="loading" @click="loadAudit">刷新</button>
        </div>
      </div>

      <div v-for="r in records" :key="r.id" class="page-list-row">
        <span class="page-list-icon"><AppIcon name="i-file" /></span>
        <div class="page-list-content">
          <strong>{{ r.action }} · {{ r.target }}</strong>
          <p>原因：{{ r.reason }}</p>
          <small>结果：{{ r.result }}</small>
          <div class="admin-item-meta">
            <span class="admin-item-chip">编号：{{ r.id }}</span>
            <span class="admin-item-chip">类型：{{ typeLabel[r.type] || r.type }}</span>
            <span class="admin-item-chip">操作者：{{ r.operator }}</span>
            <span class="admin-item-chip">时间：{{ r.at }}</span>
            <span v-if="r.caseNo" class="admin-item-chip amber">关联案件：{{ r.caseNo }}</span>
            <span v-if="r.isNew" class="admin-item-chip green">本次会话</span>
          </div>
        </div>
      </div>

      <div v-if="!records.length && !loading" class="page-empty">当前筛选条件下没有审计记录。</div>
    </template>
  </AdminShell>
</template>
