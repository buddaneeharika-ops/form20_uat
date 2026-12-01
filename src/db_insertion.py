import os
import asyncio
import pandas as pd
from dotenv import load_dotenv
import asyncpg

load_dotenv()

db_config = {
    "user": os.getenv("DB_USER"),
    "password": os.getenv("DB_PASSWORD"),
    "database": os.getenv("DB_NAME"),
    "host": os.getenv("DB_HOST"),
    "port": int(os.getenv("DB_PORT", "5432")),
}


async def insert_form20_data(df: pd.DataFrame, db_config: dict, batch_size: int = 10000):
    # Standardize column names if raw/longform columns are present
    col_map = {
        'State_abb': 'cr_state',
        'Booth_Name': 'booth_name',
        'Election Year': 'year',
        'Election Type': 'e_type',
        'AC': 'cr_cons_id',
        'Booth': 'booth_no_voterroll',
        'org_abb': 'candidate_party',
        'Candidate_Name': 'candidate_name',
        'Votes': 'votes',
        'Rank_Booth_Wise': 'booth_rank'
    }
    df = df.rename(columns={k: v for k, v in col_map.items() if k in df.columns})

    conn = await asyncpg.connect(**db_config)
    inserted_count = 0

    try:
        # Get all unique (year, e_type) pairs
        election_keys = df[['year', 'e_type']].drop_duplicates()

        # Fetch el_id from election table using (year, e_type)
        election_map = {}
        # Get all unique (year, e_type) pairs
        election_keys = df[['year', 'e_type']].drop_duplicates()
        el_years = election_keys['year'].tolist()
        el_types = election_keys['e_type'].tolist()

        # Fetch el_id using unnest and join
        election_rows = await conn.fetch(
            """
            WITH input(years, types) AS (
              SELECT * FROM unnest($1::int[], $2::text[])
            )
            SELECT e.el_id, e.el_year, e.el_type
            FROM election e
            JOIN input i ON e.el_year = i.years AND e.el_type = i.types
            """,
            el_years,
            el_types
        )

        election_map = {(r['el_year'], r['el_type']): r['el_id'] for r in election_rows}

        # Prepare records for bulk insert
        records = []
        for _, row in df.iterrows():
            try:
                state_abb = str(row['cr_state']).strip()
                ac_no = int(row['cr_cons_id'])
                booth_no = str(row['booth_no_voterroll'])
                el_year = int(row['year'])
                e_type = str(row['e_type']).strip()
                party_abb = str(row['candidate_party']).strip()
                ca_full_name = str(row['candidate_name']).strip()
                votes = int(row['votes'])
                booth_rank = int(row['booth_rank'])
                booth_name = str(row['booth_name']).strip()

                el_id = election_map.get((el_year, e_type))
                if el_id is None:
                    print(f"⚠️ Skipping: el_id not found for ({el_year}, {e_type})")
                    continue

                records.append((
                    None,              # el_res_id (currently unavailable)
                    state_abb,
                    ac_no,
                    booth_name,              # booth_name
                    booth_no,
                    el_id,
                    party_abb,
                    ca_full_name,
                    votes,
                    booth_rank
                ))

                if len(records) >= batch_size:
                    await conn.executemany(
                        """
                        INSERT INTO form_20 (
                            el_res_id,
                            state_abb,
                            ac_no,
                            booth_name,
                            booth_no,
                            el_id,
                            party_abb,
                            ca_full_name,
                            votes,
                            booth_rank
                        )
                        VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10)
                        ON CONFLICT (
                            state_abb, ac_no, el_id, ca_full_name, party_abb, booth_no, booth_rank
                        ) DO NOTHING
                        """,
                        records
                    )
                    inserted_count += len(records)
                    print(f"✅ Inserted batch of {len(records)}")
                    records = []

            except Exception as e:
                print(f"❌ Error processing row: {e}")

        # Insert any remaining records
        if records:
            await conn.executemany(
                """
                INSERT INTO form_20 (
                    el_res_id,
                    state_abb,
                    ac_no,
                    booth_name,
                    booth_no,
                    el_id,
                    party_abb,
                    ca_full_name,
                    votes,
                    booth_rank
                )
                VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10)
                ON CONFLICT (
                    state_abb, ac_no, el_id, ca_full_name, party_abb, booth_no, booth_rank
                ) DO NOTHING
                """,
                records
            )
            inserted_count += len(records)
            print(f"✅ Inserted final batch of {len(records)}")

    except Exception as e:
        print(f"❌ Error during bulk insert: {e}")
    finally:
        await conn.close()
        print("✅ Connection closed.")

    print(f"✅ Total inserted rows: {inserted_count}")
    return inserted_count


# Example usage
if __name__ == "__main__":
    import sys
    async def main():
        csv_path = sys.argv[1] if len(sys.argv) > 1 else os.getenv("INPUT_CSV_FILE", "./Data/KL_2024_GE.csv")
        print(f"Reading file for insertion: {csv_path}")
        df = pd.read_csv(csv_path)
        print(f"Loaded {len(df):,} rows.")
        await insert_form20_data(df, db_config)

    asyncio.run(main())
