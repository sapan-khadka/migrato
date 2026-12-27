import argparse
import random
from datetime import datetime, timedelta
from decimal import Decimal
from pathlib import Path

from dotenv import dotenv_values
from faker import Faker
from sqlalchemy import (
    URL,
    MetaData,
    Table,
    create_engine,
    func,
    select,
)

ROOT = Path(__file__).resolve().parents[3]


def generate(seed=42, scale=1):
    rng = random.Random(seed)
    fake = Faker("en_US")
    fake.seed_instance(seed)

    base = datetime(2024, 1, 1)

    people = []
    vehicles = []
    citations = []
    payments = []
    permits = []

    def dollars(cents):
        return Decimal(cents) / Decimal(100)

    for i in range(1, 1000 * scale + 1):
        first = fake.first_name().split()[0]
        last = fake.last_name().split()[0]

        people.append(
            {
                "prs_no": i,
                "nm_full": f"{first} {last}",
                "eml_addr": f"person{i}@example.test",
                "created_on": base,
            }
        )

    for i in range(1, 1500 * scale + 1):
        vehicles.append(
            {
                "veh_no": i,
                "prs_ref": rng.randint(1, len(people)),
                "plate_txt": f"M{i:08d}",
                "plate_state": rng.choice(["MO", "IL", "KY", "AR", "TN"]),
            }
        )

    statuses = (
        ["paid"] * (1500 * scale)
        + ["partial"] * (500 * scale)
        + ["open"] * (1200 * scale)
        + ["void"] * (300 * scale)
    )
    rng.shuffle(statuses)

    extra_payments = 500 * scale

    for i, status in enumerate(statuses, start=1):
        assessed = rng.choice([2500, 3500, 5000, 7500, 10000, 15000])

        adjustment = rng.choice([0, 0, 500, 1000])
        issued = base + timedelta(days=rng.randint(0, 365))

        if status == "void":
            adjustment = assessed

        net = assessed - adjustment
        paid = 0

        if status == "paid":
            paid = net
        elif status == "partial":
            paid = rng.randint(1, net - 1)

        code = 2 if status == "void" else 1 if status == "paid" else 0

        citations.append(
            {
                "vio_no": i,
                "veh_ref": rng.randint(1, len(vehicles)),
                "issued_on": issued,
                "ass_amt": dollars(assessed),
                "adj_amt": dollars(adjustment),
                "stat_cd": code,
            }
        )

        if paid:
            amounts = [paid]

            if status == "paid" and extra_payments > 0 and paid > 1:
                first = rng.randint(1, paid - 1)
                amounts = [first, paid - first]
                extra_payments -= 1

            for j, amount in enumerate(amounts):
                payments.append(
                    {
                        "pmt_no": len(payments) + 1,
                        "vio_ref": i,
                        "pmt_amt": dollars(amount),
                        "paid_on": issued + timedelta(days=j + 1),
                    }
                )

    for i in range(1, 1500 * scale + 1):
        start = base.date() + timedelta(days=rng.randint(0, 365))

        permits.append(
            {
                "permit_no": i,
                "veh_ref": rng.randint(1, len(vehicles)),
                "permit_kind": rng.choice(["STUDENT", "STAFF", "VISITOR"]),
                "starts_on": start,
                "exp_dt": start + timedelta(days=180),
            }
        )

    return {
        "tbl_prk_person": people,
        "tbl_prk_veh": vehicles,
        "tbl_prk_vio": citations,
        "tbl_prk_pmt": payments,
        "tbl_prk_permit": permits,
    }


def seed_database(seed, scale):
    config = dotenv_values(ROOT / ".env")

    if (
        config["MYSQL_DATABASE"] != "legacy_parking"
        or config["POSTGRES_DB"] != "modern_parking"
    ):
        raise RuntimeError("Unexpected database names.")

    source = create_engine(
        URL.create(
            "mysql+pymysql",
            username=config["MYSQL_USER"],
            password=config["MYSQL_PASSWORD"],
            host="127.0.0.1",
            port=int(config["MYSQL_PORT"]),
            database=config["MYSQL_DATABASE"],
        )
    )

    target = create_engine(
        URL.create(
            "postgresql+psycopg",
            username=config["POSTGRES_USER"],
            password=config["POSTGRES_PASSWORD"],
            host="127.0.0.1",
            port=int(config["POSTGRES_PORT"]),
            database=config["POSTGRES_DB"],
        )
    )

    data = generate(seed, scale)

    try:
        with target.connect() as conn:
            for name in [
                "account_holders",
                "registered_vehicles",
                "citations",
                "transactions",
                "parking_passes",
            ]:
                table = Table(name, MetaData(), autoload_with=conn)

                count = conn.scalar(select(func.count()).select_from(table))

                if count:
                    raise RuntimeError(f"Target table {name} is not empty.")

        with source.begin() as conn:
            tables = {}

            for name in data:
                table = Table(name, MetaData(), autoload_with=conn)
                tables[name] = table

                count = conn.scalar(select(func.count()).select_from(table))

                if count:
                    raise RuntimeError(f"Source table {name} is not empty.")

            for name, records in data.items():
                for start in range(0, len(records), 1000):
                    conn.execute(
                        tables[name].insert(),
                        records[start : start + 1000],
                    )

        print("Synthetic dataset committed successfully.")

        for name, records in data.items():
            print(f"{name}: {len(records):,}")

        print(
            "Total records:",
            f"{sum(map(len, data.values())):,}",
        )
        print(f"Seed: {seed}")
        print(f"Scale: {scale}")

    finally:
        source.dispose()
        target.dispose()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--scale", type=int, default=1)
    args = parser.parse_args()

    if args.scale not in (1, 10, 100):
        parser.error("Scale must be 1, 10, or 100.")

    seed_database(args.seed, args.scale)
