from django.db import models


class NanoQuote(models.Model):
    """The exact XNO amount one order must be paid with, and the send that paid it."""

    order_number = models.CharField(max_length=128, unique=True)
    account = models.CharField(max_length=65)
    amount_raw = models.CharField(max_length=40)
    currency = models.CharField(max_length=12)
    total = models.DecimalField(max_digits=12, decimal_places=2)
    created = models.DateTimeField()
    expires = models.DateTimeField()
    # The send block's hash. Unique, so one send can never pay two orders.
    block_hash = models.CharField(max_length=64, unique=True, null=True, blank=True)
    paid_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created"]

    def __str__(self):
        return f"{self.order_number}: {self.amount_raw} raw"

    @property
    def is_paid(self):
        return self.block_hash is not None
