import type { Metadata, Viewport } from "next";
import { Outfit } from "next/font/google";
import { QueryProvider } from "@/components/providers/query-provider";
import "./globals.css";

const outfit = Outfit({
  subsets: ["latin"],
  weight: ["300", "400", "500", "600", "700"],
  variable: "--font-outfit",
});

export const viewport: Viewport = {
  themeColor: "#040533",
};

export const metadata: Metadata = {
  title: {
    default: "AKA Growth Engine",
    template: "%s | AKA Growth Engine",
  },
  description: "AI-powered business development and healthcare prospect intelligence platform for AKA Innovations",
  applicationName: "AKA Growth Engine",
  icons: {
    icon: [
      { url: "/favicon.ico", sizes: "any" },
      { url: "/icon.svg", type: "image/svg+xml" },
      { url: "/icon-192.png", sizes: "192x192", type: "image/png" },
      { url: "/icon-512.png", sizes: "512x512", type: "image/png" },
    ],
    shortcut: ["/favicon.ico"],
    apple: [{ url: "/apple-icon.png", sizes: "180x180", type: "image/png" }],
  },
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en" className={`${outfit.variable} h-full antialiased`} suppressHydrationWarning>
      <body className="font-sans min-h-screen bg-surface text-foreground overflow-x-hidden grain">
        <QueryProvider>{children}</QueryProvider>
      </body>
    </html>
  );
}
