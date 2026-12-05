import test from 'node:test';
import assert from 'node:assert/strict';
import { detailPatches, loadVisibleDetails, mergeDetailPatches } from './savedDetails.js';

const leads = (count) => Array.from({ length: count }, (_, index) => ({
  id: index + 1, place_id: `place-${index + 1}`, details_status: 'loading',
}));
const responseFor = (ids) => ({ items: ids.reverse().map((id) => ({
  id, requested_place_id: `place-${id}`, place: { place_id: `place-${id}`, name: `Business ${id}` }, stale: false,
})) });

for (const count of [5, 10, 25, 50, 100]) {
  test(`enriches all ${count} visible saved leads in bounded batches`, async () => {
    let current = leads(count);
    const calls = [];
    const result = await loadVisibleDetails({ items: current, isCurrent: () => true,
      requestBatch: async (ids) => { calls.push([...ids]); return responseFor([...ids]); },
      onProgress: (patches) => { current = mergeDetailPatches(current, patches); },
    });
    assert.equal(result.requested, count);
    assert.equal(result.batches, Math.ceil(count / 10));
    assert.deepEqual(calls.map((batch) => batch.length),
      Array.from({ length: Math.ceil(count / 10) }, (_, i) => Math.min(10, count - i * 10)));
    assert.equal(new Set(calls.flat()).size, count);
    assert.ok(current.every((item) => item.details_status === 'loaded'));
    assert.ok(current.every((item) => item.place.name === `Business ${item.id}`));
  });
}

test('does not merge an unmatched ID or Place ID into another row', () => {
  const batch = leads(2);
  const patches = detailPatches(batch, { items: [
    { id: 2, requested_place_id: 'place-1', place: { name: 'Wrong business' } },
    { id: 1, requested_place_id: 'place-1', place: { name: 'Right business' } },
  ] });
  const merged = mergeDetailPatches(batch, patches);
  assert.equal(merged[0].place.name, 'Right business');
  assert.equal(merged[1].details_status, 'failed');
  assert.equal(merged[1].place, null);
});

test('a failed batch does not prevent later batches and failed records can retry', async () => {
  let current = leads(25);
  let calls = 0;
  const run = (items, requestBatch) => loadVisibleDetails({ items, isCurrent: () => true, requestBatch,
    onProgress: (patches) => { current = mergeDetailPatches(current, patches); } });
  await run(current, async (ids) => {
    calls += 1;
    if (calls === 1) throw new Error('Network failure');
    return responseFor([...ids]);
  });
  assert.equal(calls, 3);
  assert.equal(current.filter((item) => item.details_status === 'failed').length, 10);
  assert.equal(current.filter((item) => item.details_status === 'loaded').length, 15);
  await run(current.filter((item) => item.details_status === 'failed'), async (ids) => responseFor([...ids]));
  assert.ok(current.every((item) => item.details_status === 'loaded'));
});

test('marks individual Google failures and obsolete IDs without skipping siblings', async () => {
  let current = leads(5);
  await loadVisibleDetails({ items: current, isCurrent: () => true,
    requestBatch: async (ids) => ({ items: ids.map((id) => id === 2
      ? { id, requested_place_id: `place-${id}`, place: null, error: 'Google failure', error_status: 502 }
      : id === 3 ? { id, requested_place_id: `place-${id}`, place: null, stale: true }
        : { id, requested_place_id: `place-${id}`, place: { name: `Business ${id}` } }) }),
    onProgress: (patches) => { current = mergeDetailPatches(current, patches); },
  });
  assert.deepEqual(current.map((item) => item.details_status), ['loaded', 'failed', 'unavailable', 'loaded', 'loaded']);
});

test('does not merge responses into a page changed during an in-flight batch', async () => {
  let current = leads(25);
  let onOldPage = true;
  let resolveBatch;
  const running = loadVisibleDetails({ items: current, isCurrent: () => onOldPage,
    requestBatch: () => new Promise((resolve) => { resolveBatch = resolve; }),
    onProgress: (patches) => { current = mergeDetailPatches(current, patches); },
  });
  onOldPage = false;
  current = [{ id: 101, place_id: 'different-page', details_status: 'loading' }];
  resolveBatch(responseFor([1, 2, 3, 4, 5, 6, 7, 8, 9, 10]));
  await running;
  assert.deepEqual(current, [{ id: 101, place_id: 'different-page', details_status: 'loading' }]);
});

test('stops after a quota error and leaves every unrequested row retryable', async () => {
  let current = leads(25);
  let calls = 0;
  await loadVisibleDetails({ items: current, isCurrent: () => true,
    requestBatch: async (ids) => {
      calls += 1;
      return { items: ids.map((id) => ({ id, requested_place_id: `place-${id}`,
        error: 'Google quota exceeded', error_status: 429, place: null })) };
    },
    onProgress: (patches) => { current = mergeDetailPatches(current, patches); },
  });
  assert.equal(calls, 1);
  assert.ok(current.every((item) => item.details_status === 'failed'));
});
