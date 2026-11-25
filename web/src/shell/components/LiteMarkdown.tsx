import React from 'react';

interface LiteMarkdownProps {
  text: string;
  cursor?: React.ReactNode;
}

function renderInline(line: string, keyPrefix: string): React.ReactNode[] {
  const tokenRe = /(`[^`\n]+`|\*\*[^*\n]+\*\*)/g;
  const parts: React.ReactNode[] = [];
  let lastIdx = 0;
  let match: RegExpExecArray | null = tokenRe.exec(line);
  let seq = 0;

  while (match !== null) {
    if (match.index > lastIdx) {
      parts.push(line.slice(lastIdx, match.index));
    }
    const token = match[0];
    if (token.startsWith('`') && token.endsWith('`') && token.length >= 2) {
      parts.push(
        <code
          key={`${keyPrefix}-c-${seq++}`}
          className="mx-0.5 rounded bg-slate-200/80 px-1 py-0.5 font-mono text-[11px] text-slate-900"
        >
          {token.slice(1, -1)}
        </code>
      );
    } else if (token.startsWith('**') && token.endsWith('**') && token.length >= 4) {
      parts.push(
        <strong key={`${keyPrefix}-b-${seq++}`} className="font-semibold text-slate-950">
          {token.slice(2, -2)}
        </strong>
      );
    } else {
      parts.push(token);
    }
    lastIdx = match.index + token.length;
    match = tokenRe.exec(line);
  }
  if (lastIdx < line.length) {
    parts.push(line.slice(lastIdx));
  }
  return parts.length > 0 ? parts : [line];
}

function splitTableRow(raw: string): string[] {
  const trimmed = raw.trim().replace(/^\|/, '').replace(/\|$/, '');
  return trimmed.split('|').map((cell) => cell.trim());
}

function isTableDivider(raw: string): boolean {
  const cells = splitTableRow(raw);
  return cells.length > 0 && cells.every((c) => /^:?-{2,}:?$/.test(c));
}

export const LiteMarkdown: React.FC<LiteMarkdownProps> = ({ text, cursor }) => {
  const lines = String(text || '').replace(/\r\n/g, '\n').split('\n');
  const blocks: Array<{ inlineCapable: boolean; node: (tail?: React.ReactNode) => React.ReactNode }> = [];

  let i = 0;
  let blkIdx = 0;

  while (i < lines.length) {
    const line = lines[i];
    const trimmed = line.trim();

    if (!trimmed) {
      i += 1;
      continue;
    }

    // Fenced code block
    if (trimmed.startsWith('```')) {
      const codeLines: string[] = [];
      i += 1;
      while (i < lines.length && !lines[i].trim().startsWith('```')) {
        codeLines.push(lines[i]);
        i += 1;
      }
      if (i < lines.length && lines[i].trim().startsWith('```')) {
        i += 1;
      }
      const bKey = `pre-${blkIdx++}`;
      const codeText = codeLines.join('\n');
      blocks.push({
        inlineCapable: false,
        node: () => (
          <pre
            key={bKey}
            className="my-1.5 overflow-x-auto rounded-lg bg-slate-900 p-2.5 font-mono text-[11px] leading-relaxed text-slate-100"
          >
            {codeText}
          </pre>
        ),
      });
      continue;
    }

    // Headings
    const hMatch = /^(#{1,4})\s+(.+)$/.exec(trimmed);
    if (hMatch) {
      const level = hMatch[1].length;
      const content = hMatch[2];
      const bKey = `h-${blkIdx++}`;
      const cls =
        level <= 2
          ? 'mt-2 mb-1 text-[13px] font-bold text-slate-950'
          : 'mt-1.5 mb-0.5 text-xs font-semibold text-slate-900';
      blocks.push({
        inlineCapable: true,
        node: (tail) => (
          <div key={bKey} className={cls}>
            {renderInline(content, bKey)}
            {tail}
          </div>
        ),
      });
      i += 1;
      continue;
    }

    // Markdown table
    if (
      trimmed.includes('|') &&
      i + 1 < lines.length &&
      lines[i + 1].trim().includes('|') &&
      isTableDivider(lines[i + 1])
    ) {
      const headers = splitTableRow(trimmed);
      i += 2;
      const bodyRows: string[][] = [];
      while (i < lines.length && lines[i].trim().includes('|')) {
        bodyRows.push(splitTableRow(lines[i]));
        i += 1;
      }
      const bKey = `tbl-${blkIdx++}`;
      blocks.push({
        inlineCapable: false,
        node: () => (
          <div key={bKey} className="my-1.5 overflow-x-auto rounded-lg border border-slate-200 bg-white">
            <table className="min-w-full divide-y divide-slate-200 text-left text-[11px]">
              <thead className="bg-slate-50 font-semibold text-slate-700">
                <tr>
                  {headers.map((h, hi) => (
                    <th key={`${bKey}-th-${hi}`} className="whitespace-nowrap px-2.5 py-1.5">
                      {renderInline(h, `${bKey}-th-${hi}`)}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100 text-slate-700">
                {bodyRows.map((row, ri) => (
                  <tr key={`${bKey}-tr-${ri}`}>
                    {headers.map((_, ci) => (
                      <td key={`${bKey}-td-${ri}-${ci}`} className="px-2.5 py-1.5">
                        {renderInline(row[ci] ?? '', `${bKey}-td-${ri}-${ci}`)}
                      </td>
                    ))}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ),
      });
      continue;
    }

    // Unordered list
    if (/^[-*•]\s+/.test(trimmed)) {
      const items: string[] = [];
      while (i < lines.length && /^[-*•]\s+/.test(lines[i].trim())) {
        items.push(lines[i].trim().replace(/^[-*•]\s+/, ''));
        i += 1;
      }
      const bKey = `ul-${blkIdx++}`;
      blocks.push({
        inlineCapable: true,
        node: (tail) => (
          <ul key={bKey} className="my-1 list-disc space-y-1 pl-4">
            {items.map((item, li) => (
              <li key={`${bKey}-li-${li}`}>
                {renderInline(item, `${bKey}-li-${li}`)}
                {li === items.length - 1 ? tail : null}
              </li>
            ))}
          </ul>
        ),
      });
      continue;
    }

    // Ordered list
    if (/^\d+\.\s+/.test(trimmed)) {
      const items: string[] = [];
      while (i < lines.length && /^\d+\.\s+/.test(lines[i].trim())) {
        items.push(lines[i].trim().replace(/^\d+\.\s+/, ''));
        i += 1;
      }
      const bKey = `ol-${blkIdx++}`;
      blocks.push({
        inlineCapable: true,
        node: (tail) => (
          <ol key={bKey} className="my-1 list-decimal space-y-1 pl-4">
            {items.map((item, li) => (
              <li key={`${bKey}-li-${li}`}>
                {renderInline(item, `${bKey}-li-${li}`)}
                {li === items.length - 1 ? tail : null}
              </li>
            ))}
          </ol>
        ),
      });
      continue;
    }

    // Paragraph (absorb contiguous non-special lines)
    const paraLines: string[] = [line];
    i += 1;
    while (i < lines.length) {
      const next = lines[i].trim();
      if (
        !next ||
        next.startsWith('```') ||
        /^(#{1,4})\s+/.test(next) ||
        /^[-*•]\s+/.test(next) ||
        /^\d+\.\s+/.test(next) ||
        (next.includes('|') &&
          i + 1 < lines.length &&
          lines[i + 1].trim().includes('|') &&
          isTableDivider(lines[i + 1]))
      ) {
        break;
      }
      paraLines.push(lines[i]);
      i += 1;
    }
    const bKey = `p-${blkIdx++}`;
    blocks.push({
      inlineCapable: true,
      node: (tail) => (
        <p key={bKey} className="whitespace-pre-wrap leading-relaxed">
          {paraLines.map((pl, pi) => (
            <React.Fragment key={`${bKey}-ln-${pi}`}>
              {pi > 0 ? '\n' : null}
              {renderInline(pl, `${bKey}-ln-${pi}`)}
            </React.Fragment>
          ))}
          {tail}
        </p>
      ),
    });
  }

  if (blocks.length === 0) {
    return (
      <div data-testid="lite-markdown" className="space-y-1">
        <span>{cursor}</span>
      </div>
    );
  }

  const lastInlineAttached = Boolean(cursor) && blocks[blocks.length - 1].inlineCapable;

  return (
    <div data-testid="lite-markdown" className="space-y-1.5">
      {blocks.map((blk, idx) =>
        blk.node(idx === blocks.length - 1 && lastInlineAttached ? cursor : undefined)
      )}
      {cursor && !lastInlineAttached ? <div>{cursor}</div> : null}
    </div>
  );
};
