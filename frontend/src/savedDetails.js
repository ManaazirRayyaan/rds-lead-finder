export const DETAILS_BATCH_SIZE = 10;
export const MAX_VISIBLE_DETAILS = 100;
export const DETAILS_TIMEOUT_MS = 30000;

const failed = (row, error, errorStatus = null) => ({
  id: row.id, requested_place_id: row.place_id, details_status: 'failed',
  place: null, stale: false, error, error_status: errorStatus,
});

export function detailPatches(batch, response) {
  const byId = new Map((Array.isArray(response?.items) ? response.items : []).map((item) => [item.id, item]));
  return batch.map((row) => {
    const item = byId.get(row.id);
    if (!item || item.requested_place_id !== row.place_id) {
      return failed(row, 'The details response did not match this saved listing.');
    }
    if (item.error) return failed(row, item.error, item.error_status ?? null);
    if (item.stale || item.place === null) {
      return { id: row.id, requested_place_id: row.place_id, details_status: 'unavailable',
        place: null, stale: true, error: '', error_status: null };
    }
    if (!item.place || typeof item.place !== 'object') return failed(row, 'Google returned invalid listing details.');
    return { id: row.id, requested_place_id: row.place_id, details_status: 'loaded',
      place: item.place, stale: false, error: '', error_status: null };
  });
}

export function mergeDetailPatches(items, patches) {
  const byId = new Map(patches.map((patch) => [patch.id, patch]));
  return items.map((item) => {
    const patch = byId.get(item.id);
    return patch && patch.requested_place_id === item.place_id ? { ...item, ...patch } : item;
  });
}

async function requestWithTimeout(requestBatch, ids, signal, timeoutMs) {
  const controller = new AbortController();
  let timedOut = false;
  const abort = () => controller.abort();
  if (signal?.aborted) controller.abort();
  else signal?.addEventListener('abort', abort, { once: true });
  const timer = setTimeout(() => { timedOut = true; controller.abort(); }, timeoutMs);
  try {
    return await requestBatch(ids, controller.signal);
  } catch (error) {
    if (timedOut && !signal?.aborted) {
      const timeout = new Error('Details request timed out. Retry this listing.');
      timeout.status = 408;
      throw timeout;
    }
    throw error;
  } finally {
    clearTimeout(timer);
    signal?.removeEventListener('abort', abort);
  }
}

export async function loadVisibleDetails({ items, requestBatch, signal, isCurrent, onProgress,
  timeoutMs = DETAILS_TIMEOUT_MS }) {
  const unique = [...new Map(items.map((item) => [item.id, item])).values()];
  const visible = unique.slice(0, MAX_VISIBLE_DETAILS);
  if (unique.length > MAX_VISIBLE_DETAILS && isCurrent() && !signal?.aborted) {
    onProgress(unique.slice(MAX_VISIBLE_DETAILS).map((row) => failed(row, 'This page exceeds the 100-listing detail budget.')));
  }
  let batches = 0;
  for (let start = 0; start < visible.length; start += DETAILS_BATCH_SIZE) {
    if (signal?.aborted || !isCurrent()) break;
    const batch = visible.slice(start, start + DETAILS_BATCH_SIZE);
    let patches;
    try {
      const response = await requestWithTimeout(requestBatch, batch.map((row) => row.id), signal, timeoutMs);
      if (signal?.aborted || !isCurrent()) break;
      patches = detailPatches(batch, response);
    } catch (error) {
      if (signal?.aborted || !isCurrent()) break;
      patches = batch.map((row) => failed(row, error.message || 'Details request failed.', error.status ?? null));
    }
    batches += 1;
    onProgress(patches);
    if (patches.some((patch) => patch.error_status === 401 || patch.error_status === 429)) {
      const message = patches.some((patch) => patch.error_status === 429)
        ? 'Google detail quota was reached. Retry later.' : 'Your session expired. Sign in again.';
      if (start + DETAILS_BATCH_SIZE < visible.length) {
        onProgress(visible.slice(start + DETAILS_BATCH_SIZE).map((row) => failed(row, message)));
      }
      break;
    }
  }
  return { requested: visible.length, batches };
}
