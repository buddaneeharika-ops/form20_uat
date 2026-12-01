"""
Form 20 Database Insertion Script

Pushes validated clean Form 20 booth data into RDS PostgreSQL (public.form_20).
"""

import os
import sys
from pathlib import Path
import psycopg2
import pandas as pd
from dotenv import load_dotenv

# Load .env
load_dotenv(Path(__file__).parent / ".env")

DB_HOST = os.getenv("DB_HOST")
DB_PORT = int(os.getenv("DB_PORT", "5432"))
DB_NAME = os.getenv("DB_NAME")
DB_USER = os.getenv("DB_USER")
DB_PASSWORD = os.getenv("DB_PASSWORD")

INPUT_CSV = os.getenv("INPUT_CSV_FILE", "./Data/KL_2024_GE.csv")


def insert_form20(csv_path: str = None):
    if not all([DB_HOST, DB_NAME, DB_USER, DB_PASSWORD]):
        print("Error: Missing required database environment variables (DB_HOST, DB_NAME, DB_USER, DB_PASSWORD).")
        return 1
    target_csv = Path(csv_path or INPUT_CSV)
    if not target_csv.exists():
        print(f"Error: File not found at {target_csv}")
        return 1

    print(f"Connecting to {DB_NAME} on {DB_HOST} as {DB_USER}...")
    conn = psycopg2.connect(
        host=DB_HOST,
        port=DB_PORT,
        dbname=DB_NAME,
        user=DB_USER,
        password=DB_PASSWORD
    )
    cur = conn.cursor()

    df = pd.read_csv(target_csv)
    print(f"Loaded {len(df)} rows from {target_csv.name}")

    # Extract metadata from data
    state = str(df['State_abb'].iloc[0]).strip().upper()
    year = int(df['Election Year'].iloc[0])
    e_type = str(df['Election Type'].iloc[0]).strip().upper()
    ac_list = df['AC'].unique().tolist()

    print(f"Election: {state} {year} {e_type} | AC(s): {ac_list}")

    # Fetch el_id from election table
    cur.execute(
        "SELECT el_id FROM public.election WHERE el_year = %s AND el_type = %s",
        (year, e_type)
    )
    res = cur.fetchone()
    if not res:
        print(f"Error: No election record found in public.election for year {year} type {e_type}")
        conn.close()
        return 1
    el_id = res[0]
    print(f"Resolved el_id = {el_id}")

    # Check existing rows to prevent unwanted duplicate loads
    cur.execute(
        "SELECT count(*) FROM public.form_20 WHERE el_id = %s AND state_abb = %s AND ac_no = ANY(%s)",
        (el_id, state, [int(ac) for ac in ac_list])
    )
    existing_count = cur.fetchone()[0]
    if existing_count > 0:
        print(f"Warning: Found {existing_count} existing rows in public.form_20 for this election and AC(s).")
        response = input("Do you want to proceed inserting (p) or cancel (c)? [p/c]: ").strip().lower()
        if response != 'p':
            print("Cancelled insertion.")
            conn.close()
            return 0

    insert_query = """
        INSERT INTO public.form_20 (
            el_id, state_abb, ac_no, booth_no, booth_name, party_abb, ca_full_name, votes, booth_rank
        ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
    """

    records = [
        (
            el_id,
            str(row['State_abb']).strip().upper(),
            int(row['AC']),
            str(row['Booth']),
            str(row['Booth_Name']) if pd.notna(row.get('Booth_Name')) else '',
            str(row['org_abb']).strip(),
            str(row['Candidate_Name']).strip(),
            int(row['Votes']),
            int(row['Rank_Booth_Wise'])
        )
        for _, row in df.iterrows()
    ]

    batch_size = 10000
    total_inserted = 0
    for i in range(0, len(records), batch_size):
        chunk = records[i:i + batch_size]
        cur.executemany(insert_query, chunk)
        conn.commit()
        total_inserted += len(chunk)
        print(f"  Inserted {total_inserted:,} / {len(records):,} rows...")

    # Post-insert verification
    cur.execute(
        "SELECT count(*) FROM public.form_20 WHERE el_id = %s AND state_abb = %s AND ac_no = ANY(%s)",
        (el_id, state, [int(ac) for ac in ac_list])
    )
    new_count = cur.fetchone()[0]
    print(f"\n[Verification] Total rows in public.form_20 for AC(s) {ac_list}: {new_count:,}")

    cur.close()
    conn.close()
    print("Database insertion finished successfully!")
    return 0


if __name__ == "__main__":
    file_arg = sys.argv[1] if len(sys.argv) > 1 else None
    sys.exit(insert_form20(file_arg))
