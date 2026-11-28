"use client";
import { motion, useReducedMotion } from "motion/react";
import type { ReactNode } from "react";

/** DESIGN §5 reveal: 16px rise + opacity, 480ms, stagger 60ms capped at five. Reduced motion: opacity only. */
export function Reveal({ i = 0, children, className }: { i?: number; children: ReactNode; className?: string }) {
  const reduce = useReducedMotion();
  return (
    <motion.div
      className={className}
      initial={{ opacity: 0, y: reduce ? 0 : 16 }}
      animate={{ opacity: 1, y: 0 }}
      transition={{ duration: 0.48, ease: [0.2, 0.7, 0.2, 1], delay: Math.min(i, 4) * 0.06 }}
    >
      {children}
    </motion.div>
  );
}
