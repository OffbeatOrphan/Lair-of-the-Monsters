// The Kaiju Version Helper does not answer and the one KaijuFlow fetched did not help (#704, ADR 0017): every page shows
// one line to paste in a terminal on the laptop. The server decides (/api/helper, src/setup/helperRepair.ts).
import { useEffect, useRef, useState } from 'react';
import { Button, StateLine } from '@/components/form';
import { useAuth } from '@/auth/auth';
import { api } from '@/lib/api';

export function HelperBroken() {
  const { status } = useAuth();
  const [line, setLine] = useState<string | null>(null);
  const [copied, setCopied] = useState<string | null>(null);
  const box = useRef<HTMLTextAreaElement>(null);
  useEffect(() => {
    if (status !== 'authenticated') return setLine(null);
    const ask = () =>
      void api<{ line?: string | null }>('/api/helper').then((r) => {
        if (r.status === 200) setLine(r.body.line ?? null);
      });
    ask();
    const asking = setInterval(ask, 60_000);
    return () => clearInterval(asking);
  }, [status]);
  if (!line) return null;
  const copy = async () => {
    try {
      // As on the Install page: a LAN address over http has no clipboard API, so select the text and copy it.
      if (navigator.clipboard && window.isSecureContext) await navigator.clipboard.writeText(line);
      else {
        box.current?.select();
        if (!document.execCommand('copy')) throw new Error('no copy');
      }
      setCopied('Copied.');
    } catch {
      box.current?.select();
      setCopied('Selected: press Ctrl+C to copy it.');
    }
  };
  return (
    <section aria-labelledby="helper-broken-title" className="flex max-w-[860px] flex-col gap-3 rounded-sm border border-border-strong bg-surface px-4 py-3">
      <h2 id="helper-broken-title" className="m-0 text-[17px] leading-6 font-bold">
        Updates need a repair
      </h2>
      <StateLine tone="warn">The Kaiju Version Helper on your laptop stopped, and KaijuFlow could not repair it.</StateLine>
      <p className="m-0">Paste this line in a terminal on the laptop and type your password when asked. Your settings are kept.</p>
      <label htmlFor="helper-repair-line" className="sr-only">
        Repair line
      </label>
      <textarea
        id="helper-repair-line"
        ref={box}
        readOnly
        rows={1}
        value={line}
        spellCheck={false}
        onFocus={(e) => e.currentTarget.select()}
        className="field-sizing-content min-h-9 w-full min-w-0 resize-none rounded-sm border border-border-strong bg-surface px-3 py-2 font-mono text-[13px] leading-5 break-all text-text"
      />
      <div className="flex flex-wrap items-center gap-x-3 gap-y-2">
        <Button onClick={copy}>Copy line</Button>
        <p role="status" aria-live="polite" className="m-0 min-w-0 text-[14px]">
          {copied && <StateLine tone="ok">{copied}</StateLine>}
        </p>
      </div>
    </section>
  );
}
