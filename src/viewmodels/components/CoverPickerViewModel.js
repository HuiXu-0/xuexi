/**
 * CoverPicker 的 ViewModel —— View: src/components/CoverPicker.vue
 *
 * 契约（固定输出接口）：返回对象的键 = 模板可绑定的状态/动作。
 * View 只允许解构返回对象的键；内部实现可改，键名不随便动。
 * 依赖方向：View → ViewModel → Model（Model 不感知 ViewModel / View）。
 */
import { computed, ref, watch } from "vue"
import { COVER_TEMPLATES, defaultCoverTemplate, coverTemplateImage, resolveCoverUrl } from '../../models/data/covers.js'
import { uploadCoverImage } from '../../models/services/coverService.js'

export function useCoverPickerViewModel(props, emit) {
  const templates = COVER_TEMPLATES
  const uploading = ref(false)
  const uploadError = ref('')
  const previewFailed = ref(false)

  const usingUpload = computed(() => !!props.coverUrl && !previewFailed.value)
  const effectiveTemplate = computed(
    () => props.coverTemplate || defaultCoverTemplate(props.resourceType, props.category, props.fallbackTitle),
  )
  const previewTitle = computed(
    () => (props.coverTitle || '').trim() || (props.fallbackTitle || '').trim() || '封面标题',
  )
  const previewImage = computed(
    () => (usingUpload.value ? resolveCoverUrl(props.coverUrl) : coverTemplateImage(effectiveTemplate.value)),
  )
  const titleValue = computed({
    get: () => props.coverTitle || '',
    set: (value) => emit('update:coverTitle', value),
  })

  watch(() => props.coverUrl, () => { previewFailed.value = false })
  watch(() => props.coverTemplate, () => { previewFailed.value = false })

  function chooseTemplate(key) {
    emit('update:coverTemplate', key)
    // 选择内置模板时清掉已上传图片，预览才能立即切到所选模板
    if (props.coverUrl) emit('update:coverUrl', '')
    uploadError.value = ''
  }

  async function onFileChange(event) {
    const input = event?.target
    const file = input?.files?.[0]
    if (input) input.value = ''
    if (!file) return
    uploadError.value = ''
    uploading.value = true
    try {
      const url = await uploadCoverImage(file)
      emit('update:coverUrl', url)
      previewFailed.value = false
    } catch (err) {
      uploadError.value = err?.message || '上传失败，请稍后重试。'
    } finally {
      uploading.value = false
    }
  }

  function clearUpload() {
    emit('update:coverUrl', '')
    previewFailed.value = false
    uploadError.value = ''
  }

  function onPreviewError() {
    previewFailed.value = true
  }

  return {
    templates,
    usingUpload,
    effectiveTemplate,
    previewTitle,
    previewImage,
    uploading,
    uploadError,
    titleValue,
    chooseTemplate,
    onFileChange,
    clearUpload,
    onPreviewError,
  }
}
