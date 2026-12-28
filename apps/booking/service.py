"""The booking application's adapter. It runs in its own container, next to its own database."""
import os
from rejoinguard.adapters.booking import BookingAdapter
from rejoinguard.adapters.http_server import create_adapter_app
from rejoinguard.db.engine import connect

app = create_adapter_app(BookingAdapter(connect(os.environ["BOOKING_DB"])),
                         os.environ["ADAPTER_SECRET"])
