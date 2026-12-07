// A Version's notes (#576). They are not signed, so they are text and never a page's code: React writes every piece as
// text, and no link, picture or tag in them becomes one. Only the marks GitHub's page would not show are left out
// (headings, bullets, bold, code, remarks, the fold around the list of pull requests), so they read as on that page.
import { useState } from 'react';
import { Button } from '@/components/form';
import { Dialog } from '@/components/Dialog';
import type { Newest } from './newest';

const plain = (s: string) => s.replace(/\*\*([^*]+)\*\*/g, '$1').replace(/`([^`]+)`/g, '$1');

function Notes({ text }: { text: string }) {
  const lines = text.replace(/<!--[\s\S]*?-->/g, '').split(/\r?\n/)
    .filter((l) => l.trim() && !/^\s*(```\w*|<\/details>)\s*$/.test(l));
  if (lines.length === 0) return <p className="m-0">This Version came without notes.</p>;
  return (
    // Takes focus, so the keyboard scrolls long notes.
    <div role="group" aria-label="Notes" tabIndex={0} className="flex flex-col gap-2 [overflow-wrap:anywhere]">
      {lines.map((l, i) => {
        const head = /^#{1,6}\s+(.*)$/.exec(l) ?? /^<details><summary>(.*)<\/summary>$/.exec(l.trim());
        if (head) return <h3 key={i} className="m-0 mt-3 text-[14px] leading-5 font-bold first:mt-0">{plain(head[1])}</h3>;
        const bullet = /^\s*[-*]\s+(.*)$/.exec(l);
        if (bullet) {
          return (
            <p key={i} className="m-0 flex gap-2">
              <span aria-hidden>•</span>
              <span className="min-w-0">{plain(bullet[1])}</span>
            </p>
          );
        }
        return <p key={i} className="m-0">{plain(l)}</p>;
      })}
    </div>
  );
}

/** "What changed": the notes in a dialog over the page. */
export function WhatChanged({ newest }: { newest: Newest }) {
  const [open, setOpen] = useState(false);
  return (
    <>
      <Button kind="quiet" onClick={() => setOpen(true)}>
        What changed
      </Button>
      <Dialog wide open={open} onClose={() => setOpen(false)} title={`What changed in KaijuFlow ${newest.version}`}>
        <Notes text={newest.notes} />
      </Dialog>
    </>
  );
}
