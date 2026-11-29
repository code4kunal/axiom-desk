import type { ReactNode } from "react";
import { cn } from "@/lib/cn";

/** Loading: hairline rows in the shape of the table that will replace them. No spinner, no shimmer. */
export function Skeleton({ rows = 6, className }: { rows?: number; className?: string }) {
  return (
    <div className={cn("rounded-2 border border-hairline", className)} role="status" aria-label="Loading">
      {Array.from({ length: rows }, (_, i) => (
        <div key={i} className="flex h-9 items-center gap-3 border-b border-hairline px-3 last:border-b-0">
          <span className="h-2 w-20 bg-raised" />
          <span className="h-2 flex-1 bg-raised" />
          <span className="h-2 w-12 bg-raised" />
        </div>
      ))}
    </div>
  );
}

/** Empty: says what is missing and the command that produces it. */
export function Empty({ title, children }: { title: string; children?: ReactNode }) {
  return (
    <div className="rounded-2 border border-dashed border-hairline px-4 py-6">
      <p className="label text-ink-dim">Empty</p>
      <p className="mt-2 font-medium text-ink">{title}</p>
      {children && <p className="mt-1 max-w-[65ch] text-ink-dim">{children}</p>}
    </div>
  );
}

export function ErrorState({ error }: { error: string }) {
  return (
    <div className="rounded-2 border border-c-down-mark px-4 py-4" role="alert">
      <p className="label text-c-down">Error</p>
      <p className="num mt-2 whitespace-normal break-words text-ink">{error}</p>
    </div>
  );
}

export const Cmd = ({ children }: { children: ReactNode }) => (
  <code className="num whitespace-normal rounded-1 border border-hairline bg-raised px-1 text-ink">{children}</code>
);

/** Numbered section head: `01 Screener hits`. */
export function Section({ n, title, note, children, id }: { n: string; title: string; note?: ReactNode; children: ReactNode; id?: string }) {
  return (
    <section id={id} className="mt-12">
      <header className="mb-4 flex flex-wrap items-baseline gap-x-4 gap-y-1 border-t border-ink pt-2">
        <span className="num font-medium text-ink-dim">{n}</span>
        <h2 className="font-display text-[22px] font-bold leading-none tracking-[-0.01em]">{title}</h2>
        {note && <span className="text-caption text-ink-dim">{note}</span>}
      </header>
      {children}
    </section>
  );
}
