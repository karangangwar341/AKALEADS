import type { Metadata } from "next";

export const metadata: Metadata = {
  title: "Website Audit Report | AKA Innovations",
  robots: {
    index: false,
    follow: false,
    nocache: true,
  },
  referrer: "no-referrer",
};

export default function SharedAuditLayout({ children }: { children: React.ReactNode }) {
  return children;
}
