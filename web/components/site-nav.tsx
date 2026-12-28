"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { useEffect, useRef, useState } from "react";

import { BallMark } from "@/components/ball-mark";
import { GAME_NAME } from "@/lib/site";

/** The predictions and the docs about them, behind the game. */
const MODEL = [
  { href: "/games", label: "Today's games", also: "/game/" },
  { href: "/how-it-works", label: "How it works" },
  { href: "/performance", label: "Model performance" },
  { href: "/odds", label: "Season odds", also: "/teams" },
  { href: "/docs", label: "Docs" },
];
const GITHUB_URL = "https://github.com/ivanxie0615/NBA";
const LINK = "ink-link block py-2.5 font-mono text-xs tracking-[0.08em] uppercase transition-colors hover:text-foreground md:py-1.5";

export function SiteNav() {
  const pathname = usePathname();
  // A new page starts with its menus closed.
  return <NavBar key={pathname} pathname={pathname} />;
}

/** Rendered while the pathname streams in on dynamic routes (no active link yet). */
export function SiteNavFallback() {
  return <NavBar pathname={null} />;
}

function NavBar({ pathname }: { pathname: string | null }) {
  const [open, setOpen] = useState(false);
  const [model, setModel] = useState(false);
  const group = useRef<HTMLLIElement>(null);
  const button = useRef<HTMLButtonElement>(null);
  const isActive = (l: { href: string; also?: string }) =>
    pathname !== null && (pathname === l.href || pathname.startsWith(`${l.href}/`) || (!!l.also && pathname.startsWith(l.also)));
  const inModel = MODEL.some(isActive);

  // The desktop panel closes on Escape and when the pointer or keyboard goes elsewhere.
  useEffect(() => {
    if (!model) return;
    const away = (e: Event) => {
      if (!group.current?.contains(e.target as Node)) setModel(false);
    };
    const onKey = (e: KeyboardEvent) => {
      if (e.key !== "Escape") return;
      setModel(false);
      button.current?.focus();
    };
    document.addEventListener("pointerdown", away);
    document.addEventListener("focusin", away);
    document.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("pointerdown", away);
      document.removeEventListener("focusin", away);
      document.removeEventListener("keydown", onKey);
    };
  }, [model]);

  return (
    // Pages scroll under the nav, so it gets a dark glass backing.
    <header className="fixed inset-x-0 top-0 z-40 bg-background/75 backdrop-blur-md">
      <nav aria-label="Main" className="mx-auto flex h-14 max-w-[1600px] items-center justify-between px-4 sm:px-6">
        <Link href="/" aria-label={`${GAME_NAME}, home`} className="group flex items-center">
          {/* The site's mark; it spins up like a ball on hover. */}
          <BallMark className="size-6 text-foreground transition-transform duration-500 ease-out group-hover:-translate-y-0.5 group-hover:rotate-[200deg]" />
        </Link>
        <button
          type="button"
          className="-mr-3 rounded-md px-3 py-3 font-mono text-xs tracking-[0.08em] text-muted-foreground uppercase hover:text-foreground md:hidden"
          aria-expanded={open}
          aria-controls="site-menu"
          onClick={() => setOpen((v) => !v)}
        >
          {open ? "Close" : "Menu"}
        </button>
        <ul
          id="site-menu"
          className={`${open ? "flex" : "hidden"} absolute inset-x-0 top-14 flex-col gap-1 border-b border-border bg-background p-4 md:static md:flex md:flex-row md:items-center md:gap-6 md:border-0 md:bg-transparent md:p-0`}
        >
          <li>
            <Link
              href="/"
              onClick={() => setOpen(false)}
              aria-current={pathname === "/" ? "page" : undefined}
              className={`${LINK} font-bold ${pathname === "/" ? "text-foreground" : "text-muted-foreground"}`}
            >
              {GAME_NAME}
            </Link>
          </li>
          <li ref={group} className="md:relative">
            {/* Phones list the group under its name; wider screens open it as a panel. */}
            <p id="model-label" className="mt-3 border-t border-border pt-4 pb-1 text-sm font-semibold md:hidden">
              The model
            </p>
            <button
              ref={button}
              type="button"
              aria-expanded={model}
              aria-controls="model-menu"
              onClick={() => setModel((v) => !v)}
              className={`hidden cursor-pointer items-center gap-1.5 md:flex ${LINK} ${inModel ? "text-foreground" : "text-muted-foreground"}`}
            >
              The model
              <svg viewBox="0 0 10 6" aria-hidden className={`w-2.5 fill-none stroke-current stroke-[1.5] ${model ? "rotate-180" : ""}`}>
                <path d="M1 1l4 4 4-4" />
              </svg>
            </button>
            <ul
              id="model-menu"
              aria-label="The model"
              className={`${model ? "md:block" : "md:hidden"} md:absolute md:top-full md:right-0 md:mt-2 md:w-56 md:rounded-md md:border md:border-border md:bg-background md:px-4 md:py-2`}
            >
              {MODEL.map((l) => (
                <li key={l.href}>
                  <Link
                    href={l.href}
                    onClick={() => {
                      setOpen(false);
                      setModel(false);
                    }}
                    aria-current={isActive(l) ? "page" : undefined}
                    className={`${LINK} md:py-2 ${isActive(l) ? "text-foreground" : "text-muted-foreground"}`}
                  >
                    {l.label}
                  </Link>
                </li>
              ))}
            </ul>
          </li>
          <li>
            <a href={GITHUB_URL} target="_blank" rel="noreferrer" className={`${LINK} text-muted-foreground`}>
              GitHub
            </a>
          </li>
        </ul>
      </nav>
    </header>
  );
}
