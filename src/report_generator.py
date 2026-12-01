"""
Election UAT Report Generator Module

Generates comprehensive QC reports in multiple formats including:
- CSV error reports
- Summary text reports
- HTML dashboard reports
- UAT Score cards

Author: Election Data Team
Version: 2.0.0
"""

import json
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Optional, Any

import pandas as pd
import numpy as np

from .config import UATConfig, ElectionParams
from .quality_checks import UATScore, CheckResult, CheckStatus
from .logger import UATLogger


@dataclass
class ReportMetadata:
    """Metadata for generated reports."""
    generated_at: datetime
    input_file: str
    state: str
    year: int
    election_type: str
    total_rows: int
    rows_with_errors: int
    uat_score: float
    
    def to_dict(self) -> Dict[str, Any]:
        return {
            'generated_at': self.generated_at.isoformat(),
            'input_file': self.input_file,
            'state': self.state,
            'year': self.year,
            'election_type': self.election_type,
            'total_rows': self.total_rows,
            'rows_with_errors': self.rows_with_errors,
            'error_rate_percent': round(self.rows_with_errors / self.total_rows * 100, 2) if self.total_rows > 0 else 0,
            'uat_score': round(self.uat_score, 2)
        }


class ReportGenerator:
    """
    Generates comprehensive UAT reports.
    
    Supports multiple output formats and includes both detailed
    error reports and high-level summary dashboards.
    """
    
    def __init__(self, config: UATConfig, logger: UATLogger):
        """
        Initialize report generator.
        
        Args:
            config: UAT configuration
            logger: Logger instance
        """
        self.config = config
        self.logger = logger
        self.timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    
    def generate_all_reports(
        self,
        df_with_remarks: pd.DataFrame,
        vote_comparison_df: Optional[pd.DataFrame],
        deviation_df: Optional[pd.DataFrame],
        uat_score: UATScore,
        check_results: Dict[str, CheckResult]
    ) -> Dict[str, Path]:
        """
        Generate all report types.
        
        Args:
            df_with_remarks: DataFrame with QC remarks
            vote_comparison_df: AC-level vote comparison
            deviation_df: Candidate count deviations
            uat_score: Calculated UAT score
            check_results: Dictionary of check results
            
        Returns:
            Dictionary mapping report type to file path
        """
        self.logger.log_section("Report Generation")
        
        report_paths = {}
        
        # Create output directory
        output_dir = self.config.paths.output_report_dir
        output_dir.mkdir(parents=True, exist_ok=True)
        
        # Generate error report (CSV with only error rows)
        error_report_path = self._generate_error_report(df_with_remarks, output_dir)
        if error_report_path:
            report_paths['error_report'] = error_report_path
        
        # Generate summary report (text)
        summary_path = self._generate_summary_report(
            df_with_remarks, uat_score, check_results, output_dir
        )
        report_paths['summary_report'] = summary_path
        
        # Generate vote comparison report
        if vote_comparison_df is not None:
            vote_report_path = self._generate_vote_comparison_report(
                vote_comparison_df, output_dir
            )
            report_paths['vote_comparison'] = vote_report_path
        
        # Generate UAT score card (JSON)
        score_card_path = self._generate_score_card(
            df_with_remarks, uat_score, check_results, output_dir
        )
        report_paths['score_card'] = score_card_path
        
        # Generate HTML dashboard
        html_path = self._generate_html_dashboard(
            df_with_remarks, uat_score, check_results, 
            vote_comparison_df, output_dir
        )
        report_paths['html_dashboard'] = html_path
        
        self.logger.info(f"Generated {len(report_paths)} reports")
        for name, path in report_paths.items():
            self.logger.info(f"  {name}: {path}")
        
        return report_paths
    
    def _get_remark_columns(self, df: pd.DataFrame) -> List[str]:
        """Get list of remark columns in DataFrame."""
        return [col for col in df.columns if col.startswith('REMARK')]
    
    def _identify_error_rows(self, df: pd.DataFrame) -> pd.Series:
        """Identify rows that have any remarks."""
        remark_cols = self._get_remark_columns(df)
        return (df[remark_cols].astype(str).replace('', np.nan).notna()).any(axis=1)
    
    def _generate_error_report(
        self, 
        df: pd.DataFrame, 
        output_dir: Path
    ) -> Optional[Path]:
        """
        Generate CSV report containing only rows with errors.
        """
        error_mask = self._identify_error_rows(df)
        error_df = df[error_mask].copy()
        
        if error_df.empty:
            self.logger.info("No errors found - skipping error report")
            return None
        
        # Remove internal columns
        cols_to_drop = ['unique_row_id', 'booth_no_numeric']
        cols_to_drop = [c for c in cols_to_drop if c in error_df.columns]
        error_df.drop(columns=cols_to_drop, inplace=True, errors='ignore')
        
        filename = f"QC_Error_Report_{self.config.election.state}_{self.config.election.year}_{self.timestamp}.csv"
        filepath = output_dir / filename
        
        error_df.to_csv(filepath, index=False)
        self.logger.info(f"Error report: {len(error_df)} rows with issues")
        
        return filepath
    
    def _generate_summary_report(
        self,
        df: pd.DataFrame,
        uat_score: UATScore,
        check_results: Dict[str, CheckResult],
        output_dir: Path
    ) -> Path:
        """Generate text summary report."""
        filename = f"QC_Summary_{self.config.election.state}_{self.config.election.year}_{self.timestamp}.txt"
        filepath = output_dir / filename
        
        lines = []
        border = "=" * 70
        
        # Header
        lines.append(border)
        lines.append("  ELECTION DATA UAT SUMMARY REPORT")
        lines.append(border)
        lines.append(f"Generated: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
        lines.append(f"Input File: {self.config.paths.input_csv}")
        lines.append(f"State: {self.config.election.state}")
        lines.append(f"Year: {self.config.election.year}")
        lines.append(f"Election Type: {self.config.election.election_type}")
        lines.append("")
        
        # Data Summary
        lines.append("-" * 70)
        lines.append("  DATA SUMMARY")
        lines.append("-" * 70)
        lines.append(f"Total Rows: {len(df):,}")
        
        error_mask = self._identify_error_rows(df)
        error_count = error_mask.sum()
        lines.append(f"Rows with Issues: {error_count:,}")
        lines.append(f"Clean Rows: {len(df) - error_count:,}")
        lines.append(f"Error Rate: {error_count/len(df)*100:.2f}%")
        lines.append("")
        
        # UAT Score
        lines.append("-" * 70)
        lines.append("  UAT SCORE")
        lines.append("-" * 70)
        lines.append(f"TOTAL SCORE: {uat_score.total_score:.2f} / 100")
        lines.append("")
        lines.append("Component Scores:")
        lines.append(f"  Vote Validation (40%):     {uat_score.vote_score:.1f}")
        lines.append(f"  Metadata Validation (20%): {uat_score.metadata_score:.1f}")
        lines.append(f"  Candidate Validation (20%): {uat_score.candidate_score:.1f}")
        lines.append(f"  Ranking Validation (20%):  {uat_score.ranking_score:.1f}")
        lines.append("")
        
        if uat_score.failing_acs:
            lines.append(f"Failing ACs ({len(uat_score.failing_acs)}): {uat_score.failing_acs[:10]}")
            if len(uat_score.failing_acs) > 10:
                lines.append(f"  ... and {len(uat_score.failing_acs) - 10} more")
        lines.append("")
        
        # Check Results
        lines.append("-" * 70)
        lines.append("  CHECK RESULTS")
        lines.append("-" * 70)
        
        for name, result in check_results.items():
            status_icon = "+" if result.status == CheckStatus.PASSED else "X" if result.status == CheckStatus.FAILED else "O"
            lines.append(f"{status_icon} {result.name}")
            lines.append(f"    Status: {result.status.name}")
            lines.append(f"    Passed: {result.passed_count:,} / {result.total_count:,} ({result.pass_rate:.1f}%)")
            if result.details:
                lines.append(f"    Details: {result.details}")
            lines.append("")
        
        lines.append(border)
        lines.append("  END OF REPORT")
        lines.append(border)
        
        with open(filepath, 'w') as f:
            f.write('\n'.join(lines))
        
        return filepath
    
    def _generate_vote_comparison_report(
        self,
        vote_df: pd.DataFrame,
        output_dir: Path
    ) -> Path:
        """Generate vote comparison CSV report."""
        filename = f"Vote_Comparison_{self.config.election.state}_{self.config.election.year}_{self.timestamp}.csv"
        filepath = output_dir / filename
        
        vote_df = vote_df.copy()
        vote_df['within_tolerance'] = vote_df['percent_diff'] <= self.config.thresholds.vote_tolerance_percent
        vote_df['percent_diff_formatted'] = (vote_df['percent_diff'] * 100).round(2).astype(str) + '%'
        
        vote_df.to_csv(filepath, index=False)
        
        return filepath
    
    def _generate_score_card(
        self,
        df: pd.DataFrame,
        uat_score: UATScore,
        check_results: Dict[str, CheckResult],
        output_dir: Path
    ) -> Path:
        """Generate JSON score card."""
        filename = f"UAT_ScoreCard_{self.config.election.state}_{self.config.election.year}_{self.timestamp}.json"
        filepath = output_dir / filename
        
        error_mask = self._identify_error_rows(df)
        
        metadata = ReportMetadata(
            generated_at=datetime.now(),
            input_file=str(self.config.paths.input_csv),
            state=self.config.election.state,
            year=self.config.election.year,
            election_type=self.config.election.election_type,
            total_rows=len(df),
            rows_with_errors=int(error_mask.sum()),  # Convert to native int
            uat_score=float(uat_score.total_score)   # Convert to native float
        )
        
        score_card = {
            'metadata': metadata.to_dict(),
            'uat_score': uat_score.to_dict(),
            'checks': {
                name: {
                    'status': result.status.name,
                    'passed_count': int(result.passed_count),   # Convert to native int
                    'failed_count': int(result.failed_count),   # Convert to native int
                    'total_count': int(result.total_count),     # Convert to native int
                    'pass_rate': round(float(result.pass_rate), 2),  # Convert to native float
                    'details': result.details
                }
                for name, result in check_results.items()
            }
        }
        
        with open(filepath, 'w') as f:
            json.dump(score_card, f, indent=2, default=str)  # default=str handles any remaining non-serializable types
        
        return filepath
    
    def _generate_html_dashboard(
        self,
        df: pd.DataFrame,
        uat_score: UATScore,
        check_results: Dict[str, CheckResult],
        vote_df: Optional[pd.DataFrame],
        output_dir: Path
    ) -> Path:
        """Generate HTML dashboard report."""
        filename = f"UAT_Dashboard_{self.config.election.state}_{self.config.election.year}_{self.timestamp}.html"
        filepath = output_dir / filename
        
        error_mask = self._identify_error_rows(df)
        error_count = error_mask.sum()
        
        # Determine score color and label
        if uat_score.total_score >= 90:
            score_color = "#28a745"
            score_label = "Excellent"
        elif uat_score.total_score >= 70:
            score_color = "#ffc107"
            score_label = "Good"
        elif uat_score.total_score >= 50:
            score_color = "#fd7e14"
            score_label = "Fair"
        else:
            score_color = "#dc3545"
            score_label = "Poor"
        
        # Build check results table rows
        check_rows = ""
        for name, result in check_results.items():
            status_class = "passed" if result.status == CheckStatus.PASSED else "failed" if result.status == CheckStatus.FAILED else "skipped"
            status_icon = "+" if result.status == CheckStatus.PASSED else "X" if result.status == CheckStatus.FAILED else "O"
            check_rows += f"""
            <tr class="{status_class}">
                <td>{result.name}</td>
                <td class="status-{status_class}">{status_icon} {result.status.name}</td>
                <td>{result.passed_count:,} / {result.total_count:,}</td>
                <td>{result.pass_rate:.1f}%</td>
            </tr>"""
        
        html_content = f"""<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>UAT Dashboard - {self.config.election.state} {self.config.election.year}</title>
    <style>
        * {{ margin: 0; padding: 0; box-sizing: border-box; }}
        body {{ font-family: 'Segoe UI', Tahoma, Geneva, Verdana, sans-serif; background: #f5f7fa; color: #333; }}
        .container {{ max-width: 1200px; margin: 0 auto; padding: 20px; }}
        .header {{ background: linear-gradient(135deg, #1e3c72 0%, #2a5298 100%); color: white; padding: 30px; border-radius: 10px; margin-bottom: 20px; }}
        .header h1 {{ font-size: 28px; margin-bottom: 10px; }}
        .header .subtitle {{ opacity: 0.9; font-size: 14px; }}
        
        .score-card {{ background: white; border-radius: 10px; padding: 30px; margin-bottom: 20px; box-shadow: 0 2px 10px rgba(0,0,0,0.1); text-align: center; }}
        .score-value {{ font-size: 72px; font-weight: bold; color: {score_color}; }}
        .score-label {{ font-size: 24px; color: {score_color}; margin-top: 10px; }}
        .score-breakdown {{ display: flex; justify-content: space-around; margin-top: 30px; flex-wrap: wrap; }}
        .score-item {{ text-align: center; padding: 15px; min-width: 150px; }}
        .score-item .value {{ font-size: 32px; font-weight: bold; color: #2a5298; }}
        .score-item .label {{ font-size: 12px; color: #666; margin-top: 5px; }}
        .score-item .weight {{ font-size: 10px; color: #999; }}
        
        .grid {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(300px, 1fr)); gap: 20px; margin-bottom: 20px; }}
        .card {{ background: white; border-radius: 10px; padding: 20px; box-shadow: 0 2px 10px rgba(0,0,0,0.1); }}
        .card h3 {{ color: #1e3c72; margin-bottom: 15px; font-size: 16px; border-bottom: 2px solid #eee; padding-bottom: 10px; }}
        
        .stat {{ display: flex; justify-content: space-between; padding: 10px 0; border-bottom: 1px solid #eee; }}
        .stat:last-child {{ border-bottom: none; }}
        .stat .label {{ color: #666; }}
        .stat .value {{ font-weight: bold; }}
        
        table {{ width: 100%; border-collapse: collapse; }}
        th, td {{ padding: 12px; text-align: left; border-bottom: 1px solid #eee; }}
        th {{ background: #f8f9fa; font-weight: 600; color: #1e3c72; }}
        tr:hover {{ background: #f8f9fa; }}
        
        .status-passed {{ color: #28a745; font-weight: bold; }}
        .status-failed {{ color: #dc3545; font-weight: bold; }}
        .status-skipped {{ color: #6c757d; font-weight: bold; }}
        
        .progress-bar {{ background: #e9ecef; border-radius: 5px; height: 20px; overflow: hidden; }}
        .progress-fill {{ height: 100%; background: linear-gradient(90deg, #28a745, #20c997); transition: width 0.5s; }}
        
        .footer {{ text-align: center; padding: 20px; color: #666; font-size: 12px; }}
    </style>
</head>
<body>
    <div class="container">
        <div class="header">
            <h1>Election Data QA Dashboard</h1>
            <div class="subtitle">
                {self.config.election.state} | {self.config.election.year} | {self.config.election.election_type} | 
                Generated: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}
            </div>
        </div>
        
        <div class="score-card">
            <div class="score-value">{uat_score.total_score:.1f}</div>
            <div class="score-label">{score_label}</div>
            <div class="score-breakdown">
                <div class="score-item">
                    <div class="value">{uat_score.vote_score:.1f}</div>
                    <div class="label">Vote Validation</div>
                    <div class="weight">Weight: 40%</div>
                </div>
                <div class="score-item">
                    <div class="value">{uat_score.metadata_score:.1f}</div>
                    <div class="label">Metadata</div>
                    <div class="weight">Weight: 20%</div>
                </div>
                <div class="score-item">
                    <div class="value">{uat_score.candidate_score:.1f}</div>
                    <div class="label">Candidate</div>
                    <div class="weight">Weight: 20%</div>
                </div>
                <div class="score-item">
                    <div class="value">{uat_score.ranking_score:.1f}</div>
                    <div class="label">Ranking</div>
                    <div class="weight">Weight: 20%</div>
                </div>
            </div>
        </div>
        
        <div class="grid">
            <div class="card">
                <h3>Data Summary</h3>
                <div class="stat">
                    <span class="label">Total Records</span>
                    <span class="value">{len(df):,}</span>
                </div>
                <div class="stat">
                    <span class="label">Records with Issues</span>
                    <span class="value" style="color: #dc3545;">{error_count:,}</span>
                </div>
                <div class="stat">
                    <span class="label">Clean Records</span>
                    <span class="value" style="color: #28a745;">{len(df) - error_count:,}</span>
                </div>
                <div class="stat">
                    <span class="label">Error Rate</span>
                    <span class="value">{error_count/len(df)*100:.2f}%</span>
                </div>
                <div style="margin-top: 15px;">
                    <div class="progress-bar">
                        <div class="progress-fill" style="width: {(len(df)-error_count)/len(df)*100}%"></div>
                    </div>
                </div>
            </div>
            
            <div class="card">
                <h3>File Information</h3>
                <div class="stat">
                    <span class="label">Input File</span>
                    <span class="value">{self.config.paths.input_csv.name}</span>
                </div>
                <div class="stat">
                    <span class="label">State</span>
                    <span class="value">{self.config.election.state}</span>
                </div>
                <div class="stat">
                    <span class="label">Year</span>
                    <span class="value">{self.config.election.year}</span>
                </div>
                <div class="stat">
                    <span class="label">Election Type</span>
                    <span class="value">{self.config.election.election_type}</span>
                </div>
                <div class="stat">
                    <span class="label">Tolerance</span>
                    <span class="value">{self.config.thresholds.ac_tolerance_percent*100:.0f}%</span>
                </div>
            </div>
        </div>
        
        <div class="card">
            <h3>Quality Check Results</h3>
            <table>
                <thead>
                    <tr>
                        <th>Check Name</th>
                        <th>Status</th>
                        <th>Passed / Total</th>
                        <th>Pass Rate</th>
                    </tr>
                </thead>
                <tbody>
                    {check_rows}
                </tbody>
            </table>
        </div>
        
        <div class="footer">
            Election UAT Pipeline v2.0 | Generated by Automated Quality Assurance System
        </div>
    </div>
</body>
</html>"""
        
        with open(filepath, 'w', encoding='utf-8') as f:
            f.write(html_content)
        
        return filepath
    
    def save_clean_data(
        self,
        df: pd.DataFrame,
        has_errors: bool
    ) -> Optional[Path]:
        """Save clean data file if no errors found."""
        if has_errors:
            self.logger.info("Errors found - clean data file not generated")
            return None
        
        clean_df = df.copy()
        cols_to_drop = ['unique_row_id', 'booth_no_numeric'] + self._get_remark_columns(clean_df)
        cols_to_drop = [c for c in cols_to_drop if c in clean_df.columns]
        clean_df.drop(columns=cols_to_drop, inplace=True, errors='ignore')
        
        clean_dir = self.config.paths.clean_output_dir
        clean_dir.mkdir(parents=True, exist_ok=True)
        
        filename = f"{self.config.election.state}_{self.config.election.year}_{self.config.election.election_type}_clean.csv"
        filepath = clean_dir / filename
        
        clean_df.to_csv(filepath, index=False)
        self.logger.info(f"Clean data saved: {filepath}")
        
        return filepath
