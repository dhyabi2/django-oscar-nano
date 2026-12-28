# django-oscar-nano

Accept **Nano (XNO)** in [django-oscar](https://github.com/django-oscar/django-oscar). Customers pay your own Nano account, and **your own node** confirms each payment. No processor holds the money, and the shop holds no keys.

It works like a bank transfer:

1. At checkout the order is placed, unpaid (status `PENDING_STATUS`), with an **exact XNO amount**. The amount is the order total converted with your price source, rounded up to a millionth of an XNO, plus a small per-order tag below that, so two open orders for the same price still differ.
2. The thank-you page shows the amount, your account and a `nano:` payment URI (`{% nano_payment order %}`). Wallets open the URI with the amount filled in, and it can be shown as a QR code.
3. Your node is asked whether a send of exactly that amount arrived. This happens when the customer presses "I have paid" (a POST to the status view) and from a cron job (`manage.py check_nano_payments`). When it has arrived:
   - the Nano `Source` is debited with the send block's hash as reference;
   - a `Paid` payment event is added;
   - the order moves to `PAID_STATUS`.

   One send block can never pay two orders, because the hash is unique in the database.

Tested with django-oscar 4.2 on Django 5.2 and 6.0.

## Install

```
pip install git+https://github.com/dhyabi2/django-oscar-nano
```

```python
INSTALLED_APPS = [..., "oscar_nano"]

OSCAR_NANO = {
    "ACCOUNT": "nano_1yourshop...",          # receives the payments; checksum verified
    "NODE_URL": "http://127.0.0.1:7076",      # https, or http to a local/private address
    "NODE_HEADERS": {},                       # e.g. an API key for a hosted node
    "PRICE": "myshop.prices.xno_price",       # price(currency) -> Decimal, the price of 1 XNO
    "EXPIRES": 3600,                          # seconds a quote is shown as payable
    "PENDING_STATUS": "Pending payment",      # initial status of a Nano order
    "PAID_STATUS": "Paid",                    # status once paid; must be allowed by your pipeline
}
```

```python
# urls.py
path("nano/", include("oscar_nano.urls")),
```

Run `python manage.py migrate oscar_nano`, then add the mixin to your forked checkout's `PaymentDetailsView`:

```python
from oscar.apps.checkout import views
from oscar_nano.mixins import NanoPaymentMixin

class PaymentDetailsView(NanoPaymentMixin, views.PaymentDetailsView):
    pass
```

Show the instructions on the thank-you page and in the order detail page:

```django
{% load oscar_nano %}
{% nano_payment order %}
```

Check open quotes every minute or so:

```
python manage.py check_nano_payments
```

## The node

The shop needs only two read-only RPC actions, `receivable` and `account_history`. Do not expose wallet actions to it.

A payment is matched in two places, both by the **send** block's hash:

- `receivable`: it arrived and is not pocketed yet;
- raw-mode `account_history`: your wallet already received it.

Only sends seen after the quote was made count.

## Status view

`/nano/<order number>/<order.verification_hash()>/`

- `GET` returns the quote as JSON: `paid`, `block_hash`, `account`, `amount`, `amount_raw`, `uri`, `expires`.
- `POST` asks the node first, and answers 503 if the node is unavailable.

A wrong hash is a 404, so only the customer's own links work.

## Limits

- Refunds are manual: send XNO back from your wallet.
- A payment that arrives after `EXPIRES` is still recorded, because the money did arrive. Cancel stale orders the way you usually do.
- If `PAID_STATUS` is not allowed from the order's current status, the payment is still recorded and a system note is added to the order.

## Tests

```
pip install -e ".[test]"
pytest
```

The tests:

- run a real Oscar order placement with the mixin;
- fake the node;
- check addresses against the genesis account's public key;
- cover exact and wrong amounts, receivable and history, one send for two orders, node failure, late payment, status pipeline refusal, the status view, the template tag and the command.

## License

MIT
