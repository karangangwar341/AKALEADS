from __future__ import annotations

REPLY_EVAL_DATASET: list[tuple[str, str]] = [
    ("Please unsubscribe me from these emails.", "unsubscribe"),
    ("Kindly remove me from your mailing list.", "unsubscribe"),
    ("Stop emailing our clinic.", "unsubscribe"),
    ("Do not contact us again.", "unsubscribe"),
    ("Opt out please.", "unsubscribe"),
    ("Take me off your list immediately.", "unsubscribe"),
    ("This is spam and unsolicited.", "complaint"),
    ("If you keep messaging I will report you.", "complaint"),
    ("Please stop messaging, this feels like harassment.", "complaint"),
    ("How much does a clinic website redesign cost?", "pricing_question"),
    ("Can you share pricing or a rough quote?", "pricing_question"),
    ("Yes, I'm interested — let's talk next week.", "interested"),
    ("Sounds good, happy to discuss on a quick call.", "interested"),
    ("Can you share portfolio samples and more details?", "information_request"),
    ("Please speak to our clinic manager about this.", "referral"),
    ("No thanks, we already have an agency.", "not_interested"),
    ("Auto-reply: I am currently out of office until Monday.", "out_of_office"),
    ("Thanks, noted.", "unknown"),
]

AUDIT_EVAL_DATASET: list[dict] = [
    {
        "name": "missing_ssl_and_viewport",
        "url": "http://basicclinic.example/",
        "html": "<html><head><title>Hi</title></head><body><p>Welcome</p><img src='a.jpg'></body></html>",
        "ssl": False,
        "http_status": 200,
        "expected_categories": {"technical", "mobile", "seo", "conversion", "accessibility"},
    },
    {
        "name": "modern_clinic_site",
        "url": "https://goodclinic.example/",
        "html": (
            "<html><head><title>Dr. Sharma Dermatology Clinic Lucknow</title>"
            "<meta name='description' content='Evidence-based skin and hair care in Lucknow.'>"
            "<meta name='viewport' content='width=device-width, initial-scale=1'>"
            "<link rel='canonical' href='https://goodclinic.example/'></head>"
            "<body><h1>Dr. Sharma Dermatology Clinic</h1>"
            "<p>MBBS, MD Dermatology with 12 years experience.</p>"
            "<nav><a href='/services'>Treatments</a><a href='/book'>Book Appointment</a>"
            "<a href='/contact'>Contact Us</a></nav>"
            "<img src='clinic.jpg' alt='Clinic reception'></body></html>"
        ),
        "ssl": True,
        "http_status": 200,
        "expected_min_score": 90.0,
    },
]
