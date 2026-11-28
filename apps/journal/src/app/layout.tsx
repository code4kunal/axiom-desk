import type { Metadata } from "next";
import { Anek_Latin, Eczar, Martian_Mono } from "next/font/google";
import { type ReactNode, Suspense } from "react";
import { Shell } from "@/components/shell";
import { themeScript } from "@/lib/theme";
import "./globals.css";

const display = Eczar({ weight: ["700", "800"], subsets: ["latin"], display: "swap", variable: "--ff-display" });
const body = Anek_Latin({ weight: ["400", "500", "600"], subsets: ["latin"], display: "swap", variable: "--ff-body" });
const mono = Martian_Mono({ weight: ["400", "500"], subsets: ["latin"], display: "swap", variable: "--ff-mono" });

export const metadata: Metadata = {
  title: { default: "Swing journal · backtest", template: "%s · Swing journal" },
  description: "Local troubleshooting journal for the NSE swing-momentum backtest: daily screener hits, simulated trades, entry and exit reasons.",
  robots: { index: false },
};

export default function RootLayout({ children }: { children: ReactNode }) {
  return (
    // data-theme is set by the head script before hydration, so React must not flag it.
    <html lang="en-IN" suppressHydrationWarning className={`${display.variable} ${body.variable} ${mono.variable}`}>
      <head>
        <script dangerouslySetInnerHTML={{ __html: themeScript }} />
      </head>
      <body>
        {/* Suspense: the shell and every page read ?mode= through useSearchParams. */}
        <Suspense>
          <Shell>{children}</Shell>
        </Suspense>
      </body>
    </html>
  );
}
