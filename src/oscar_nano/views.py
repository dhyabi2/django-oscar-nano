from django.http import Http404, JsonResponse
from django.shortcuts import get_object_or_404
from django.views import View

from .core import check, payment_uri, raw_to_xno
from .models import NanoQuote
from .rpc import NodeError


class NanoStatusView(View):
    """GET: the payment details. POST: ask the node now. Needs the order's verification hash."""

    def _quote(self, order_number, hash):
        from oscar.core.loading import get_model

        Order = get_model("order", "Order")
        order = get_object_or_404(Order, number=order_number)
        if not order.check_verification_hash(hash):
            raise Http404
        return get_object_or_404(NanoQuote, order_number=order_number)

    def _answer(self, quote, error=None, status=200):
        body = {
            "paid": quote.is_paid,
            "block_hash": quote.block_hash,
            "account": quote.account,
            "amount": raw_to_xno(quote.amount_raw),
            "amount_raw": quote.amount_raw,
            "uri": payment_uri(quote),
            "expires": int(quote.expires.timestamp()),
        }
        if error:
            body["error"] = error
        return JsonResponse(body, status=status)

    def get(self, request, order_number, hash):
        return self._answer(self._quote(order_number, hash))

    def post(self, request, order_number, hash):
        quote = self._quote(order_number, hash)
        try:
            check(quote)
        except NodeError:
            return self._answer(quote, error="node unavailable, try again", status=503)
        return self._answer(quote)
