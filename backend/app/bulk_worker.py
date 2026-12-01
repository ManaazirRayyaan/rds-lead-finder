"""On-demand Vercel Queues subscriber; no always-on worker or browser dependency."""
from fastapi.concurrency import run_in_threadpool
from vercel.queue import Message, Topic, subscribe

from .bulk import _enqueue, mark_failed, process_batch

topic = Topic[dict[str, int]]("rds-bulk-discovery")


@subscribe(topic=topic, max_concurrency=1, max_attempts=5, retry_after=30)
async def process_bulk_campaign(message: Message[dict[str, int]]) -> None:
    campaign_id = int(message.payload["campaign_id"])
    try:
        more = await run_in_threadpool(process_batch, campaign_id)
        if more:
            await _enqueue(campaign_id)
    except Exception:
        if message.metadata.delivery_count >= 5:
            await run_in_threadpool(mark_failed, campaign_id)
            return
        raise
