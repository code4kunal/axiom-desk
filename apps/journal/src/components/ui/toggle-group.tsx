"use client";
import { ToggleGroup as T } from "radix-ui";
import type { ComponentProps } from "react";
import { cn } from "@/lib/cn";

// Segmented control as butting hairline cells; the pressed cell is ink, so state never rests on hue.
export function ToggleGroup({ className, ...props }: ComponentProps<typeof T.Root>) {
  return <T.Root className={cn("inline-flex rounded-2 border border-hairline", className)} {...props} />;
}

export function ToggleItem({ className, ...props }: ComponentProps<typeof T.Item>) {
  return (
    <T.Item
      className={cn(
        "label h-8 border-l border-hairline px-3 text-ink-dim first:border-l-0 hover:text-ink data-[state=on]:bg-brass-mark data-[state=on]:text-on-brass",
        className,
      )}
      {...props}
    />
  );
}
