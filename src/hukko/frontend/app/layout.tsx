import type { Metadata } from "next";
import { Inter, Inter_Tight } from "next/font/google";

import { AuthProvider } from "@/lib/auth";

import "./globals.css";

const inter = Inter({ subsets: ["latin", "cyrillic"], variable: "--font-inter" });
const interTight = Inter_Tight({ subsets: ["latin", "cyrillic"], variable: "--font-inter-tight" });

export const metadata: Metadata = {
  title: "Hukko — монтаж Reels, Shorts и TikTok за минуты",
  description: "Загрузите говорящее видео — Hukko сам вырежет паузы, добавит субтитры, музыку и опубликует ролик.",
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="ru" className={`${inter.variable} ${interTight.variable}`}>
      <body className="font-sans">
        <AuthProvider>{children}</AuthProvider>
      </body>
    </html>
  );
}
