import Link from "next/link";

import { Logo } from "@/components/Shell";

const STEPS = [
  { title: "Загрузите дубли", text: "Одно видео или несколько дублей с телефона, хоть 500 МБ." },
  { title: "Выберите стиль", text: "Hukko режет паузы, ставит субтитры, наезды, музыку и хук." },
  { title: "Опубликуйте", text: "Готовый ролик 9:16 уходит в Instagram, TikTok и YouTube Shorts." },
];

export default function Landing() {
  return (
    <div className="mx-auto max-w-5xl px-5">
      <header className="flex items-center justify-between py-5">
        <Logo />
        <Link href="/login" className="btn">Войти</Link>
      </header>
      <section className="py-20 text-center">
        <h1 className="mx-auto max-w-3xl text-5xl font-semibold leading-[1.05] sm:text-6xl">
          Говорящее видео → готовый Reels за&nbsp;минуты
        </h1>
        <p className="mx-auto mt-6 max-w-xl text-lg text-muted">
          ИИ-режиссёр монтирует ролик за вас и сам публикует его в Instagram, TikTok и YouTube.
        </p>
        <div className="mt-10 flex justify-center gap-3">
          <Link href="/login?tab=signup" className="btn btn-primary min-h-12 px-7 text-base">Попробовать бесплатно</Link>
          <Link href="/login" className="btn min-h-12 px-7 text-base">У меня есть аккаунт</Link>
        </div>
        <p className="mt-4 text-sm text-muted">3 видео в месяц бесплатно. Только для взрослых, 18+.</p>
      </section>
      <section className="grid gap-4 pb-24 sm:grid-cols-3">
        {STEPS.map((s, i) => (
          <div key={s.title} className="card">
            <span className="text-sm text-accent">0{i + 1}</span>
            <h3 className="mt-2 text-xl font-semibold">{s.title}</h3>
            <p className="mt-2 text-sm text-muted">{s.text}</p>
          </div>
        ))}
      </section>
    </div>
  );
}
