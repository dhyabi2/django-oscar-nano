"""Quotes and node checks. Kept free of views so a cron job can use them too."""
from __future__ import annotations

import hashlib
from datetime import timedelta
from decimal import ROUND_UP, Decimal, InvalidOperation, localcontext
from urllib.parse import urlencode

from django.conf import settings
from django.core.exceptions import ImproperlyConfigured
from django.db import IntegrityError, transaction
from django.utils import timezone
from django.utils.module_loading import import_string

from .address import is_valid
from .models import NanoQuote
from .rpc import NanoRPC

RAW_PER_XNO = 10**30
QUOTE_STEP = 10**24  # prices are rounded up to a millionth of an XNO
TAG_RANGE = 10**6  # the per-order tag lives below that step
HISTORY_COUNT = 200
SOURCE_TYPE = "Nano (XNO)"


def config() -> dict:
    conf = dict(getattr(settings, "OSCAR_NANO", {}))
    account = conf.get("ACCOUNT", "")
    if not is_valid(account):
        raise ImproperlyConfigured("OSCAR_NANO['ACCOUNT'] must be a valid nano_ address")
    conf["ACCOUNT"] = account.replace("xrb_", "nano_", 1)
    if not conf.get("NODE_URL"):
        raise ImproperlyConfigured("OSCAR_NANO['NODE_URL'] is required")
    conf.setdefault("NODE_HEADERS", {})
    conf.setdefault("EXPIRES", 3600)
    conf.setdefault("PENDING_STATUS", None)
    conf.setdefault("PAID_STATUS", None)
    price = conf.get("PRICE")
    if isinstance(price, str):
        conf["PRICE"] = import_string(price)
    return conf


def rpc(conf: dict | None = None) -> NanoRPC:
    conf = conf or config()
    try:
        return NanoRPC(conf["NODE_URL"], conf["NODE_HEADERS"])
    except ValueError as exc:
        raise ImproperlyConfigured(str(exc)) from exc


def raw_to_xno(raw: int | str) -> str:
    whole, frac = divmod(int(raw), RAW_PER_XNO)
    return f"{whole}.{frac:030d}".rstrip("0").rstrip(".")


def _tag(order_number: str) -> int:
    digest = hashlib.sha256(f"oscar-nano:{order_number}".encode()).digest()
    return 1 + int.from_bytes(digest[:8], "big") % (TAG_RANGE - 1)


def quote_raw(order_number: str, total: Decimal, currency: str, conf: dict) -> int:
    with localcontext() as ctx:
        ctx.prec = 80  # raw amounts have up to 39 digits; the default context keeps 28
        total = Decimal(str(total))
        if total <= 0:
            raise ValueError("an order total must be above zero")
        if (currency or "").upper() == "XNO":
            xno = total
        else:
            price = conf.get("PRICE")
            if price is None:
                raise ImproperlyConfigured(f"A {currency} order needs OSCAR_NANO['PRICE']")
            try:
                rate = Decimal(str(price(currency)))
            except (InvalidOperation, TypeError) as exc:
                raise ValueError("OSCAR_NANO['PRICE'] did not return a number") from exc
            if rate <= 0:
                raise ValueError("OSCAR_NANO['PRICE'] returned a non-positive price")
            xno = total / rate
        raw = int((xno * RAW_PER_XNO).to_integral_value(rounding=ROUND_UP))
    return -(-raw // QUOTE_STEP) * QUOTE_STEP + _tag(order_number)


def get_or_create_quote(order_number: str, total: Decimal, currency: str) -> NanoQuote:
    """The order's quote, made on first use. A resubmitted order keeps its first quote."""
    existing = NanoQuote.objects.filter(order_number=order_number).first()
    if existing:
        return existing
    conf = config()
    now = timezone.now()
    quote = NanoQuote(
        order_number=order_number,
        account=conf["ACCOUNT"],
        amount_raw=str(quote_raw(order_number, total, currency, conf)),
        currency=currency,
        total=total,
        created=now,
        expires=now + timedelta(seconds=int(conf["EXPIRES"])),
    )
    try:
        with transaction.atomic():
            quote.save()
    except IntegrityError:
        return NanoQuote.objects.get(order_number=order_number)
    return quote


def payment_uri(quote: NanoQuote) -> str:
    return f"nano:{quote.account}?" + urlencode({"amount": quote.amount_raw})


def _hash_used(block_hash: str, quote: NanoQuote) -> bool:
    return NanoQuote.objects.filter(block_hash=block_hash).exclude(pk=quote.pk).exists()


def find_payment(quote: NanoQuote, node: NanoRPC) -> str | None:
    """The hash of a send of exactly quote.amount_raw to quote.account, made after the quote."""
    want = quote.amount_raw
    blocks = node.call(
        "receivable", account=quote.account, count=HISTORY_COUNT, threshold=want, source="true"
    ).get("blocks") or {}
    if isinstance(blocks, dict):
        for block_hash, info in blocks.items():
            amount = info.get("amount") if isinstance(info, dict) else info
            if str(amount) == want and not _hash_used(block_hash, quote):
                return block_hash
    # Raw history reports a receive with the send's hash in "link": the same hash
    # receivable gives, so a payment keeps one identity before and after it is pocketed.
    history = node.call(
        "account_history", account=quote.account, count=HISTORY_COUNT, raw="true"
    ).get("history") or []
    created = int(quote.created.timestamp())
    for entry in history if isinstance(history, list) else []:
        if (entry.get("subtype") or entry.get("type")) != "receive" or str(entry.get("amount")) != want:
            continue
        try:
            stamp = int(entry.get("local_timestamp") or 0)
        except (TypeError, ValueError):
            stamp = 0
        if stamp and stamp < created:
            continue
        send_hash = entry.get("link")
        if send_hash and not _hash_used(send_hash, quote):
            return send_hash
    return None


def check(quote: NanoQuote, node: NanoRPC | None = None, conf: dict | None = None) -> bool:
    """Ask the node about quote; record the payment on the order when it has arrived.

    A payment that arrives after the quote expired is still recorded: the money did
    arrive. Node errors propagate (NodeError) and change nothing.
    """
    if quote.is_paid:
        return True
    conf = conf or config()
    block_hash = find_payment(quote, node or rpc(conf))
    if not block_hash:
        return False
    try:
        with transaction.atomic():
            updated = NanoQuote.objects.filter(pk=quote.pk, block_hash__isnull=True).update(
                block_hash=block_hash, paid_at=timezone.now()
            )
            if updated:
                _record_on_order(quote, block_hash, conf)
    except IntegrityError:
        return False  # that send was just recorded for another order
    quote.refresh_from_db()
    return quote.is_paid


def _record_on_order(quote: NanoQuote, block_hash: str, conf: dict) -> None:
    from oscar.core.loading import get_class, get_model

    Order = get_model("order", "Order")
    Source = get_model("payment", "Source")
    PaymentEventType = get_model("order", "PaymentEventType")
    InvalidOrderStatus = get_class("order.exceptions", "InvalidOrderStatus")

    order = Order.objects.filter(number=quote.order_number).first()
    if order is None:
        return  # quoted, but the order was never placed
    source = Source.objects.filter(order=order, source_type__name=SOURCE_TYPE).first()
    if source is not None:
        source.debit(source.amount_allocated or quote.total, reference=block_hash, status="confirmed")
    event_type, _ = PaymentEventType.objects.get_or_create(name="Paid")
    order.payment_events.create(event_type=event_type, amount=quote.total, reference=block_hash)
    paid_status = conf.get("PAID_STATUS")
    if paid_status:
        try:
            order.set_status(paid_status)
        except InvalidOrderStatus:
            order.notes.create(
                message=f"Nano payment {block_hash} received; could not move to '{paid_status}' from '{order.status}'.",
                note_type="System",
            )
