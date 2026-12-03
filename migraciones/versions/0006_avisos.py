"""Avisos de estado: tabla `webhooks` y el aviso pendiente de cada documento.

Revisión: 0006
Anterior: 0005
Fecha: 2026-12-02

Spec docs/specs/envio/01-aviso-de-estado.md. Extensión del fork: Go y Rust no la tienen y sus
INSERT no nombran las columnas nuevas (toman el valor por defecto).

- `webhooks` (nueva): a dónde avisar los cambios de estado de los documentos. Una fila por
  instancia (`cuenta_id` nulo); `cuenta_id` queda para tener, más adelante, uno por token. El
  secreto de la firma va cifrado con Fernet (L6).
- Columnas nuevas en `dtes` (las escribe `core/servicios/avisos.py`): se avisa el **último**
  estado, no la historia.
    `aviso_estado`       NULL (nada que avisar) | pendiente | entregado | fallido
    `aviso_ocurrido_en`  cuándo cambió el estado que se avisa (parte del `event_id`)
    `aviso_intentos`     entregas fallidas seguidas
    `aviso_proximo`      cuándo toca intentar la entrega
    `aviso_motivo`       el último error de entrega
"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None

DDL_SQLITE = [
    """CREATE TABLE webhooks (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    cuenta_id INTEGER,
    url TEXT NOT NULL,
    secreto_cifrado BLOB NOT NULL,
    activo INTEGER NOT NULL DEFAULT 1,
    ultimo_resultado TEXT,
    ultimo_intento_en TEXT,
    creado_en TEXT NOT NULL,
    actualizado_en TEXT NOT NULL,
    CONSTRAINT uq_webhooks_cuenta_id UNIQUE (cuenta_id)
)""",
    "ALTER TABLE dtes ADD COLUMN aviso_estado TEXT",
    "ALTER TABLE dtes ADD COLUMN aviso_ocurrido_en TEXT",
    "ALTER TABLE dtes ADD COLUMN aviso_intentos INTEGER NOT NULL DEFAULT 0",
    "ALTER TABLE dtes ADD COLUMN aviso_proximo TEXT",
    "ALTER TABLE dtes ADD COLUMN aviso_motivo TEXT",
    "CREATE INDEX ix_dtes_aviso_estado_aviso_proximo ON dtes(aviso_estado, aviso_proximo)",
]

COLUMNAS = ["aviso_estado", "aviso_ocurrido_en", "aviso_intentos", "aviso_proximo", "aviso_motivo"]


def upgrade() -> None:
    if op.get_bind().dialect.name == "sqlite":
        for sentencia in DDL_SQLITE:
            op.execute(sentencia)
        return
    op.create_table(
        "webhooks",
        sa.Column("id", sa.BigInteger, primary_key=True, autoincrement=True),
        sa.Column("cuenta_id", sa.BigInteger, comment="Nulo: el webhook de la instancia"),
        sa.Column("url", sa.Text, nullable=False, comment="A dónde se avisan los cambios de estado"),
        sa.Column("secreto_cifrado", sa.LargeBinary, nullable=False, comment="Secreto HMAC cifrado con Fernet"),
        sa.Column("activo", sa.BigInteger, nullable=False, server_default=sa.text("1")),
        sa.Column("ultimo_resultado", sa.Text, comment="Resultado de la última entrega o prueba"),
        sa.Column("ultimo_intento_en", sa.Text),
        sa.Column("creado_en", sa.Text, nullable=False),
        sa.Column("actualizado_en", sa.Text, nullable=False),
        sa.UniqueConstraint("cuenta_id", name="uq_webhooks_cuenta_id"),
        comment="Webhook de avisos de estado (docs/specs/envio/01-aviso-de-estado.md)",
    )
    op.add_column("dtes", sa.Column("aviso_estado", sa.Text, comment="pendiente | entregado | fallido"))
    op.add_column("dtes", sa.Column("aviso_ocurrido_en", sa.Text))
    op.add_column("dtes", sa.Column("aviso_intentos", sa.BigInteger, nullable=False, server_default=sa.text("0")))
    op.add_column("dtes", sa.Column("aviso_proximo", sa.Text))
    op.add_column("dtes", sa.Column("aviso_motivo", sa.Text))
    op.create_index("ix_dtes_aviso_estado_aviso_proximo", "dtes", ["aviso_estado", "aviso_proximo"])


def downgrade() -> None:
    op.drop_index("ix_dtes_aviso_estado_aviso_proximo", table_name="dtes")
    for columna in reversed(COLUMNAS):
        op.execute(f"ALTER TABLE dtes DROP COLUMN {columna}")
    op.drop_table("webhooks")
