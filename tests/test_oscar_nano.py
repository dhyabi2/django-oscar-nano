from datetime import timedelta
from decimal import Decimal

import pytest
from django.core.exceptions import ImproperlyConfigured
from django.core.management import call_command
from django.template import Context, Template
from django.test import override_settings
from django.utils import timezone

from oscar.apps.checkout.mixins import OrderPlacementMixin
from oscar.core.loading import get_class, get_model
from oscar.test.factories import create_product, create_stockrecord

import oscar_nano.core as core
from oscar_nano.address import is_valid, public_key
from oscar_nano.mixins import NanoPaymentMixin
from oscar_nano.models import NanoQuote
from oscar_nano.rpc import NodeError

from .conftest import GENESIS

Basket = get_model("basket", "Basket")
Source = get_model("payment", "Source")
Default = get_class("partner.strategy", "Default")
Free = get_class("shipping.methods", "Free")
OrderTotalCalculator = get_class("checkout.calculators", "OrderTotalCalculator")
SurchargeApplicator = get_class("checkout.applicator", "SurchargeApplicator")

SEND = "A" * 64
OTHER = "B" * 64
pytestmark = pytest.mark.django_db


class FakeNode:
    def __init__(self, receivable=None, history=None, fail=False):
        self.receivable = receivable or {}
        self.history = history or []
        self.fail = fail
        self.calls = []

    def call(self, action, **params):
        self.calls.append((action, params))
        if self.fail:
            raise NodeError("node request failed")
        if action == "receivable":
            return {"blocks": self.receivable}
        if action == "account_history":
            return {"history": self.history}
        raise AssertionError(action)


class Checkout(NanoPaymentMixin, OrderPlacementMixin):
    """The two mixins a shop's PaymentDetailsView combines, without HTTP."""


def place(number="100001", price="10.00"):
    basket = Basket.objects.create()
    basket.strategy = Default()
    product = create_product()
    create_stockrecord(product, num_in_stock=10, price=Decimal(price))
    basket.add_product(product)
    method = Free()
    charge = method.calculate(basket)
    surcharges = SurchargeApplicator().get_applicable_surcharges(basket)
    total = OrderTotalCalculator().calculate(basket, charge, surcharges)
    view = Checkout()
    view.handle_payment(number, total)
    order = view.place_order(
        order_number=number, user=None, basket=basket, shipping_address=None,
        shipping_method=method, shipping_charge=charge, order_total=total, surcharges=surcharges,
    )
    return order, NanoQuote.objects.get(order_number=number)


def test_address_vectors():
    assert public_key(GENESIS).hex().upper() == "E89208DD038FBB269987689621D52292AE9C35941A7484756ECCED92A65093BA"
    assert not is_valid(GENESIS[:-1] + "4")


def test_checkout_places_a_pending_order_with_an_exact_quote():
    order, quote = place()
    assert order.status == "Pending"
    source = Source.objects.get(order=order)
    assert source.source_type.name == "Nano (XNO)" and source.amount_allocated == order.total_incl_tax
    assert source.amount_debited == 0
    assert order.payment_events.get().event_type.name == "Quoted"
    # 10.00 GBP at 3 per XNO = 3.333334 XNO after rounding up to a millionth, plus a tag below that
    raw = int(quote.amount_raw)
    assert raw // 10**24 == 3333334 and 0 < raw % 10**24 < 10**6
    assert quote.account == GENESIS
    assert core.payment_uri(quote) == f"nano:{GENESIS}?amount={raw}"


def test_resubmitted_order_keeps_its_first_quote():
    q1 = core.get_or_create_quote("200", Decimal("5"), "XNO")
    q2 = core.get_or_create_quote("200", Decimal("7"), "XNO")
    assert q1.pk == q2.pk and q2.amount_raw == q1.amount_raw


def test_xno_priced_order_needs_no_price_and_keeps_39_digits():
    big = Decimal("1234567890.12")
    raw = core.quote_raw("x", big, "XNO", core.config())
    assert raw // 10**24 == 1234567890120000


@override_settings(OSCAR_NANO={"ACCOUNT": GENESIS, "NODE_URL": "https://node.example/rpc"})
def test_fiat_order_without_a_price_is_a_configuration_error():
    with pytest.raises(ImproperlyConfigured):
        core.get_or_create_quote("300", Decimal("5"), "EUR")


@pytest.mark.parametrize("conf", [
    {"ACCOUNT": GENESIS[:-1] + "4", "NODE_URL": "https://node.example/rpc"},
    {"ACCOUNT": GENESIS},
    {"ACCOUNT": GENESIS, "NODE_URL": "http://node.example/rpc"},
])
def test_bad_configuration_is_refused(conf):
    with override_settings(OSCAR_NANO=conf):
        with pytest.raises(ImproperlyConfigured):
            core.rpc(core.config())


def test_exact_receivable_marks_the_order_paid():
    order, quote = place()
    node = FakeNode(receivable={
        OTHER: {"amount": str(int(quote.amount_raw) + 1)},
        SEND: {"amount": quote.amount_raw, "source": GENESIS},
    })
    assert core.check(quote, node) is True
    order.refresh_from_db()
    quote.refresh_from_db()
    assert quote.block_hash == SEND and order.status == "Paid"
    source = Source.objects.get(order=order)
    assert source.amount_debited == order.total_incl_tax
    assert source.transactions.get().reference == SEND
    assert order.payment_events.filter(event_type__name="Paid", reference=SEND).exists()
    assert node.calls[0][1]["threshold"] == quote.amount_raw


def test_pocketed_payment_is_found_by_its_send_hash_in_raw_history():
    order, quote = place()
    created = int(quote.created.timestamp())
    node = FakeNode(history=[
        {"subtype": "receive", "amount": quote.amount_raw, "link": OTHER, "local_timestamp": str(created - 60)},
        {"subtype": "send", "amount": quote.amount_raw, "link": "C" * 64, "local_timestamp": str(created + 5)},
        {"subtype": "receive", "amount": quote.amount_raw, "link": SEND, "hash": "D" * 64, "local_timestamp": str(created + 5)},
    ])
    assert core.check(quote, node)
    quote.refresh_from_db()
    assert quote.block_hash == SEND
    assert ("account_history", {"account": GENESIS, "count": 200, "raw": "true"}) in node.calls


def test_wrong_amount_leaves_the_order_pending():
    order, quote = place()
    assert core.check(quote, FakeNode(receivable={SEND: {"amount": str(int(quote.amount_raw) - 1)}})) is False
    order.refresh_from_db()
    assert order.status == "Pending" and NanoQuote.objects.get(pk=quote.pk).block_hash is None


def test_one_send_never_pays_two_orders():
    order1, q1 = place("1")
    order2, q2 = place("2")
    NanoQuote.objects.filter(pk=q2.pk).update(amount_raw=q1.amount_raw)  # force equal amounts
    q2.refresh_from_db()
    node = FakeNode(receivable={SEND: {"amount": q1.amount_raw}})
    assert core.check(q1, node)
    assert core.check(q2, node) is False
    order2.refresh_from_db()
    assert order2.status == "Pending"


def test_node_failure_changes_nothing():
    order, quote = place()
    with pytest.raises(NodeError):
        core.check(quote, FakeNode(fail=True))
    order.refresh_from_db()
    assert order.status == "Pending"


def test_paid_quote_is_not_queried_again():
    order, quote = place()
    core.check(quote, FakeNode(receivable={SEND: {"amount": quote.amount_raw}}))
    node = FakeNode(fail=True)
    assert core.check(quote, node) and node.calls == []


def test_late_payment_is_still_recorded():
    order, quote = place()
    NanoQuote.objects.filter(pk=quote.pk).update(expires=timezone.now() - timedelta(hours=1))
    quote.refresh_from_db()
    assert core.check(quote, FakeNode(receivable={SEND: {"amount": quote.amount_raw}}))


def test_status_outside_the_pipeline_leaves_a_note():
    order, quote = place()
    order.status = "Cancelled"
    order.save()
    assert core.check(quote, FakeNode(receivable={SEND: {"amount": quote.amount_raw}}))
    order.refresh_from_db()
    assert order.status == "Cancelled"
    assert SEND in order.notes.get().message


def test_status_view_needs_the_verification_hash(client, monkeypatch):
    order, quote = place()
    base = f"/nano/{order.number}/"
    assert client.get(base + "wrong/").status_code == 404
    url = base + order.verification_hash() + "/"
    body = client.get(url).json()
    assert body["paid"] is False and body["amount_raw"] == quote.amount_raw and body["uri"].startswith("nano:")
    monkeypatch.setattr(core, "rpc", lambda conf=None: FakeNode(fail=True))
    assert client.post(url).status_code == 503
    monkeypatch.setattr(core, "rpc", lambda conf=None: FakeNode(receivable={SEND: {"amount": quote.amount_raw}}))
    body = client.post(url).json()
    assert body["paid"] is True and body["block_hash"] == SEND


def test_template_tag_renders_instructions_then_receipt():
    order, quote = place()
    tpl = Template("{% load oscar_nano %}{% nano_payment order %}")
    html = tpl.render(Context({"order": order}))
    assert quote.account in html and "nano:" in html and order.verification_hash() in html
    core.check(quote, FakeNode(receivable={SEND: {"amount": quote.amount_raw}}))
    assert SEND in tpl.render(Context({"order": order}))


def test_management_command_records_payments(monkeypatch, capsys):
    order, quote = place()
    monkeypatch.setattr("oscar_nano.management.commands.check_nano_payments.rpc",
                        lambda conf=None: FakeNode(receivable={SEND: {"amount": quote.amount_raw}}))
    call_command("check_nano_payments")
    assert "1 payment(s) recorded" in capsys.readouterr().out
    order.refresh_from_db()
    assert order.status == "Paid"
