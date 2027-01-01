from __future__ import annotations

from datetime import datetime, timedelta, timezone
from sqlalchemy import select
from sqlalchemy.orm import Session

from ai.services.personalization import generate_outreach_draft
from ai.services.scoring import calculate_opportunity_score
from config import get_settings
from database.models import (
    Activity,
    AgentRun,
    AgentStep,
    AnalyticsEvent,
    Approval,
    ApprovalEvent,
    AuditFinding,
    Campaign,
    CampaignLead,
    Contact,
    Conversation,
    Lead,
    LeadNote,
    LeadSource,
    LeadTag,
    Meeting,
    Message,
    Opportunity,
    PromptVersion,
    ProviderAccount,
    ProviderUsage,
    ResearchFinding,
    ResearchRun,
    Role,
    SuppressionEntry,
    SystemEvent,
    Task,
    User,
    WebsiteAudit,
)
from integrations.business_data.normalizer import extract_domain, normalize_business_name
from security.auth import compute_content_hash, hash_password


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _seed_unified_inbound_and_telemetry(db: Session, admin: User) -> None:
    """Seed realistic inbound website leads & first-party web analytics events once."""
    if not db.scalar(select(Lead).where(Lead.direction == "inbound").limit(1)):
        tag_erp = db.scalar(select(LeadTag).where(LeadTag.name == "school-erp")) or LeadTag(name="school-erp")
        tag_hot = db.scalar(select(LeadTag).where(LeadTag.name == "hot-lead")) or LeadTag(name="hot-lead")
        tag_web = db.scalar(select(LeadTag).where(LeadTag.name == "website-inbound")) or LeadTag(name="website-inbound")
        db.add_all([tag_erp, tag_hot, tag_web])
        db.flush()

        in1 = Lead(
            business_name="St. Xavier Public School",
            normalized_name=normalize_business_name("St. Xavier Public School"),
            business_type="inbound_inquiry",
            specialty="education",
            city="Lucknow",
            state="Uttar Pradesh",
            phone="+91-98390-44110",
            email="principal@stxavierlucknow.example",
            website_url="https://stxavierlucknow.example",
            website_domain="stxavierlucknow.example",
            status="qualified",
            source="website",
            direction="inbound",
            priority="high",
            assignee_id=admin.id,
            budget="₹2,50,000 - ₹4,00,000",
            project_type="AI School ERP",
            inquiry_message="Looking to deploy smart attendance, fee ledger, and parent app for 1,200 students starting next session.",
            utm_source="google",
            utm_medium="organic",
            utm_campaign="school-erp-india",
            opportunity_score=91.0,
            verified=True,
            next_follow_up_at=_utcnow() + timedelta(days=2),
            last_activity_at=_utcnow() - timedelta(hours=6),
        )
        in1.tags = [tag_erp, tag_hot, tag_web]

        in2 = Lead(
            business_name="Lotus Diagnostics & Imaging",
            normalized_name=normalize_business_name("Lotus Diagnostics & Imaging"),
            business_type="inbound_inquiry",
            specialty="diagnostics",
            city="Noida",
            state="Uttar Pradesh",
            phone="+91-98110-77220",
            email="ops@lotusdiagnostics.example",
            website_url="https://lotusdiagnostics.example",
            website_domain="lotusdiagnostics.example",
            status="engaged",
            source="referral",
            direction="inbound",
            priority="medium",
            assignee_id=admin.id,
            budget="₹80,000 - ₹1,50,000",
            project_type="Healthcare Software",
            inquiry_message="We were referred by a partner clinic and need a faster website with online test booking and reports portal.",
            utm_source="linkedin",
            utm_medium="social",
            utm_campaign="healthcare-q1",
            opportunity_score=82.5,
            verified=True,
            next_follow_up_at=_utcnow() + timedelta(days=4),
            last_activity_at=_utcnow() - timedelta(days=1),
        )
        in2.tags = [tag_web]
        db.add_all([in1, in2])
        db.flush()

        db.add(LeadNote(lead_id=in1.id, author_name=admin.full_name, body="Principal requested a live demo of the fee management & parent mobile app module."))
        db.add(LeadNote(lead_id=in2.id, author_name=admin.full_name, body="Sent initial scope questions regarding LIS report export format."))
        db.add(Activity(lead_id=in1.id, activity_type="inquiry_received", summary="Website inquiry from St. Xavier Public School (AI School ERP)", actor_name="AKA Website Intake"))
        db.add(Activity(lead_id=in2.id, activity_type="inquiry_received", summary="Referral inquiry from Lotus Diagnostics & Imaging (Healthcare Software)", actor_name="AKA Website Intake"))

    if not db.scalar(select(AnalyticsEvent).limit(1)):
        now = _utcnow()
        journey_paths = [
            ("/", None, "google", "school-erp-india", 14),
            ("/school-erp", "/", "google", "school-erp-india", 10),
            ("/agentic-school-erp", "/school-erp", "google", "school-erp-india", 6),
            ("/school-fee-management", "/school-erp", "google", "school-erp-india", 5),
            ("/attendance-management", "/school-erp", "direct", "", 4),
            ("/parent-app", "/school-fee-management", "direct", "", 4),
            ("/principal-dashboard", "/agentic-school-erp", "linkedin", "school-erp-india", 3),
            ("/services", "/", "linkedin", "healthcare-q1", 8),
            ("/services/healthcare-software-development", "/services", "linkedin", "healthcare-q1", 6),
            ("/products", "/", "direct", "", 5),
            ("/producthealth", "/products", "direct", "", 3),
            ("/blog", "/", "google", "", 7),
            ("/compare/manual-vs-ai-school", "/blog", "google", "", 4),
            ("/guides/choose-school-erp", "/blog", "google", "school-erp-india", 4),
            ("/contact", "/school-erp", "google", "school-erp-india", 5),
            ("/contact", "/services/healthcare-software-development", "linkedin", "healthcare-q1", 3),
        ]
        for idx, (path, prev, utm_src, utm_camp, count) in enumerate(journey_paths):
            for j in range(count):
                ts = now - timedelta(days=(idx + j) % 13, hours=(j * 3) % 22)
                db.add(
                    AnalyticsEvent(
                        type="page_view",
                        path=path,
                        referrer=f"https://{utm_src}.com/" if utm_src != "direct" else None,
                        landing_page=prev or path,
                        utm_source=utm_src if utm_src != "direct" else None,
                        utm_campaign=utm_camp or None,
                        metadata_json={"prevPath": prev} if prev else {},
                        created_at=ts,
                    )
                )
        for p, t, cnt in [
            ("/services/healthcare-software-development", "service_view", 6),
            ("/services", "service_view", 5),
            ("/school-erp", "project_view", 8),
            ("/producthealth", "project_view", 4),
            ("/blog/ai-in-indian-schools", "blog_view", 5),
        ]:
            for j in range(cnt):
                db.add(AnalyticsEvent(type=t, path=p, created_at=now - timedelta(days=j % 12)))
        for lbl, cnt in [("Book ERP Demo", 7), ("Request Healthcare Audit", 5), ("Contact Sales", 4)]:
            for j in range(cnt):
                db.add(AnalyticsEvent(type="cta_click", path="/", metadata_json={"label": lbl}, created_at=now - timedelta(days=j % 10)))
        db.add(AnalyticsEvent(type="contact_submission", path="/contact", utm_source="google", utm_campaign="school-erp-india", metadata_json={"service": "AI School ERP"}, created_at=now - timedelta(hours=6)))
        db.add(AnalyticsEvent(type="contact_submission", path="/contact", utm_source="linkedin", utm_campaign="healthcare-q1", metadata_json={"service": "Healthcare Software"}, created_at=now - timedelta(days=1)))


def seed_database(db: Session) -> None:
    settings = get_settings()

    # 1. Roles
    role_defs = [
        ("owner", "Full application access"),
        ("admin", "Campaigns, users, and settings"),
        ("sales", "Leads, CRM, and communications"),
        ("reviewer", "Approvals and audit review"),
        ("analyst", "Read-only analytics"),
        ("system_operator", "Infrastructure monitoring"),
    ]
    for name, desc in role_defs:
        if not db.scalar(select(Role).where(Role.name == name)):
            db.add(Role(name=name, description=desc))
    db.flush()

    # 2. Seed admin user
    admin = db.scalar(select(User).where(User.email == settings.seed_admin_email))
    if not admin:
        admin = User(
            email=settings.seed_admin_email,
            full_name="AKA Platform Owner",
            hashed_password=hash_password(settings.seed_admin_password),
            role="owner",
            is_active=True,
        )
        db.add(admin)
        db.flush()

    # Only seed sample operational data once
    if db.scalar(select(Lead).limit(1)):
        _seed_unified_inbound_and_telemetry(db, admin)
        db.commit()
        return

    # 3. Providers
    providers = [
        ("openstreetmap", "business_data", "OpenStreetMap Nominatim", "available", {"requires_key": False}),
        ("google_places", "business_data", "Google Places (New)", "configured" if settings.google_places_api_key else "not_configured", {"requires_key": True}),
        ("manual_csv", "business_data", "Manual CSV Import", "available", {"requires_key": False}),
        ("openai", "ai", "OpenAI", "configured" if settings.openai_api_key else "not_configured", {"model": settings.openai_model}),
        ("local_ai", "ai", "Local Deterministic Engine", "available", {"model": "deterministic-v1"}),
        ("gemini", "ai", "Google Gemini", "configured" if settings.gemini_api_key else "not_configured", {"model": "gemini-2.0-flash"}),
        ("groq", "ai", "Groq Inference", "configured" if settings.groq_api_key else "not_configured", {"model": "llama-3.3-70b-versatile"}),
        ("crawl_auditor", "crawling", "SSRF-Safe HTML Auditor", "available", {"timeout_s": settings.crawl_timeout_seconds}),
        ("console_email", "email", "Console Email Adapter (Dev)", "available", {"from": settings.email_from_address}),
    ]
    for pname, cat, dname, status, cfg in providers:
        db.add(ProviderAccount(provider_name=pname, category=cat, display_name=dname, status=status, config_summary=cfg))

    # 4. Prompt versions
    prompt_seeds = [
        ("market_researcher", "v1.0", "Generate structured healthcare search queries for target Indian cities without fabricating market counts.", "local", "published", "Initial Lucknow pilot prompt"),
        ("website_auditor", "v1.0", "Summarize deterministic HTML audit findings while strictly separating observed facts from hypotheses.", "local", "published", "Evidence-first audit summarizer"),
        ("personalization", "v1.0", "Draft concise, respectful clinic outreach grounded exclusively in verified website findings. Never fabricate metrics.", "local", "published", "Strict anti-hallucination outreach prompt"),
        ("reply_classifier", "v1.0", "Classify inbound replies into strict schema. Prioritize unsubscribe and complaint recall above all other classes.", "local", "published", "Deterministic-first reply classification"),
    ]
    for agent, ver, prompt_text, model_pref, status, desc in prompt_seeds:
        db.add(PromptVersion(agent_name=agent, version=ver, system_prompt=prompt_text, model_preference=model_pref, status=status, description=desc))

    # 5. Campaigns
    c_lucknow = Campaign(
        name="Lucknow Doctors & Clinics Pilot",
        description="Targeted discovery and evidence-backed website audits for dermatology, plastic surgery, and dental clinics in Lucknow.",
        target_industry="healthcare",
        target_cities=["Lucknow"],
        specialties=["dermatology", "plastic_surgery", "dental"],
        service_offering="Doctor & Clinic Website Development",
        qualification_criteria={"min_opportunity_score": 65, "require_verified_contact": True},
        daily_limit=15,
        budget_inr=12000.0,
        spent_inr=1450.0,
        require_approval=True,
        status="active",
    )
    c_ncr = Campaign(
        name="Delhi NCR Specialty Hospitals",
        description="Upcoming expansion campaign targeting orthopedic and ophthalmology clinics in Noida and Gurugram.",
        target_industry="healthcare",
        target_cities=["Noida", "Gurugram"],
        specialties=["orthopedics", "ophthalmology"],
        service_offering="Website Redesign & Appointment Flow",
        qualification_criteria={"min_opportunity_score": 70, "require_verified_contact": True},
        daily_limit=10,
        budget_inr=20000.0,
        spent_inr=0.0,
        require_approval=True,
        status="draft",
    )
    db.add_all([c_lucknow, c_ncr])
    db.flush()

    # 6. Leads with realistic provenance & scores
    lead_specs = [
        ("Gomti Skin & Hair Clinic", "clinic", "dermatology", "Lucknow", "Uttar Pradesh", "Gomti Nagar, Lucknow", "+91-98390-11201", "hello@gomtiskin.example", "https://gomtiskin.example", "ready_for_review", "openstreetmap", 58.6, True, "Dr. Ananya Verma", "Lead Dermatologist"),
        ("Awadh Plastic Surgery Centre", "clinic", "plastic_surgery", "Lucknow", "Uttar Pradesh", "Hazratganj, Lucknow", "+91-98390-22302", "care@awadhplastics.example", "https://awadhplastics.example", "contacted", "manual_csv", 63.2, True, "Dr. Rajiv Mishra", "Medical Director"),
        ("Indiranagar Dental Studio", "clinic", "dental", "Lucknow", "Uttar Pradesh", "Indira Nagar, Lucknow", "+91-98390-33403", "appointments@indiranagardental.example", "https://indiranagardental.example", "engaged", "openstreetmap", 61.5, True, "Dr. Neha Kapoor", "Principal Dentist"),
        ("Aliganj Eye & Retina Care", "clinic", "ophthalmology", "Lucknow", "Uttar Pradesh", "Aliganj, Lucknow", "+91-98390-44504", "info@aliganjeye.example", "", "qualified", "manual_csv", None, True, "Dr. Vivek Saxena", "Consultant Ophthalmologist"),
        ("Capital Ortho & Spine Clinic", "clinic", "orthopedics", "Noida", "Uttar Pradesh", "Sector 62, Noida", "+91-98110-55605", "desk@capitalortho.example", "https://capitalortho.example", "opportunity", "google_places", 54.0, True, "Dr. Sameer Bhatia", "Chief Orthopedic Surgeon"),
        ("Doon Smile Dental Care", "clinic", "dental", "Dehradun", "Uttarakhand", "Rajpur Road, Dehradun", "+91-94120-66706", "contact@doonsmile.example", "https://doonsmile.example", "discovered", "openstreetmap", None, False, "Dr. Pooja Rawat", "Founder"),
        ("Charbagh Heart & Care", "hospital", "cardiology", "Lucknow", "Uttar Pradesh", "Station Road, Lucknow", "+91-98390-77807", "", "https://charbaghheart.example", "researching", "openstreetmap", 71.0, False, "", ""),
        ("Mahanagar Aesthetic Clinic", "clinic", "dermatology", "Lucknow", "Uttar Pradesh", "Mahanagar, Lucknow", "+91-98390-88908", "clinic@mahanagaraesthetic.example", "https://mahanagaraesthetic.example", "ready_for_review", "manual_csv", 55.4, True, "Dr. Kavita Tandon", "Director"),
    ]

    created_leads: list[Lead] = []
    for idx, (name, btype, spec, city, state, addr, phone, email, url, status, src, a_score, ver, cname, crole) in enumerate(lead_specs):
        opp_score, breakdown = calculate_opportunity_score(
            specialty=spec,
            city=city,
            website_url=url,
            audit_score=a_score,
            has_email=bool(email),
            has_phone=bool(phone),
            verified=ver,
        )
        lead = Lead(
            business_name=name,
            normalized_name=normalize_business_name(name),
            business_type=btype,
            specialty=spec,
            city=city,
            state=state,
            address=addr,
            phone=phone,
            email=email,
            website_url=url,
            website_domain=extract_domain(url),
            status=status,
            source=src,
            audit_score=a_score,
            opportunity_score=opp_score,
            score_breakdown=breakdown,
            confidence_score=0.92 if ver else 0.68,
            verified=ver,
            last_activity_at=_utcnow() - timedelta(hours=idx * 5),
        )
        db.add(lead)
        db.flush()
        created_leads.append(lead)

        db.add(LeadSource(
            lead_id=lead.id,
            provider=src,
            external_id=f"seed-{idx+101}",
            source_url=url or f"https://maps.example/{idx+101}",
            raw_reference={"seeded": True, "batch": "lucknow-pilot-v1"},
        ))
        if cname:
            db.add(Contact(
                lead_id=lead.id,
                full_name=cname,
                role_title=crole,
                email=email,
                phone=phone,
                is_primary=True,
                verified=ver,
                source="manual_verification" if ver else src,
            ))
        if city == "Lucknow":
            db.add(CampaignLead(campaign_id=c_lucknow.id, lead_id=lead.id, stage=status))

    # 7. Detailed Website Audits & Findings
    audit_lead = created_leads[0]  # Gomti Skin & Hair Clinic
    audit = WebsiteAudit(
        lead_id=audit_lead.id,
        target_url=audit_lead.website_url,
        final_url=audit_lead.website_url,
        status="completed",
        http_status=200,
        has_ssl=True,
        overall_score=58.6,
        category_scores={"technical": 90, "seo": 52, "mobile": 55, "conversion": 42, "content": 58, "accessibility": 63, "trust": 50},
        page_metadata={"title": "Gomti Clinic", "meta_description": "", "has_viewport": False, "has_canonical": False, "h1_count": 0, "internal_links_count": 6, "images_total": 8, "images_missing_alt": 5},
        pages_crawled=1,
        recommended_service="Healthcare Website Redesign & Appointment Flow",
        summary="Homepage lacks clear appointment CTA, mobile viewport meta tag, and structured specialty service pages.",
        completed_at=_utcnow() - timedelta(hours=3),
    )
    db.add(audit)
    db.flush()

    findings_seed = [
        ("conversion", "high", "Appointment journey is difficult to locate", "The primary navigation does not expose an obvious appointment or enquiry route.", audit_lead.website_url, {"observed": "No clear appointment link found in primary navigation", "source": "homepage HTML"}, "observed", 0.94),
        ("mobile", "high", "Missing mobile viewport meta tag", "Mobile visitors may experience cramped text and zooming issues on clinic pages.", audit_lead.website_url, {"observed": "No <meta name='viewport'> element present", "source": "homepage HTML"}, "observed", 0.97),
        ("seo", "medium", "Missing meta description", "Search snippets lack a structured summary of dermatology treatments offered.", audit_lead.website_url, {"observed": "No <meta name='description'> tag detected", "source": "homepage HTML"}, "observed", 0.95),
        ("content", "medium", "No dedicated treatment pages linked", "Internal links do not separate acne, laser, and hair restoration treatments.", audit_lead.website_url, {"observed": "Checked 6 internal links; none matched service/treatment paths", "source": "homepage HTML"}, "observed", 0.87),
    ]
    for cat, sev, title, desc, purl, ev, ftype, conf in findings_seed:
        db.add(AuditFinding(
            audit_id=audit.id, category=cat, severity=sev, title=title, description=desc,
            page_url=purl, evidence=ev, fact_type=ftype, confidence=conf, verified=True,
        ))

    db.add(ResearchRun(
        lead_id=audit_lead.id,
        status="completed",
        summary="Established dermatology clinic in Gomti Nagar, Lucknow with strong local presence but limited website conversion pathways.",
        digital_presence={"has_website": True, "ssl": True, "booking_flow": "weak"},
        recommended_service="Healthcare Website Redesign & Appointment Flow",
        confidence=0.91,
        model_used="deterministic-v1",
    ))
    db.add(ResearchFinding(
        lead_id=audit_lead.id,
        category="conversion",
        finding="Primary navigation exposes no direct appointment booking or enquiry flow.",
        fact_type="observed",
        confidence=0.94,
        generated_by="website_auditor",
        verified=True,
    ))

    # 8. Pending Approvals (Immutable SHA-256 content hash)
    for target_lead in (created_leads[0], created_leads[7]):
        draft = generate_outreach_draft(
            business_name=target_lead.business_name,
            specialty=target_lead.specialty,
            city=target_lead.city,
            service_offering=c_lucknow.service_offering,
            audit_findings=[{"title": "Appointment journey is difficult to locate"}, {"title": "Missing mobile viewport meta tag"}],
            has_website=bool(target_lead.website_url),
        )
        chash = compute_content_hash(target_lead.email, draft["email_subject"], draft["email_body"])
        appr = Approval(
            lead_id=target_lead.id,
            campaign_id=c_lucknow.id,
            recipient_email=target_lead.email,
            subject=draft["email_subject"],
            body=draft["email_body"],
            content_hash=chash,
            evidence_summary=[
                {"category": "conversion", "finding": "No clear appointment link found in primary navigation"},
                {"category": "mobile", "finding": "Missing mobile viewport meta tag"},
            ],
            compliance_checks={"suppression_clear": True, "has_opt_out_notice": True, "no_medical_claims": True, "source_verified": True},
            status="pending",
        )
        db.add(appr)
        db.flush()
        db.add(ApprovalEvent(
            approval_id=appr.id,
            action="requested",
            actor_email="agent-runtime@akainnovations.in",
            content_hash=chash,
            note="Initial outreach draft queued for mandatory human review.",
        ))

    # 9. Communication Hub conversations
    conv_engaged = Conversation(
        lead_id=created_leads[2].id,
        campaign_id=c_lucknow.id,
        subject="A website improvement note for Indiranagar Dental Studio",
        status="open",
        last_reply_category="pricing_question",
        last_reply_confidence=0.90,
        suggested_reply="Thank you for your reply. Website development pricing depends on your clinic's pages and appointment flow. Could we schedule a 15-minute call to share a tailored estimate?",
        requires_human_review=True,
        last_message_at=_utcnow() - timedelta(hours=2),
    )
    db.add(conv_engaged)
    db.flush()
    db.add(Message(
        conversation_id=conv_engaged.id,
        direction="outbound",
        sender=settings.email_from_address,
        recipient=created_leads[2].email,
        subject=conv_engaged.subject,
        body="Hello Team Indiranagar Dental Studio, we noticed a couple of practical improvements on your homepage appointment journey...",
        status="delivered",
        sent_at=_utcnow() - timedelta(days=1),
    ))
    db.add(Message(
        conversation_id=conv_engaged.id,
        direction="inbound",
        sender=created_leads[2].email,
        recipient=settings.email_from_address,
        subject=f"Re: {conv_engaged.subject}",
        body="Thanks for sharing those notes. Could you give us a rough idea of pricing and timeline for a clinic website redesign?",
        status="received",
        classification="pricing_question",
        classification_confidence=0.90,
        sent_at=_utcnow() - timedelta(hours=2),
    ))

    # 10. CRM Opportunity, Activity, Task, Meeting
    opp = Opportunity(
        lead_id=created_leads[4].id,
        title="Capital Ortho Website & Booking Redesign",
        stage="proposal_sent",
        estimated_value_inr=85000.0,
        service_offering="Website Redesign & Appointment Flow",
        owner_name="AKA Platform Owner",
        expected_close_date=(_utcnow() + timedelta(days=18)).strftime("%Y-%m-%d"),
        notes="Clinic requested structured department pages for knee, hip, and spine plus online appointment requests.",
    )
    db.add(opp)
    db.flush()
    db.add(Activity(lead_id=created_leads[4].id, opportunity_id=opp.id, activity_type="proposal", summary="Shared reviewed website audit and redesign scope.", actor_name="AKA Platform Owner"))
    db.add(Task(lead_id=created_leads[2].id, title="Follow up with Dr. Neha Kapoor on pricing call", due_date=(_utcnow() + timedelta(days=1)).strftime("%Y-%m-%d"), status="open", assignee_name="AKA Platform Owner"))
    db.add(Meeting(lead_id=created_leads[4].id, opportunity_id=opp.id, title="Discovery & Scope Review — Capital Ortho", scheduled_at=(_utcnow() + timedelta(days=2)).strftime("%Y-%m-%dT15:00:00+05:30"), timezone="Asia/Kolkata", status="scheduled", meeting_link="https://meet.example/aka-capital-ortho"))

    # 11. Agent Runs & Steps
    arun = AgentRun(
        workflow_name="prospect_intelligence_pipeline",
        lead_id=audit_lead.id,
        campaign_id=c_lucknow.id,
        status="waiting_approval",
        current_node="human_approval_gate",
        model_used="deterministic-v1",
        total_tokens=480,
        estimated_cost_inr=0.0,
        output_summary={"audit_score": 58.6, "opportunity_score": 84.3, "approval_created": True},
        started_at=_utcnow() - timedelta(hours=3, minutes=4),
        completed_at=None,
    )
    db.add(arun)
    db.flush()
    for node_name, ms, toks in [
        ("validate_url_ssrf", 42, 0),
        ("crawl_homepage", 1240, 0),
        ("deterministic_audit_checks", 185, 0),
        ("calculate_opportunity_score", 14, 0),
        ("draft_evidence_outreach", 96, 480),
        ("queue_human_approval", 28, 0),
    ]:
        db.add(AgentStep(
            run_id=arun.id,
            node_name=node_name,
            status="completed",
            execution_time_ms=ms,
            token_usage={"total": toks},
            output_summary={"ok": True},
        ))

    # 12. Provider Usage & System Events & Suppression sample
    db.add(ProviderUsage(provider_name="openstreetmap", operation="search_clinics", campaign_id=c_lucknow.id, units_consumed=25, estimated_cost=0.0, currency="INR"))
    db.add(ProviderUsage(provider_name="crawl_auditor", operation="website_audit", campaign_id=c_lucknow.id, units_consumed=5, estimated_cost=0.0, currency="INR"))
    db.add(SuppressionEntry(email="donotcontact@example.in", domain="example.in", reason="unsubscribe", source="seed_policy_check"))
    db.add(SystemEvent(level="info", component="api", message="AKA Growth Engine initialized with seed healthcare pilot dataset."))
    db.add(SystemEvent(level="info", component="policy", message="OutboundPolicyService active: 100% initial outreach requires human approval."))
    _seed_unified_inbound_and_telemetry(db, admin)

    db.commit()
