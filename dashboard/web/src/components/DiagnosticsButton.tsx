import { useState } from "react";
import { api, type HostInfo, type Phone } from "../api";
import { browserCopyEnv, copyText } from "../clipboard";
import { diagnosticsText } from "../stream/diagnostics";
import { browserEnv, type StreamStats } from "../stream/player";
import { useToast } from "./ui";

/** "Copy diagnostics": the numbers on this page plus the versions on the computer, as plain text to paste into a chat.
 *  Where the browser will not copy (some plain-http pages), the text is shown to copy by hand. */
export default function DiagnosticsButton({ phone, stats, fallback, problem = "" }: { phone: Phone; stats: StreamStats | null; fallback: string; problem?: string }) {
  const toast = useToast();
  const [busy, setBusy] = useState(false);
  const [byHand, setByHand] = useState("");

  const copy = async () => {
    setBusy(true);
    try {
      const [host, session] = await Promise.allSettled([api<HostInfo>("/api/host"), api<{ version?: string }>("/api/session")]);
      const env = browserEnv();
      const text = diagnosticsText({
        stats,
        fallback,
        problem,
        browser: { userAgent: navigator.userAgent, secure: env.isSecureContext, webcodecs: env.hasVideoDecoder, mse: !!env.hasMediaSource },
        phone,
        host: host.status === "fulfilled" ? host.value : null,
        dashboardVersion: session.status === "fulfilled" ? (session.value.version ?? null) : null,
      });
      if (await copyText(text, browserCopyEnv())) {
        setByHand("");
        toast("Diagnostics copied. Paste them into the chat.");
      } else setByHand(text);
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className={byHand ? "w-full" : undefined}>
      <button className="btn small" onClick={copy} disabled={busy}>
        {busy ? "Collecting…" : "Copy diagnostics"}
      </button>
      {byHand && (
        <div className="mt-2">
          <p className="mb-1 max-w-[60ch] text-[0.85rem] text-muted">This browser would not copy for you. Select all of this, copy it, and paste it into the chat.</p>
          <textarea className="field w-full font-mono text-[0.8rem]" readOnly rows={9} value={byHand} onFocus={(e) => e.currentTarget.select()} />
        </div>
      )}
    </div>
  );
}
