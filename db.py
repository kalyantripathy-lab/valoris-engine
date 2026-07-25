import os
import psycopg2
from psycopg2.extras import execute_values
import json
from datetime import datetime

DATABASE_URL = os.environ.get("DATABASE_URL")


def get_connection():
    if not DATABASE_URL:
        raise ValueError("DATABASE_URL environment variable not set")
    return psycopg2.connect(DATABASE_URL)


def init_schema():
    """
    Create tables if they do not exist.
    Safe to run on every startup.
    """
    conn = get_connection()
    cur = conn.cursor()

    cur.execute("""
        CREATE TABLE IF NOT EXISTS deals (
            deal_id SERIAL PRIMARY KEY,
            deal_name TEXT NOT NULL,
            company_a_name TEXT,
            company_b_name TEXT,
            created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            status TEXT NOT NULL DEFAULT 'diagnostic_complete',
            combined_total NUMERIC(18,2),
            overlap_spend NUMERIC(18,2),
            path1_count INTEGER,
            path2_count INTEGER
        );
    """)

    cur.execute("""
        CREATE TABLE IF NOT EXISTS canonical_vendors (
            vendor_id SERIAL PRIMARY KEY,
            canonical_name TEXT NOT NULL UNIQUE,
            l0_category TEXT,
            l1_system_category TEXT,
            l2_function TEXT,
            tier SMALLINT,
            dependency_group TEXT,
            dependency_order INTEGER,
            category_confidence SMALLINT DEFAULT 1,
            created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            last_seen_at TIMESTAMPTZ NOT NULL DEFAULT now()
        );
    """)

    cur.execute("""
        CREATE TABLE IF NOT EXISTS deal_vendor_links (
            link_id SERIAL PRIMARY KEY,
            deal_id INTEGER NOT NULL REFERENCES deals(deal_id),
            entity_company CHAR(1) NOT NULL CHECK (entity_company IN ('A','B')),
            canonical_name TEXT NOT NULL,
            net_spend NUMERIC(18,2) NOT NULL,
            txn_count INTEGER NOT NULL,
            l1_category TEXT,
            tier SMALLINT,
            created_at TIMESTAMPTZ NOT NULL DEFAULT now()
        );
    """)

    cur.execute("""
        CREATE TABLE IF NOT EXISTS overlap_results (
            overlap_id SERIAL PRIMARY KEY,
            deal_id INTEGER NOT NULL REFERENCES deals(deal_id),
            path TEXT NOT NULL CHECK (path IN ('path1','path2')),
            l1_category TEXT,
            tier SMALLINT,
            dependency_group TEXT,
            dependency_order INTEGER,
            vendor_or_category TEXT,
            spend_company_a NUMERIC(18,2),
            spend_company_b NUMERIC(18,2),
            combined_spend NUMERIC(18,2) NOT NULL,
            action TEXT,
            gate_note TEXT,
            sequence_rank INTEGER,
            created_at TIMESTAMPTZ NOT NULL DEFAULT now()
        );
    """)

    conn.commit()
    cur.close()
    conn.close()


def write_deal(result, file_a_name, file_b_name):
    """
    Write a completed diagnostic run to Postgres.
    Returns the deal_id for reference.
    """
    if result.get("status") != "RECONCILED":
        return None

    conn = get_connection()
    cur = conn.cursor()

    try:
        # 1. Insert deal record
        cur.execute("""
            INSERT INTO deals
                (deal_name, company_a_name, company_b_name, combined_total,
                 overlap_spend, path1_count, path2_count)
            VALUES (%s, %s, %s, %s, %s, %s, %s)
            RETURNING deal_id
        """, (
            f"{file_a_name} x {file_b_name}",
            file_a_name,
            file_b_name,
            result["control"]["combined_total"],
            result["overlap_summary"]["total_overlap_spend"],
            result["overlap_summary"]["path1_count"],
            result["overlap_summary"]["path2_count"],
        ))
        deal_id = cur.fetchone()[0]

        # 2. Upsert canonical vendors and write deal vendor links
        for vendor in result.get("top_vendors_a", []):
            _upsert_vendor(cur, vendor)
            cur.execute("""
                INSERT INTO deal_vendor_links
                    (deal_id, entity_company, canonical_name, net_spend, txn_count, l1_category, tier)
                VALUES (%s, %s, %s, %s, %s, %s, %s)
            """, (
                deal_id, "A",
                vendor["Vendor_Norm"],
                vendor["Net_Spend"],
                vendor["Txn"],
                vendor.get("L1", ""),
                vendor.get("Tier") or None,
            ))

        for vendor in result.get("top_vendors_b", []):
            _upsert_vendor(cur, vendor)
            cur.execute("""
                INSERT INTO deal_vendor_links
                    (deal_id, entity_company, canonical_name, net_spend, txn_count, l1_category, tier)
                VALUES (%s, %s, %s, %s, %s, %s, %s)
            """, (
                deal_id, "B",
                vendor["Vendor_Norm"],
                vendor["Net_Spend"],
                vendor["Txn"],
                vendor.get("L1", ""),
                vendor.get("Tier") or None,
            ))

        # 3. Write Path 1 overlaps
        for item in result.get("path1_overlaps", []):
            cur.execute("""
                INSERT INTO overlap_results
                    (deal_id, path, l1_category, tier, dependency_group,
                     dependency_order, vendor_or_category, spend_company_a,
                     spend_company_b, combined_spend, action, gate_note, sequence_rank)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            """, (
                deal_id, "path1",
                item.get("L1_Category"),
                item.get("Tier"),
                item.get("Dependency_Group"),
                item.get("Dependency_Order"),
                item.get("Vendor"),
                item.get("Spend_Company_A"),
                item.get("Spend_Company_B"),
                item.get("Combined_Spend"),
                item.get("Action"),
                item.get("Gate_Note"),
                item.get("Sequence_Rank"),
            ))

        # 4. Write Path 2 overlaps
        for item in result.get("path2_overlaps", []):
            cur.execute("""
                INSERT INTO overlap_results
                    (deal_id, path, l1_category, tier, dependency_group,
                     dependency_order, vendor_or_category, spend_company_a,
                     spend_company_b, combined_spend, action, gate_note, sequence_rank)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            """, (
                deal_id, "path2",
                item.get("L1_Category"),
                item.get("Tier"),
                item.get("Dependency_Group"),
                item.get("Dependency_Order"),
                item.get("L1_Category"),
                item.get("Spend_Company_A"),
                item.get("Spend_Company_B"),
                item.get("Combined_Spend"),
                item.get("Action"),
                item.get("Gate_Note"),
                item.get("Sequence_Rank"),
            ))

        conn.commit()
        return deal_id

    except Exception as e:
        conn.rollback()
        raise e
    finally:
        cur.close()
        conn.close()


def _upsert_vendor(cur, vendor):
    """
    Insert vendor into canonical_vendors if not exists.
    Update last_seen_at if it does.
    """
    cur.execute("""
        INSERT INTO canonical_vendors
            (canonical_name, l1_system_category, tier)
        VALUES (%s, %s, %s)
        ON CONFLICT (canonical_name) DO UPDATE
            SET last_seen_at = now()
    """, (
        vendor["Vendor_Norm"],
        vendor.get("L1", ""),
        vendor.get("Tier") or None,
    ))


def get_deal_history():
    """
    Return all deals from Postgres for the history endpoint.
    """
    conn = get_connection()
    cur = conn.cursor()
    cur.execute("""
        SELECT deal_id, deal_name, company_a_name, company_b_name,
               created_at, combined_total, overlap_spend, path1_count, path2_count
        FROM deals
        ORDER BY created_at DESC
        LIMIT 50
    """)
    rows = cur.fetchall()
    cur.close()
    conn.close()

    return [
        {
            "deal_id": r[0],
            "deal_name": r[1],
            "company_a": r[2],
            "company_b": r[3],
            "run_at": r[4].isoformat() if r[4] else None,
            "combined_total": float(r[5]) if r[5] else None,
            "overlap_spend": float(r[6]) if r[6] else None,
            "path1_count": r[7],
            "path2_count": r[8],
        }
        for r in rows
    ]


def get_vendor_count():
    """
    Return count of canonical vendors in the database.
    """
    conn = get_connection()
    cur = conn.cursor()
    cur.execute("SELECT COUNT(*) FROM canonical_vendors")
    count = cur.fetchone()[0]
    cur.close()
    conn.close()
    return count
