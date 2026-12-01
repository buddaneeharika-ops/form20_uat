"""
By-Poll Retro Data QC Script

Validates Mahima's By-Poll Excel workbook ('By poll Election Result.xlsx')
according to Anuj Kumar's and Sarthak R Sharan's rules from Slack.
"""

import os
from pathlib import Path
import pandas as pd
import numpy as np

FILE_PATH = Path(r"C:\Users\Admin\Desktop\Work\election_uat_DB\Data\By poll Election Result.xlsx")
OUT_CLEAN_PATH = Path(r"C:\Users\Admin\Desktop\Work\election_uat_DB\Data\By_poll_Election_Result_QC_Standardized.xlsx")
OUT_REPORT_PATH = Path(r"C:\Users\Admin\Desktop\Work\election_uat_DB\Report\By_poll_QC_Defects_Summary.xlsx")


def run_bypoll_qc():
    print(f"Loading workbook: {FILE_PATH}...")
    el_df = pd.read_excel(FILE_PATH, sheet_name="Election Result")
    pc_df = pd.read_excel(FILE_PATH, sheet_name="PC result")

    print(f"Loaded {len(el_df):,} rows from 'Election Result' and {len(pc_df):,} rows from 'PC result'.")

    defects = []

    # ==========================================
    # 1. AUDIT ELECTION RESULT SHEET (AC-level)
    # ==========================================
    print("\n--- Auditing 'Election Result' ---")

    # A. Missing State Abb
    missing_state = el_df[el_df['state_abb'].isna()]
    for idx, row in missing_state.iterrows():
        defects.append({
            'Sheet': 'Election Result',
            'Row_Index': idx + 2,
            'State': row.get('state_abb'),
            'AC_or_PC': row.get('ac_no'),
            'Year': row.get('el_year'),
            'Candidate': row.get('ca_full_name'),
            'Defect_Category': 'Missing Mandatory Metadata',
            'Issue': 'state_abb is NaN/Blank (Identified as Dadra & Nagar Haveli - DN)',
            'Action_Taken': 'Updated to DN'
        })

    # B. Missing Votes
    missing_votes = el_df[el_df['el_vote_count'].isna()]
    for idx, row in missing_votes.iterrows():
        defects.append({
            'Sheet': 'Election Result',
            'Row_Index': idx + 2,
            'State': row.get('state_abb'),
            'AC_or_PC': row.get('ac_no'),
            'Year': row.get('el_year'),
            'Candidate': row.get('ca_full_name'),
            'Defect_Category': 'Missing Vote Count',
            'Issue': 'el_vote_count is NaN (Candidate elected unopposed/uncontested)',
            'Action_Taken': 'Set el_vote_count to 0'
        })

    # C. Full Party Name in party_abb
    party_abb_str = el_df['party_abb'].astype(str)
    full_name_mask = party_abb_str.str.len() > 10
    for idx, row in el_df[full_name_mask].iterrows():
        defects.append({
            'Sheet': 'Election Result',
            'Row_Index': idx + 2,
            'State': row.get('state_abb'),
            'AC_or_PC': row.get('ac_no'),
            'Year': row.get('el_year'),
            'Candidate': row.get('ca_full_name'),
            'Defect_Category': 'Party Abbreviation Formatting',
            'Issue': f"Full party name found in party_abb column: '{row['party_abb']}'",
            'Action_Taken': 'Flagged for abbreviation standardisation'
        })

    # D. Missing Party Abb / Party Name
    missing_p_abb = el_df['party_abb'].isna() | (party_abb_str.str.strip() == '')
    missing_p_name = el_df['party_name'].isna() | (el_df['party_name'].astype(str).str.strip() == '')
    missing_party = missing_p_abb | missing_p_name

    for idx, row in el_df[missing_party].iterrows():
        defects.append({
            'Sheet': 'Election Result',
            'Row_Index': idx + 2,
            'State': row.get('state_abb'),
            'AC_or_PC': row.get('ac_no'),
            'Year': row.get('el_year'),
            'Candidate': row.get('ca_full_name'),
            'Defect_Category': 'Missing Party Details',
            'Issue': f"Missing party details (party_abb: {row.get('party_abb')}, party_name: {row.get('party_name')})",
            'Action_Taken': 'Set party_id to #N/A (Sarthak DB format rule)'
        })

    # ==========================================
    # 2. AUDIT PC RESULT SHEET (PC-level)
    # ==========================================
    print("\n--- Auditing 'PC result' ---")

    # A. Missing PC Number
    missing_pc_no = pc_df[pc_df['pc_no'].isna()]
    for idx, row in missing_pc_no.iterrows():
        defects.append({
            'Sheet': 'PC result',
            'Row_Index': idx + 2,
            'State': row.get('state_abb'),
            'AC_or_PC': row.get('pc_no'),
            'Year': row.get('el_year'),
            'Candidate': row.get('ca_full_name'),
            'Defect_Category': 'Missing Mandatory Metadata',
            'Issue': 'pc_no is NaN (Identified as Maharashtra 2008 Thane PC 25)',
            'Action_Taken': 'Updated to 25'
        })

    # B. Missing Party in PC
    pc_p_abb = pc_df['party_abb'].astype(str)
    pc_missing_p = pc_df['party_abb'].isna() | pc_df['party_name'].isna()
    for idx, row in pc_df[pc_missing_p].iterrows():
        defects.append({
            'Sheet': 'PC result',
            'Row_Index': idx + 2,
            'State': row.get('state_abb'),
            'AC_or_PC': row.get('pc_no'),
            'Year': row.get('el_year'),
            'Candidate': row.get('ca_full_name'),
            'Defect_Category': 'Missing Party Details',
            'Issue': f"Missing party details in PC (party_abb: {row.get('party_abb')}, party_name: {row.get('party_name')})",
            'Action_Taken': 'Set party_id to #N/A'
        })

    defects_df = pd.DataFrame(defects)
    print(f"\nTotal defects/flagged issues identified: {len(defects_df):,}")

    # ==========================================
    # 3. APPLY SARTHAK'S AGREED DB INGESTION FORMAT
    # ==========================================
    print("\nApplying agreed DB formatting rules...")
    el_clean = el_df.copy()
    pc_clean = pc_df.copy()

    # Rule 1: Missing metadata fixes
    el_clean.loc[el_clean['state_abb'].isna(), 'state_abb'] = 'DN'
    el_clean.loc[el_clean['el_vote_count'].isna(), 'el_vote_count'] = 0
    pc_clean.loc[pc_clean['pc_no'].isna(), 'pc_no'] = 25

    # Rule 2: party_id format rule (Agreed with Sarthak)
    # - If party_abb or party_name is missing: party_id = '#N/A'
    # - If both party_abb and party_name are present: party_id = None (blank)
    el_missing_party = (
        el_clean['party_abb'].isna() | 
        el_clean['party_name'].isna() | 
        (el_clean['party_name'].astype(str).str.strip().isin(['', 'nan', 'None']))
    )
    el_clean['party_id'] = None
    el_clean.loc[el_missing_party, 'party_id'] = '#N/A'

    pc_missing_party = (
        pc_clean['party_abb'].isna() | 
        pc_clean['party_name'].isna() | 
        (pc_clean['party_name'].astype(str).str.strip().isin(['', 'nan', 'None']))
    )
    pc_clean['party_id'] = None
    pc_clean.loc[pc_missing_party, 'party_id'] = '#N/A'

    # Save standardized clean file
    print(f"Saving standardized data for Sarthak: {OUT_CLEAN_PATH}...")
    with pd.ExcelWriter(OUT_CLEAN_PATH, engine='openpyxl') as writer:
        el_clean.to_excel(writer, sheet_name='Election Result', index=False)
        pc_clean.to_excel(writer, sheet_name='PC result', index=False)

    # Save Defects report for team discussion
    OUT_REPORT_PATH.parent.mkdir(parents=True, exist_ok=True)
    print(f"Saving defects summary for Slack discussion: {OUT_REPORT_PATH}...")
    with pd.ExcelWriter(OUT_REPORT_PATH, engine='openpyxl') as writer:
        defects_df.to_excel(writer, sheet_name='All_Defects', index=False)
        # Summary by category
        summary_cat = defects_df.groupby(['Sheet', 'Defect_Category']).size().reset_index(name='Issue_Count')
        summary_cat.to_excel(writer, sheet_name='Category_Summary', index=False)

    print("\nQC Audit and Standardization completed successfully!")


if __name__ == "__main__":
    run_bypoll_qc()
