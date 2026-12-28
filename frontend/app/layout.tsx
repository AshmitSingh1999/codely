import type { Metadata } from "next";
import "@xyflow/react/dist/style.css";
import "./globals.css";
import { Shell } from "@/components/shell";

export const metadata: Metadata = { title: "Prep Forge", description: "Your 30-day interview plan" };

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return <html lang="en"><body><Shell>{children}</Shell></body></html>;
}
