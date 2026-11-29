import type { ReactNode } from "react";
import { Reveal } from "@/components/reveal";

// A template remounts on navigation, so every route enters with the same reveal.
export default function Template({ children }: { children: ReactNode }) {
  return <Reveal>{children}</Reveal>;
}
