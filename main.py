"""REST API for utility payment records."""

from contextlib import closing
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path
import sqlite3

from fastapi import FastAPI, HTTPException, Response, status
from pydantic import BaseModel, Field


DB_PATH = Path(__file__).with_name("payments.db")
app = FastAPI(title="Коммунальные платежи", version="1.0.0")


class PaymentInput(BaseModel):
    account_number: str = Field(min_length=1, max_length=50, examples=["12345"])
    service: str = Field(min_length=1, max_length=100, examples=["Электроэнергия"])
    period: str = Field(pattern=r"^\d{4}-(0[1-9]|1[0-2])$", examples=["2026-12"])
    consumption: Decimal = Field(ge=0, examples=["120.5"])
    tariff: Decimal = Field(ge=0, examples=["5.25"])


class Payment(PaymentInput):
    id: int
    amount: Decimal


class PaymentAmount(BaseModel):
    payment_id: int
    amount: Decimal


def connect() -> sqlite3.Connection:
    connection = sqlite3.connect(DB_PATH)
    connection.row_factory = sqlite3.Row
    return connection


def init_db() -> None:
    with closing(connect()) as connection:
        with connection:
            connection.execute("""
                CREATE TABLE IF NOT EXISTS payments (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    account_number TEXT NOT NULL,
                    service TEXT NOT NULL,
                    period TEXT NOT NULL,
                    consumption TEXT NOT NULL,
                    tariff TEXT NOT NULL,
                    amount TEXT NOT NULL
                )
            """)


def calculate_amount(data: PaymentInput) -> Decimal:
    return (data.consumption * data.tariff).quantize(
        Decimal("0.01"), rounding=ROUND_HALF_UP
    )


def payment_from_row(row: sqlite3.Row) -> Payment:
    return Payment(**dict(row))


def get_payment_or_404(payment_id: int) -> Payment:
    with closing(connect()) as connection:
        row = connection.execute(
            "SELECT * FROM payments WHERE id = ?", (payment_id,)
        ).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail="Платёж не найден")
    return payment_from_row(row)


init_db()


@app.get("/")
def root() -> dict[str, str]:
    return {"message": "API коммунальных платежей работает", "docs": "/docs"}


@app.post("/payments", response_model=Payment, status_code=status.HTTP_201_CREATED)
def create_payment(data: PaymentInput) -> Payment:
    amount = calculate_amount(data)
    with closing(connect()) as connection:
        with connection:
            cursor = connection.execute(
                """INSERT INTO payments
                   (account_number, service, period, consumption, tariff, amount)
                   VALUES (?, ?, ?, ?, ?, ?)""",
                (
                    data.account_number, data.service, data.period,
                    str(data.consumption), str(data.tariff), str(amount),
                ),
            )
            payment_id = cursor.lastrowid
    return get_payment_or_404(payment_id)


@app.get("/payments", response_model=list[Payment])
def list_payments(account_number: str | None = None) -> list[Payment]:
    with closing(connect()) as connection:
        if account_number is None:
            rows = connection.execute("SELECT * FROM payments ORDER BY id").fetchall()
        else:
            rows = connection.execute(
                "SELECT * FROM payments WHERE account_number = ? ORDER BY id",
                (account_number,),
            ).fetchall()
    return [payment_from_row(row) for row in rows]


@app.get("/payments/{payment_id}", response_model=Payment)
def read_payment(payment_id: int) -> Payment:
    return get_payment_or_404(payment_id)


@app.get("/payments/{payment_id}/amount", response_model=PaymentAmount)
def read_payment_amount(payment_id: int) -> PaymentAmount:
    payment = get_payment_or_404(payment_id)
    return PaymentAmount(payment_id=payment.id, amount=payment.amount)


@app.put("/payments/{payment_id}", response_model=Payment)
def update_payment(payment_id: int, data: PaymentInput) -> Payment:
    get_payment_or_404(payment_id)
    amount = calculate_amount(data)
    with closing(connect()) as connection:
        with connection:
            connection.execute(
                """UPDATE payments SET account_number = ?, service = ?, period = ?,
                   consumption = ?, tariff = ?, amount = ? WHERE id = ?""",
                (
                    data.account_number, data.service, data.period,
                    str(data.consumption), str(data.tariff), str(amount), payment_id,
                ),
            )
    return get_payment_or_404(payment_id)


@app.delete("/payments/{payment_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_payment(payment_id: int) -> Response:
    with closing(connect()) as connection:
        with connection:
            cursor = connection.execute(
                "DELETE FROM payments WHERE id = ?", (payment_id,)
            )
    if cursor.rowcount == 0:
        raise HTTPException(status_code=404, detail="Платёж не найден")
    return Response(status_code=status.HTTP_204_NO_CONTENT)
