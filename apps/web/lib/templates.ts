export interface EmailTemplatePreset {
  id: string;
  industry: string;
  label: string;
  subject: string;
  body: string;
}

export const EMAIL_TEMPLATE_PRESETS: EmailTemplatePreset[] = [
  {
    id: "general_audit",
    industry: "General",
    label: "Evidence-Led Website Audit Intro",
    subject: "A quick website note for {{business_name}}",
    body:
      "Hello Team {{business_name}},\n\n" +
      "We reviewed {{business_name}}'s public website in {{city}}{{score_note}}{{lcp_note}} and spotted a few practical improvements that could help more visitors understand your offerings and enquire easily.\n\n" +
      "At AKA Innovations, we specialize in {{recommended_service}} tailored for growing teams.\n\n" +
      "Happy to send over a concise 1-page summary if helpful — just reply to this email.\n\n" +
      "Best regards,\nAKA Innovations\nIf you prefer not to receive future emails from us, simply reply 'unsubscribe'.",
  },
  {
    id: "school_erp",
    industry: "Education",
    label: "Schools — Website & Admission Portal",
    subject: "Online admissions & website idea for {{business_name}}",
    body:
      "Hello Principal & Team {{business_name}},\n\n" +
      "Parents in {{city}} increasingly compare schools online before scheduling a campus visit. We checked {{business_name}}'s web presence and wanted to share a practical idea around modern mobile design, admission enquiry capture, and optional fee/attendance portals.\n\n" +
      "Would you like a short summary of what could be improved first?\n\n" +
      "Best regards,\nAKA Innovations\nIf you prefer not to receive future emails from us, simply reply 'unsubscribe'.",
  },
  {
    id: "pharmacy_catalog",
    industry: "Pharmacy",
    label: "Medical Stores — Medicine Catalog & Pharmacist Info",
    subject: "Digital medicine catalog website for {{business_name}}",
    body:
      "Hello Team {{business_name}},\n\n" +
      "We are helping independent medical stores in {{city}} launch clean, easy-to-update websites displaying available medicines, transparent pricing details, store timings, and pharmacist credentials.\n\n" +
      "If you'd like to see a simple sample layout built for medical stores, reply and I'll send it over.\n\n" +
      "Best regards,\nAKA Innovations\nIf you prefer not to receive future emails from us, simply reply 'unsubscribe'.",
  },
  {
    id: "clinic_speed",
    industry: "Healthcare",
    label: "Clinics — Speed & Appointment Flow",
    subject: "Mobile speed & booking note for {{business_name}}",
    body:
      "Hello Team {{business_name}},\n\n" +
      "During a quick review of {{business_name}}'s public website in {{city}}{{lcp_note}}, we noticed a few straightforward opportunities to improve mobile usability and make appointment enquiries smoother.\n\n" +
      "If helpful, I can share a concise one-page summary of the exact observations.\n\n" +
      "Best regards,\nAKA Innovations\nIf you prefer not to receive future emails from us, simply reply 'unsubscribe'.",
  },
  {
    id: "followup_day4",
    industry: "Follow-up",
    label: "Day 4 — Short Polite Follow-Up",
    subject: "Re: A quick website note for {{business_name}}",
    body:
      "Hello Team {{business_name}},\n\n" +
      "Just circling back briefly in case my previous note got buried. Happy to share the 1-page breakdown for {{business_name}} whenever convenient — and if this isn't a priority right now, no worries at all.\n\n" +
      "Best regards,\nAKA Innovations\nIf you prefer not to receive future emails from us, simply reply 'unsubscribe'.",
  },
];

export function applyTemplate(
  preset: EmailTemplatePreset,
  vars: {
    business_name?: string;
    city?: string;
    audit_score?: number | null;
    lcp_ms?: number | null;
    recommended_service?: string;
  }
): { subject: string; body: string } {
  const lcpNote =
    vars.lcp_ms != null && vars.lcp_ms > 2500
      ? `, mobile LCP ${(vars.lcp_ms / 1000).toFixed(1)}s`
      : "";
  const scoreNote =
    vars.audit_score != null ? ` (current score: ${vars.audit_score}/100)` : "";
  const map: Record<string, string> = {
    business_name: vars.business_name || "your team",
    city: vars.city || "your city",
    audit_score: vars.audit_score != null ? String(vars.audit_score) : "Not audited yet",
    score_note: scoreNote,
    lcp_note: lcpNote,
    recommended_service: (vars.recommended_service || "website & software development").toLowerCase(),
  };
  const render = (s: string) =>
    s.replace(/\{\{(\w+)\}\}/g, (_, key) => (key in map ? map[key] : ""));
  return { subject: render(preset.subject), body: render(preset.body) };
}
