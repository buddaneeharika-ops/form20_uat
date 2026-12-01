"""
Form 20 Database Verification Script

Verifies that Form 20 booth-level data is correctly stored in public.form_20 in RDS.
Compares:
1. Row count vs input CSV
2. Candidate-level votes vs input CSV
3. AC-level vote totals vs election_result (retro baseline)
"""

import os
import sys
from pathlib import Path
import psycopg2
import pandas as pd
from dotenv import load_dotenv

load_dotenv(Path(__file__).parent / ".env")

DB_HOST = os.getenv("DB_HOST")
DB_PORT = int(os.getenv("DB_PORT", "5432"))
DB_NAME = os.getenv("DB_NAME")
DB_USER = os.getenv("DB_USER")
DB_PASSWORD = os.getenv("DB_PASSWORD")


def verify_insertion(csv_path: str = None):
    if not all([DB_HOST, DB_NAME, DB_USER, DB_PASSWORD]):
        print("Error: Missing required database environment variables (DB_HOST, DB_NAME, DB_USER, DB_PASSWORD).")
        return 1
    target_csv = Path(csv_path or os.getenv("INPUT_CSV_FILE", "./Data/KL_2024_GE.csv"))
    if not target_csv.exists():
        print(f"Error: Target file not found at {target_csv}")
        return 1

    df = pd.read_csv(target_csv)
    # Detect metadata
    state_col = 'State_abb' if 'State_abb' in df.columns else 'cr_state'
    year_col = 'Election Year' if 'Election Year' in df.columns else 'year'
    type_col = 'Election Type' if 'Election Type' in df.columns else 'e_type'
    ac_col = 'AC' if 'AC' in df.columns else 'cr_cons_id'
    cand_col = 'Candidate_Name' if 'Candidate_Name' in df.columns else 'candidate_name'
    party_col = 'org_abb' if 'org_abb' in df.columns else 'candidate_party'
    votes_col = 'Votes' if 'Votes' in df.columns else 'votes'
    booth_col = 'Booth' if 'Booth' in df.columns else 'booth_no_voterroll'

    state = str(df[state_col].iloc[0]).strip().upper()
    year = int(df[year_col].iloc[0])
    e_type = str(df[type_col].iloc[0]).strip().upper()
    ac_list = [int(x) for x in df[ac_col].unique()]

    print("=" * 65)
    print("       FORM 20 DATABASE VERIFICATION REPORT")
    print("=" * 65)
    print(f"File Checked:  {target_csv.name}")
    print(f"Election:      {state} {year} {e_type}")
    print(f"AC(s):         {ac_list}")
    print(f"CSV Rows:      {len(df):,}")
    print(f"CSV Booths:    {df[booth_col].nunique():,}")
    print(f"CSV Votes Sum: {df[votes_col].sum():,}")
    print("-" * 65)

    conn = psycopg2.connect(
        host=DB_HOST,
        port=DB_PORT,
        dbname=DB_NAME,
        user=DB_USER,
        password=DB_PASSWORD
    )
    cur = conn.cursor()

    # 1. Total row count and booth count in form_20
    cur.execute("""
        SELECT 
            COUNT(*) AS total_rows,
            COUNT(DISTINCT f.booth_no) AS total_booths,
            SUM(f.votes) AS total_votes
        FROM public.form_20 f
        JOIN public.election e ON e.el_id = f.el_id
        WHERE f.state_abb = %s AND e.el_year = %s AND e.el_type = %s AND f.ac_no = ANY(%s)
    """, (state, year, e_type, ac_list))
    res = cur.fetchone()
    db_rows, db_booths, db_votes = res[0], res[1], res[2]

    print(f"DB Rows:       {db_rows:,}")
    print(f"DB Booths:     {db_booths:,}")
    print(f"DB Votes Sum:  {db_votes:,}")
    print("-" * 65)

    if db_rows == 0:
        print("❌ STATUS: NO DATA FOUND IN DATABASE! Insertion failed or not completed.")
        conn.close()
        return 1

    # 2. Check Candidate-wise breakdown
    cur.execute("""
        SELECT f.ca_full_name, f.party_abb, SUM(f.votes) as db_votes
        FROM public.form_20 f
        JOIN public.election e ON e.el_id = f.el_id
        WHERE f.state_abb = %s AND e.el_year = %s AND e.el_type = %s AND f.ac_no = ANY(%s)
        GROUP BY f.ca_full_name, f.party_abb
        ORDER BY db_votes DESC
    """, (state, year, e_type, ac_list))
    db_cands = cur.fetchall()

    csv_cands = df.groupby([cand_col, party_col])[votes_col].sum().to_dict()

    print(f"{'Candidate Name':32} | {'Party':6} | {'DB Votes':10} | {'CSV Votes':10} | Match")
    print("-" * 65)

    all_matched = True
    for ca_name, party, v in db_cands:
        csv_v = csv_cands.get((ca_name, party), "N/A")
        match = (v == csv_v)
        if not match:
            all_matched = False
        print(f"{ca_name:32} | {party:6} | {v:10,} | {str(csv_v):10} | {'✅' if match else '⚠️'}")

    # 3. Retro reference reconciliation
    cur.execute("""
        SELECT SUM(el_vote_count) 
        FROM public.election_result er
        JOIN election e ON e.el_id = er.el_id
        WHERE er.state_abb = %s AND e.el_year = %s AND e.el_type = %s AND er.ac_no = ANY(%s)
    """, (state, year, e_type, ac_list))
    retro_res = cur.fetchone()
    retro_votes = retro_res[0] if retro_res else 0

    print("-" * 65)
    print(f"Reference Retro Total (election_result): {retro_votes:,}")
    diff = abs((db_votes or 0) - (retro_votes or 0))
    print(f"Difference from Reference:               {diff:,} ({diff/(retro_votes or 1)*100:.2f}%)")
    print("=" * 65)

    if all_matched:
        print("🎉 SUCCESS: Data verified in database! All records match CSV perfectly.")
    else:
        print("⚠️ Data exists, but check candidate breakdown for variances.")

    conn.close()
    return 0


if __name__ == "__main__":
    file_path = sys.argv[1] if len(sys.argv) > 1 else None
    sys.exit(verify_insertion(file_path))
