import type { ComponentProps } from "react";
import { cn } from "@/lib/cn";

// Specimen table: cells butt, one hairline per edge. Scrolls inside its wrapper, never the page.
// border-separate: collapsed borders do not travel with sticky cells.
// The first column (symbol) sticks while the rest scrolls sideways; the header sticks vertically.
export function Table({ className, children, ...props }: ComponentProps<"table">) {
  return (
    <div className="relative max-h-[72vh] max-w-full overflow-auto rounded-2 border border-hairline" tabIndex={0} role="region" aria-label={props["aria-label"]}>
      <table className={cn("w-full border-separate border-spacing-0 text-left", className)} {...props}>
        {children}
      </table>
    </div>
  );
}

const cell =
  "h-9 border-b border-l border-hairline px-3 py-1 first:sticky first:left-0 first:z-10 first:border-l-0 first:bg-ground [tr:last-child>&]:border-b-0";

export function Th({ className, num, ...props }: ComponentProps<"th"> & { num?: boolean }) {
  return (
    <th
      scope="col"
      className={cn(cell, "label whitespace-nowrap sticky top-0 z-20 bg-raised font-medium text-ink-dim first:z-30 first:bg-raised [tr:last-child>&]:border-b", num && "text-right", className)}
      {...props}
    />
  );
}

export function Td({ className, num, ...props }: ComponentProps<"td"> & { num?: boolean }) {
  return <td className={cn(cell, num ? "num text-right" : "whitespace-nowrap", className)} {...props} />;
}
