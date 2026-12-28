/**
 * ModalHost 的 ViewModel —— View: src/components/ModalHost.vue
 *
 * 契约（固定输出接口）：返回对象的键 = 模板可绑定的状态/动作。
 * View 只允许解构返回对象的键；内部实现可改，键名不随便动。
 * 依赖方向：View → ViewModel → Model（Model 不感知 ViewModel / View）。
 */
import { ref, computed, onMounted, onBeforeUnmount, watch } from "vue"
import { useRoute, useRouter } from "vue-router"
import { takeReaderOpener } from '../shared/resourceActions.js'
import {
  useModal,
  registerModalElements,
  syncReader,
  closeModal,
  onBackdropClick,
} from '../../composables/useModal.js'
import { feedbackSchemas } from '../../models/data/details.js'
import { handleCreateSubmit } from '../shared/createActions.js'
import { showToast } from '../../composables/useToast.js'

export function useModalHostViewModel() {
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
  /** 带封面设置表单的创建类型（笔记 / 资源 / 案例） */
  const COVER_KINDS = { note: 'platform_note', resource: 'external_resource', case: 'project_case' }
  const hasCoverFields = computed(() => !!COVER_KINDS[createKind.value])
  const coverResourceType = computed(() => COVER_KINDS[createKind.value] || '')
  const submitting = ref(false)
  const submitError = ref('')
  // 提交状态变化会触发重新渲染；不能把输入框重置回 schema 的初始值。
  const inputValues = ref({})
  watch(() => modal.schema, schema => {
    submitError.value = ''
    const initial = Object.fromEntries((schema?.fields || []).map(field => [
      field.name, field.value ?? field.default ?? field.options?.[0]?.[0] ?? '',
    ]))
    if (COVER_KINDS[modal.createKind]) {
      initial.coverTitle = ''
      initial.coverTemplate = ''
      initial.coverUrl = ''
    }
    inputValues.value = initial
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
    const values = { ...inputValues.value, ...Object.fromEntries(new FormData(form).entries()) }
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

  return {
    modal,
    modalEl,
    backdropEl,
    closeBtnEl,
    formFields,
    feedbackConfig,
    createKind,
    hasCoverFields,
    coverResourceType,
    submitting,
    submitError,
    inputValues,
    fieldId,
    onFormSubmit,
    closeModal,
    onBackdropClick,
  }
}
