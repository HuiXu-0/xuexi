<script setup>
import AppIcon from '../components/AppIcon.vue'
import { useAdminReasonFormViewModel } from '../viewmodels/components/AdminReasonFormViewModel.js'

const props = defineProps({
  /** 是否展开 */
  open: { type: Boolean, default: false },
  /** 操作名称，显示在标题里 */
  action: { type: String, default: '执行此操作' },
  /** 理由输入框的提示文案 */
  hint: { type: String, default: '请说明处理理由。' },
  /** 理由是否为必填（高影响操作为 true） */
  required: { type: Boolean, default: true },
  /** 关联案件编号 */
  caseNo: { type: String, default: '' },
  fixedCase: { type: Boolean, default: false },
  busy: { type: Boolean, default: false },
  /** 提交按钮文案 */
  confirmText: { type: String, default: '确认执行' },
  /** 危险操作时提交按钮用红色 */
  danger: { type: Boolean, default: false },
})
const emit = defineEmits(['confirm', 'cancel'])

const { reasonField, reason, caseInput, canSubmit, submit } = useAdminReasonFormViewModel(props, emit)
</script>

<template>
  <div v-if="open" class="admin-reason">
    <div class="admin-reason-head">
      <span class="admin-reason-icon"><AppIcon name="i-info" /></span>
      <div>
        <strong>{{ action }}</strong>
        <p>{{ hint }}</p>
      </div>
    </div>

    <div class="auth-field">
      <label for="adminReason">处理理由{{ required ? ' *' : '' }}</label>
      <div class="auth-input-wrap">
        <AppIcon name="i-file" />
        <textarea
          ref="reasonField"
          id="adminReason"
          :required="required"
          v-model="reason"
          :disabled="busy"
          class="textarea-md"
          rows="3"
          placeholder="这条记录会进入操作审计，写清依据以便后续复核"
        ></textarea>
      </div>
    </div>

    <div class="auth-field mt-12">
      <label for="adminCase">关联案件编号</label>
      <div class="auth-input-wrap">
        <AppIcon name="i-file" />
        <input id="adminCase" v-model="caseInput" :readonly="fixedCase" type="text" placeholder="例：W-105、RP-203" />
      </div>
    </div>

    <div class="page-actions mt-12">
      <button class="mini-btn" :disabled="busy" @click="emit('cancel')">取消</button>
      <button
        class="mini-btn"
        :class="danger ? 'is-danger' : 'primary'"
        :disabled="busy || !canSubmit"
        @click="submit"
      >
        {{ busy ? '保存中…' : confirmText }}
      </button>
    </div>
    <p v-if="required && !canSubmit" class="auth-case-note">
      这是高影响操作，必须填写处理理由后才能执行。
    </p>
  </div>
</template>
