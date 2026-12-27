/**
 * Welcome 的 ViewModel —— View: src/views/WelcomeView.vue
 *
 * 契约（固定输出接口）：返回对象的键 = 模板可绑定的状态/动作。
 * View 只允许解构返回对象的键；内部实现可改，键名不随便动。
 * 依赖方向：View → ViewModel → Model（Model 不感知 ViewModel / View）。
 */
import { useRouter } from "vue-router"

export function useWelcomeViewModel() {
  const router = useRouter()

  /** 平台内的演示卡片（仅用于宣传页视觉预览） */
  const showcaseCards = [
    { icon: 'i-book', tone: '', tag: '知识沉淀', title: '学习笔记', desc: '教程、实验记录与复盘经验' },
    { icon: 'i-users', tone: 'blue', tag: '一起成长', title: '学习小组', desc: '入组申请、组规与课程公告' },
    { icon: 'i-trophy', tone: 'amber', tag: '发现机会', title: '竞赛资源', desc: '赛事线索、备赛方向与案例' },
    { icon: 'i-spark', tone: '', tag: '实践成长', title: '优秀案例', desc: '项目过程、成果展示与复盘' },
  ]

  const features = [
    {
      icon: 'i-book',
      title: '学习资源，集中发现',
      desc: '按学习方向、课程主题与资源类型查找笔记、外部教程和竞赛线索，减少在不同渠道间反复寻找。',
    },
    {
      icon: 'i-users',
      title: '知识协作，共同进步',
      desc: '申请加入学习小组，查阅教师发布的实验安排与学习要求。',
    },
    {
      icon: 'i-spark',
      title: '实践成果，清晰呈现',
      desc: '整理项目案例、竞赛复盘和个人学习成果，并由作者明确展示范围与使用许可。',
    },
  ]

  /** 使用流程：让访客在几秒内明白平台怎么用 */
  const steps = [
    {
      step: '01',
      title: '开通账号',
      desc: '请联系管理员核验校园身份，使用已开通的账号登录。',
      icon: 'i-users',
    },
    {
      step: '02',
      title: '发现内容',
      desc: '通过全站搜索、分类筛选或学习小组，找到与你方向相关的笔记和案例。',
      icon: 'i-search',
    },
    {
      step: '03',
      title: '沉淀与协作',
      desc: '分享笔记、申请入组，查看组规和上课通知。',
      icon: 'i-bookmark',
    },
  ]

  function enterPlatform() {
    router.push({ name: 'home' })
  }

  return {
    router,
    showcaseCards,
    features,
    steps,
    enterPlatform,
  }
}
