from celery import shared_task
from django.core.management import call_command
from django.db import OperationalError

from .services import finalize_expired_batch


@shared_task(name="auctions.tasks.finalize_expired_auctions", autoretry_for=(OperationalError,),
             retry_backoff=True, retry_jitter=True, max_retries=4)
def finalize_expired_auctions():
    return finalize_expired_batch()


@shared_task(name="auctions.tasks.purge_expired_tokens")
def purge_expired_tokens():
    call_command("flushexpiredtokens")
