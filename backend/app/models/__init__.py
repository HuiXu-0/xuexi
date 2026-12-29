"""所有 ORM 模型的汇总入口。

`Base.metadata.create_all()` 依赖这里被 import，
否则模型不会注册到 metadata，建表会漏表。
"""

from app.models.agreement import UserAgreement
from app.models.account_ops import (
    PasswordResetRequest,
    TeacherConfirmation,
    UserPrivacySetting,
)
from app.models.agent_ops import AgentConfig, AgentFeedback, AgentPromptVersion, AgentRun
from app.models.audit import AuditEvent
from app.models.email_verification import EmailVerificationCode
from app.models.notification import Notification
from app.models.llm_providers import LlmProvider
from app.models.learning import (
    CapabilityEvidence,
    KnowledgeConcept,
    KnowledgeDomain,
    KnowledgeRelation,
    LearningActivity,
    LearningGoal,
    LearningPlan,
    LearningProfile,
    LearningTask,
    LearningTaskConcept,
    LearningTaskResource,
    LearningTaskSkill,
    OntologyChangeRequest,
    PlanStage,
    Skill,
    SkillConceptRelation,
    ResourceConcept,
)
from app.models.moderation import (
    Appeal,
    ModerationCase,
    ModerationDecision,
    ModerationReview,
    ModerationRule,
    ModerationRuleVersion,
    Report,
)
from app.models.resources import (
    Category,
    ForumGroup,
    ForumPost,
    Resource,
    ResourceCompetition,
    ResourceExternal,
    ResourceNote,
    ResourceFavorite,
    ResourceOfficialNotice,
    ResourceProjectCase,
    ResourceTag,
    Tag,
    ForumGroupMember,
)
from app.models.teacher_ops import (
    ForumJoinRequest,
    ResourceCaseAuthorization,
    TeacherNotice,
    TeacherQuestion,
)
from app.models.users import (
    Permission,
    Role,
    RolePermission,
    ScopeGrant,
    User,
    UserCapability,
    UserRole,
)

__all__ = [
    "UserAgreement",
    "EmailVerificationCode",
    "ForumGroupMember",
    "ForumJoinRequest",
    "ResourceCaseAuthorization",
    "TeacherNotice",
    "TeacherQuestion",
    "AgentConfig",
    "AgentFeedback",
    "AgentPromptVersion",
    "AgentRun",
    "AuditEvent",
    "LlmProvider",
    "Notification",
    "UserPrivacySetting",
    "TeacherConfirmation",
    "PasswordResetRequest",
    "User",
    "Role",
    "Permission",
    "UserRole",
    "RolePermission",
    "UserCapability",
    "ScopeGrant",
    "Resource",
    "ResourceNote",
    "ResourceFavorite",
    "ResourceExternal",
    "ResourceProjectCase",
    "ResourceCompetition",
    "ResourceOfficialNotice",
    "ForumGroup",
    "ForumPost",
    "Category",
    "Tag",
    "ResourceTag",
    "ModerationRule",
    "ModerationRuleVersion",
    "ModerationCase",
    "ModerationDecision",
    "ModerationReview",
    "Report",
    "Appeal",
    "LearningProfile",
    "LearningGoal",
    "CapabilityEvidence",
    "LearningPlan",
    "PlanStage",
    "LearningTask",
    "LearningTaskResource",
    "LearningTaskConcept",
    "LearningTaskSkill",
    "LearningActivity",
    "KnowledgeDomain",
    "KnowledgeConcept",
    "KnowledgeRelation",
    "Skill",
    "SkillConceptRelation",
    "ResourceConcept",
    "OntologyChangeRequest",
]
