"use client";

import Image from "next/image";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { useEffect } from "react";

import { useAuth } from "@/lib/auth";

const NAV = [
  { href: "/studio", label: "Студия" },
  { href: "/growth", label: "Идеи и тренды" },
  { href: "/settings", label: "Настройки" },
];

export function Logo() {
  return (
    <Link href="/" className="inline-flex items-center gap-2.5 font-display text-xl font-semibold tracking-tight">
      <Image src="/brand/logo.png" alt="" width={30} height={30} className="rounded-lg" />
      Hukko
    </Link>
  );
}

/** Cabinet frame: sends signed-out visitors to /login, shows the nav and the monthly quota. */
export function Shell({ children }: { children: React.ReactNode }) {
  const { user, loading, signOut } = useAuth();
  const router = useRouter();
  const path = usePathname();

  useEffect(() => {
    if (!loading && !user) router.replace(`/login?next=${encodeURIComponent(path)}`);
  }, [loading, user, router, path]);

  if (loading || !user) {
    return <div className="grid min-h-screen place-items-center text-muted">Загрузка…</div>;
  }

  return (
    <div className="mx-auto max-w-5xl px-5">
      <header className="flex flex-wrap items-center justify-between gap-4 py-5">
        <Logo />
        <div className="flex items-center gap-3">
          <span className="rounded-full border border-line bg-white/5 px-3.5 py-2 text-xs text-muted">
            {user.plan_name}: <b className="text-ink">{user.left}</b> из {user.limit} видео
          </span>
          <button
            className="text-sm text-muted hover:text-ink"
            onClick={() => {
              signOut();
              router.replace("/login");
            }}
          >
            Выйти
          </button>
        </div>
      </header>
      <nav className="sticky top-3 z-20 mb-8 flex gap-1 overflow-x-auto rounded-full border border-line bg-white/5 p-1.5 backdrop-blur-md">
        {NAV.map((item) => {
          const active = path.startsWith(item.href) || (item.href === "/studio" && path.startsWith("/videos"));
          return (
            <Link
              key={item.href}
              href={item.href}
              className={`whitespace-nowrap rounded-full px-4 py-2 text-sm transition ${
                active ? "bg-accent font-semibold text-accent-ink" : "text-muted hover:text-ink"
              }`}
            >
              {item.label}
            </Link>
          );
        })}
      </nav>
      <main className="pb-20">{children}</main>
    </div>
  );
}

export function ErrorNote({ message }: { message: string | null }) {
  if (!message) return null;
  return <p role="alert" className="rounded-2xl border border-bad/30 bg-bad/10 px-4 py-3 text-sm text-bad">{message}</p>;
}
