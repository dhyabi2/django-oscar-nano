from django import template
from django.urls import reverse

from ..core import payment_uri, raw_to_xno
from ..models import NanoQuote

register = template.Library()


@register.inclusion_tag("oscar_nano/payment.html")
def nano_payment(order):
    """Payment instructions for an order paid with Nano; nothing for other orders."""
    quote = NanoQuote.objects.filter(order_number=order.number).first()
    if quote is None:
        return {"quote": None}
    return {
        "quote": quote,
        "amount": raw_to_xno(quote.amount_raw),
        "uri": payment_uri(quote),
        "status_url": reverse("oscar_nano:status", args=[order.number, order.verification_hash()]),
    }
