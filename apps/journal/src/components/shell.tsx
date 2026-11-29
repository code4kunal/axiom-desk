"use client";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { type ReactNode, useEffect, useState } from "react";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogTitle } from "@/components/ui/dialog";
import { ToggleGroup, ToggleItem } from "@/components/ui/toggle-group";
import { type Meta, MODES, setTheme, useApi, useHref, useMode, useSetQuery, useTheme } from "@/lib/api";
import { cn } from "@/lib/cn";
import { rankSymbols } from "@/lib/search";

const NAV = [
  { n: "00", label: "Ledger", path: "/", match: /^\/$/ },
  { n: "01", label: "Screener", path: "/screener", match: /^\/screener/ },
  { n: "02", label: "Day", path: "/day/latest", match: /^\/day/ },
  { n: "03", label: "Trades", path: "/trades", match: /^\/trades/ },
  { n: "04", label: "Live", path: "/live", match: /^\/live/ },
];
// Detail routes are reached from rows; the rail still names where you are.
const DETAIL = [
  { n: "05", label: "Trade", match: /^\/trade\// },
  { n: "06", label: "Symbol", match: /^\/symbol\// },
];

function ModeSwitch({ modes }: { modes: string[] }) {
  const mode = useMode();
  const set = useSetQuery();
  const pick = (m: string) => set({ mode: m === "3r" ? null : m });
  return (
    <>
      <label className="flex items-center gap-2 md:hidden">
        <span className="label text-ink-dim">Exit mode</span>
        <select className="num h-8 rounded-2 border border-hairline bg-ground px-2" value={mode} onChange={(e) => pick(e.target.value)}>
          {modes.map((m) => <option key={m}>{m}</option>)}
        </select>
      </label>
      <div className="hidden items-center gap-2 md:flex">
        <span className="label text-ink-dim" id="mode-label">Exit mode</span>
        <ToggleGroup type="single" value={mode} onValueChange={(m) => m && pick(m)} aria-labelledby="mode-label">
          {modes.map((m) => <ToggleItem key={m} value={m}>{m}</ToggleItem>)}
        </ToggleGroup>
      </div>
    </>
  );
}

function ThemeToggle() {
  const theme = useTheme();
  const next = theme === "dark" ? "light" : "dark";
  return (
    <Button onClick={() => setTheme(next)} aria-label={`Switch to ${next} theme`} suppressHydrationWarning>
      <span className="label" suppressHydrationWarning>{next}</span>
    </Button>
  );
}

/** Symbol search. `/` opens it; Enter goes to the symbol history even for a symbol with no trades in this mode. */
function Palette({ open, setOpen }: { open: boolean; setOpen: (o: boolean) => void }) {
  const href = useHref();
  const router = useRouter();
  const [q, setQ] = useState("");
  // One small read per shell mount (sorted unique symbols, all modes). An error or 404 leaves the list empty; Enter still opens the typed symbol.
  const symbols = useApi<string[]>("/symbols");
  const term = q.trim().toUpperCase();
  const found = rankSymbols(symbols.data ?? [], term);
  const go = (s: string) => {
    setOpen(false);
    setQ("");
    router.push(href(`/symbol/${encodeURIComponent(s)}`));
  };
  return (
    <Dialog open={open} onOpenChange={setOpen}>
      <DialogContent>
        <DialogTitle className="label border-b border-hairline px-4 py-3 text-ink-dim">Symbol search</DialogTitle>
        <DialogDescription className="sr-only">Type an NSE symbol and press Enter to open its history.</DialogDescription>
        <form onSubmit={(e) => { e.preventDefault(); const s = found[0] ?? term; if (s) go(s); }}>
          <input
            autoFocus
            value={q}
            onChange={(e) => setQ(e.target.value)}
            placeholder="NSE symbol, e.g. THELEELA"
            aria-label="Symbol"
            className="num h-12 w-full border-b border-hairline bg-ground px-4 text-[15px] uppercase placeholder:normal-case placeholder:text-ink-dim"
          />
        </form>
        <ul>
          {found.map((s) => (
            <li key={s} className="border-b border-hairline last:border-b-0">
              <button type="button" onClick={() => go(s)} className="num flex h-10 w-full items-center px-4 text-left hover:bg-raised">{s}</button>
            </li>
          ))}
          {!found.length && (
            <li className="px-4 py-3 text-ink-dim">
              {symbols.loading ? "Reading symbols…" : term ? `No symbol on file matches ${term}. Enter opens its history anyway.` : symbols.error ? "Symbol list unavailable. Type a symbol and press Enter." : "No symbols on file: run backtest.py."}
            </li>
          )}
        </ul>
      </DialogContent>
    </Dialog>
  );
}

const stamp = (t: number | null) =>
  t === null ? "MISSING" : new Date(t * 1000).toLocaleString("en-IN", { day: "2-digit", month: "short", hour: "2-digit", minute: "2-digit", hour12: false });

/** The backtest visibly at work: which result files the API is reading and when each was last written. */
function FileStrip({ meta, error }: { meta?: Meta; error?: string }) {
  const files: [string, string, number | null][] = meta
    ? [
        ["signals", "backtest.py", meta.files.hits],
        ["trades", "backtest.py", meta.files.trades],
        ["15m", "intraday test", meta.files.intraday],
      ]
    : [];
  return (
    <div className="flex min-h-8 flex-wrap items-center gap-x-4 gap-y-1 border-b border-hairline bg-raised px-4 py-1 lg:px-6" aria-live="polite">
      <span className="label text-ink-dim">Backtest files</span>
      {error && <span className="num whitespace-normal text-c-down">journal API unreachable on 127.0.0.1:8765 — start uvicorn journal_api:app --port 8765</span>}
      {!meta && !error && <span className="num text-ink-dim">reading…</span>}
      {files.map(([name, by, t]) => (
        <span key={name} className="num" title={`Written by ${by}`}>
          <span className="text-ink-dim">{name} </span>
          <span className={t === null ? "text-c-down" : "text-ink"}>{stamp(t)}</span>
        </span>
      ))}
      {meta && meta.files.hits === null && <span className="num whitespace-normal text-ink-dim">signals file not written yet: backtest.py still running or not run</span>}
    </div>
  );
}

export function Shell({ children }: { children: ReactNode }) {
  const pathname = usePathname();
  const href = useHref();
  const [open, setOpen] = useState(false);
  // shortcut: one meta read per route change, not a poll; reload to refresh mid-run.
  const meta = useApi<Meta>(`/meta?at=${encodeURIComponent(pathname)}`);
  const modes = meta.data?.modes.length ? MODES.filter((m) => meta.data?.modes.includes(m)).concat(meta.data.modes.filter((m) => !MODES.includes(m))) : MODES;

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const t = e.target as HTMLElement | null;
      if (e.key !== "/" || e.metaKey || e.ctrlKey || (t && /^(INPUT|TEXTAREA|SELECT)$/.test(t.tagName))) return;
      e.preventDefault();
      setOpen(true);
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);

  const here = DETAIL.find((d) => d.match.test(pathname));
  const item = "flex flex-col items-center justify-center gap-1 text-ink-dim hover:text-ink aria-[current=page]:bg-brass-mark aria-[current=page]:text-on-brass";

  return (
    <div className="lg:pl-16">
      <a href="#main" className="sr-only focus:not-sr-only focus:fixed focus:left-2 focus:top-2 focus:z-50 focus:rounded-2 focus:border focus:border-hairline focus:bg-raised focus:px-3 focus:py-2">Skip to content</a>

      {/* Rail: 64px, numbered, at 1024 and up. */}
      <nav aria-label="Sections" className="fixed inset-y-0 left-0 z-30 hidden w-16 flex-col border-r border-hairline bg-ground lg:flex">
        <Link href={href("/")} className="flex h-14 items-center justify-center border-b border-hairline font-display text-[22px] font-extrabold leading-none" aria-label="Swing journal, ledger">SJ</Link>
        {NAV.map((x) => (
          <Link key={x.n} href={href(x.path)} aria-current={x.match.test(pathname) ? "page" : undefined} className={cn(item, "h-16 border-b border-hairline")}>
            <span className="num font-medium">{x.n}</span>
            <span className="text-[12px] leading-none">{x.label}</span>
          </Link>
        ))}
        {here && (
          <span aria-current="page" className={cn(item, "h-16 border-b border-hairline")}>
            <span className="num font-medium">{here.n}</span>
            <span className="text-[12px] leading-none">{here.label}</span>
          </span>
        )}
      </nav>

      <header className="sticky top-0 z-20 border-b border-hairline bg-ground">
        <div className="flex min-h-14 flex-wrap items-center gap-x-4 gap-y-2 px-4 py-2 lg:px-6">
          <Link href={href("/")} className="mr-auto font-display text-[20px] font-bold leading-none tracking-[-0.01em]">
            Swing journal <span className="label ml-1 align-middle text-ink-dim">backtest · simulated</span>
          </Link>
          <ModeSwitch modes={modes} />
          <Button onClick={() => setOpen(true)} aria-keyshortcuts="/">
            Symbol <kbd className="num rounded-1 border border-hairline px-1 text-ink-dim">/</kbd>
          </Button>
          <ThemeToggle />
        </div>
        {/* Top bar nav below 1024. */}
        <nav aria-label="Sections" className="flex border-t border-hairline lg:hidden">
          {NAV.map((x) => (
            <Link key={x.n} href={href(x.path)} aria-current={x.match.test(pathname) ? "page" : undefined} className={cn(item, "h-12 flex-1 flex-row gap-2 border-l border-hairline first:border-l-0")}>
              <span className="num font-medium">{x.n}</span>
              <span className="text-caption">{x.label}</span>
            </Link>
          ))}
        </nav>
      </header>
      <FileStrip meta={meta.data} error={meta.error} />
      <main id="main" className="frame pb-24 pt-8">{children}</main>
      <Palette open={open} setOpen={setOpen} />
    </div>
  );
}

/** Page head: number, title, one plain line of what the page is. */
export function PageHead({ title, children }: { title: string; children?: ReactNode }) {
  return (
    <header className="mb-8">
      <h1 className="font-display text-[clamp(32px,23.71px+2.21vw,52px)] font-extrabold leading-[1.03] tracking-[-0.02em]">{title}</h1>
      {children && <p className="mt-3 max-w-[70ch] text-[17px] text-ink-dim">{children}</p>}
    </header>
  );
}
