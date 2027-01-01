// Safe manual WhatsApp click-to-chat URL builder (never used for automated bulk spam).
export function normalizeWhatsAppDigits(phone: string | null | undefined): string | null {
  if (!phone) return null;
  const digits = phone.replace(/\D/g, "");
  if (digits.length === 10) return `91${digits}`;
  if (digits.length >= 11 && digits.length <= 15) return digits;
  return null;
}

export function buildWhatsAppUrl(
  phone: string | null | undefined,
  message: string
): string | null {
  const digits = normalizeWhatsAppDigits(phone);
  if (!digits) return null;
  return `https://wa.me/${digits}?text=${encodeURIComponent(message)}`;
}

export function buildDefaultWhatsAppIntro(opts: {
  businessName: string;
  city?: string;
  auditScore?: number | null;
  lcpMs?: number | null;
  recommendedService?: string;
}): string {
  const cityPart = opts.city ? ` in ${opts.city}` : "";
  const speedPart =
    opts.lcpMs != null && opts.lcpMs > 3000
      ? ` (we noticed mobile load time is around ${(opts.lcpMs / 1000).toFixed(1)}s)`
      : opts.auditScore != null && opts.auditScore <= 30
      ? ` (the domain currently shows a placeholder page)`
      : "";
  const servicePart = opts.recommendedService || "a faster, modern website & enquiry setup";
  return (
    `Hello Team ${opts.businessName},\n\n` +
    `We came across your business${cityPart} and did a quick review of your online presence${speedPart}. ` +
    `At AKA Innovations, we help businesses with ${servicePart.toLowerCase()}.\n\n` +
    `Would you like me to share a short 1-page breakdown of what we noticed? No obligation at all.`
  );
}
