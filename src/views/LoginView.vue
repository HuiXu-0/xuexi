<script setup>
import { ref, computed, reactive, onMounted } from 'vue'
import { useRouter } from 'vue-router'
import AppIcon from '../components/AppIcon.vue'
import { userRoles } from '../data/dict.js'
import { authStore } from '../stores/auth.js'
import { API_BASE, apiFetch, loginAccount, registerAccount } from '../services/api.js'
import { showToast } from '../composables/useToast.js'

const router = useRouter()

const localMode = import.meta.env.DEV
const mode = ref('login')
const isRegister = computed(() => mode.value === 'register')

/**
 * 身份不再由前端声明（D1 决策，2026-12-03）。
 *
 * 早前这里是「选一个身份 → 登录后就是这个身份」，
 * 于是任何人在界面上点一下就能拿到教师/管理员权限 ——
 * 前端选的角色与后端权限完全是两回事。
 *
 * 现在角色**一律由后端解析**：账号实际拥有什么角色，登录后就是什么角色。
 * 下面这三张卡片的作用改成「**演示账号快捷填充**」——
 * 点一下把对应的演示账号填进表单，本地体验时不必手打。
 */
const selectedRole = ref('student')
const roleOptions = userRoles

/** 本地体验用的演示账号（种子数据创建，密码统一） */
const DEMO_ACCOUNTS = import.meta.env.DEV ? {
  student: 'student@campus.test',
  teacher: 'teacher@campus.test',
  admin: 'admin@campus.test',
} : {}
const DEMO_PASSWORD = import.meta.env.DEV ? 'campus2026' : ''

/** 点演示账号卡片：把账号与密码填进表单 */
function pickDemoAccount(r) {
  selectedRole.value = r.key
  identifier.value = DEMO_ACCOUNTS[r.key] || ''
  password.value = DEMO_PASSWORD
  clearErrors()
}

const identifier = ref('')
const displayName = ref('')
const password = ref('')
const confirmPassword = ref('')
const remember = ref(false)
const agreement = ref(false)
const showPassword = ref(false)
/** 提交中：避免重复点击 */
const submitting = ref(false)
const showConfirm = ref(false)

const identifierRef = ref(null)
const displayNameRef = ref(null)
const passwordRef = ref(null)
const confirmRef = ref(null)
const demoEnterRef = ref(null)

/** 字段级错误：直接在输入框下方提示，不依赖页面底部的提示条 */
const errors = reactive({
  identifier: '',
  displayName: '',
  password: '',
  confirm: '',
  agreement: '',
})

const notice = reactive({ visible: false, isError: false, title: '', message: '' })

/**
 * 左侧文案必须随登录 / 注册切换。
 * 之前这里是写死的「欢迎回来」，切到注册标签后右侧表单变成「创建账号」，
 * 左侧却还在说「欢迎回来」，属于前后不一致的逻辑错误。
 */
const intro = computed(() =>
  isRegister.value
    ? {
        kicker: 'JOIN THE CAMPUS',
        lead: '欢迎加入，',
        accent: '开启你的学习旅程。',
        desc: '注册一个账号，把课程笔记、项目案例和小组讨论沉淀成可持续积累的个人学习空间。',
        benefits: [
          { icon: 'i-grid', title: '建立你的学习档案', desc: '展示名称与学习方向，让同行者更容易找到你。' },
          { icon: 'i-spark', title: '从第一天就开始沉淀', desc: '发布的笔记与案例会被整理、检索，成为别人可复用的经验。' },
          { icon: 'i-shield', title: '自主管理可见范围', desc: '自己决定哪些内容公开、哪些仅自己可见，权限逐项校验。' },
        ],
      }
    : {
        kicker: 'YOUR LEARNING SPACE',
        lead: '欢迎回来，',
        accent: '继续你的学习旅程。',
        desc: '登录后可管理笔记、收藏资料、加入学习小组，继续上次的学习。',
        benefits: [
          { icon: 'i-bookmark', title: '积累个人学习空间', desc: '整理收藏、笔记和持续更新的学习记录。' },
          { icon: 'i-users', title: '参与校园知识协作', desc: '发现学习小组、问题讨论和实践伙伴。' },
          { icon: 'i-shield', title: '尊重内容与隐私边界', desc: '账号角色、内容可见范围和操作权限应分别校验。' },
        ],
      }
)

const title = computed(() => (isRegister.value ? '创建你的学习账号' : '登录校园学习平台'))

const subtitle = computed(() =>
  isRegister.value
    ? '填写邮箱与显示名称。密码至少 8 位，须含字母和数字。此处仅供本地测试注册。'
    : '使用已开通的邮箱或用户名继续。'
)
const submitLabel = computed(() => (isRegister.value ? '创建账号' : '登录并继续'))
const demoEnterLabel = ref('用演示账号快速体验')

/** 密码强度：长度 + 字母数字组合 + 符号 */
const strength = computed(() => {
  const p = password.value
  if (!p) return { tone: '', percent: 0, label: '未输入' }
  let score = 0
  if (p.length >= 8) score++
  if (p.length >= 10) score++
  if (/[A-Za-z]/.test(p) && /\d/.test(p)) score++
  if (/[^A-Za-z0-9]/.test(p)) score++
  return [
    { tone: 'weak', percent: 18, label: '偏弱' },
    { tone: 'weak', percent: 34, label: '偏弱' },
    { tone: 'mid', percent: 58, label: '一般' },
    { tone: 'strong', percent: 80, label: '较强' },
    { tone: 'strong', percent: 100, label: '很强' },
  ][score]
})

const hasMinLength = computed(() => password.value.length >= 8)
const hasMixed = computed(() => /[A-Za-z]/.test(password.value) && /\d/.test(password.value))

function setMode(next) {
  const target = next === 'register' ? 'register' : 'login'
  if (mode.value === target) return
  mode.value = target
  notice.visible = false
  clearErrors()
  /* 两种模式的字段不同，密码类输入不应带过去 */
  password.value = ''
  confirmPassword.value = ''
  agreement.value = false
  demoEnterLabel.value = '用演示账号快速体验'
  /*
   * 这里**不自动聚焦**输入框。
   * 之前切换后 40ms 就把焦点交给首个输入框，而此时切换动画（260ms）还没结束 ——
   * 输入框在动画中途突然获得焦点、边框高亮突变，视觉上就是一次明显的闪屏。
   * 焦点留在用户刚点的标签上更自然，也顺带避免了滚动跳动。
   */
}

function clearErrors() {
  for (const key of Object.keys(errors)) errors[key] = ''
}

function setNotice(t, m, isError = false) {
  notice.title = t
  notice.message = m
  notice.isError = isError
  notice.visible = true
}

function focusField(name) {
  const map = {
    identifier: identifierRef,
    displayName: displayNameRef,
    password: passwordRef,
    confirm: confirmRef,
  }
  const el = map[name]?.value
  if (!el) return
  el.focus({ preventScroll: true })
  el.scrollIntoView({ behavior: 'smooth', block: 'center' })
}

async function onSubmit() {
  notice.visible = false
  clearErrors()

  if (!identifier.value.trim()) {
    errors.identifier = '请输入校园邮箱或用户名。'
    focusField('identifier')
    return
  }
  if (!password.value) {
    errors.password = '请输入密码。'
    focusField('password')
    return
  }
  if (isRegister.value) {
    if (!displayName.value.trim()) {
      errors.displayName = '请填写平台显示名称。'
      focusField('displayName')
      return
    }
    if (password.value.length < 8) {
      errors.password = '密码至少需要 8 位字符。'
      focusField('password')
      return
    }
    if (!/[A-Za-z]/.test(password.value) || !/\d/.test(password.value)) {
      errors.password = '密码需要同时包含字母与数字。'
      focusField('password')
      return
    }
    if (confirmPassword.value !== password.value) {
      errors.confirm = '两次输入的密码不一致。'
      focusField('confirm')
      return
    }
    if (!agreement.value) {
      errors.agreement = '请先确认已阅读内容规则与隐私说明。'
      document.getElementById('authAgreement')?.focus()
      return
    }
  }

  if (remember.value && !isRegister.value) {
    try {
      localStorage.setItem('campus-auth-identifier', identifier.value.trim())
    } catch (_) {}
  }

  submitting.value = true
  try {
    if (isRegister.value) {
      /* 注册成功即已登录：后端直接返回 token 与真实身份 */
      await registerAccount({
        email: identifier.value.trim(),
        display_name: displayName.value.trim(),
        password: password.value,
        agreement: agreement.value,
      })
      setNotice('注册成功', '账号已创建，已为你自动登录。')
    } else {
      await loginAccount(identifier.value.trim(), password.value)
    }
    const landing = landingFor(authStore.role)
    router.push({ name: landing })
  } catch (err) {
    const msg = err?.message || '操作失败，请稍后重试。'
    if (isRegister.value) {
      errors.identifier = msg
    } else {
      errors.password = msg
    }
    setNotice(isRegister.value ? '注册未完成' : '登录未成功', msg, true)
  } finally {
    submitting.value = false
  }
}

/** 按后端解析出的角色决定落地页 */
function landingFor(role) {
  if (role === 'admin') return 'admin'
  if (role === 'teacher') return 'teacher'
  return 'home'
}

/* ── 找回密码（V1.0 M16 账号恢复）────────────────────────────
 * 没有邮件服务：提交申请 → 管理员核验身份后发一次性重置码（30 分钟有效）
 * → 用户凭码设置新密码。
 */
const resetOpen = ref(false)
const resetCode = ref('')
const resetNewPassword = ref('')
const resetBusy = ref(false)
const resetError = ref('')
const resetMessage = ref('')

function openReset() {
  resetOpen.value = true
  resetError.value = ''
  resetMessage.value = ''
  notice.visible = false
}

async function requestReset() {
  resetError.value = ''
  resetMessage.value = ''
  const account = (identifier.value || '').trim()
  if (!account) {
    resetError.value = '请先填写邮箱或用户名。'
    return
  }
  resetBusy.value = true
  try {
    const data = await apiFetch('/api/auth/password-reset/request', {
      method: 'POST',
      auth: false,
      body: { account },
    })
    resetMessage.value = data?.message || '如果该账号存在，重置申请已登记。'
  } catch (err) {
    resetError.value = err?.message || '提交失败，请稍后重试。'
  } finally {
    resetBusy.value = false
  }
}

async function confirmReset() {
  resetError.value = ''
  resetMessage.value = ''
  const account = (identifier.value || '').trim()
  const code = (resetCode.value || '').trim()
  if (!account || !code || !resetNewPassword.value) {
    resetError.value = '请填写账号、一次性重置码和新密码。'
    return
  }
  resetBusy.value = true
  try {
    const data = await apiFetch('/api/auth/password-reset/confirm', {
      method: 'POST',
      auth: false,
      body: { account, code, new_password: resetNewPassword.value },
    })
    resetMessage.value = data?.message || '密码已重置，请用新密码登录。'
    resetCode.value = ''
    resetNewPassword.value = ''
    password.value = ''
  } catch (err) {
    resetError.value = err?.message || '重置失败，请检查重置码是否正确或已过期。'
  } finally {
    resetBusy.value = false
  }
}

async function enterPlatform() {
  /*
   * 「快速体验」= 用对应的演示账号真登录一次。
   *
   * 早前这里是直接 signIn({ role: selectedRole }) —— 不发任何请求、
   * 不换任何 token，界面就变成了那个角色。现在角色由后端解析，
   * 想体验某个角色的界面，就必须真的用那个角色的账号登录。
   */
  const account = DEMO_ACCOUNTS[selectedRole.value]
  if (!account) return
  submitting.value = true
  try {
    await loginAccount(account, DEMO_PASSWORD)
    router.push({ name: landingFor(authStore.role) })
  } catch (err) {
    setNotice('无法连接后端', err?.message || '请确认后端服务已启动。', true)
  } finally {
    submitting.value = false
  }
}

onMounted(() => {
  try {
    const saved = localStorage.getItem('campus-auth-identifier')
    if (saved) {
      identifier.value = saved
      remember.value = true
    }
  } catch (_) {}
  if (document.activeElement === document.body) identifierRef.value?.focus({ preventScroll: true })
})
</script>

<template>
  <section class="login-screen" id="loginPage">
    <!--
      左侧介绍区：登录/注册文案不同，切换时用淡入淡出过渡。
      容器固定高度且内容叠放（position:absolute），避免切换时把整页撑高、顶边位移。
    -->
    <div class="login-intro">
      <Transition name="swap">
        <div :key="mode" class="login-intro-swap">
          <div class="welcome-kicker"><span class="demo-dot"></span> {{ intro.kicker }}</div>
          <h1>
            {{ intro.lead }}<br /><span class="highlight">{{ intro.accent }}</span>
          </h1>
          <p>{{ intro.desc }}</p>

          <div class="login-benefits">
            <div v-for="b in intro.benefits" :key="b.title" class="login-benefit">
              <span class="icon-wrap"><AppIcon :name="b.icon" /></span>
              <div>
                <strong>{{ b.title }}</strong>{{ b.desc }}
              </div>
            </div>
          </div>
        </div>
      </Transition>
    </div>

    <div class="auth-card">
      <div class="auth-card-head">
        <h2>{{ title }}</h2>
        <p>{{ subtitle }}</p>
      </div>

      <div v-if="localMode" class="auth-tabs" role="tablist" aria-label="登录或注册">
        <!-- 滑动指示器：切换时用位移过渡，比直接变色更有方向感 -->
        <span class="auth-tabs-indicator" :class="{ 'on-register': isRegister }" aria-hidden="true"></span>
        <button
          :class="{ active: !isRegister }"
          type="button"
          role="tab"
          :aria-selected="String(!isRegister)"
          @click="setMode('login')"
        >
          登录
        </button>
        <button
          type="button"
          role="tab"
          :class="{ active: isRegister }"
          :aria-selected="String(isRegister)"
          @click="setMode('register')"
        >
          注册账号
        </button>
      </div>

      <!-- 提示条放在表单上方：底部提示在长表单下会被滚出视口 -->
      <div
        v-if="notice.visible"
        class="auth-notice visible"
        :class="{ error: notice.isError }"
        role="status"
        aria-live="polite"
      >
        <strong>{{ notice.title }}</strong><span>{{ notice.message }}</span>
      </div>

      <!--
        表单区：登录与注册字段不同，切换时整块淡入淡出。

        容器用 grid 叠放（两份表单占同一格），**不要用 position:absolute 叠放**：
        absolute 的包含块是最近的有定位的祖先，而 .auth-card 原本没有
        position:relative，包含块会一路向上找到 .welcome-gate，
        结果切换瞬间整份表单被拉到视口左上角 (0,0) 并撑成 100vw，
        压住左侧介绍区 —— 表现为「切一下就整页闪白 / 按钮横跨全屏」。

        min-height 固定为两模式中较高者，切换时容器高度恒定。
      -->
      <div v-if="!API_BASE" class="page-callout" role="status">当前为静态预览，未连接平台服务。请勿在预览站提交账号信息。</div>
      <div v-else class="auth-form-stack">
      <Transition name="swap">
        <form v-if="!resetOpen" :key="mode" novalidate class="auth-form" @submit.prevent="onSubmit">
        <!--
          演示账号快捷填充。

          **这里不再是「选择身份」** —— 早前它选出的角色会直接决定登录后的权限，
          于是点一下「平台管理员」就真的成了管理员。
          现在角色一律由后端解析（设计书 §9.1）；这三张卡片只负责把演示账号填进表单。
        -->
        <div v-if="localMode && !isRegister" class="auth-role">
          <div class="auth-role-head">
            <label>演示账号</label>
            <span>点击自动填入账号与密码，用于本地体验</span>
          </div>
          <div class="auth-role-list" role="radiogroup" aria-label="选择演示账号">
            <button
              v-for="r in roleOptions"
              :key="r.key"
              class="auth-role-item"
              :class="{ active: selectedRole === r.key }"
              type="button"
              role="radio"
              :aria-checked="String(selectedRole === r.key)"
              @click="pickDemoAccount(r)"
            >
              <span class="auth-role-icon"><AppIcon :name="r.icon" /></span>
              <span class="auth-role-text">
                <strong>{{ r.label }}</strong>
                <small>{{ r.desc }}</small>
              </span>
            </button>
          </div>
        </div>

        <!--
          浮动标签（floating label）。
          label 初始落在输入框内当占位符用，聚焦或已有内容时上浮成小标签，
          这样输入框聚焦时不会把提示文字清空 —— 用 placeholder 做不到这一点。
          placeholder 保留一个空格，是为了让 :not(:placeholder-shown) 能判断「有没有值」。
        -->
        <div class="auth-field" :class="{ filled: !!identifier }">
          <label for="authIdentifier">{{ isRegister ? '邮箱' : '邮箱或用户名' }}</label>
          <div class="auth-input-wrap" :class="{ 'is-error': errors.identifier }">
            <AppIcon name="i-users" />
            <input
              id="authIdentifier"
              ref="identifierRef"
              v-model="identifier"
              autocomplete="username"
              placeholder=" "
              :aria-invalid="!!errors.identifier"
              :aria-describedby="errors.identifier ? 'errIdentifier' : undefined"
              required
            />
          </div>
          <p v-if="errors.identifier" id="errIdentifier" role="alert" class="auth-error">{{ errors.identifier }}</p>
        </div>

        <!--
          注册时的显示名称字段。
          原来这里是一个两列 grid（显示名称 + 学校/院系），D3 决定「学校/院系」
          暂不入库 —— 改字段要动表结构，先不做。现在只剩一个字段，
          外层 grid 也一并去掉，否则单列会占掉半幅宽度。
        -->
        <div v-if="isRegister" class="auth-field" :class="{ filled: !!displayName }">
          <label for="authDisplayName">平台显示名称</label>
          <div class="auth-input-wrap" :class="{ 'is-error': errors.displayName }">
            <AppIcon name="i-grid" />
            <input
              id="authDisplayName"
              ref="displayNameRef"
              v-model="displayName"
              autocomplete="nickname"
              placeholder=" "
              :aria-invalid="!!errors.displayName"
              :aria-describedby="errors.displayName ? 'err-displayName' : undefined"
              required
            />
          </div>
          <p v-if="errors.displayName" id="err-displayName" role="alert" class="auth-error">{{ errors.displayName }}</p>
        </div>

        <div class="auth-field" :class="{ filled: !!password }">
          <label for="authPassword">密码</label>
          <div class="auth-input-wrap" :class="{ 'is-error': errors.password }">
            <AppIcon name="i-shield" />
            <input
              id="authPassword"
              ref="passwordRef"
              v-model="password"
              :type="showPassword ? 'text' : 'password'"
              :autocomplete="isRegister ? 'new-password' : 'current-password'"
              :minlength="isRegister ? 8 : undefined" maxlength="128"
              placeholder=" "
              :aria-invalid="!!errors.password"
              :aria-describedby="errors.password ? 'err-password' : undefined"
              required
            />
            <button
              class="auth-show-password"
              type="button"
              :aria-label="showPassword ? '隐藏密码' : '显示密码'"
              @click="showPassword = !showPassword"
            >
              {{ showPassword ? '隐藏' : '显示' }}
            </button>
          </div>
          <p v-if="errors.password" id="err-password" role="alert" class="auth-error">{{ errors.password }}</p>
        </div>

        <!-- 注册时给出密码规则与强度，避免用户填完才被拒 -->
        <div v-if="isRegister" class="auth-strength">
          <div class="auth-strength-bar" :class="strength.tone">
            <span :style="{ width: strength.percent + '%' }"></span>
          </div>
          <div class="auth-strength-meta">
            <span class="auth-strength-label">密码强度：{{ strength.label }}</span>
            <span class="auth-rule" :class="{ ok: hasMinLength }"><i></i>至少 8 位</span>
            <span class="auth-rule" :class="{ ok: hasMixed }"><i></i>字母与数字</span>
          </div>
        </div>

        <div v-if="isRegister" class="auth-field" :class="{ filled: !!confirmPassword }">
          <label for="authConfirmPassword">确认密码</label>
          <div class="auth-input-wrap" :class="{ 'is-error': errors.confirm }">
            <AppIcon name="i-shield" />
            <input
              id="authConfirmPassword"
              ref="confirmRef"
              v-model="confirmPassword"
              :type="showConfirm ? 'text' : 'password'"
              autocomplete="new-password"
              :minlength="isRegister ? 8 : undefined" maxlength="128"
              placeholder=" "
              :aria-invalid="!!errors.confirm"
              :aria-describedby="errors.confirm ? 'err-confirm' : undefined"
              required
            />
            <button
              class="auth-show-password"
              type="button"
              :aria-label="showConfirm ? '隐藏确认密码' : '显示确认密码'"
              @click="showConfirm = !showConfirm"
            >
              {{ showConfirm ? '隐藏' : '显示' }}
            </button>
          </div>
          <p v-if="errors.confirm" id="err-confirm" role="alert" class="auth-error">{{ errors.confirm }}</p>
        </div>

        <div v-if="!isRegister" class="auth-options">
          <label class="auth-check">
            <input id="authRemember" v-model="remember" type="checkbox" /> 记住本次输入的账号
          </label>
          <button class="welcome-link" type="button" @click="openReset">忘记密码？</button>
        </div>

        <label v-else class="auth-check auth-agreement" :class="{ 'is-error': errors.agreement }">
          <input
            id="authAgreement"
            v-model="agreement"
            type="checkbox"
            :aria-invalid="!!errors.agreement"
            :aria-describedby="errors.agreement ? 'errAgreement' : undefined"
          />
          <span>我已阅读平台的内容规则与隐私说明</span>
        </label>
        <p v-if="errors.agreement" id="errAgreement" role="alert" class="auth-error">{{ errors.agreement }}</p>

        <button class="solid-btn auth-submit" type="submit" :disabled="submitting">
          {{ submitting ? '处理中…' : submitLabel }} <AppIcon name="i-arrow" />
        </button>
        </form>
      </Transition>

      <!-- 找回密码（V1.0 M16）：申请 → 管理员核验发码 → 用码改密 -->
      <form v-if="resetOpen" class="auth-form auth-reset" novalidate @submit.prevent="confirmReset">
        <h2 class="auth-reset-title">找回密码</h2>
        <p class="auth-reset-hint">
          提交申请后由管理员核验身份，线下给你一次性重置码（30 分钟内有效）。
        </p>

        <div class="auth-field" :class="{ filled: !!identifier }">
          <label for="resetAccount">邮箱或用户名</label>
          <div class="auth-input-wrap">
            <AppIcon name="i-users" />
            <input id="resetAccount" v-model="identifier" autocomplete="username" placeholder=" " />
          </div>
        </div>

        <button class="outline-btn" type="button" :disabled="resetBusy" @click="requestReset">
          {{ resetBusy ? '提交中…' : '提交重置申请' }}
        </button>

        <div class="auth-field" :class="{ filled: !!resetCode }">
          <label for="resetCode">一次性重置码</label>
          <div class="auth-input-wrap">
            <AppIcon name="i-shield" />
            <input
              id="resetCode"
              v-model="resetCode"
              inputmode="numeric"
              maxlength="8"
              autocomplete="one-time-code"
              placeholder=" "
            />
          </div>
        </div>

        <div class="auth-field" :class="{ filled: !!resetNewPassword }">
          <label for="resetNewPassword">新密码（至少 8 位，含字母和数字）</label>
          <div class="auth-input-wrap">
            <AppIcon name="i-shield" />
            <input
              id="resetNewPassword"
              v-model="resetNewPassword"
              type="password"
              autocomplete="new-password"
              maxlength="128"
              placeholder=" "
            />
          </div>
        </div>

        <button class="solid-btn auth-submit" type="submit" :disabled="resetBusy">
          {{ resetBusy ? '处理中…' : '用重置码设置新密码' }}
        </button>

        <p v-if="resetError" role="alert" class="auth-error">{{ resetError }}</p>
        <p v-else-if="resetMessage" role="status" class="auth-reset-msg">{{ resetMessage }}</p>

        <button class="welcome-link" type="button" @click="resetOpen = false">← 返回登录</button>
      </form>
      </div>

      <div class="auth-divider">或</div>

      <button
        v-if="localMode" ref="demoEnterRef"
        class="outline-btn auth-demo-enter"
        type="button"
        @click="enterPlatform"
      >
        {{ demoEnterLabel }}
      </button>

      <div v-if="API_BASE" class="auth-demo-note">
        <AppIcon name="i-info" />
        <span v-if="localMode">账号为真实账号：注册后默认是学生身份，教师与平台管理员需由管理员在「账号与权限」中授予。演示账号仅用于本地体验。</span>
        <span v-else>自助注册暂不可用。请联系试点管理员核验身份并开通账号。</span>
      </div>

      <div class="auth-back">
        <button type="button" class="welcome-link" @click="router.push({ name: 'welcome' })">
          ← 返回平台介绍
        </button>
      </div>
    </div>
  </section>
</template>
