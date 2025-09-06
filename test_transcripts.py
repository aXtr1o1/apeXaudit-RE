#!/usr/bin/env python3
"""
Transcript Testing Script for GSquare Evaluation System

This script processes all transcript files in the fuel-docs directory and generates
a comprehensive report with scoring results, statistics, and analysis.
Uses the backend API endpoints instead of direct module imports.
"""

import os
import json
import csv
import logging
import requests
from pathlib import Path
from typing import Dict, List, Any
from datetime import datetime
import pandas as pd
import time

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
    handlers=[
        logging.StreamHandler(),
        logging.FileHandler('transcript_test.log')
    ]
)

logger = logging.getLogger(__name__)


class TranscriptTester:
    def __init__(self, api_base_url: str = "http://localhost:8000", rubric_path: str = "gsquare_pointing.yaml"):
        """Initialize the transcript tester with API configuration."""
        self.api_base_url = api_base_url.rstrip('/')
        self.rubric_path = rubric_path
        self.session = requests.Session()
        self.session.headers.update({
            'Content-Type': 'application/json',
            'Accept': 'application/json'
        })
        self.results = []
        
        # Test API connectivity
        self._test_api_connection()
        
    def _test_api_connection(self):
        """Test if the API is accessible."""
        try:
            response = self.session.get(f"{self.api_base_url}/docs")
            if response.status_code == 200:
                logger.info("API connection successful")
            else:
                logger.warning(f"API responded with status {response.status_code}")
        except requests.exceptions.ConnectionError:
            logger.error(f"Cannot connect to API at {self.api_base_url}")
            logger.error("Make sure the API server is running with: uvicorn api.main:app --reload")
            raise
        except Exception as e:
            logger.error(f"Error testing API connection: {e}")
            raise
    
    def _extract_transcript_text(self, file_path: Path) -> str:
        """Extract transcript text from various file formats."""
        try:
            with open(file_path, 'r', encoding='utf-8') as f:
                content = f.read()
            
            # Try to parse as JSON first (for structured transcripts)
            try:
                data = json.loads(content)
                if isinstance(data, dict) and 'segments' in data:
                    # Extract text from segments
                    text_parts = []
                    for segment in data['segments']:
                        if 'text' in segment:
                            text_parts.append(segment['text'])
                    return ' '.join(text_parts)
                elif isinstance(data, dict) and 'text' in data:
                    return data['text']
            except json.JSONDecodeError:
                pass
            
            # If not JSON, return as plain text
            return content
            
        except Exception as e:
            logger.error(f"Error reading file {file_path}: {e}")
            return ""
    
    def _find_transcript_files(self, directory: str = "fuel-docs") -> List[Path]:
        """Find all transcript files in the specified directory."""
        transcript_dir = Path(directory)
        if not transcript_dir.exists():
            logger.error(f"Directory {directory} does not exist")
            return []
        
        # Look for .txt files that contain transcript data
        transcript_files = []
        for file_path in transcript_dir.glob("*.txt"):
            if "transcription" in file_path.name.lower() or "call" in file_path.name.lower():
                transcript_files.append(file_path)
        
        logger.info(f"Found {len(transcript_files)} transcript files")
        return transcript_files
    
    def test_single_transcript(self, file_path: Path) -> Dict[str, Any]:
        """Test a single transcript file using the API and return results."""
        logger.info(f"Testing transcript: {file_path.name}")
        
        try:
            # Extract transcript text
            transcript_text = self._extract_transcript_text(file_path)
            if not transcript_text.strip():
                logger.warning(f"Empty transcript content in {file_path.name}")
                return {
                    'file_name': file_path.name,
                    'status': 'error',
                    'error': 'Empty transcript content',
                    'total_score': 0,
                    'total_points': 100,  # Default value
                    'passed': False,
                    'criteria_scores': []
                }
            
            # Use the /score endpoint for text-based scoring
            payload = {
                "text": transcript_text
            }
            
            response = self.session.post(
                f"{self.api_base_url}/score",
                json=payload,
                timeout=120  # 2 minute timeout for API calls
            )
            
            if response.status_code == 200:
                result = response.json()
                
                # Prepare result data
                criteria_data = []
                for criterion in result.get('criteria', []):
                    criteria_data.append({
                        'id': criterion.get('id', ''),
                        'name': criterion.get('name', ''),
                        'max_points': criterion.get('max_points', 0),
                        'points_awarded': criterion.get('points_awarded', 0),
                        'rationale': criterion.get('rationale', ''),
                        'percentage': (criterion.get('points_awarded', 0) / criterion.get('max_points', 1) * 100) if criterion.get('max_points', 0) > 0 else 0
                    })
                
                return {
                    'file_name': file_path.name,
                    'status': 'success',
                    'total_score': result.get('total_score', 0),
                    'total_points': result.get('total_points', 0),
                    'percentage': (result.get('total_score', 0) / result.get('total_points', 1) * 100) if result.get('total_points', 0) > 0 else 0,
                    'passed': result.get('passed', False),
                    'criteria_scores': criteria_data,
                    'metadata': result.get('metadata', {}),
                    'transcript_length': len(transcript_text),
                    'transcript_preview': transcript_text[:200] + "..." if len(transcript_text) > 200 else transcript_text
                }
            else:
                logger.error(f"API error for {file_path.name}: {response.status_code} - {response.text}")
                return {
                    'file_name': file_path.name,
                    'status': 'error',
                    'error': f"API error: {response.status_code} - {response.text}",
                    'total_score': 0,
                    'total_points': 100,
                    'passed': False,
                    'criteria_scores': []
                }
            
        except requests.exceptions.Timeout:
            logger.error(f"Timeout error testing {file_path.name}")
            return {
                'file_name': file_path.name,
                'status': 'error',
                'error': 'API request timeout',
                'total_score': 0,
                'total_points': 100,
                'passed': False,
                'criteria_scores': []
            }
        except requests.exceptions.ConnectionError:
            logger.error(f"Connection error testing {file_path.name}")
            return {
                'file_name': file_path.name,
                'status': 'error',
                'error': 'API connection error',
                'total_score': 0,
                'total_points': 100,
                'passed': False,
                'criteria_scores': []
            }
        except Exception as e:
            logger.error(f"Error testing {file_path.name}: {e}")
            return {
                'file_name': file_path.name,
                'status': 'error',
                'error': str(e),
                'total_score': 0,
                'total_points': 100,
                'passed': False,
                'criteria_scores': []
            }
    
    def test_single_transcript_upload(self, file_path: Path) -> Dict[str, Any]:
        """Test a single transcript file using the upload endpoint."""
        logger.info(f"Testing transcript upload: {file_path.name}")
        
        try:
            # Use the /score-upload endpoint for file upload
            with open(file_path, 'rb') as f:
                files = {'file': (file_path.name, f, 'text/plain')}
                
                response = self.session.post(
                    f"{self.api_base_url}/score-upload",
                    files=files,
                    timeout=120  # 2 minute timeout for API calls
                )
            
            if response.status_code == 200:
                result = response.json()
                
                # Prepare result data
                criteria_data = []
                for criterion in result.get('criteria', []):
                    criteria_data.append({
                        'id': criterion.get('id', ''),
                        'name': criterion.get('name', ''),
                        'max_points': criterion.get('max_points', 0),
                        'points_awarded': criterion.get('points_awarded', 0),
                        'rationale': criterion.get('rationale', ''),
                        'percentage': (criterion.get('points_awarded', 0) / criterion.get('max_points', 1) * 100) if criterion.get('max_points', 0) > 0 else 0
                    })
                
                return {
                    'file_name': file_path.name,
                    'status': 'success',
                    'total_score': result.get('total_score', 0),
                    'total_points': result.get('total_points', 0),
                    'percentage': (result.get('total_score', 0) / result.get('total_points', 1) * 100) if result.get('total_points', 0) > 0 else 0,
                    'passed': result.get('passed', False),
                    'criteria_scores': criteria_data,
                    'metadata': result.get('metadata', {}),
                    'transcript_length': file_path.stat().st_size,
                    'transcript_preview': f"File size: {file_path.stat().st_size} bytes"
                }
            else:
                logger.error(f"API error for {file_path.name}: {response.status_code} - {response.text}")
                return {
                    'file_name': file_path.name,
                    'status': 'error',
                    'error': f"API error: {response.status_code} - {response.text}",
                    'total_score': 0,
                    'total_points': 100,
                    'passed': False,
                    'criteria_scores': []
                }
            
        except requests.exceptions.Timeout:
            logger.error(f"Timeout error testing {file_path.name}")
            return {
                'file_name': file_path.name,
                'status': 'error',
                'error': 'API request timeout',
                'total_score': 0,
                'total_points': 100,
                'passed': False,
                'criteria_scores': []
            }
        except requests.exceptions.ConnectionError:
            logger.error(f"Connection error testing {file_path.name}")
            return {
                'file_name': file_path.name,
                'status': 'error',
                'error': 'API connection error',
                'total_score': 0,
                'total_points': 100,
                'passed': False,
                'criteria_scores': []
            }
        except Exception as e:
            logger.error(f"Error testing {file_path.name}: {e}")
            return {
                'file_name': file_path.name,
                'status': 'error',
                'error': str(e),
                'total_score': 0,
                'total_points': 100,
                'passed': False,
                'criteria_scores': []
            }
    
    def test_all_transcripts(self, use_upload_endpoint: bool = False) -> List[Dict[str, Any]]:
        """Test all transcript files and return consolidated results."""
        transcript_files = self._find_transcript_files()
        
        if not transcript_files:
            logger.error("No transcript files found")
            return []
        
        logger.info(f"Starting testing of {len(transcript_files)} transcripts")
        logger.info(f"Using {'upload' if use_upload_endpoint else 'text'} endpoint")
        
        results = []
        for i, file_path in enumerate(transcript_files, 1):
            logger.info(f"Processing {i}/{len(transcript_files)}: {file_path.name}")
            
            if use_upload_endpoint:
                result = self.test_single_transcript_upload(file_path)
            else:
                result = self.test_single_transcript(file_path)
            
            results.append(result)
            
            # Add a small delay between requests to be respectful to the API
            if i < len(transcript_files):
                time.sleep(0.5)
        
        self.results = results
        return results
    
    def generate_summary_report(self) -> Dict[str, Any]:
        """Generate a summary report from all test results."""
        if not self.results:
            return {}
        
        successful_results = [r for r in self.results if r['status'] == 'success']
        failed_results = [r for r in self.results if r['status'] == 'error']
        
        if not successful_results:
            return {
                'total_files': len(self.results),
                'successful_files': 0,
                'failed_files': len(failed_results),
                'error_rate': 100.0
            }
        
        scores = [r['total_score'] for r in successful_results]
        percentages = [r['percentage'] for r in successful_results]
        passed_count = sum(1 for r in successful_results if r['passed'])
        
        # Calculate statistics
        summary = {
            'total_files': len(self.results),
            'successful_files': len(successful_results),
            'failed_files': len(failed_results),
            'error_rate': (len(failed_results) / len(self.results)) * 100,
            'average_score': sum(scores) / len(scores),
            'average_percentage': sum(percentages) / len(percentages),
            'min_score': min(scores),
            'max_score': max(scores),
            'passed_count': passed_count,
            'pass_rate': (passed_count / len(successful_results)) * 100,
            'score_distribution': {
                'excellent': sum(1 for p in percentages if p >= 90),
                'good': sum(1 for p in percentages if 80 <= p < 90),
                'fair': sum(1 for p in percentages if 70 <= p < 80),
                'poor': sum(1 for p in percentages if p < 70)
            }
        }
        
        return summary
    
    def generate_criteria_analysis(self) -> Dict[str, Any]:
        """Generate analysis of how each criterion performed across all transcripts."""
        if not self.results:
            return {}
        
        successful_results = [r for r in self.results if r['status'] == 'success']
        if not successful_results:
            return {}
        
        # Initialize criteria analysis
        criteria_analysis = {}
        
        # Get unique criteria from successful results
        for result in successful_results:
            for criterion_score in result['criteria_scores']:
                criterion_id = criterion_score['id']
                if criterion_id not in criteria_analysis:
                    criteria_analysis[criterion_id] = {
                        'name': criterion_score['name'],
                        'max_points': criterion_score['max_points'],
                        'total_possible': 0,
                        'total_awarded': 0,
                        'average_score': 0,
                        'average_percentage': 0,
                        'perfect_scores': 0,
                        'zero_scores': 0,
                        'scores': []
                    }
        
        # Collect scores for each criterion
        for result in successful_results:
            for criterion_score in result['criteria_scores']:
                criterion_id = criterion_score['id']
                if criterion_id in criteria_analysis:
                    points = criterion_score['points_awarded']
                    max_points = criterion_score['max_points']
                    
                    criteria_analysis[criterion_id]['total_possible'] += max_points
                    criteria_analysis[criterion_id]['total_awarded'] += points
                    criteria_analysis[criterion_id]['scores'].append(points)
                    
                    if points == max_points:
                        criteria_analysis[criterion_id]['perfect_scores'] += 1
                    elif points == 0:
                        criteria_analysis[criterion_id]['zero_scores'] += 1
        
        # Calculate averages and percentages
        for criterion_id, analysis in criteria_analysis.items():
            if analysis['scores']:
                analysis['average_score'] = sum(analysis['scores']) / len(analysis['scores'])
                analysis['average_percentage'] = (analysis['total_awarded'] / analysis['total_possible']) * 100
        
        return criteria_analysis
    
    def save_results(self, output_dir: str = "test_results"):
        """Save all results to files."""
        output_path = Path(output_dir)
        output_path.mkdir(exist_ok=True)
        
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        
        # Save detailed results as JSON
        detailed_file = output_path / f"detailed_results_{timestamp}.json"
        with open(detailed_file, 'w', encoding='utf-8') as f:
            json.dump(self.results, f, indent=2, ensure_ascii=False)
        logger.info(f"Detailed results saved to {detailed_file}")
        
        # Save summary report
        summary = self.generate_summary_report()
        summary_file = output_path / f"summary_report_{timestamp}.json"
        with open(summary_file, 'w', encoding='utf-8') as f:
            json.dump(summary, f, indent=2, ensure_ascii=False)
        logger.info(f"Summary report saved to {summary_file}")
        
        # Save criteria analysis
        criteria_analysis = self.generate_criteria_analysis()
        criteria_file = output_path / f"criteria_analysis_{timestamp}.json"
        with open(criteria_file, 'w', encoding='utf-8') as f:
            json.dump(criteria_analysis, f, indent=2, ensure_ascii=False)
        logger.info(f"Criteria analysis saved to {criteria_file}")
        
        # Save CSV report for easy analysis
        csv_file = output_path / f"results_summary_{timestamp}.csv"
        self._save_csv_report(csv_file)
        logger.info(f"CSV report saved to {csv_file}")
        
        # Generate and save HTML report
        html_file = output_path / f"report_{timestamp}.html"
        self._generate_html_report(html_file, summary, criteria_analysis)
        logger.info(f"HTML report saved to {html_file}")
    
    def _save_csv_report(self, csv_file: Path):
        """Save a CSV summary report."""
        successful_results = [r for r in self.results if r['status'] == 'success']
        
        with open(csv_file, 'w', newline='', encoding='utf-8') as f:
            writer = csv.writer(f)
            
            # Write header
            header = ['File Name', 'Status', 'Total Score', 'Total Points', 'Percentage', 'Passed', 'Transcript Length']
            
            # Get all unique criteria names for CSV headers
            criteria_names = set()
            for result in successful_results:
                for criterion in result['criteria_scores']:
                    criteria_names.add(criterion['name'])
            
            for criterion_name in sorted(criteria_names):
                header.extend([f'{criterion_name}_Score', f'{criterion_name}_Max'])
            
            writer.writerow(header)
            
            # Write data
            for result in self.results:
                row = [
                    result['file_name'],
                    result['status'],
                    result.get('total_score', 0),
                    result.get('total_points', 0),
                    result.get('percentage', 0),
                    result.get('passed', False),
                    result.get('transcript_length', 0)
                ]
                
                # Add criterion scores
                if result['status'] == 'success':
                    for criterion_name in sorted(criteria_names):
                        criterion_score = next((cs for cs in result['criteria_scores'] if cs['name'] == criterion_name), None)
                        if criterion_score:
                            row.extend([criterion_score['points_awarded'], criterion_score['max_points']])
                        else:
                            row.extend([0, 0])
                else:
                    # Fill with zeros for failed results
                    for criterion_name in sorted(criteria_names):
                        row.extend([0, 0])
                
                writer.writerow(row)
    
    def _generate_html_report(self, html_file: Path, summary: Dict, criteria_analysis: Dict):
        """Generate an HTML report with charts and analysis."""
        successful_results = [r for r in self.results if r['status'] == 'success']
        
        html_content = f"""
<!DOCTYPE html>
<html>
<head>
    <title>GSquare Transcript Testing Report</title>
    <style>
        body {{ font-family: Arial, sans-serif; margin: 20px; }}
        .header {{ background-color: #f0f0f0; padding: 20px; border-radius: 5px; }}
        .summary {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(200px, 1fr)); gap: 20px; margin: 20px 0; }}
        .summary-card {{ background-color: #e8f4fd; padding: 15px; border-radius: 5px; text-align: center; }}
        .summary-card h3 {{ margin: 0; color: #333; }}
        .summary-card p {{ font-size: 24px; font-weight: bold; color: #007acc; margin: 10px 0; }}
        .results-table {{ width: 100%; border-collapse: collapse; margin: 20px 0; }}
        .results-table th, .results-table td {{ border: 1px solid #ddd; padding: 8px; text-align: left; }}
        .results-table th {{ background-color: #f2f2f2; }}
        .passed {{ color: green; font-weight: bold; }}
        .failed {{ color: red; font-weight: bold; }}
        .criteria-analysis {{ margin: 20px 0; }}
        .criteria-card {{ background-color: #f9f9f9; padding: 15px; margin: 10px 0; border-radius: 5px; }}
        .progress-bar {{ background-color: #ddd; height: 20px; border-radius: 10px; overflow: hidden; }}
        .progress-fill {{ background-color: #007acc; height: 100%; transition: width 0.3s; }}
        .api-info {{ background-color: #fff3cd; padding: 15px; border-radius: 5px; margin: 20px 0; }}
    </style>
</head>
<body>
    <div class="header">
        <h1>GSquare Transcript Testing Report</h1>
        <p>Generated on: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}</p>
        <p>Total Files Tested: {summary.get('total_files', 0)}</p>
        <p>API Endpoint: {self.api_base_url}</p>
    </div>
    
    <div class="api-info">
        <h3>API Testing Information</h3>
        <p><strong>API Base URL:</strong> {self.api_base_url}</p>
        <p><strong>Test Method:</strong> HTTP API calls to backend endpoints</p>
        <p><strong>Endpoints Used:</strong> /score (text-based) and /score-upload (file upload)</p>
    </div>
    
    <div class="summary">
        <div class="summary-card">
            <h3>Success Rate</h3>
            <p>{summary.get('successful_files', 0)}/{summary.get('total_files', 0)}</p>
        </div>
        <div class="summary-card">
            <h3>Average Score</h3>
            <p>{summary.get('average_score', 0):.1f}/{summary.get('total_points', 100)}</p>
        </div>
        <div class="summary-card">
            <h3>Average Percentage</h3>
            <p>{summary.get('average_percentage', 0):.1f}%</p>
        </div>
        <div class="summary-card">
            <h3>Pass Rate</h3>
            <p>{summary.get('pass_rate', 0):.1f}%</p>
        </div>
    </div>
    
    <h2>Score Distribution</h2>
    <div class="summary">
        <div class="summary-card">
            <h3>Excellent (90%+)</h3>
            <p>{summary.get('score_distribution', {}).get('excellent', 0)}</p>
        </div>
        <div class="summary-card">
            <h3>Good (80-89%)</h3>
            <p>{summary.get('score_distribution', {}).get('good', 0)}</p>
        </div>
        <div class="summary-card">
            <h3>Fair (70-79%)</h3>
            <p>{summary.get('score_distribution', {}).get('fair', 0)}</p>
        </div>
        <div class="summary-card">
            <h3>Poor (<70%)</h3>
            <p>{summary.get('score_distribution', {}).get('poor', 0)}</p>
        </div>
    </div>
    
    <h2>Individual Results</h2>
    <table class="results-table">
        <tr>
            <th>File Name</th>
            <th>Status</th>
            <th>Score</th>
            <th>Percentage</th>
            <th>Passed</th>
            <th>Length</th>
        </tr>
"""
        
        for result in self.results:
            status_class = "passed" if result.get('passed', False) else "failed"
            html_content += f"""
        <tr>
            <td>{result['file_name']}</td>
            <td>{result['status']}</td>
            <td>{result.get('total_score', 0)}/{result.get('total_points', 0)}</td>
            <td>{result.get('percentage', 0):.1f}%</td>
            <td class="{status_class}">{'Yes' if result.get('passed', False) else 'No'}</td>
            <td>{result.get('transcript_length', 0)}</td>
        </tr>
"""
        
        html_content += """
    </table>
    
    <h2>Criteria Analysis</h2>
    <div class="criteria-analysis">
"""
        
        for criterion_id, analysis in criteria_analysis.items():
            percentage = analysis.get('average_percentage', 0)
            html_content += f"""
        <div class="criteria-card">
            <h3>{analysis['name']}</h3>
            <p>Average Score: {analysis.get('average_score', 0):.1f}/{analysis['max_points']}</p>
            <p>Average Percentage: {percentage:.1f}%</p>
            <div class="progress-bar">
                <div class="progress-fill" style="width: {percentage}%"></div>
            </div>
            <p>Perfect Scores: {analysis.get('perfect_scores', 0)} | Zero Scores: {analysis.get('zero_scores', 0)}</p>
        </div>
"""
        
        html_content += """
    </div>
</body>
</html>
"""
        
        with open(html_file, 'w', encoding='utf-8') as f:
            f.write(html_content)
    
    def print_summary(self):
        """Print a summary to the console."""
        summary = self.generate_summary_report()
        
        print("\n" + "="*60)
        print("GSQUARE TRANSCRIPT TESTING SUMMARY")
        print("="*60)
        print(f"API Endpoint: {self.api_base_url}")
        print(f"Total Files Tested: {summary.get('total_files', 0)}")
        print(f"Successful: {summary.get('successful_files', 0)}")
        print(f"Failed: {summary.get('failed_files', 0)}")
        print(f"Error Rate: {summary.get('error_rate', 0):.1f}%")
        print()
        print(f"Average Score: {summary.get('average_score', 0):.1f}/{summary.get('total_points', 100)}")
        print(f"Average Percentage: {summary.get('average_percentage', 0):.1f}%")
        print(f"Pass Rate: {summary.get('pass_rate', 0):.1f}%")
        print()
        print("Score Distribution:")
        dist = summary.get('score_distribution', {})
        print(f"  Excellent (90%+): {dist.get('excellent', 0)}")
        print(f"  Good (80-89%): {dist.get('good', 0)}")
        print(f"  Fair (70-79%): {dist.get('fair', 0)}")
        print(f"  Poor (<70%): {dist.get('poor', 0)}")
        print("="*60)


def main():
    """Main function to run the transcript testing."""
    print("Starting GSquare Transcript Testing...")
    
    # Configuration
    api_url = os.getenv('GSQUARE_API_URL', 'http://localhost:8000')
    use_upload = os.getenv('USE_UPLOAD_ENDPOINT', 'false').lower() == 'true'
    
    print(f"API URL: {api_url}")
    print(f"Using upload endpoint: {use_upload}")
    
    # Initialize tester
    try:
        tester = TranscriptTester(api_base_url=api_url)
    except Exception as e:
        print(f"Failed to initialize tester: {e}")
        print("\nMake sure the API server is running with:")
        print("uvicorn api.main:app --reload")
        return
    
    # Test all transcripts
    results = tester.test_all_transcripts(use_upload_endpoint=use_upload)
    
    if not results:
        print("No results generated. Check if transcript files exist in fuel-docs/")
        return
    
    # Print summary
    tester.print_summary()
    
    # Save results
    tester.save_results()
    
    print("\nTesting completed! Check the test_results/ directory for detailed reports.")


if __name__ == "__main__":
    main()
