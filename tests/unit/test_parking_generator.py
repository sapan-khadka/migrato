from collections import defaultdict
from decimal import Decimal

from examples.parking.fixtures.generate import generate


def test_record_counts():
    data = generate(seed=42, scale=1)

    assert len(data["tbl_prk_person"]) == 1000
    assert len(data["tbl_prk_veh"]) == 1500
    assert len(data["tbl_prk_vio"]) == 3500
    assert len(data["tbl_prk_pmt"]) == 2500
    assert len(data["tbl_prk_permit"]) == 1500
    assert sum(map(len, data.values())) == 10000


def test_reproducibility():
    assert generate(seed=42) == generate(seed=42)


def test_different_seeds():
    assert generate(seed=42) != generate(seed=43)


def test_relationship_integrity():
    data = generate()

    people = {row["prs_no"] for row in data["tbl_prk_person"]}

    vehicles = {row["veh_no"] for row in data["tbl_prk_veh"]}

    citations = {row["vio_no"] for row in data["tbl_prk_vio"]}

    assert all(row["prs_ref"] in people for row in data["tbl_prk_veh"])

    assert all(row["veh_ref"] in vehicles for row in data["tbl_prk_vio"])

    assert all(row["vio_ref"] in citations for row in data["tbl_prk_pmt"])

    assert all(row["veh_ref"] in vehicles for row in data["tbl_prk_permit"])


def test_financial_consistency():
    data = generate()
    payments = defaultdict(Decimal)

    for row in data["tbl_prk_pmt"]:
        assert row["pmt_amt"] > 0
        payments[row["vio_ref"]] += row["pmt_amt"]

    for row in data["tbl_prk_vio"]:
        assessed = row["ass_amt"]
        adjustment = row["adj_amt"]
        paid = payments[row["vio_no"]]

        balance = assessed - adjustment - paid

        assert 0 <= adjustment <= assessed
        assert balance >= 0

        if row["stat_cd"] == 0:
            assert balance > 0

        elif row["stat_cd"] == 1:
            assert balance == 0
            assert paid > 0

        elif row["stat_cd"] == 2:
            assert adjustment == assessed
            assert paid == 0

        else:
            raise AssertionError("Unknown status")


def test_unique_identifiers():
    data = generate()

    keys = {
        "tbl_prk_person": "prs_no",
        "tbl_prk_veh": "veh_no",
        "tbl_prk_vio": "vio_no",
        "tbl_prk_pmt": "pmt_no",
        "tbl_prk_permit": "permit_no",
    }

    for table, key in keys.items():
        records = data[table]
        identifiers = {row[key] for row in records}
        assert len(identifiers) == len(records)


def test_permit_dates():
    data = generate()

    assert all(row["exp_dt"] >= row["starts_on"] for row in data["tbl_prk_permit"])
