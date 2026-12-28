import type { Metadata } from "next";
import "@xyflow/react/dist/style.css";
import "@fontsource-variable/bricolage-grotesque";
import "@fontsource-variable/onest";
import "@fontsource-variable/jetbrains-mono";
import "./globals.css";
import { Shell } from "@/components/shell";

export const metadata: Metadata = { title: "Prep Forge", description: "Your interview preparation plan" };

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return <html lang="en"><body><Shell>{children}</Shell></body></html>;
}
