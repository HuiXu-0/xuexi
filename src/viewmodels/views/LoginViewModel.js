/**
 * Login 的 ViewModel —— View: src/views/LoginView.vue
 *
 * 契约（固定输出接口）：返回对象的键 = 模板可绑定的状态/动作。
 * View 只允许解构返回对象的键；内部实现可改，键名不随便动。
 * 依赖方向：View → ViewModel → Model（Model 不感知 ViewModel / View）。
 */
import { ref, computed, reactive, onMounted, onUnmounted, nextTick, watch } from "vue"
import { useRouter, useRoute } from "vue-router"
import { userRoles } from '../../models/data/dict.js'
import { authStore, canAccess } from '../../models/stores/auth.js'
import { featureStore, loadFeatures } from '../../models/stores/features.js'
import { defaultLandingForRole, sanitizeInternalTarget } from '../../models/services/navigationTargets.js'
import { API_BASE, apiFetch, loginAccount, registerAccount } from '../../models/services/api.js'
import { showToast } from '../../composables/useToast.js'

export function useLoginViewModel() {
  const router = useRouter()
  const route = useRoute()

  /*
   * 本地开发默认显示演示账号与「登录/注册」切换；
   * 预览/演示部署可用 VITE_SHOW_DEMO_ACCOUNTS=true 显式打开同一套界面
   * （与后端 ALLOW_SEED_ACCOUNTS=true 配套）。正式环境不要开启。
   */
  const localMode = computed(() => featureStore.show_demo_accounts)

  /** 注册开关由后端策略决定（预览环境开放邮箱注册；正式试点关闭后隐藏注册入口） */
  const registrationEnabled = ref(import.meta.env.DEV)
  const agreementVersion = ref('')
  /** Cloudflare Turnstile Site Key（后端策略下发；为空表示未启用人机验证） */
  const turnstileSiteKey = ref('')

  async function loadRegistrationPolicy() {
    if (!API_BASE) return
    try {
      const data = await apiFetch('/api/auth/registration-policy', { auth: false })
      registrationEnabled.value = !!data?.enabled
      agreementVersion.value = data?.agreement_version || ''
      turnstileSiteKey.value = data?.turnstile_site_key || ''
    } catch (_) {
      /* 策略接口不可达时保持默认（本地开发仍可注册，生产默认关闭） */
    }
  }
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

  /** 演示账号（种子数据创建，密码统一；是否显示由后端能力开关决定） */
  const DEMO_ACCOUNTS = {
    student: 'student@campus.test',
    teacher: 'teacher@campus.test',
    admin: 'admin@campus.test',
  }
  const DEMO_PASSWORD = 'campus2026'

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
  const emailCodeRef = ref(null)

  /** 邮箱验证码（注册必填；需先点「发送验证码」） */
  const emailCode = ref('')
  const codeSending = ref(false)
  const codeSent = ref(false)
  const codeCountdown = ref(0)
  let codeTimer = null

  /** Turnstile token：发送验证码时一并提交给后端校验 */
  const turnstileToken = ref('')
  let turnstileWidgetId = null
  let turnstileScriptPromise = null

  /** 字段级错误：直接在输入框下方提示，不依赖页面底部的提示条 */
  const errors = reactive({
    identifier: '',
    displayName: '',
    emailCode: '',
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
      ? '填写邮箱并获取验证码。密码至少 8 位，须含字母和数字。注册后默认是学生身份。'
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
    /* 邮箱验证码只对注册有效，切走时清掉并停止倒计时 */
    emailCode.value = ''
    codeSent.value = false
    stopCountdown()
    codeCountdown.value = 0
    resetTurnstile()
    /* 切到注册且已配置 Turnstile 时渲染人机验证组件 */
    if (target === 'register' && turnstileSiteKey.value) renderTurnstile()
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
      emailCode: emailCodeRef,
      password: passwordRef,
      confirm: confirmRef,
    }
    const el = map[name]?.value
    if (!el) return
    el.focus({ preventScroll: true })
    el.scrollIntoView({ behavior: 'smooth', block: 'center' })
  }

  /* ── 邮箱验证码与人机验证 ─────────────────────────────────────
   * 注册必须先向邮箱发送 6 位验证码并校验通过；
   * 配置 Turnstile 时，发码前还要完成人机验证。
   */
  function stopCountdown() {
    if (codeTimer) {
      clearInterval(codeTimer)
      codeTimer = null
    }
  }

  function startCountdown(seconds) {
    stopCountdown()
    codeCountdown.value = Math.max(0, Math.floor(Number(seconds) || 0))
    if (codeCountdown.value <= 0) return
    codeTimer = setInterval(() => {
      codeCountdown.value -= 1
      if (codeCountdown.value <= 0) stopCountdown()
    }, 1000)
  }

  function ensureTurnstileScript() {
    if (typeof window !== 'undefined' && window.turnstile) return Promise.resolve()
    if (!turnstileScriptPromise) {
      turnstileScriptPromise = new Promise((resolve, reject) => {
        const script = document.createElement('script')
        script.src = 'https://challenges.cloudflare.com/turnstile/v0/api.js?render=explicit'
        script.async = true
        script.defer = true
        script.onload = () => resolve()
        script.onerror = () => {
          turnstileScriptPromise = null
          reject(new Error('人机验证脚本加载失败'))
        }
        document.head.appendChild(script)
      })
    }
    return turnstileScriptPromise
  }

  function resetTurnstile() {
    turnstileToken.value = ''
    try {
      if (turnstileWidgetId != null && window.turnstile) window.turnstile.reset(turnstileWidgetId)
    } catch (_) {
      /* 忽略组件重置失败 */
    }
  }

  async function renderTurnstile() {
    if (!turnstileSiteKey.value || !isRegister.value) return
    try {
      await ensureTurnstileScript()
    } catch (_) {
      return
    }
    await nextTick()
    const el = document.getElementById('turnstileWidget')
    if (!el || !window.turnstile) return
    if (turnstileWidgetId != null) {
      try {
        window.turnstile.remove(turnstileWidgetId)
      } catch (_) {}
      turnstileWidgetId = null
    }
    turnstileToken.value = ''
    try {
      turnstileWidgetId = window.turnstile.render(el, {
        sitekey: turnstileSiteKey.value,
        action: 'register_email_code',
        callback: (token) => {
          turnstileToken.value = token || ''
          errors.emailCode = ''
        },
        'expired-callback': () => {
          turnstileToken.value = ''
        },
        'error-callback': () => {
          turnstileToken.value = ''
        },
      })
    } catch (_) {
      /* 渲染失败时保留人工重试空间，不阻塞页面 */
    }
  }

  async function sendEmailCode() {
    errors.emailCode = ''
    errors.identifier = ''
    notice.visible = false
    const email = identifier.value.trim()
    if (!email) {
      errors.identifier = '请先填写邮箱。'
      focusField('identifier')
      return
    }
    if (!/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(email)) {
      errors.identifier = '邮箱格式不正确，请检查后再试。'
      focusField('identifier')
      return
    }
    if (turnstileSiteKey.value && !turnstileToken.value) {
      errors.emailCode = '请先完成下方人机验证。'
      return
    }
    codeSending.value = true
    try {
      const data = await apiFetch('/api/auth/email-code', {
        method: 'POST',
        auth: false,
        body: {
          email,
          turnstile_token: turnstileSiteKey.value ? turnstileToken.value : undefined,
        },
      })
      codeSent.value = true
      startCountdown(data?.cooldown_seconds ?? 60)
      /* 本地开发未配置 SMTP 时后端会回传 dev_code，便于联调 */
      if (data?.dev_code && !emailCode.value) emailCode.value = data.dev_code
      setNotice('验证码已发送', data?.message || '请查收邮箱（含垃圾箱），验证码 10 分钟内有效。')
      resetTurnstile()
    } catch (err) {
      const msg = err?.message || '发送失败，请稍后重试。'
      const status = err?.status
      if (status === 409) {
        errors.identifier = msg
        focusField('identifier')
      } else if (status === 429) {
        const wait = Number(err?.retryAfter) || Number(/(\d+)\s*秒/.exec(msg)?.[1]) || 60
        startCountdown(wait)
        errors.emailCode = msg
      } else if (status === 400) {
        errors.emailCode = msg
      } else {
        errors.emailCode = msg
      }
      resetTurnstile()
    } finally {
      codeSending.value = false
    }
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
      if (!emailCode.value.trim()) {
        errors.emailCode = '请先填写邮箱验证码，点击「发送验证码」获取。'
        focusField('emailCode')
        return
      }
      if (!/^\d{6}$/.test(emailCode.value.trim())) {
        errors.emailCode = '邮箱验证码为 6 位数字，请检查后重试。'
        focusField('emailCode')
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
          agreement_version: agreementVersion.value || undefined,
          email_code: emailCode.value.trim(),
        })
        setNotice('注册成功', '账号已创建，已为你自动登录。')
      } else {
        await loginAccount(identifier.value.trim(), password.value)
      }
      navigateAfterAuth()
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

  /**
   * 登录/注册成功后的落点：优先回原站内目标（需已匹配路由且当前角色可访问），
   * 否则按角色进入默认工作区。使用 replace，避免后退回登录页。
   */
  function navigateAfterAuth() {
    const raw = typeof route.query.redirect === 'string' ? route.query.redirect : ''
    const target = sanitizeInternalTarget(raw)
    if (target) {
      const resolved = router.resolve(target)
      if (resolved.matched.length && resolved.name && canAccess(resolved.name)) {
        router.replace(target)
        return
      }
    }
    router.replace({ name: defaultLandingForRole(authStore.role) })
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
    if (!featureStore.show_demo_accounts) return
    const account = DEMO_ACCOUNTS[selectedRole.value]
    if (!account) return
    submitting.value = true
    try {
      await loginAccount(account, DEMO_PASSWORD)
      navigateAfterAuth()
    } catch (err) {
      setNotice('无法连接后端', err?.message || '请确认后端服务已启动。', true)
    } finally {
      submitting.value = false
    }
  }

  onMounted(() => {
    loadFeatures()
    loadRegistrationPolicy()
    try {
      const saved = localStorage.getItem('campus-auth-identifier')
      if (saved) {
        identifier.value = saved
        remember.value = true
      }
    } catch (_) {}
    if (document.activeElement === document.body) identifierRef.value?.focus({ preventScroll: true })
  })

  onUnmounted(stopCountdown)

  /* 策略接口可能晚于用户切到注册标签返回：拿到 Site Key 后再渲染 Turnstile */
  watch([isRegister, turnstileSiteKey], ([reg, key]) => {
    if (reg && key) renderTurnstile()
  })

  return {
    router,
    localMode,
    registrationEnabled,
    turnstileSiteKey,
    emailCode,
    emailCodeRef,
    codeSending,
    codeSent,
    codeCountdown,
    sendEmailCode,
    mode,
    isRegister,
    selectedRole,
    roleOptions,
    pickDemoAccount,
    identifier,
    displayName,
    password,
    confirmPassword,
    remember,
    agreement,
    showPassword,
    submitting,
    showConfirm,
    identifierRef,
    displayNameRef,
    passwordRef,
    confirmRef,
    demoEnterRef,
    errors,
    notice,
    intro,
    title,
    subtitle,
    submitLabel,
    demoEnterLabel,
    strength,
    hasMinLength,
    hasMixed,
    setMode,
    onSubmit,
    resetOpen,
    resetCode,
    resetNewPassword,
    resetBusy,
    resetError,
    resetMessage,
    openReset,
    requestReset,
    confirmReset,
    enterPlatform,
    API_BASE,
  }
}
