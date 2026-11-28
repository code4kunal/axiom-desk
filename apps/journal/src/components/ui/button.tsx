import { cva, type VariantProps } from "class-variance-authority";
import { Slot } from "radix-ui";
import type { ComponentProps } from "react";
import { cn } from "@/lib/cn";

// Colour-only hover: no lift, no shadow, no scale (DESIGN §3).
const button = cva(
  "inline-flex items-center justify-center gap-2 whitespace-nowrap rounded-2 border font-body font-medium text-small disabled:cursor-not-allowed disabled:text-ink-faint aria-disabled:pointer-events-none aria-disabled:text-ink-faint",
  {
    variants: {
      variant: {
        primary: "border-brass-mark bg-brass-mark text-on-brass hover:bg-ink-dim hover:border-ink-dim",
        ghost: "border-hairline bg-ground text-ink hover:border-ink-dim",
        bare: "border-transparent text-ink-dim hover:text-ink",
      },
      size: { md: "h-8 px-3", icon: "h-8 w-8 px-0" },
    },
    defaultVariants: { variant: "ghost", size: "md" },
  },
);

type Props = ComponentProps<"button"> & VariantProps<typeof button> & { asChild?: boolean };

export function Button({ className, variant, size, asChild, ...props }: Props) {
  const Comp = asChild ? Slot.Root : "button";
  return <Comp className={cn(button({ variant, size }), className)} {...props} />;
}
