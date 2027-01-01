import type { Metadata } from "next";
import { Outfit } from "next/font/google";
import "./globals.css";

const outfit = Outfit({
  subsets: ["latin"],
  weight: ["300", "400", "500", "600", "700"],
  variable: "--font-outfit",
});

export const metadata: Metadata = {
  title: "AKA Growth Engine",
  description: "AI-powered business development and healthcare prospect intelligence platform for AKA Innovations",
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en" className={`${outfit.variable} h-full antialiased`} suppressHydrationWarning>
      <body className="font-sans min-h-screen bg-surface text-foreground overflow-x-hidden grain">
        {children}
      </body>
    </html>
  );
}
