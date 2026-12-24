<script setup>
import { nextTick, onMounted, ref } from 'vue'
import AdminShell from '../../components/AdminShell.vue'
import { useApiList } from '../../composables/useApiList.js'
import { apiFetch } from '../../services/api.js'
import { showToast } from '../../composables/useToast.js'

const { items, loading, error, load } = useApiList('/api/admin/notices')
const showForm = ref(false)
const saving = ref(false)
const title = ref('')
const body = ref('')
const saveError = ref('')
onMounted(load)
const toggleButton = ref(null)
const titleField = ref(null)
function toggleForm() {
  showForm.value = !showForm.value
  nextTick(() => (showForm.value ? titleField : toggleButton).value?.focus())
}

async function saveDraft() {
  if (saving.value || !title.value.trim() || !body.value.trim()) return
  saving.value = true
  saveError.value = ''
  try {
    await apiFetch('/api/resources', {
      method: 'POST',
      body: {
        resource_type: 'official_notice', title: title.value.trim(), body: body.value.trim(),
        visibility: 'campus', source_type: 'official',
      },
    })
    title.value = ''
    body.value = ''
    toggleForm()
    showToast('已保存为草稿，尚未发布。')
    await load()
  } catch (err) {
    saveError.value = err?.message || '保存结果未确认，请核对列表后重试。'
  } finally {
    saving.value = false
    if (!showForm.value) nextTick(() => toggleButton.value?.focus())
  }
}
</script>

<template>
  <AdminShell module="notices" title="官方通知管理" desc="可保存并查阅校级通知草稿。发布与撤回暂未开放。">
    <div class="page-toolbar">
      <button ref="toggleButton" class="solid-btn" :aria-expanded="showForm" :disabled="saving" @click="toggleForm">{{ showForm ? '收起表单' : '新建官方通知' }}</button>
      <button class="outline-btn" :disabled="loading" @click="load">刷新列表</button>
    </div>
    <form v-if="showForm" class="stacked-editor" @submit.prevent="saveDraft" @keydown.esc.prevent="!saving && toggleForm()">
      <label for="anTitle">通知标题</label>
      <input ref="titleField" id="anTitle" v-model="title" class="page-input" maxlength="255" :disabled="saving" required />
      <label for="anBody">正文</label>
      <textarea id="anBody" v-model="body" class="page-input" rows="6" maxlength="15000" :disabled="saving" required />
      <p v-if="saveError" role="alert">{{ saveError }}</p>
      <button class="solid-btn" :disabled="saving || !title.trim() || !body.trim()">{{ saving ? '保存中…' : '保存为草稿' }}</button>
    </form>
    <p v-if="loading" role="status">正在读取通知…</p>
    <p v-else-if="error" role="alert">读取失败：{{ error }}</p>
    <p v-else-if="!items.length">暂无官方通知。</p>
    <div v-else class="page-list">
      <article v-for="item in items" :key="item.notice_id" class="page-list-row">
        <div class="page-list-content">
          <strong>{{ item.title }}</strong>
          <p style="white-space: pre-wrap; overflow-wrap: anywhere">{{ item.body }}</p>
          <small>{{ item.updated_at?.replace('T', ' ') }} · 版本 {{ item.version }}</small>
        </div>
        <span class="page-badge">{{ ({ draft: '草稿', published: '已发布', withdrawn: '已撤回', archived: '已归档' })[item.status] || item.status }}</span>
      </article>
    </div>
  </AdminShell>
</template>
