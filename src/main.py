"""Rewear - application entry point.

A sourcing agent for secondhand clothing: buyers hand over a wishlist, the
agent searches resale marketplaces for the same or comparable items, and human
resellers can bid against those results through the same ranking pipeline.
"""
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from config.settings import get_settings
from src.api.routes import auth, health, offers, orders, sourcing, wishlist
from src.core.logging import configure_logging

settings = get_settings()
configure_logging(settings.log_level)

# Refuse to start a production deployment with development secrets. A default
# JWT key means anyone can mint a token for any account.
_insecure = settings.get_insecure_defaults()
if settings.is_production() and _insecure:
    raise RuntimeError(
        "refusing to start in production with insecure settings: "
        + ", ".join(_insecure)
    )

app = FastAPI(
    title="Rewear",
    description=(
        "Wishlist-driven sourcing across secondhand marketplaces, with a "
        "reseller bidding layer."
    ),
    version="0.1.0",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(auth.router)
app.include_router(health.router)
app.include_router(wishlist.router)
app.include_router(sourcing.router)
app.include_router(offers.router)
app.include_router(orders.router)
