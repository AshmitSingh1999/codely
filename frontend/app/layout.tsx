import type { Metadata } from "next";
import "@xyflow/react/dist/style.css";
import "@fontsource-variable/bricolage-grotesque";
import "@fontsource-variable/onest";
import "@fontsource-variable/jetbrains-mono";
import "./globals.css";
import { Shell } from "@/components/shell";

export const metadata: Metadata = {
  title: "Codely",
  description: "Practise coding interviews: write, see every step, get help while you type",
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en">
      <body>
        <Shell>{children}</Shell>
      </body>
    </html>
  );
}
