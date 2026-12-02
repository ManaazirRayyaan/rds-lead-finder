"""On-demand Vercel Queues subscriber; no always-on worker or browser dependency."""
from fastapi.concurrency import run_in_threadpool
from vercel.queue import Message, Topic, subscribe

from .bulk import _enqueue, mark_failed, process_batch
from .overture import process_batch as process_overture_batch
from .db import SessionLocal
from .models import BulkCampaign

topic = Topic[dict[str, int]]("rds-bulk-discovery")


@subscribe(topic=topic, max_concurrency=1, max_attempts=5, retry_after=30)
async def process_bulk_campaign(message: Message[dict[str, int]]) -> None:
    campaign_id = int(message.payload["campaign_id"])
    try:
        with SessionLocal() as db:
            campaign = db.get(BulkCampaign, campaign_id)
            provider = campaign.provider if campaign else None
        if provider not in {"authorized_import", "overture"}:
            return
        processor = process_overture_batch if provider == "overture" else process_batch
        more = await run_in_threadpool(processor, campaign_id)
        if more:
            await _enqueue(campaign_id)
    except Exception:
        if message.metadata.delivery_count >= 5:
            await run_in_threadpool(mark_failed, campaign_id)
            return
        raise
