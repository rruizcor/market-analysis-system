"""Initial schema: buyer requests and seller offers

Revision ID: 0001
Revises:
Create Date: 2026-07-26
"""
from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0001"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "buyer_requests",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("buyer_id", sa.String(64), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("fulfilled", sa.Boolean(), nullable=False),
        sa.Column("item_id", sa.String(36), nullable=False),
        sa.Column("item_title", sa.String(512), nullable=False),
        sa.Column("item_keywords", sa.JSON(), nullable=False),
        sa.Column("item_brand", sa.String(64), nullable=True),
        sa.Column("item_category", sa.String(64), nullable=True),
        sa.Column("item_size", sa.String(16), nullable=True),
        sa.Column("item_color", sa.String(32), nullable=True),
        sa.Column("item_condition_floor", sa.String(32), nullable=False),
        sa.Column("item_max_price_cents", sa.Integer(), nullable=True),
        sa.Column("item_max_price_currency", sa.String(3), nullable=True),
        sa.Column("item_reference_price_cents", sa.Integer(), nullable=True),
        sa.Column("item_reference_price_currency", sa.String(3), nullable=True),
        sa.Column("item_quantity", sa.Integer(), nullable=False),
        sa.Column("item_source", sa.String(32), nullable=False),
        sa.Column("item_source_url", sa.Text(), nullable=True),
    )
    op.create_index("ix_buyer_requests_buyer_id", "buyer_requests", ["buyer_id"])
    op.create_index("ix_buyer_requests_expires_at", "buyer_requests", ["expires_at"])
    op.create_index("ix_buyer_requests_fulfilled", "buyer_requests", ["fulfilled"])
    # Seller-side matching queries open requests by item and by attribute.
    op.create_index("ix_buyer_requests_item_id", "buyer_requests", ["item_id"])
    op.create_index("ix_buyer_requests_item_brand", "buyer_requests", ["item_brand"])
    op.create_index("ix_buyer_requests_item_category", "buyer_requests", ["item_category"])
    op.create_index("ix_buyer_requests_item_size", "buyer_requests", ["item_size"])

    op.create_table(
        "seller_offers",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("request_id", sa.String(36), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("seller_id", sa.String(64), nullable=False),
        sa.Column("seller_display_name", sa.String(128), nullable=False),
        sa.Column("seller_platform", sa.String(32), nullable=False),
        sa.Column("seller_rating", sa.Float(), nullable=True),
        sa.Column("seller_sales_count", sa.Integer(), nullable=True),
        sa.Column("seller_verified", sa.Boolean(), nullable=False),
        sa.Column("title", sa.String(512), nullable=False),
        sa.Column("price_cents", sa.Integer(), nullable=False),
        sa.Column("price_currency", sa.String(3), nullable=False),
        sa.Column("shipping_cents", sa.Integer(), nullable=False),
        sa.Column("shipping_currency", sa.String(3), nullable=False),
        sa.Column("condition", sa.String(32), nullable=False),
        sa.Column("brand", sa.String(64), nullable=True),
        sa.Column("size", sa.String(16), nullable=True),
        sa.Column("color", sa.String(32), nullable=True),
        sa.Column("url", sa.Text(), nullable=True),
        sa.Column("image_url", sa.Text(), nullable=True),
        sa.Column("message", sa.Text(), nullable=True),
        sa.ForeignKeyConstraint(["request_id"], ["buyer_requests.id"], ondelete="CASCADE"),
    )
    op.create_index("ix_seller_offers_request_id", "seller_offers", ["request_id"])
    op.create_index("ix_seller_offers_status", "seller_offers", ["status"])
    op.create_index("ix_seller_offers_expires_at", "seller_offers", ["expires_at"])
    op.create_index("ix_seller_offers_seller_id", "seller_offers", ["seller_id"])


def downgrade() -> None:
    op.drop_table("seller_offers")
    op.drop_table("buyer_requests")
