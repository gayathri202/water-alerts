"""Hyderabad water shutdown alerts.

Watches news feeds that carry HMWSSB (Hyderabad water board) shutdown notices,
turns each notice into structured data, and works out who to warn and when.
Delivery (Telegram, WhatsApp, web page, SMS...) is a pluggable layer: see
``wateralerts.notify``.
"""

__version__ = "0.1.0"
