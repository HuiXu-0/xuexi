<script setup>
import { ref, computed, onMounted, onBeforeUnmount, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import ResourceReader from './ResourceReader.vue'
import { takeReaderOpener } from '../services/resourceActions.js'
import AppIcon from './AppIcon.vue'
import {
  useModal,
  registerModalElements,
  syncReader,
  closeModal,
  onBackdropClick,
} from '../composables/useModal.js'
import { feedbackSchemas } from '../data/details.js'
import { handleCreateSubmit } from '../stores/createActions.js'
import { showToast } from '../composables/useToast.js'

const { modal } = useModal()
const route = useRoute()
const router = useRouter()
function dismissReader() {
  if (window.history.state?.fromList) return router.back()
  const query = { ...route.query }
  delete query.read
  router.replace({ path: route.path, query, hash: route.hash })
}
function updateReader() {
  const id = route.query.read
  const enabled = typeof id === 'string' && !['login', 'welcome'].includes(route.name)
  syncReader(enabled ? id : null, takeReaderOpener(), dismissReader)
}
watch(() => route.fullPath, updateReader)

const modalEl = ref(null)
const backdropEl = ref(null)
const closeBtnEl = ref(null)

/** 当前表单字段（反馈表单 / 创建表单共用渲染） */
const formFields = computed(() => modal.schema?.fields || [])
const feedbackConfig = computed(() => feedbackSchemas[modal.createKind] || null)
const createKind = computed(() => modal.createKind)
const submitting = ref(false)
const submitError = ref('')
// 提交状态变化会触发重新渲染；不能把输入框重置回 schema 的初始值。
const inputValues = ref({})
watch(() => modal.schema, schema => {
  submitError.value = ''
  inputValues.value = Object.fromEntries((schema?.fields || []).map(field => [
    field.name, field.value ?? field.default ?? field.options?.[0]?.[0] ?? '',
  ]))
}, { immediate: true })

function fieldId(index) {
  return modal.isCreate ? `createField${index}` : `mfield${index}`
}

function onKeydown(e) {
  if (!modal.open) return
  if (e.key === 'Escape') {
    e.preventDefault()
    closeModal()
    return
  }
  if (e.key !== 'Tab') return
  const controls = [...modalEl.value.querySelectorAll(
    'button:enabled, a[href], input:enabled, textarea:enabled, select:enabled, [tabindex="0"]'
  )].filter(el => el.getClientRects().length && el.tabIndex >= 0)
  const first = controls[0]
  const last = controls.at(-1)
  const current = document.activeElement
  if (!controls.includes(current) || current === (e.shiftKey ? first : last)) {
    e.preventDefault()
    ;(e.shiftKey ? last : first)?.focus()
  }
}

onMounted(() => {
  registerModalElements({
    modal: modalEl.value,
    backdrop: backdropEl.value,
    closeBtn: closeBtnEl.value,
  })
  updateReader()
  document.addEventListener('keydown', onKeydown)
})

onBeforeUnmount(() => {
  document.removeEventListener('keydown', onKeydown)
})

async function onFormSubmit(event) {
  const form = event.currentTarget
  event.preventDefault()
  if (submitting.value || modal.closing) return
  if (!modal.isCreate) {
    closeModal()
    showToast('演示表单已验证；当前预览不会实际发送数据。')
    return
  }
  const values = Object.fromEntries(new FormData(form).entries())
  if (createKind.value === 'note') values.draftOnly = event.submitter?.value === 'draft'
  values.title = (values.title || '').trim()
  submitError.value = ''
  if ('reasonText' in values) {
    values.reasonText = values.reasonText.trim()
    const minimum = ['reportContent', 'moderationAppeal'].includes(createKind.value) ? 5 : 1
    if ([...values.reasonText].length < minimum) {
      submitError.value = `请填写至少 ${minimum} 个字符的有效说明。`
      return
    }
  }
  // 反馈、举报和申诉提交失败时保留已填写内容。异步返回不能关闭后来打开的弹窗。
  const result = handleCreateSubmit(createKind.value, values)
  if (!result) {
    closeModal()
    return
  }
  submitting.value = true
  try {
    await result
    if (form.isConnected) closeModal()
  } catch (err) {
    if (form.isConnected) submitError.value = err.message || '提交失败，请稍后重试。'
  } finally {
    submitting.value = false
  }
}
</script>

<template>
  <div
    ref="backdropEl"
    class="modal-backdrop"
    role="dialog"
    aria-modal="true"
    aria-labelledby="modalTitle"
    @click.self="onBackdropClick"
  >
    <div ref="modalEl" class="modal" :class="{ reader: modal.kind === 'reader' }">
      <div class="modal-head">
        <div>
          <h3 id="modalTitle">{{ modal.title }}</h3>
          <p v-if="modal.subtitle">{{ modal.subtitle }}</p>
        </div>
        <button ref="closeBtnEl" class="close-btn" aria-label="关闭" @click="closeModal">
          <AppIcon name="i-x" />
        </button>
      </div>

      <ResourceReader v-if="modal.kind === 'reader'" :id="modal.readerId" @title="modal.title = $event" />
      <div v-else class="modal-body">
        <!-- 详情 -->
        <template v-if="modal.kind === 'detail'">
          <p style="white-space: pre-wrap; overflow-wrap: anywhere">{{ modal.body }}</p>
          <a v-if="modal.url" class="text-link" :href="modal.url" target="_blank" rel="noopener noreferrer">
            打开原始资源（站外）
          </a>
          <div class="modal-info">
            <div v-for="f in modal.fields" :key="f[0]" class="info-cell">
              <span>{{ f[0] }}</span><strong>{{ f[1] }}</strong>
            </div>
          </div>
          <div v-if="modal.note" class="form-help">{{ modal.note }}</div>
          <div class="modal-actions">
            <button class="outline-btn" @click="closeModal">关闭详情</button>
          </div>
        </template>

        <!-- 规则说明 -->
        <template v-else-if="modal.kind === 'policy'">
          <p>{{ modal.body }}</p>
          <div class="form-help">{{ modal.note }}</div>
          <div class="modal-actions">
            <button class="solid-btn" @click="closeModal">知道了</button>
          </div>
        </template>

        <!-- 子页条目详情 -->
        <template v-else-if="modal.kind === 'pageItem'">
          <p>{{ modal.body }}</p>
          <div class="page-callout">
            <AppIcon name="i-info" />
            <div>此预览不连接真实账号、数据库或外部资源链接。</div>
          </div>
          <div class="modal-actions">
            <button class="solid-btn" @click="closeModal">关闭</button>
          </div>
        </template>

        <!-- 表单：反馈 / 创建 -->
        <template v-else-if="modal.kind === 'form'">
          <p v-if="!modal.isCreate">{{ feedbackConfig?.intro }}</p>
          <form :key="createKind" @submit.prevent="onFormSubmit">
            <div v-for="(field, i) in formFields" :key="fieldId(i)" class="form-row">
              <label :for="fieldId(i)">
                {{ field.label }}<template v-if="modal.isCreate && field.required">（必填）</template>
                <template v-else-if="!modal.isCreate && i === 0">（建议填写）</template>
              </label>

              <textarea
                v-if="field.type === 'textarea'"
                :id="fieldId(i)"
                :name="field.name"
                v-model="inputValues[field.name]"
                :placeholder="field.placeholder"
                :required="field.required"
              ></textarea>

              <select
                v-else-if="field.type === 'select'"
                :id="fieldId(i)"
                :name="field.name"
                v-model="inputValues[field.name]"
                class="page-select select-full"
              >
                <option v-for="opt in field.options" :key="opt[0]" :value="opt[0]">{{ opt[1] }}</option>
              </select>

              <input
                v-else
                :id="fieldId(i)"
                :name="field.name"
                v-model="inputValues[field.name]"
                :type="field.type === 'url' ? 'url' : field.type === 'hidden' ? 'hidden' : 'text'"
                :readonly="field.readonly"
                :placeholder="field.placeholder"
                :required="field.required"
              />
            </div>

            <div class="form-help">
              {{
                modal.isCreate
                  ? '提交后将发送至平台，请勿填写密码等敏感信息。'
                  : '这是本地交互预览，不会将内容发送到服务器。'
              }}
            </div>

            <p v-if="submitError" role="alert" class="auth-error">{{ submitError }}</p>
            <div class="modal-actions">
              <button type="button" class="outline-btn" @click="closeModal">取消</button>
              <button v-if="createKind === 'note'" type="submit" value="draft" class="outline-btn" :disabled="submitting">
                仅保存草稿
              </button>
              <button type="submit" class="solid-btn" :disabled="submitting">
                {{ submitting ? '提交中…' : modal.isCreate ? modal.schema?.submit : feedbackConfig?.submit }}
                <AppIcon name="i-send" />
              </button>
            </div>
          </form>
        </template>
      </div>
    </div>
  </div>
</template>
