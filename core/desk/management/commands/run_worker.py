import logging
from time import sleep

import httpx
from django.core.management.base import BaseCommand
from django.db import OperationalError, close_old_connections

from desk.payments import process_payment
from desk.triage import process_triage

logger = logging.getLogger(__name__)


class Command(BaseCommand):
    help = "Process durable triage and payment work from PostgreSQL."

    def handle(self, *args, **options):
        with httpx.Client(trust_env=False) as client:
            while True:
                close_old_connections()
                try:
                    triaged = process_triage(client)
                    paid = process_payment(client)
                except OperationalError:
                    logger.exception("The worker lost its PostgreSQL connection")
                    sleep(1)
                    continue
                if not triaged and not paid:
                    sleep(0.5)
