"""On-demand Vercel Queues subscriber; no always-on worker or browser dependency."""
from fastapi.concurrency import run_in_threadpool
from vercel.queue import Message, Topic, subscribe

from .bulk import _enqueue, mark_failed, process_batch
from .overture import process_batch as process_overture_batch
from .db import SessionLocal
from .models import BulkCampaign
from .autopilot import qualify_batch
from .crm_import import _enqueue_import, mark_import_failed, process_import_job

topic = Topic[dict[str, int]]("rds-bulk-discovery")
import_topic = Topic[dict[str, int]]("rds-crm-import")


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
        if provider == "overture" and not more:
            more = await run_in_threadpool(qualify_batch, campaign_id)
        if more:
            await _enqueue(campaign_id)
    except Exception:
        if message.metadata.delivery_count >= 5:
            await run_in_threadpool(mark_failed, campaign_id)
            await run_in_threadpool(qualify_batch, campaign_id)
            return
        raise


@subscribe(topic=import_topic, max_concurrency=1, max_attempts=5, retry_after=30)
async def process_crm_import(message: Message[dict[str, int]]) -> None:
    job_id = int(message.payload["job_id"])
    try:
        more = await run_in_threadpool(process_import_job, job_id)
        if more:
            from .models import CRMImportJob
            with SessionLocal() as db:
                cursor = db.get(CRMImportJob, job_id).cursor
            await _enqueue_import(job_id, cursor)
    except Exception:
        if message.metadata.delivery_count >= 5:
            await run_in_threadpool(mark_import_failed, job_id)
            return
        raise
