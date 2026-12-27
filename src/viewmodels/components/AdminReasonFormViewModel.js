/**
 * AdminReasonForm 的 ViewModel —— View: src/components/AdminReasonForm.vue
 *
 * 契约（固定输出接口）：返回对象的键 = 模板可绑定的状态/动作。
 * View 只允许解构返回对象的键；内部实现可改，键名不随便动。
 * 依赖方向：View → ViewModel → Model（Model 不感知 ViewModel / View）。
 */
import { computed, nextTick, ref, watch } from "vue"

export function useAdminReasonFormViewModel(props, emit) {
  /**
   * 高影响操作的「填写理由」确认层。
   *
   * 设计书 §7.2.2：涉及角色变化、内容删除恢复、封禁解封、规则更新的操作
   * 需要记录原因，并且高影响操作应先确认再执行。
   *
   * 为什么自己写而不是用全局 ModalHost：
   *   全局 ModalHost 是全局常驻单例，多个模块共用一个状态槽，
   *   两个页面同时触发会互相抢状态。这里是管理员端专用的内联确认层，
   *   每个卡片自己持有展开状态，互不干扰。
   */

  const reasonField = ref(null)
  let opener
  const reason = ref('')
  const caseInput = ref(props.caseNo)

  /* 每次重新展开时清空上一次的输入，避免误提交旧理由 */
  watch(
    [() => props.open, () => props.action, () => props.caseNo],
    ([v], [wasOpen]) => {
      if (v) {
        if (!wasOpen) opener = document.activeElement
        nextTick(() => reasonField.value?.focus())
        reason.value = ''
        caseInput.value = props.caseNo
      } else if (wasOpen) {
        nextTick(() => { if (opener?.isConnected) opener.focus({ preventScroll: true }) })
      }
    }
  )

  const canSubmit = computed(() => (props.required ? reason.value.trim().length > 0 : true))

  function submit() {
    if (props.busy || !canSubmit.value) return
    emit('confirm', { reason: reason.value.trim(), caseNo: caseInput.value.trim() })
  }

  return {
    reasonField,
    reason,
    caseInput,
    canSubmit,
    submit,
  }
}
