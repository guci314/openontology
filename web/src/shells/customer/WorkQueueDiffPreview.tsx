import React, { useEffect, useState } from 'react';
import type { ConsoleMeta, WorkQueuePreviewResponse } from '../../api/client';
import { consoleApi } from '../../api/client';
import { AutoDiffCard } from '../../primitives/AutoDiffCard';

export interface WorkQueueDiffPreviewProps {
  meta: ConsoleMeta;
  itemId: string;
  refreshTick: number;
  onInspectObject?: (entityType: string, recordId: string) => void;
}

export const WorkQueueDiffPreview: React.FC<WorkQueueDiffPreviewProps> = ({
  meta,
  itemId,
  refreshTick,
  onInspectObject,
}) => {
  const [preview, setPreview] = useState<WorkQueuePreviewResponse | null>(null);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    let active = true;
    const isInitialForItem = !preview || preview.item_id !== itemId;
    if (isInitialForItem) {
      setLoading(true);
    }
    const timer = window.setTimeout(() => {
      if (!active) return;
      consoleApi
        .previewWorkQueueItem(itemId)
        .then((res) => {
          if (active) setPreview(res);
        })
        .catch(() => {
          if (active && isInitialForItem) setPreview(null);
        })
        .finally(() => {
          if (active) setLoading(false);
        });
    }, isInitialForItem ? 80 : 40);
    return () => {
      active = false;
      window.clearTimeout(timer);
    };
  }, [itemId, meta.actor.actor_id, refreshTick]);

  const previewTitle = preview?.preview_actor_name
    ? `预计变更明细（预演视角：${preview.preview_actor_name}）`
    : '批准后预计变更明细';

  return (
    <div data-testid={`workcard-preview-${itemId}`}>
      {loading && (!preview || preview.item_id !== itemId) ? (
        <div className="rounded-xl border border-slate-200/80 bg-slate-50/60 px-3 py-2 text-[11px] text-slate-400">
          正在预演批准后的业务字段变更...
        </div>
      ) : (
        <AutoDiffCard
          meta={meta}
          changes={preview?.changes || []}
          compact
          title={previewTitle}
          emptyText={preview?.hint_zh || '核准通过后将更新该审批事项状态'}
          onInspectObject={onInspectObject}
        />
      )}
    </div>
  );
};
