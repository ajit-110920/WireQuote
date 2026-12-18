"""Standalone background worker entrypoint for Historical Document Intelligence (Milestone 4.2).

Compatible with Windows local development and Linux container deployments:
  backend\\.venv\\Scripts\\python.exe backend\\worker.py [--once]
"""

import argparse
import asyncio
import logging
import os
import signal
import socket

from app.core.config import get_settings
from app.services.ai.gemini_provider import GeminiAIProvider
from app.services.historical.pipeline import (
    WorkerAuthSession,
    claim_next_job,
    process_claimed_job,
)
from app.services.supabase_rest import SupabaseRestClient

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger("wirequote.worker")


async def run_worker_loop(*, once: bool = False, poll_interval: float = 3.0) -> None:
    settings = get_settings()
    if not settings.is_historical_worker_configured:
        raise RuntimeError(
            "Worker configuration incomplete: ensure SUPABASE_URL, SUPABASE_PUBLISHABLE_KEY, "
            "HISTORICAL_WORKER_SECRET, WORKER_SUPABASE_EMAIL, and WORKER_SUPABASE_PASSWORD are set."
        )

    worker_id = f"{socket.gethostname()}-{os.getpid()}"[:100]
    auth_session = WorkerAuthSession(settings)
    supabase = SupabaseRestClient(settings)
    provider = GeminiAIProvider(settings) if settings.is_ai_available else None

    stop_event = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, getattr(signal, "SIGTERM", signal.SIGINT)):
        try:
            loop.add_signal_handler(sig, stop_event.set)
        except NotImplementedError:
            pass

    idle_sleep = poll_interval
    logger.info("WireQuote historical worker started (worker_id=%s, once=%s).", worker_id, once)

    try:
        while not stop_event.is_set():
            worker_token, worker_uid = await auth_session.ensure_token()
            claimed = await claim_next_job(
                supabase=supabase,
                settings=settings,
                worker_token=worker_token,
                worker_user_id=worker_uid,
                worker_id=worker_id,
            )
            if claimed is None:
                if once:
                    logger.info("No queued historical jobs; exiting cleanly (--once).")
                    break
                try:
                    await asyncio.wait_for(stop_event.wait(), timeout=idle_sleep)
                except asyncio.TimeoutError:
                    idle_sleep = min(15.0, idle_sleep * 1.5)
                continue

            idle_sleep = poll_interval
            job_id = claimed["job"]["id"]
            logger.info("Processing historical job %s...", job_id)
            await process_claimed_job(
                claimed=claimed,
                supabase=supabase,
                settings=settings,
                provider=provider,
                worker_token=worker_token,
                worker_user_id=worker_uid,
                worker_id=worker_id,
            )
            if once:
                break
    finally:
        await GeminiAIProvider.aclose_all()
        await SupabaseRestClient.aclose_all()
        logger.info("WireQuote historical worker stopped cleanly.")


def main() -> None:
    parser = argparse.ArgumentParser(description="WireQuote Historical Document Worker")
    parser.add_argument("--once", action="store_true", help="Claim and process at most one job then exit.")
    parser.add_argument("--poll-seconds", type=float, default=3.0, help="Idle poll interval in seconds.")
    args = parser.parse_args()
    try:
        asyncio.run(run_worker_loop(once=args.once, poll_interval=max(0.5, args.poll_seconds)))
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
