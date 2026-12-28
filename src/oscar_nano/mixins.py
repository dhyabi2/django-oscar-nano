from django.utils.translation import gettext_lazy as _

from .core import SOURCE_TYPE, config, get_or_create_quote


class NanoPaymentMixin:
    """Mix into your checkout PaymentDetailsView to take Nano (XNO).

    The order is placed straight away, unpaid, with an exact XNO quote. The thank-you
    page shows the amount and a ``nano:`` URI ({% nano_payment order %}), and the
    payment is confirmed from your node by the status view or the
    ``check_nano_payments`` command.
    """

    def handle_payment(self, order_number, total, **kwargs):
        from oscar.core.loading import get_model

        Source = get_model("payment", "Source")
        SourceType = get_model("payment", "SourceType")
        quote = get_or_create_quote(order_number, total.incl_tax, total.currency)
        source_type, _created = SourceType.objects.get_or_create(name=SOURCE_TYPE)
        self.add_payment_source(
            Source(
                source_type=source_type,
                currency=total.currency,
                amount_allocated=total.incl_tax,
                label=str(_("Nano (XNO)")),
            )
        )
        self.add_payment_event("Quoted", total.incl_tax, reference=quote.amount_raw)

    def get_initial_order_status(self, basket):
        return config().get("PENDING_STATUS") or super().get_initial_order_status(basket)
