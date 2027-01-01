from __future__ import annotations

from enum import Enum


class UserRoleEnum(str, Enum):
    OWNER = "owner"
    ADMIN = "admin"
    SALES = "sales"
    REVIEWER = "reviewer"
    ANALYST = "analyst"
    SYSTEM_OPERATOR = "system_operator"


class LeadStatus(str, Enum):
    DISCOVERED = "discovered"
    VALIDATING = "validating"
    RESEARCHING = "researching"
    QUALIFIED = "qualified"
    READY_FOR_REVIEW = "ready_for_review"
    APPROVED = "approved"
    CONTACTED = "contacted"
    ENGAGED = "engaged"
    OPPORTUNITY = "opportunity"
    WON = "won"
    LOST = "lost"
    REJECTED = "rejected"
    DUPLICATE = "duplicate"
    INVALID = "invalid"
    SUPPRESSED = "suppressed"
    ARCHIVED = "archived"


ALLOWED_LEAD_TRANSITIONS: dict[LeadStatus, set[LeadStatus]] = {
    LeadStatus.DISCOVERED: {
        LeadStatus.VALIDATING, LeadStatus.RESEARCHING, LeadStatus.QUALIFIED,
        LeadStatus.DUPLICATE, LeadStatus.INVALID, LeadStatus.SUPPRESSED, LeadStatus.ARCHIVED,
    },
    LeadStatus.VALIDATING: {
        LeadStatus.RESEARCHING, LeadStatus.QUALIFIED, LeadStatus.DUPLICATE,
        LeadStatus.INVALID, LeadStatus.SUPPRESSED, LeadStatus.ARCHIVED,
    },
    LeadStatus.RESEARCHING: {
        LeadStatus.QUALIFIED, LeadStatus.READY_FOR_REVIEW, LeadStatus.INVALID,
        LeadStatus.SUPPRESSED, LeadStatus.REJECTED, LeadStatus.ARCHIVED,
    },
    LeadStatus.QUALIFIED: {
        LeadStatus.READY_FOR_REVIEW, LeadStatus.RESEARCHING, LeadStatus.REJECTED,
        LeadStatus.SUPPRESSED, LeadStatus.ARCHIVED,
    },
    LeadStatus.READY_FOR_REVIEW: {
        LeadStatus.APPROVED, LeadStatus.REJECTED, LeadStatus.QUALIFIED,
        LeadStatus.SUPPRESSED, LeadStatus.ARCHIVED,
    },
    LeadStatus.APPROVED: {
        LeadStatus.CONTACTED, LeadStatus.READY_FOR_REVIEW, LeadStatus.SUPPRESSED,
        LeadStatus.REJECTED, LeadStatus.ARCHIVED,
    },
    LeadStatus.CONTACTED: {
        LeadStatus.ENGAGED, LeadStatus.OPPORTUNITY, LeadStatus.SUPPRESSED,
        LeadStatus.LOST, LeadStatus.ARCHIVED,
    },
    LeadStatus.ENGAGED: {
        LeadStatus.OPPORTUNITY, LeadStatus.WON, LeadStatus.LOST,
        LeadStatus.SUPPRESSED, LeadStatus.ARCHIVED,
    },
    LeadStatus.OPPORTUNITY: {
        LeadStatus.WON, LeadStatus.LOST, LeadStatus.SUPPRESSED, LeadStatus.ARCHIVED,
    },
    LeadStatus.WON: {LeadStatus.ARCHIVED},
    LeadStatus.LOST: {LeadStatus.ARCHIVED, LeadStatus.QUALIFIED},
    LeadStatus.REJECTED: {LeadStatus.ARCHIVED, LeadStatus.QUALIFIED},
    LeadStatus.DUPLICATE: {LeadStatus.ARCHIVED},
    LeadStatus.INVALID: {LeadStatus.ARCHIVED, LeadStatus.VALIDATING},
    LeadStatus.SUPPRESSED: {LeadStatus.ARCHIVED},
    LeadStatus.ARCHIVED: set(),
}


class CampaignStatus(str, Enum):
    DRAFT = "draft"
    ACTIVE = "active"
    PAUSED = "paused"
    COMPLETED = "completed"
    TERMINATED = "terminated"


class ApprovalStatus(str, Enum):
    PENDING = "pending"
    APPROVED = "approved"
    REJECTED = "rejected"
    INVALIDATED = "invalidated"


class AuditStatus(str, Enum):
    PENDING = "pending"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"


class AuditSeverity(str, Enum):
    HIGH = "high"
    MEDIUM = "medium"
    LOW = "low"
    INFO = "info"


class ReplyCategory(str, Enum):
    INTERESTED = "interested"
    PRICING_QUESTION = "pricing_question"
    INFORMATION_REQUEST = "information_request"
    REFERRAL = "referral"
    NOT_INTERESTED = "not_interested"
    OUT_OF_OFFICE = "out_of_office"
    UNSUBSCRIBE = "unsubscribe"
    COMPLAINT = "complaint"
    UNKNOWN = "unknown"


class OpportunityStage(str, Enum):
    DISCOVERY = "discovery"
    QUALIFIED = "qualified"
    PROPOSAL_SENT = "proposal_sent"
    NEGOTIATION = "negotiation"
    WON = "won"
    LOST = "lost"


class AgentRunStatus(str, Enum):
    PENDING = "pending"
    RUNNING = "running"
    WAITING_APPROVAL = "waiting_approval"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"


class MessageDirection(str, Enum):
    OUTBOUND = "outbound"
    INBOUND = "inbound"


class MessageStatus(str, Enum):
    DRAFT = "draft"
    PENDING_APPROVAL = "pending_approval"
    APPROVED = "approved"
    QUEUED = "queued"
    SENT = "sent"
    DELIVERED = "delivered"
    BOUNCED = "bounced"
    FAILED = "failed"
    CANCELLED = "cancelled"
    RECEIVED = "received"
