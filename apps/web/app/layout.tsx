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
  themeColor: "#0f172a",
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
      <head>
        <script
          dangerouslySetInnerHTML={{
            __html:
              "try{if(localStorage.getItem('aka_ge_theme')==='dark'){document.documentElement.classList.add('dark-theme');}}catch(e){}",
          }}
        />
      </head>
      <body className="font-sans min-h-screen bg-surface text-foreground overflow-x-clip">
        <QueryProvider>{children}</QueryProvider>
      </body>
    </html>
  );
}
