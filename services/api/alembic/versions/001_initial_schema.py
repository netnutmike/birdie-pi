"""Initial schema — all core tables.

Revision ID: 001
Revises: None
Create Date: 2024-01-01 00:00:00.000000+00:00
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "001"
down_revision: Union[str, None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # --- listeners ---
    op.create_table(
        "listeners",
        sa.Column("id", sa.String(50), primary_key=True),
        sa.Column("location", sa.String(100), nullable=False),
        sa.Column("latitude", sa.Numeric(9, 6), nullable=True),
        sa.Column("longitude", sa.Numeric(9, 6), nullable=True),
        sa.Column(
            "registered_at",
            sa.DateTime,
            nullable=False,
            server_default=sa.text("CURRENT_TIMESTAMP"),
        ),
        sa.Column(
            "last_seen",
            sa.DateTime,
            nullable=False,
            server_default=sa.text("CURRENT_TIMESTAMP"),
        ),
        sa.Column("status", sa.String(20), nullable=False, server_default="active"),
        sa.Column("config", sa.JSON, nullable=True),
    )

    # --- species ---
    op.create_table(
        "species",
        sa.Column("code", sa.String(10), primary_key=True),
        sa.Column("common_name", sa.String(100), nullable=False),
        sa.Column("scientific_name", sa.String(100), nullable=False),
        sa.Column("taxonomy_order", sa.Integer, nullable=True),
    )
    op.create_index("idx_species_common_name", "species", ["common_name"])

    # --- detections ---
    op.create_table(
        "detections",
        sa.Column(
            "id",
            sa.String(36),
            primary_key=True,
            server_default=sa.text("(lower(hex(randomblob(16))))"),
        ),
        sa.Column(
            "listener_id",
            sa.String(50),
            sa.ForeignKey("listeners.id"),
            nullable=False,
        ),
        sa.Column("species_code", sa.String(10), nullable=False),
        sa.Column("common_name", sa.String(100), nullable=False),
        sa.Column("scientific_name", sa.String(100), nullable=False),
        sa.Column("confidence", sa.Numeric(4, 3), nullable=False),
        sa.Column("detected_at", sa.DateTime, nullable=False),
        sa.Column("start_time", sa.Numeric(10, 3), nullable=False),
        sa.Column("end_time", sa.Numeric(10, 3), nullable=False),
        sa.Column("audio_clip_path", sa.String(500), nullable=True),
        sa.Column("spectrogram_path", sa.String(500), nullable=True),
        sa.Column(
            "uploaded_to_birdweather",
            sa.Boolean,
            nullable=True,
            server_default=sa.text("0"),
        ),
        sa.Column(
            "created_at",
            sa.DateTime,
            nullable=False,
            server_default=sa.text("CURRENT_TIMESTAMP"),
        ),
    )
    op.create_index("idx_detections_detected_at", "detections", ["detected_at"])
    op.create_index("idx_detections_species_code", "detections", ["species_code"])
    op.create_index("idx_detections_listener_id", "detections", ["listener_id"])
    op.create_index("idx_detections_confidence", "detections", ["confidence"])

    # --- bird_images ---
    op.create_table(
        "bird_images",
        sa.Column(
            "id",
            sa.String(36),
            primary_key=True,
            server_default=sa.text("(lower(hex(randomblob(16))))"),
        ),
        sa.Column(
            "species_code",
            sa.String(10),
            sa.ForeignKey("species.code"),
            nullable=False,
        ),
        sa.Column("image_url", sa.String(500), nullable=False),
        sa.Column("cached_path", sa.String(500), nullable=True),
        sa.Column("photographer", sa.String(100), nullable=True),
        sa.Column("license", sa.String(50), nullable=True),
        sa.Column("source", sa.String(50), nullable=False),
        sa.Column(
            "cached_at",
            sa.DateTime,
            nullable=False,
            server_default=sa.text("CURRENT_TIMESTAMP"),
        ),
    )
    op.create_index("idx_bird_images_species_code", "bird_images", ["species_code"])

    # --- users ---
    op.create_table(
        "users",
        sa.Column(
            "id",
            sa.String(36),
            primary_key=True,
            server_default=sa.text("(lower(hex(randomblob(16))))"),
        ),
        sa.Column("username", sa.String(50), unique=True, nullable=False),
        sa.Column("email", sa.String(100), unique=True, nullable=False),
        sa.Column("password_hash", sa.String(255), nullable=False),
        sa.Column("role", sa.String(20), nullable=False, server_default="user"),
        sa.Column(
            "created_at",
            sa.DateTime,
            nullable=False,
            server_default=sa.text("CURRENT_TIMESTAMP"),
        ),
        sa.Column("last_login", sa.DateTime, nullable=True),
    )

    # --- api_keys ---
    op.create_table(
        "api_keys",
        sa.Column(
            "id",
            sa.String(36),
            primary_key=True,
            server_default=sa.text("(lower(hex(randomblob(16))))"),
        ),
        sa.Column(
            "user_id",
            sa.String(36),
            sa.ForeignKey("users.id"),
            nullable=False,
        ),
        sa.Column("key_hash", sa.String(255), nullable=False),
        sa.Column("name", sa.String(100), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime,
            nullable=False,
            server_default=sa.text("CURRENT_TIMESTAMP"),
        ),
        sa.Column("expires_at", sa.DateTime, nullable=True),
        sa.Column("last_used", sa.DateTime, nullable=True),
    )
    op.create_index("idx_api_keys_user_id", "api_keys", ["user_id"])

    # --- system_config ---
    op.create_table(
        "system_config",
        sa.Column("key", sa.String(100), primary_key=True),
        sa.Column("value", sa.JSON, nullable=False),
        sa.Column(
            "updated_at",
            sa.DateTime,
            nullable=False,
            server_default=sa.text("CURRENT_TIMESTAMP"),
        ),
    )


def downgrade() -> None:
    op.drop_table("system_config")
    op.drop_table("api_keys")
    op.drop_table("users")
    op.drop_table("bird_images")
    op.drop_table("detections")
    op.drop_table("species")
    op.drop_table("listeners")
