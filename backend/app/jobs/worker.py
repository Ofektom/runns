"""Run the job worker as its own process (JOBS_MODE=external, e.g. on a VPS later).

python -m app.jobs.worker
"""

from __future__ import annotations

import asyncio

from app.core.config import get_settings
from app.core.logging import configure_logging
from app.jobs.app import job_app
from app.jobs.runner import worker_options


async def main() -> None:
    settings = get_settings()
    configure_logging(settings.log_level, json=settings.app_env != "dev")
    from app.channels.agents import use_agent_channel
    from app.channels.whatsapp.outbox import WhatsAppAdapter

    use_agent_channel(WhatsAppAdapter(settings))  # 4B Part D: agents in WhatsApp mode
    async with job_app.open_async():
        await job_app.run_worker_async(**worker_options(settings, install_signal_handlers=True))  # type: ignore[arg-type]


if __name__ == "__main__":
    asyncio.run(main())
